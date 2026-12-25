"""Minimal cloud control-plane API. No social-platform secrets are accepted here."""
from __future__ import annotations
import secrets, uuid
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Literal
from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint, select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str
    dashboard_api_token: str
    agent_api_token: str
    agent_heartbeat_timeout_seconds: int = 90
    auto_create_schema: bool = False
s = Settings()
engine = create_async_engine(s.database_url, pool_pre_ping=True)
Session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

class Base(DeclarativeBase): pass
class Status(str, Enum):
    pending_approval="pending_approval"; approved="approved"; rejected="rejected"
    running="running"; paused="paused"; interrupted="interrupted"; completed="completed"; failed="failed"

class Task(Base):
    __tablename__="tasks"
    __table_args__=(UniqueConstraint("idempotency_key", name="uq_tasks_idempotency_key"),)
    id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    legacy_task_id: Mapped[str|None]=mapped_column(String(160), nullable=True, index=True)
    platform: Mapped[str]=mapped_column(String(32), index=True)
    action: Mapped[str]=mapped_column(String(64))
    post_url: Mapped[str]=mapped_column(Text)
    draft_text: Mapped[str]=mapped_column(Text, default="")
    status: Mapped[str]=mapped_column(String(32), default=Status.pending_approval.value, index=True)
    idempotency_key: Mapped[str]=mapped_column(String(200))
    version: Mapped[int]=mapped_column(Integer, default=1)
    assigned_agent: Mapped[str|None]=mapped_column(String(120), nullable=True, index=True)
    approved_by: Mapped[str|None]=mapped_column(String(160), nullable=True)
    approved_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True), nullable=True)
    approval_comment: Mapped[str|None]=mapped_column(Text, nullable=True)
    external_id: Mapped[str|None]=mapped_column(String(200), nullable=True)
    result_url: Mapped[str|None]=mapped_column(Text, nullable=True)
    error_code: Mapped[str|None]=mapped_column(String(100), nullable=True)
    error_message: Mapped[str|None]=mapped_column(Text, nullable=True)
    payload: Mapped[dict[str,Any]]=mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

class Agent(Base):
    __tablename__="agents"
    id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_name: Mapped[str]=mapped_column(String(120), unique=True)
    status: Mapped[str]=mapped_column(String(32), default="offline")
    last_heartbeat: Mapped[datetime|None]=mapped_column(DateTime(timezone=True), nullable=True)
    metrics: Mapped[dict[str,Any]]=mapped_column(JSONB, default=dict)
    last_error: Mapped[str|None]=mapped_column(Text, nullable=True)

class AuditEvent(Base):
    __tablename__="audit_events"
    id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    actor: Mapped[str]=mapped_column(String(160))
    action: Mapped[str]=mapped_column(String(80))
    task_id: Mapped[uuid.UUID|None]=mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    details: Mapped[dict[str,Any]]=mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True), server_default=func.now())

class TaskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: str; action: str="prepare_comment"; post_url: str; draft_text: str=""
    idempotency_key: str=Field(min_length=8, max_length=200)
    legacy_task_id: str|None=None; payload: dict[str,Any]=Field(default_factory=dict)
    @field_validator("payload")
    @classmethod
    def reject_secrets(cls, value):
        forbidden=("token","secret","cookie","password","authorization","profile","credential")
        def walk(item):
            if isinstance(item, dict):
                for key, child in item.items():
                    if any(word in str(key).lower() for word in forbidden):
                        raise ValueError("Credential-like fields are forbidden in cloud payloads")
                    walk(child)
            elif isinstance(item, list):
                for child in item: walk(child)
        walk(value)
        return value
class Decision(BaseModel): expected_version: int; comment: str|None=None
class Heartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_name: str; status: str="online"; metrics: dict[str,Any]=Field(default_factory=dict); last_error: str|None=None

    @field_validator("metrics")
    @classmethod
    def reject_metric_secrets(cls, value):
        forbidden=("token","secret","cookie","password","authorization","profile","credential","api_key")
        def walk(item):
            if isinstance(item, dict):
                for key, child in item.items():
                    if any(word in str(key).lower() for word in forbidden):
                        raise ValueError("Credential-like fields are forbidden in agent metrics")
                    walk(child)
            elif isinstance(item, list):
                for child in item: walk(child)
        walk(value)
        return value
class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_name: str
    status: Status; expected_version: int; external_id: str|None=None; result_url: str|None=None
    error_code: str|None=None; error_message: str|None=None
class TaskOut(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id: uuid.UUID; legacy_task_id: str|None; platform: str; action: str; post_url: str; draft_text: str
    status: str; version: int; approved_by: str|None; approved_at: datetime|None
    external_id: str|None; result_url: str|None; error_code: str|None; error_message: str|None
    created_at: datetime; updated_at: datetime

async def db():
    async with Session() as session: yield session
def token_ok(value: str|None, expected: str) -> bool:
    return bool(value) and secrets.compare_digest(value, expected)
async def owner(authorization: str|None=Header(default=None)):
    value=authorization.removeprefix("Bearer ") if authorization else None
    if not token_ok(value, s.dashboard_api_token): raise HTTPException(401, "Owner authentication required")
    return "owner"
async def agent(authorization: str|None=Header(default=None)):
    value=authorization.removeprefix("Bearer ") if authorization else None
    if not token_ok(value, s.agent_api_token): raise HTTPException(401, "Agent authentication required")
    return "local-agent"
app=FastAPI(title="Irina Agent Control Plane", version="0.1.0")

@app.on_event("startup")
async def startup():
    # Opt-in development bootstrap only. Production schema changes must use Alembic.
    if s.auto_create_schema:
        async with engine.begin() as conn: await conn.run_sync(Base.metadata.create_all)
@app.get("/health")
async def health():
    async with engine.connect() as conn: await conn.execute(select(1))
    return {"status":"ok","database":"reachable","platform_credentials_stored":False}
@app.get("/api/tasks", response_model=list[TaskOut])
async def list_tasks(status: str|None=None, session: AsyncSession=Depends(db), _: str=Depends(owner)):
    q=select(Task).order_by(Task.created_at.desc()).limit(500)
    if status: q=q.where(Task.status==status)
    return list((await session.scalars(q)).all())
@app.post("/api/tasks", response_model=TaskOut, status_code=201)
async def create_task(body: TaskIn, session: AsyncSession=Depends(db), _: str=Depends(owner)):
    existing=await session.scalar(select(Task).where(Task.idempotency_key==body.idempotency_key))
    if existing: return existing
    task=Task(**body.model_dump(), status=Status.pending_approval.value)
    session.add(task)
    session.add(AuditEvent(actor="owner", action="task_created", details={"idempotency_key":body.idempotency_key}))
    try:
        await session.commit()
    except IntegrityError:
        # Two requests can both miss the initial lookup. The unique constraint
        # is the final arbiter; return the winner instead of leaking a 500.
        await session.rollback()
        existing = await session.scalar(select(Task).where(Task.idempotency_key == body.idempotency_key))
        if existing is not None:
            return existing
        raise
    await session.refresh(task)
    return task
@app.post("/api/tasks/{task_id}/approve", response_model=TaskOut)
async def approve(task_id: uuid.UUID, body: Decision, session: AsyncSession=Depends(db), actor: str=Depends(owner)):
    async with session.begin():
        task=await session.scalar(select(Task).where(Task.id==task_id).with_for_update())
        if not task: raise HTTPException(404,"Task not found")
        if task.version!=body.expected_version or task.status!=Status.pending_approval.value: raise HTTPException(409,"Task changed or not awaiting approval")
        task.status=Status.approved.value; task.approved_by=actor; task.approved_at=datetime.now(timezone.utc); task.approval_comment=body.comment; task.version+=1
        session.add(AuditEvent(actor=actor,action="task_approved",task_id=task.id,details={"version":task.version}))
    await session.refresh(task); return task
@app.post("/api/tasks/{task_id}/reject", response_model=TaskOut)
async def reject(task_id: uuid.UUID, body: Decision, session: AsyncSession=Depends(db), actor: str=Depends(owner)):
    async with session.begin():
        task=await session.scalar(select(Task).where(Task.id==task_id).with_for_update())
        if not task: raise HTTPException(404,"Task not found")
        if task.version!=body.expected_version or task.status!=Status.pending_approval.value: raise HTTPException(409,"Task changed or not awaiting approval")
        task.status=Status.rejected.value; task.approval_comment=body.comment; task.version+=1
        session.add(AuditEvent(actor=actor,action="task_rejected",task_id=task.id,details={"version":task.version}))
    await session.refresh(task); return task
@app.post("/api/agents/heartbeat")
async def heartbeat(body: Heartbeat, session: AsyncSession=Depends(db), _: str=Depends(agent)):
    async with session.begin():
        row=await session.scalar(select(Agent).where(Agent.agent_name==body.agent_name).with_for_update())
        if row is None: row=Agent(agent_name=body.agent_name); session.add(row)
        row.status=body.status; row.last_heartbeat=datetime.now(timezone.utc); row.metrics=body.metrics; row.last_error=body.last_error
    return {"ok":True}
@app.post("/api/agents/claim", response_model=TaskOut|None)
async def claim(agent_name: str, session: AsyncSession=Depends(db), _: str=Depends(agent)):
    async with session.begin():
        task=await session.scalar(select(Task).where(Task.status==Status.approved.value).order_by(Task.created_at).with_for_update(skip_locked=True).limit(1))
        if task is None: return None
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=s.agent_heartbeat_timeout_seconds)
        worker = await session.scalar(select(Agent).where(Agent.agent_name == agent_name).with_for_update())
        if worker is None or worker.status != "online" or worker.last_heartbeat is None or worker.last_heartbeat < cutoff:
            raise HTTPException(409, "Agent must have a fresh online heartbeat before claiming tasks")
        task.status=Status.running.value; task.assigned_agent=agent_name; task.version+=1
        session.add(AuditEvent(actor=agent_name,action="task_claimed",task_id=task.id,details={"version":task.version}))
    await session.refresh(task); return task
@app.post("/api/tasks/{task_id}/report", response_model=TaskOut)
async def report(task_id: uuid.UUID, body: Report, session: AsyncSession=Depends(db), _: str=Depends(agent)):
    async with session.begin():
        task=await session.scalar(select(Task).where(Task.id==task_id).with_for_update())
        if not task: raise HTTPException(404,"Task not found")
        if task.version!=body.expected_version or task.status!=Status.running.value or task.assigned_agent != body.agent_name:
            raise HTTPException(409,"Task lease/version/agent conflict")
        task.status=body.status.value; task.external_id=body.external_id; task.result_url=body.result_url
        task.error_code=body.error_code; task.error_message=body.error_message; task.version+=1
        session.add(AuditEvent(actor="local-agent",action="task_reported",task_id=task.id,details={"status":body.status.value}))
    await session.refresh(task); return task
@app.post("/api/agents/recover-stale")
async def recover_stale(session: AsyncSession=Depends(db), _: str=Depends(owner)):
    cutoff=datetime.now(timezone.utc)-timedelta(seconds=s.agent_heartbeat_timeout_seconds); changed=0
    async with session.begin():
        agents=list((await session.scalars(select(Agent))).all())
        by_name={a.agent_name:a for a in agents}
        rows=list((await session.scalars(select(Task).where(Task.status==Status.running.value).with_for_update(skip_locked=True))).all())
        for task in rows:
            assigned=by_name.get(task.assigned_agent or "")
            stale=(assigned is None or assigned.status!="online" or assigned.last_heartbeat is None or assigned.last_heartbeat<cutoff)
            if stale:
                task.status=Status.interrupted.value
                task.version+=1
                changed+=1
                session.add(AuditEvent(actor="system",action="task_interrupted_after_assigned_agent_timeout",task_id=task.id,details={"assigned_agent":task.assigned_agent}))
    return {"interrupted":changed}
@app.websocket("/ws/events")
async def events(ws: WebSocket):
    # Fail closed until one-time short-lived tickets and event fan-out are implemented.
    await ws.close(code=1013, reason="WebSocket temporarily disabled; secure ticket flow is not yet available")
