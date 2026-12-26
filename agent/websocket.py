"""Authenticated WebSocket heartbeat client with exponential reconnect."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Callable

import websockets
from websockets.exceptions import WebSocketException

logger = logging.getLogger("irina.agent.websocket")


class AgentWebSocketClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        agent_id: str,
        heartbeat_seconds: int = 30,
        on_task_available: Callable[[], None] | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.agent_id = agent_id
        self.heartbeat_seconds = heartbeat_seconds
        self.on_task_available = on_task_available
        self._stop = asyncio.Event()
        self.connected = False

    def _url(self) -> str:
        if self.base_url.startswith("https://"):
            prefix = "wss://" + self.base_url[len("https://"):]
        elif self.base_url.startswith("http://"):
            prefix = "ws://" + self.base_url[len("http://"):]
        else:
            raise ValueError("AGENT_API_BASE_URL must start with http:// or https://")
        return f"{prefix}/ws/agents/{self.agent_id}"

    async def stop(self) -> None:
        self._stop.set()

    async def _send_heartbeats(self, socket) -> None:
        while not self._stop.is_set():
            await socket.send(json.dumps({
                "type": "heartbeat",
                "agent_id": self.agent_id,
            }))
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.heartbeat_seconds)
            except asyncio.TimeoutError:
                pass

    async def _receive_events(self, socket) -> None:
        async for raw in socket:
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                logger.warning("Ignored malformed WebSocket message.")
                continue
            if message.get("type") == "task_available" and self.on_task_available:
                self.on_task_available()
            elif message.get("type") not in {"heartbeat_ack", "connected"}:
                logger.warning("Ignored unknown WebSocket event type.")

    async def run_forever(self) -> None:
        delay = 1
        while not self._stop.is_set():
            try:
                async with websockets.connect(
                    self._url(),
                    additional_headers={"X-Agent-API-Key": self.api_key},
                    ping_interval=20,
                    close_timeout=5,
                ) as socket:
                    self.connected = True
                    delay = 1
                    heartbeat_task = asyncio.create_task(self._send_heartbeats(socket))
                    receive_task = asyncio.create_task(self._receive_events(socket))
                    try:
                        done, pending = await asyncio.wait(
                            {heartbeat_task, receive_task},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        for task in done:
                            exception = task.exception()
                            if exception:
                                raise exception
                    finally:
                        for task in (heartbeat_task, receive_task):
                            if not task.done():
                                task.cancel()
                        await asyncio.gather(
                            heartbeat_task, receive_task, return_exceptions=True
                        )
            except asyncio.CancelledError:
                raise
            except (OSError, WebSocketException, asyncio.TimeoutError, ValueError):
                if not self._stop.is_set():
                    logger.warning("WebSocket disconnected; reconnecting with backoff.")
            finally:
                self.connected = False
            if self._stop.is_set():
                break
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass
            delay = min(delay * 2, 30)
