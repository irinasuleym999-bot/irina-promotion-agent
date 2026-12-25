"""Validate the durable task queue without executing or publishing tasks."""
import json
from pathlib import Path
from urllib.parse import urlparse

from task_store import is_configured as task_store_configured
from task_store import load_tasks as load_durable_tasks

ROOT = Path(__file__).resolve().parents[1]
TASKS_FILE = ROOT / "tasks.json"
ALLOWED_PLATFORMS = {"Instagram", "VK", "Telegram", "MAX"}
ALLOWED_ACTIONS = {"prepare_comment", "comment"}
ALLOWED_STATUSES = {"pending_approval", "approved", "completed", "rejected", "failed"}


def validate_task(task, index):
    if not isinstance(task, dict):
        raise ValueError(f"Задание {index}: ожидается объект")
    required = ("task_id", "platform", "post_url", "action", "comment", "pause_seconds", "status")
    missing = [key for key in required if key not in task]
    if missing:
        raise ValueError(f"Задание {index}: нет полей {', '.join(missing)}")
    if not isinstance(task["task_id"], str) or not task["task_id"].strip():
        raise ValueError(f"Задание {index}: task_id должен быть непустой строкой")
    if task["platform"] not in ALLOWED_PLATFORMS:
        raise ValueError(f"Задание {index}: неизвестная площадка")
    if task["action"] not in ALLOWED_ACTIONS:
        raise ValueError(f"Задание {index}: неизвестное действие")
    if task["status"] not in ALLOWED_STATUSES:
        raise ValueError(f"Задание {index}: неизвестный статус")
    parsed = urlparse(task["post_url"])
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(f"Задание {index}: нужна корректная HTTPS-ссылка")
    if not isinstance(task["comment"], str) or not task["comment"].strip():
        raise ValueError(f"Задание {index}: текст комментария пуст")
    if not isinstance(task["pause_seconds"], int) or isinstance(task["pause_seconds"], bool) or task["pause_seconds"] < 0:
        raise ValueError(f"Задание {index}: pause_seconds должно быть целым числом >= 0")


def load_queue():
    """Use Supabase as source of truth when configured; never silently fall back."""
    if task_store_configured():
        data = load_durable_tasks()
        storage = "Supabase"
    else:
        if not TASKS_FILE.exists():
            data = {"schema_version": 1, "tasks": []}
        else:
            data = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
        storage = "local tasks.json"
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("tasks"), list):
        raise ValueError("Неверная структура очереди: ожидается schema_version=1 и массив tasks.")
    return data, storage


def main():
    data, storage = load_queue()
    for i, task in enumerate(data["tasks"], start=1):
        validate_task(task, i)
    approved = [task for task in data["tasks"] if task["status"] == "approved"]
    waiting = [task for task in data["tasks"] if task["status"] == "pending_approval"]
    print(f"Источник очереди: {storage}")
    print(f"Всего заданий: {len(data['tasks'])}")
    print(f"Ожидают одобрения: {len(waiting)}")
    print(f"Одобрено: {len(approved)}")
    print("Проверка завершена. Исполнение и публикация этим скриптом не выполняются.")


if __name__ == "__main__":
    main()
