"""Supabase repository used only by FastAPI, plus an HTTP client used by the worker."""
from __future__ import annotations

import copy
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

if __package__:
    from .errors import ConfigurationError, TaskConflictError
else:
    from errors import ConfigurationError, TaskConflictError

WORKER_PLATFORMS = ("VK", "Instagram", "Telegram")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat()


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def task_priority(task: dict[str, Any]) -> int:
    payload = task.get("payload") if isinstance(task.get("payload"), dict) else {}
    try:
        return int(payload.get("priority", 0))
    except (TypeError, ValueError):
        return 0


def lease_is_active(payload: dict[str, Any], now: datetime | None = None) -> bool:
    expires = parse_iso(payload.get("lease_expires_at"))
    current = now or utc_now()
    return bool(expires and expires > current)


def retry_is_due(payload: dict[str, Any], now: datetime | None = None) -> bool:
    retry_at = parse_iso(payload.get("next_retry_at"))
    current = now or utc_now()
    return retry_at is None or retry_at <= current


class SupabaseTaskStore:
    """Atomic task claims against the existing public.promotion_tasks table."""

    def __init__(
        self,
        supabase_url: str,
        service_role_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.supabase_url = supabase_url.strip().rstrip("/")
        self.service_role_key = service_role_key.strip()
        if self.supabase_url and not self.supabase_url.startswith("https://"):
            raise ConfigurationError("SUPABASE_URL must use https://")
        self.client = httpx.AsyncClient(
            timeout=20,
            transport=transport,
            headers={
                # Supabase sb_secret_* keys are API keys, not JWTs.
                "apikey": self.service_role_key,
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )

    @property
    def configured(self) -> bool:
        return bool(self.supabase_url and self.service_role_key)

    @property
    def endpoint(self) -> str:
        if not self.configured:
            raise ConfigurationError("Supabase bridge is not configured in agent/.env")
        return f"{self.supabase_url}/rest/v1/promotion_tasks"

    async def close(self) -> None:
        await self.client.aclose()

    async def _request(self, method: str, *, params=None, json_body=None, prefer=None):
        headers = {"Prefer": prefer} if prefer else None
        response = await self.client.request(
            method,
            self.endpoint,
            params=params,
            json=json_body,
            headers=headers,
        )
        if response.is_error:
            detail = response.text[:300]
            raise RuntimeError(f"Supabase task store HTTP {response.status_code}: {detail}")
        if not response.content:
            return []
        return response.json()

    async def list_approved(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = await self._request(
            "GET",
            params={
                "select": "task_id,platform,post_url,status,payload,updated_at",
                "status": "eq.approved",
                "platform": "in.(VK,Instagram,Telegram)",
                "order": "updated_at.asc",
                "limit": str(limit),
            },
        )
        return rows if isinstance(rows, list) else []

    async def claim_next(self, agent_id: str, lease_seconds: int) -> dict[str, Any] | None:
        rows = await self.list_approved()
        candidates = sorted(rows, key=task_priority, reverse=True)
        now = utc_now()
        for row in candidates:
            payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
            if (
                payload.get("dry_run_completed_at")
                or lease_is_active(payload, now)
                or not retry_is_due(payload, now)
            ):
                continue
            previous_updated_at = row.get("updated_at")
            if not previous_updated_at:
                continue

            claim_token = uuid.uuid4().hex
            claimed_payload = copy.deepcopy(payload)
            claimed_payload.pop("next_retry_at", None)
            claimed_payload.update({
                "claim_agent_id": agent_id,
                "claim_token": claim_token,
                "claimed_at": now.isoformat(),
                "lease_expires_at": (now + timedelta(seconds=lease_seconds)).isoformat(),
            })
            updated_at = (now + timedelta(microseconds=1)).isoformat()
            result = await self._request(
                "PATCH",
                params={
                    "task_id": f"eq.{row['task_id']}",
                    "status": "eq.approved",
                    "updated_at": f"eq.{previous_updated_at}",
                },
                json_body={"payload": claimed_payload, "updated_at": updated_at},
                prefer="return=representation",
            )
            if result:
                updated = result[0]
                return {
                    "task_id": updated["task_id"],
                    "platform": updated["platform"],
                    "post_url": updated["post_url"],
                    "status": updated["status"],
                    "payload": updated.get("payload") or claimed_payload,
                    "claim_token": claim_token,
                    "claim_updated_at": updated.get("updated_at", updated_at),
                }
        return None

    async def record_dry_run(
        self,
        task_id: str,
        claim_token: str,
        claim_updated_at: str,
        result: dict[str, Any],
    ) -> None:
        row = await self._read_claimed_row(task_id, claim_token, claim_updated_at)
        payload = copy.deepcopy(row.get("payload") or {})
        payload.pop("claim_token", None)
        payload.pop("claim_agent_id", None)
        payload.pop("claimed_at", None)
        payload.pop("lease_expires_at", None)
        payload["dry_run_result"] = result
        payload["dry_run_completed_at"] = iso_now()
        updated_at = iso_now()
        updated = await self._request(
            "PATCH",
            params={
                "task_id": f"eq.{task_id}",
                "status": "eq.approved",
                "updated_at": f"eq.{claim_updated_at}",
                "payload->>claim_token": f"eq.{claim_token}",
            },
            json_body={"payload": payload, "updated_at": updated_at},
            prefer="return=representation",
        )
        if not updated:
            raise TaskConflictError("Task changed before the dry-run result could be saved.")

    async def record_failure(
        self,
        task_id: str,
        claim_token: str,
        claim_updated_at: str,
        error: str,
        retryable: bool,
    ) -> None:
        row = await self._read_claimed_row(task_id, claim_token, claim_updated_at)
        payload = copy.deepcopy(row.get("payload") or {})
        attempts = int(payload.get("agent_attempts", 0)) + 1
        payload["agent_attempts"] = attempts
        payload["last_agent_error"] = error[:500]
        payload["last_agent_error_at"] = iso_now()
        payload.pop("claim_token", None)
        payload.pop("claim_agent_id", None)
        payload.pop("claimed_at", None)
        payload.pop("lease_expires_at", None)

        if retryable and attempts < 3:
            delay_seconds = min(5 * (2 ** (attempts - 1)), 300)
            payload["next_retry_at"] = (
                utc_now() + timedelta(seconds=delay_seconds)
            ).isoformat()
            status = "approved"
        else:
            payload.pop("next_retry_at", None)
            status = "failed"

        updated_at = iso_now()
        updated = await self._request(
            "PATCH",
            params={
                "task_id": f"eq.{task_id}",
                "status": "eq.approved",
                "updated_at": f"eq.{claim_updated_at}",
                "payload->>claim_token": f"eq.{claim_token}",
            },
            json_body={"payload": payload, "status": status, "updated_at": updated_at},
            prefer="return=representation",
        )
        if not updated:
            raise TaskConflictError("Task changed before the failure result could be saved.")

    async def _read_claimed_row(
        self, task_id: str, claim_token: str, claim_updated_at: str
    ) -> dict[str, Any]:
        rows = await self._request(
            "GET",
            params={
                "select": "task_id,platform,post_url,status,payload,updated_at",
                "task_id": f"eq.{task_id}",
                "status": "eq.approved",
                "updated_at": f"eq.{claim_updated_at}",
                "payload->>claim_token": f"eq.{claim_token}",
                "limit": "1",
            },
        )
        if not rows:
            raise TaskConflictError("Task claim expired or was changed by another worker.")
        return rows[0]


class TaskAPIClient:
    """Worker-side client. It knows only the local FastAPI URL and API key."""

    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url.rstrip("/")
        self.client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=20,
            headers={"X-Agent-API-Key": api_key},
        )

    async def close(self) -> None:
        await self.client.aclose()

    async def health(self) -> dict[str, Any]:
        response = await self.client.get("/health")
        response.raise_for_status()
        return response.json()

    async def claim_next(self, agent_id: str) -> dict[str, Any] | None:
        response = await self.client.post(
            "/internal/tasks/claim",
            json={"agent_id": agent_id},
        )
        response.raise_for_status()
        return response.json()

    async def record_dry_run(self, task: dict[str, Any], result: dict[str, Any]) -> None:
        response = await self.client.post(
            f"/internal/tasks/{task['task_id']}/dry-run-result",
            json={
                "claim_token": task["claim_token"],
                "claim_updated_at": task["claim_updated_at"],
                "result": result,
            },
        )
        response.raise_for_status()

    async def record_failure(
        self, task: dict[str, Any], error: str, retryable: bool
    ) -> None:
        response = await self.client.post(
            f"/internal/tasks/{task['task_id']}/failure",
            json={
                "claim_token": task["claim_token"],
                "claim_updated_at": task["claim_updated_at"],
                "error": error,
                "retryable": retryable,
            },
        )
        response.raise_for_status()
