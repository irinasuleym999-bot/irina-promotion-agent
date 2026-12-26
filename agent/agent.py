"""Local worker. It communicates with FastAPI and never connects to Supabase."""
from __future__ import annotations

import asyncio
import logging
import signal
from typing import Any

from platforms import PlatformRegistry
from tasks import TaskAPIClient
from websocket import AgentWebSocketClient

logger = logging.getLogger("irina.agent")


class Agent:
    def __init__(self, settings):
        self.settings = settings
        self.tasks = TaskAPIClient(settings.api_base_url, settings.api_key)
        self.platforms = PlatformRegistry(settings)
        self.websocket = AgentWebSocketClient(
            settings.api_base_url,
            settings.api_key,
            settings.agent_id,
            settings.heartbeat_seconds,
        )
        self._stop = asyncio.Event()
        self._worker_task: asyncio.Task | None = None
        self._websocket_task: asyncio.Task | None = None

    async def start(self) -> None:
        if self._worker_task is not None:
            return
        self._stop.clear()
        self._worker_task = asyncio.create_task(self._work_loop(), name="agent-worker")
        self._websocket_task = asyncio.create_task(
            self.websocket.run_forever(), name="agent-websocket"
        )
        logger.info("Agent started in dry-run mode.")

    async def stop(self) -> None:
        self._stop.set()
        await self.websocket.stop()
        for task in (self._worker_task, self._websocket_task):
            if task:
                task.cancel()
        for task in (self._worker_task, self._websocket_task):
            if task:
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._worker_task = None
        self._websocket_task = None
        await self.tasks.close()
        logger.info("Agent stopped.")

    async def _work_loop(self) -> None:
        while not self._stop.is_set():
            try:
                task = await self.tasks.claim_next(self.settings.agent_id)
                if task:
                    await self.run_task(task)
                else:
                    await asyncio.sleep(self.settings.poll_seconds)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # Avoid logging exception strings that may contain request URLs or secrets.
                logger.error("Agent loop error (%s); retrying.", type(exc).__name__)
                await asyncio.sleep(self.settings.poll_seconds)

    async def run_task(self, task: dict[str, Any]) -> None:
        platform_name = task.get("platform", "")
        try:
            adapter = self.platforms.get(platform_name)
            authorization = await adapter.check_authorization()
            result = await adapter.dry_run(task)
            result["authorization"] = authorization
            result["real_publish_attempted"] = False
            result["execution_mode"] = "dry_run"
            await self.tasks.record_dry_run(task, result)
            logger.info("Dry-run recorded for task %s (%s).", task.get("task_id"), platform_name)
        except Exception as exc:
            retryable = isinstance(exc, (OSError, asyncio.TimeoutError))
            safe_error = f"{type(exc).__name__}: task was not published"
            try:
                await self.tasks.record_failure(task, safe_error, retryable)
            except Exception as save_exc:
                logger.error(
                    "Could not persist task failure (%s); task may be retried after lease expiry.",
                    type(save_exc).__name__,
                )

    def install_signal_handlers(self, loop: asyncio.AbstractEventLoop) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self._stop.set)
            except (NotImplementedError, RuntimeError):
                # Windows event loops do not support add_signal_handler in all modes.
                pass
