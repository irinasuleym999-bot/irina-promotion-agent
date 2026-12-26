"""Authenticated WebSocket heartbeat client with exponential reconnect."""
from __future__ import annotations

import asyncio
import json
import logging

import websockets
from websockets.exceptions import WebSocketException

logger = logging.getLogger("irina.agent.websocket")


class AgentWebSocketClient:
    def __init__(self, base_url: str, api_key: str, agent_id: str, heartbeat_seconds: int = 30):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.agent_id = agent_id
        self.heartbeat_seconds = heartbeat_seconds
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
                    while not self._stop.is_set():
                        message = json.dumps({
                            "type": "heartbeat",
                            "agent_id": self.agent_id,
                        })
                        await socket.send(message)
                        try:
                            reply = await asyncio.wait_for(
                                socket.recv(), timeout=min(self.heartbeat_seconds, 10)
                            )
                            if json.loads(reply).get("type") != "heartbeat_ack":
                                logger.warning("Unexpected WebSocket message; ignoring.")
                        except asyncio.TimeoutError:
                            logger.warning("WebSocket heartbeat acknowledgement timed out.")
                            break
                        try:
                            await asyncio.wait_for(
                                self._stop.wait(), timeout=self.heartbeat_seconds
                            )
                        except asyncio.TimeoutError:
                            pass
            except (OSError, WebSocketException, asyncio.TimeoutError, ValueError):
                self.connected = False
                logger.warning("WebSocket disconnected; reconnecting with backoff.")
            finally:
                self.connected = False
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass
            delay = min(delay * 2, 30)
