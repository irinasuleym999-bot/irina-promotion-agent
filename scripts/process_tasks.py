import json
from pathlib import Path
from urllib.parse import urlparse\n\nfrom task_store import is_configured as task_store_configured, load_tasks as load_durable_tasks

ROOT = Path(__file__).resolve().parents[1]
TASKS_FILE = ROOT / "tasks.json"
ALLOWED_PLATFORMS = {"Instagram", "VK", "Telegram", "MAX"}
ALLOWED_ACTIONS = {"prepare_comment", "comment"}
ALLOWED_STATUSES = {"pending_approval", "approved", "completed", "rejected", "failed"}


def validate_task(task, index):
    required = ("task_id", "platform", "post_url", "action", "comment", "pause_seconds", "status")
    missing = [key for key in required if key not in task]
    if missing:
        raise ValueError(f"Задание {index}: нет полей {', '.join(missing)}")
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
    if not isinstance(task["pause_seconds"], int) or task["pause_seconds"] < 0:
        raise ValueError(f"Задание {index}: pause_seconds должно быть целым числом >= 0")


def main():
    if not TASKS_FILE.exists():
        print("Файл tasks.json не найден.")
        return
    data = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or not isinstance(data.get("tasks"), list):
        raise ValueError("Неверная структура tasks.json: ожидается schema_version=1 и массив tasks.")
    for i, task in enumerate(data["tasks"], start=1):
        validate_task(task, i)
    approved = [t for t in data["tasks"] if t["status"] == "approved"]
    waiting = [t for t in data["tasks"] if t["status"] == "pending_approval"]
    print(f"Всего заданий: {len(data['tasks'])}")
    print(f"Ожидают одобрения: {len(waiting)}")
    print(f"Одобрено: {len(approved)}")
    if approved:
        print("\nОдобренные задания проверены и готовы к следующему этапу интеграции.")
        print("Публикация пока не выполняется: модуль отправки не подключён.")
    else:
        print("\nНет одобренных заданий. Ничего не отправлено.")


if __name__ == "__main__":
    main()
