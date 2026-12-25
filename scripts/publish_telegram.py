"""Publish explicitly approved Telegram channel posts.

Safe by default: without --publish this script performs a dry run.
A durable journal prevents ordinary duplicate sends. If a process stops
while a post is marked "sending", the result is treated as ambiguous and
must be reconciled manually before retrying.
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POSTS_FILE = ROOT / "telegram_posts.json"
JOURNAL_FILE = ROOT / "data" / "telegram_publication_journal.json"
MAX_TEXT_LENGTH = 4096


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def fingerprint(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_posts(path=POSTS_FILE):
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or not isinstance(data.get("posts"), list):
        raise ValueError("telegram_posts.json: ожидается schema_version=1 и массив posts.")
    seen = set()
    for index, post in enumerate(data["posts"], 1):
        for key in ("post_id", "text", "status"):
            if key not in post:
                raise ValueError(f"Пост {index}: отсутствует поле {key}.")
        post_id = post["post_id"]
        text = post["text"]
        if not isinstance(post_id, str) or not post_id.strip() or post_id in seen:
            raise ValueError(f"Пост {index}: post_id должен быть непустым и уникальным.")
        seen.add(post_id)
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"Пост {index}: текст пуст.")
        if len(text) > MAX_TEXT_LENGTH:
            raise ValueError(f"Пост {index}: Telegram допускает не более {MAX_TEXT_LENGTH} символов.")
        if post["status"] not in {"draft", "pending_approval", "approved", "rejected"}:
            raise ValueError(f"Пост {index}: неизвестный статус.")
    return data["posts"]


def load_journal(path=JOURNAL_FILE):
    if not path.exists():
        return {"schema_version": 1, "posts": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or not isinstance(data.get("posts"), dict):
        raise ValueError("Журнал публикаций повреждён или имеет неизвестную схему.")
    return data


def save_journal(data, path=JOURNAL_FILE):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="telegram-journal-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def telegram_send_message(token, chat_id, text):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        message = f"Telegram HTTP {exc.code}: {detail[:300]}"
        # A server-side 5xx may happen after Telegram accepted the message.
        # Treat it as ambiguous and block automatic retries.
        if exc.code >= 500:
            raise ConnectionError(f"Неизвестно, принял ли Telegram сообщение: {message}") from exc
        raise RuntimeError(f"Telegram отклонил запрос: {message}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ConnectionError(f"Неизвестно, принял ли Telegram сообщение: {exc}") from exc
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram API error: {payload.get('description', 'unknown error')}")
    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("message_id"), int):
        raise ConnectionError("Telegram вернул неполный ответ: нельзя надёжно определить результат отправки.")
    return result


def publish(posts, token, chat_id, journal, journal_path=JOURNAL_FILE, publish=False, limit=1, sender=telegram_send_message):
    candidates = [post for post in posts if post["status"] == "approved"]
    if not candidates:
        print("Нет одобренных постов. Ничего не отправлено.")
        return 0
    sent_count = 0
    for post in candidates:
        if sent_count >= limit:
            break
        post_id = post["post_id"]
        digest = fingerprint(post["text"])
        previous = journal["posts"].get(post_id)
        if previous:
            if previous.get("fingerprint") != digest:
                print(f"БЛОКИРОВКА {post_id}: текст изменён после записи в журнал.")
                continue
            if previous.get("status") in {"sent", "sending", "unknown"}:
                print(f"ПРОПУСК {post_id}: статус в журнале — {previous['status']}.")
                continue
        if not publish:
            print(f"ПРОВЕРКА: {post_id} готов к публикации ({len(post['text'])} символов).")
            continue

        journal["posts"][post_id] = {
            "status": "sending",
            "fingerprint": digest,
            "started_at": utc_now(),
            "chat_id": chat_id,
        }
        save_journal(journal, journal_path)
        try:
            result = sender(token, chat_id, post["text"])
        except ConnectionError as exc:
            journal["posts"][post_id].update({"status": "unknown", "error": str(exc), "updated_at": utc_now()})
            save_journal(journal, journal_path)
            print(f"НЕОПРЕДЕЛЁННЫЙ РЕЗУЛЬТАТ {post_id}: {exc}")
            continue
        except Exception as exc:
            journal["posts"][post_id].update({"status": "failed", "error": str(exc), "updated_at": utc_now()})
            save_journal(journal, journal_path)
            print(f"ОШИБКА {post_id}: {exc}")
            continue
        journal["posts"][post_id].update({
            "status": "sent",
            "message_id": result.get("message_id"),
            "sent_at": utc_now(),
        })
        save_journal(journal, journal_path)
        sent_count += 1
        print(f"ОПУБЛИКОВАНО {post_id}: message_id={result.get('message_id')}")
    return sent_count


def main(argv=None):
    parser = argparse.ArgumentParser(description="Публикация одобренных постов в Telegram.")
    parser.add_argument("--publish", action="store_true", help="Разрешить реальную отправку. Без флага — только проверка.")
    parser.add_argument("--limit", type=int, default=1, help="Максимум постов за запуск (по умолчанию 1).")
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit должен быть не меньше 1.")
    try:
        posts = load_posts()
        journal = load_journal()
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "@pravdairina").strip()
        if args.publish and not token:
            raise ValueError("Для публикации требуется TELEGRAM_BOT_TOKEN в переменных окружения.")
        if not token:
            print("DRY RUN: токен не нужен, реальные сообщения не отправляются.")
        publish(posts, token, chat_id, journal, publish=args.publish, limit=args.limit)
        return 0
    except Exception as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
