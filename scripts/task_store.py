"""Durable task storage with Supabase PostgREST; JSON remains a local fallback.

Required cloud secrets: SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.
Never print or persist the service-role key. The database is the source of truth
when both settings are present; API failures are fatal to prevent silent loss.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone


def is_configured():
    return bool(os.environ.get("SUPABASE_URL", "").strip()
                and os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip())


def _base_url():
    value = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    if not value.startswith("https://"):
        raise RuntimeError("SUPABASE_URL должен начинаться с https://")
    return value


def _headers(prefer=None):
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not key:
        raise RuntimeError("Не задан SUPABASE_SERVICE_ROLE_KEY")
    headers = {
        # Supabase sb_secret_* keys are API keys, not JWTs.
        # Send them via apikey only; Authorization must carry a user JWT.
        "apikey": key,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    return headers


def _request(method, query="", payload=None, prefer=None):
    url = _base_url() + "/rest/v1/promotion_tasks"
    if query:
        url += "?" + query
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=_headers(prefer), method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else []
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Supabase task store HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Supabase task store connection error: {exc.reason}") from exc


def load_tasks():
    """Return the common tasks.json envelope from the durable database."""
    rows = _request("GET", "select=task_id,payload&order=updated_at.asc")
    tasks = []
    for row in rows:
        payload = row.get("payload")
        if isinstance(payload, dict):
            tasks.append(payload)
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "safety_note": "Drafts only. Publication requires an explicit approved action.",
        "tasks": tasks,
    }


def save_tasks(tasks):
    """Upsert complete task payloads by stable task_id; preserves unrelated rows."""
    now = datetime.now(timezone.utc).isoformat()
    rows = []
    for task in tasks:
        task_id = str(task.get("task_id", "")).strip()
        if not task_id:
            raise ValueError("Нельзя сохранить задание без task_id")
        rows.append({
            "task_id": task_id,
            "platform": task.get("platform"),
            "post_url": task.get("post_url"),
            "status": task.get("status", "pending_approval"),
            "payload": task,
            "updated_at": now,
        })
    if rows:
        _request("POST", "on_conflict=task_id", rows, "resolution=merge-duplicates,return=minimal")
    return len(rows)


def storage_mode():
    return "supabase" if is_configured() else "local_json"
