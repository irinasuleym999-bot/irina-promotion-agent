import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASKS_FILE = ROOT / "tasks.json"
LOG_FILE = ROOT / "reports" / "vk-publishing-log.jsonl"
API_VERSION = "5.199"
MAX_COMMENTS_PER_RUN = 1  # Conservative limit; run again deliberately for the next item.

def parse_vk_post(url):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"vk.com", "www.vk.com", "vk.ru", "www.vk.ru"}:
        raise ValueError("Разрешены только прямые ссылки vk.com / vk.ru.")
    match = re.search(r"/wall(-?\d+)_(\d+)", parsed.path)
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
        raise SystemExit("Не задан VK_ACCESS_TOKEN. Добавьте токен только в переменные среды Windows, не в GitHub и не в JSON.")
    data = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or not isinstance(data.get("tasks"), list):
        raise SystemExit("Неверная структура tasks.json.")
    approved = [t for t in data["tasks"] if t.get("platform") == "VK" and t.get("status") == "approved" and t.get("action") in {"comment", "prepare_comment"}]
    if not approved:
        print("Нет одобренных заданий VK. Ничего не опубликовано.")
        return
    task = approved[0]
    if not task.get("comment", "").strip():
        raise SystemExit("Пустой комментарий — отменено.")
    owner_id, post_id = parse_vk_post(task["post_url"])
    pause = task.get("pause_seconds", 0)
    if not isinstance(pause, int) or pause < 0 or pause > 86400:
        raise SystemExit("Некорректная пауза.")
    if pause:
        print(f"Ожидание {pause} секунд перед одним одобренным комментарием...")
        time.sleep(pause)
    comment_id = vk_create_comment(token, owner_id, post_id, task["comment"], task.get("task_id", "irina-task"))
    task["status"] = "completed"
    task["published_at"] = datetime.now(timezone.utc).isoformat()
    task["published_comment_id"] = comment_id
    TASKS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    LOG_FILE.parent.mkdir(exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as log:
        log.write(json.dumps({"task_id": task.get("task_id"), "platform": "VK", "post_url": task["post_url"], "comment_id": comment_id, "published_at": task["published_at"]}, ensure_ascii=False) + "\n")
    print(f"Опубликован один одобренный комментарий. ID: {comment_id}")
    print("Остальные задания не затронуты.")

if __name__ == "__main__":
    main()
