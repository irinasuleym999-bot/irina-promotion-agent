"""Publish exactly one manually approved VK comment with a durable claim.

The task is moved to 'publishing' before the network request. If the process
crashes or the response is ambiguous, it becomes 'publish_unknown' and is
never retried automatically. The owner must reconcile it in VK manually.
"""
import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from task_queue import mutate_queue

ROOT = Path(__file__).resolve().parents[1]
TASKS_FILE = ROOT / "tasks.json"
LOG_FILE = ROOT / "reports" / "vk-publishing-log.jsonl"
API_VERSION = "5.199"

def parse_vk_post(url):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"vk.com", "www.vk.com", "vk.ru", "www.vk.ru"}:
        raise ValueError("Разрешены только прямые ссылки vk.com / vk.ru.")
    match = re.search(r"/wall(-?\\d+)_(\\d+)", parsed.path)
    if not match:
        raise ValueError("Не удалось распознать ссылку. Нужен формат /wallOWNER_POST.")
    return int(match.group(1)), int(match.group(2))

def vk_create_comment(token, owner_id, post_id, message, task_guid):
    params = urllib.parse.urlencode({
        "access_token": token,
        "v": API_VERSION,
        "owner_id": owner_id,
        "post_id": post_id,
        "message": message,
        "guid": str(task_guid),
    }).encode()
    request = urllib.request.Request(
        "https://api.vk.com/method/wall.createComment",
        data=params,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if "error" in payload:
        error = payload["error"]
        raise RuntimeError(f"VK API {error.get('error_code')}: {error.get('error_msg')}")
    return payload["response"]["comment_id"]

def main():
    token = os.environ.get("VK_ACCESS_TOKEN", "").strip()
    if not token:
        raise SystemExit("Не задан VK_ACCESS_TOKEN. Добавьте токен только в локальные переменные среды.")

    claimed = {}
    def claim_one(data):
        approved = [
            task for task in data["tasks"]
            if task.get("platform") == "VK"
            and task.get("status") == "approved"
            and task.get("action") in {"comment", "prepare_comment"}
        ]
        if not approved:
            return
        task = approved[0]
        if not isinstance(task.get("comment"), str) or not task["comment"].strip():
            raise ValueError("Пустой комментарий — отправка отменена.")
        task["status"] = "publishing"
        task["publishing_started_at"] = datetime.now(timezone.utc).isoformat()
        claimed.update(task)

    mutate_queue(TASKS_FILE, claim_one)
    if not claimed:
        print("Нет одобренных заданий VK. Ничего не опубликовано.")
        return

    task_id = claimed.get("task_id")
    try:
        owner_id, post_id = parse_vk_post(claimed["post_url"])
        pause = claimed.get("pause_seconds", 0)
        if not isinstance(pause, int) or pause < 0 or pause > 86400:
            raise ValueError("Некорректная пауза.")
        if pause:
            print(f"Ожидание {pause} секунд перед одним одобренным комментарием...")
            time.sleep(pause)
        comment_id = vk_create_comment(
            token, owner_id, post_id, claimed["comment"], task_id or "irina-task"
        )
    except Exception as exc:
        def mark_unknown(data):
            for task in data["tasks"]:
                if task.get("task_id") == task_id and task.get("status") == "publishing":
                    task["status"] = "publish_unknown"
                    task["publish_error"] = f"{type(exc).__name__}: {str(exc)[:240]}"
                    task["publish_checked_at"] = datetime.now(timezone.utc).isoformat()
        mutate_queue(TASKS_FILE, mark_unknown)
        raise SystemExit(
            "Результат отправки не подтверждён. Задача переведена в publish_unknown и не будет повторена автоматически. "
            "Проверь публикацию в VK вручную перед изменением статуса."
        ) from exc

    published_at = datetime.now(timezone.utc).isoformat()
    def mark_completed(data):
        for task in data["tasks"]:
            if task.get("task_id") == task_id and task.get("status") == "publishing":
                task["status"] = "completed"
                task["published_at"] = published_at
                task["published_comment_id"] = comment_id
                return
        raise RuntimeError("VK вернул успешный ответ, но задача изменилась в очереди; требуется ручная сверка.")

    mutate_queue(TASKS_FILE, mark_completed)
    LOG_FILE.parent.mkdir(exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as log:
        log.write(json.dumps({
            "task_id": task_id, "platform": "VK", "post_url": claimed["post_url"],
            "comment_id": comment_id, "published_at": published_at,
        }, ensure_ascii=False) + "\\n")
    print(f"Опубликован один одобренный комментарий. ID: {comment_id}")
    print("Остальные задания не затронуты.")

if __name__ == "__main__":
    main()
