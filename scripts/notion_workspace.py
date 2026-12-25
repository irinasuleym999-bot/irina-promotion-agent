"""Notion-backed task workspace adapter (single-worker, approval-first).

This is an additive bridge. It does not replace tasks.json or publish anything.
Requires NOTION_API_KEY and NOTION_DATA_SOURCE_ID in the local environment.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any

API_BASE = "https://api.notion.com/v1"
API_VERSION = "2025-09-03"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TASKS = ROOT / "tasks.json"
LOCK_FILE = ROOT / ".notion-workspace.lock"
ALLOWED_PLATFORMS = {"Instagram", "Telegram", "VK", "MAX"}
STATUS_TO_APPROVAL = {
    "pending_approval": "Pending",
    "approved": "Approved",
    "rejected": "Rejected",
}
SELECTABLE_STATUSES = {
    "pending_approval", "approved", "rejected", "publishing",
    "publish_unknown", "completed", "failed", "paused", "interrupted",
}


class NotionAPIError(RuntimeError):
    pass


class NotionClient:
    def __init__(self, token: str, data_source_id: str, opener=None):
        if not token:
            raise ValueError("Не задан NOTION_API_KEY.")
        if not data_source_id:
            raise ValueError("Не задан NOTION_DATA_SOURCE_ID.")
        self.token = token
        self.data_source_id = data_source_id.replace("-", "")
        self.opener = opener or urllib.request.urlopen

    def request(self, method: str, path: str, payload: dict | None = None):
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            API_BASE + path,
            data=body,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Notion-Version": API_VERSION,
                "Content-Type": "application/json",
            },
        )
        attempts = 3 if method in {"GET", "PATCH"} else 1
        for attempt in range(attempts):
            try:
                with self.opener(request, timeout=20) as response:
                    raw = response.read().decode("utf-8")
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:1000]
                if exc.code == 429 and attempt + 1 < attempts:
                    retry_after = int(exc.headers.get("Retry-After", "2"))
                    time.sleep(min(max(retry_after, 1), 10))
                    continue
                raise NotionAPIError(f"Notion API HTTP {exc.code}: {detail}") from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                if attempt + 1 < attempts:
                    time.sleep(1 + attempt)
                    continue
                raise NotionAPIError(f"Notion API connection failed: {exc}") from exc
        raise NotionAPIError("Notion API request failed after retries.")

    def query_by_idempotency_key(self, key: str) -> list[dict]:
        payload = {
            "filter": {
                "property": "Idempotency Key",
                "rich_text": {"equals": key},
            },
            "page_size": 10,
        }
        result = self.request(
            "POST",
            f"/data_sources/{self.data_source_id}/query",
            payload,
        )
        return result.get("results", [])

    def create_task(self, task: dict) -> dict:
        key = idempotency_key(task)
        existing = self.query_by_idempotency_key(key)
        if existing:
            return {"created": False, "page": existing[0], "reason": "already_exists"}

        # Imported records must never inherit approval from the local queue.
        # A human must approve each item in Notion after reviewing its content.
        status = "pending_approval"
        approval = "Pending"
        title = str(task.get("source_title") or task.get("task_id") or "Новая задача")[:180]
        comment = str(task.get("comment") or task.get("draft_comment") or "")
        source_url = str(task.get("post_url") or task.get("url") or "")
        platform = task.get("platform")
        if platform not in ALLOWED_PLATFORMS:
            raise ValueError(f"Неизвестная площадка: {platform!r}")
        properties = {
            "Task": {"title": [{"text": {"content": title}}]},
            "Platform": {"select": {"name": platform}},
            "Execution Status": {"select": {"name": status}},
            "Approval Status": {"select": {"name": approval}},
            "Idempotency Key": {"rich_text": [{"text": {"content": key}}]},
            "Agent ID": {"rich_text": [{"text": {"content": "local-irina-agent"}}]},
            "Draft Text": {"rich_text": [{"text": {"content": comment[:2000]}}]},
        }
        if source_url:
            properties["Source URL"] = {"url": source_url}
        return {
            "created": True,
            "page": self.request("POST", "/pages", {
                "parent": {"type": "data_source_id", "data_source_id": self.data_source_id},
                "properties": properties,
            }),
            "reason": "created",
        }

    def list_tasks(self, status: str | None = None, page_size: int = 50) -> list[dict]:
        payload: dict[str, Any] = {"page_size": min(max(page_size, 1), 100)}
        if status:
            if status not in SELECTABLE_STATUSES:
                raise ValueError(f"Недопустимый статус: {status}")
            payload["filter"] = {
                "property": "Execution Status",
                "select": {"equals": status},
            }
        result = self.request(
            "POST",
            f"/data_sources/{self.data_source_id}/query",
            payload,
        )
        return result.get("results", [])

    def update_status(self, page_id: str, status: str, note: str | None = None) -> dict:
        if status not in SELECTABLE_STATUSES:
            raise ValueError(f"Недопустимый статус: {status}")
        approval = STATUS_TO_APPROVAL.get(status)
        if approval is None:
            approval = "Approved" if status in {
                "publishing", "publish_unknown", "completed"
            } else "Pending"
        properties: dict[str, Any] = {
            "Execution Status": {"select": {"name": status}},
            "Approval Status": {"select": {"name": approval}},
        }
        if note is not None:
            properties["Publication Result"] = {
                "rich_text": [{"text": {"content": note[:2000]}}]
            }
        return self.request("PATCH", f"/pages/{page_id.replace('-', '')}", {
            "properties": properties,
        })


def idempotency_key(task: dict) -> str:
    supplied = str(task.get("idempotency_key") or task.get("task_id") or "").strip()
    if supplied:
        return supplied[:200]
    stable = str(task.get("post_url") or task.get("url") or json.dumps(task, sort_keys=True))
    return "irina-" + hashlib.sha256(stable.encode("utf-8")).hexdigest()[:32]


@contextmanager
def single_worker_lock(path: Path = LOCK_FILE):
    """Prevent two local sync processes from overlapping on this workstation."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            if handle.read(1) == b"":
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("Уже запущен другой процесс синхронизации Notion.") from exc
        else:
            import fcntl
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError("Уже запущен другой процесс синхронизации Notion.") from exc
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def load_client() -> NotionClient:
    return NotionClient(
        os.environ.get("NOTION_API_KEY", "").strip(),
        os.environ.get("NOTION_DATA_SOURCE_ID", "").strip(),
    )


def sync_local_queue(client: NotionClient, tasks_path: Path = DEFAULT_TASKS, dry_run: bool = True) -> dict:
    if not tasks_path.exists():
        raise FileNotFoundError(f"Не найден файл очереди: {tasks_path}")
    data = json.loads(tasks_path.read_text(encoding="utf-8-sig"))
    if data.get("schema_version") != 1 or not isinstance(data.get("tasks"), list):
        raise ValueError("Некорректная структура tasks.json; синхронизация отменена.")
    created = 0
    existing = 0
    with single_worker_lock():
        for task in data["tasks"]:
            if not isinstance(task, dict):
                continue
            if dry_run:
                key = idempotency_key(task)
                if client.query_by_idempotency_key(key):
                    existing += 1
                else:
                    created += 1
                continue
            result = client.create_task(task)
            if result["created"]:
                created += 1
            else:
                existing += 1
    return {"created": created, "already_exists": existing, "total": created + existing, "dry_run": dry_run}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Безопасная синхронизация очереди с Notion.")
    sub = parser.add_subparsers(dest="command", required=True)
    sync = sub.add_parser("sync", help="Добавить отсутствующие задачи из tasks.json в Notion.")
    sync.add_argument("--tasks", type=Path, default=DEFAULT_TASKS)
    sync.add_argument("--apply", action="store_true", help="Создать отсутствующие записи в Notion. Без этого флага выполняется только предварительный просмотр.")
    listing = sub.add_parser("list", help="Показать задачи из Notion.")
    listing.add_argument("--status", choices=sorted(SELECTABLE_STATUSES))
    listing.add_argument("--limit", type=int, default=50)
    args = parser.parse_args(argv)
    try:
        client = load_client()
        if args.command == "sync":
            result = sync_local_queue(client, args.tasks, dry_run=not args.apply)
            mode = "ПРЕДПРОСМОТР" if result["dry_run"] else "ЗАПИСЬ В NOTION"
            print(f"{mode}: новых записей {result['created']}, уже существуют {result['already_exists']}.")
            if result["dry_run"]:
                print("Ничего не создано. Для записи после проверки запустите команду с --apply.")
        else:
            rows = client.list_tasks(args.status, args.limit)
            print(f"Задач получено: {len(rows)}")
            for row in rows:
                props = row.get("properties", {})
                title = props.get("Task", {}).get("title", [])
                name = "".join(part.get("plain_text", "") for part in title)
                status = props.get("Execution Status", {}).get("select", {})
                print(f"- {name} | {status.get('name', 'без статуса')} | {row.get('url', '')}")
    except Exception as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
