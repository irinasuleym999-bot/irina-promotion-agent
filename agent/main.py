"""FastAPI bridge to the existing Supabase queue and local agent worker."""
from __future__ import annotations

import hmac
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
import uvicorn

if __package__:
    from .agent import Agent
    from .config import Settings
    from .tasks import SupabaseTaskStore
else:
    from agent import Agent
    from config import Settings
    from tasks import SupabaseTaskStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("irina.agent.api")

settings = Settings.from_env()
store = SupabaseTaskStore(settings.supabase_url, settings.supabase_service_role_key)
agent: Agent | None = None
active_sockets: set[WebSocket] = set()
heartbeats: dict[str, str] = {}


class ClaimRequest(BaseModel):
    agent_id: str = Field(min_length=1, max_length=100)


class DryRunResultRequest(BaseModel):
    claim_token: str = Field(min_length=16, max_length=128)
    claim_updated_at: str = Field(min_length=10, max_length=80)
    result: dict[str, Any]


class FailureRequest(BaseModel):
    claim_token: str = Field(min_length=16, max_length=128)
    claim_updated_at: str = Field(min_length=10, max_length=80)
    error: str = Field(min_length=1, max_length=500)
    retryable: bool = False


class NotifyRequest(BaseModel):
    task_id: str | None = Field(default=None, max_length=128)


async def require_agent_key(x_agent_api_key: str | None = Header(default=None, alias="X-Agent-API-Key")):
    expected = settings.api_key
    if not expected or not x_agent_api_key or not hmac.compare_digest(expected, x_agent_api_key):
        raise HTTPException(status_code=401, detail="Invalid or missing local agent API key")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global agent
    settings.validate_local_server()
    if settings.autostart and settings.supabase_configured:
        agent = Agent(settings)
        await agent.start()
    elif settings.autostart:
        logger.warning("Agent worker not started: Supabase bridge credentials are not configured.")
    try:
        yield
    finally:
        if agent is not None:
            await agent.stop()
            agent = None
        await store.close()


app = FastAPI(
    title="Irina Local Agent Bridge",
    version="0.1.0",
    description="Local-only FastAPI bridge. All task execution remains dry-run.",
    lifespan=lifespan,
)


@app.get("/health")
async def health():
    return {
        "status": "ok" if settings.supabase_configured else "degraded",
        "api": "available",
        "supabase_configured": settings.supabase_configured,
        "agent_running": agent is not None,
        "dry_run": True,
        "real_publication_enabled": False,
        "queue_table": "public.promotion_tasks",
    }


@app.get("/health/agents", dependencies=[Depends(require_agent_key)])
async def agent_health():
    return {
        "active_websocket_connections": len(active_sockets),
        "last_heartbeats": heartbeats,
    }


@app.post("/internal/tasks/claim", dependencies=[Depends(require_agent_key)])
async def claim_task(request: ClaimRequest):
    if not settings.supabase_configured:
        raise HTTPException(status_code=503, detail="Supabase bridge is not configured")
    try:
        return await store.claim_next(request.agent_id, settings.lease_seconds)
    except Exception as exc:
        logger.error("Task claim failed (%s).", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Task store is temporarily unavailable") from exc


@app.post("/internal/tasks/{task_id}/dry-run-result", dependencies=[Depends(require_agent_key)])
async def record_dry_run(task_id: str, request: DryRunResultRequest):
    try:
        await store.record_dry_run(
            task_id, request.claim_token, request.claim_updated_at, request.result
        )
        return {"saved": True, "task_id": task_id, "status": "approved", "mode": "dry_run"}
    except Exception as exc:
        logger.error("Dry-run result save failed (%s).", type(exc).__name__)
        raise HTTPException(status_code=409, detail="Task claim changed or result could not be saved") from exc


@app.post("/internal/tasks/{task_id}/failure", dependencies=[Depends(require_agent_key)])
async def record_failure(task_id: str, request: FailureRequest):
    try:
        await store.record_failure(
            task_id,
            request.claim_token,
            request.claim_updated_at,
            request.error,
            request.retryable,
        )
        return {"saved": True, "task_id": task_id}
    except Exception as exc:
        logger.error("Task failure save failed (%s).", type(exc).__name__)
        raise HTTPException(status_code=409, detail="Task claim changed or failure could not be saved") from exc


@app.post("/internal/tasks/notify", dependencies=[Depends(require_agent_key)])
async def notify_task(request: NotifyRequest):
    message = {"type": "task_available", "task_id": request.task_id}
    disconnected = []
    for socket in list(active_sockets):
        try:
            await socket.send_json(message)
        except Exception:
            disconnected.append(socket)
    for socket in disconnected:
        active_sockets.discard(socket)
    return {"notified_connections": len(active_sockets) - len(disconnected)}


@app.websocket("/ws/agents/{agent_id}")
async def agent_websocket(websocket: WebSocket, agent_id: str):
    supplied = websocket.headers.get("x-agent-api-key", "")
    if not settings.api_key or not hmac.compare_digest(settings.api_key, supplied):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    active_sockets.add(websocket)
    await websocket.send_json({"type": "connected", "agent_id": agent_id})
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "reason": "invalid_json"})
                continue
            if message.get("type") == "heartbeat":
                heartbeats[agent_id] = datetime.now(timezone.utc).isoformat()
                await websocket.send_json({"type": "heartbeat_ack", "agent_id": agent_id})
    except WebSocketDisconnect:
        pass
    finally:
        active_sockets.discard(websocket)
        heartbeats.pop(agent_id, None)


if __name__ == "__main__":
    settings.validate_local_server()
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")
