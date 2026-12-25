"""Read-only Telegram bot/channel connectivity check.

This script verifies only that the bot token is accepted (getMe) and that
the configured channel can be resolved (getChat). Telegram may refuse
getChatMember with "member list is inaccessible"; no read-only API check
can then prove the bot's channel-specific posting permission. The script
therefore does not call getChatMember and never sends a message.
"""
import getpass
import json
import os
import sys
import urllib.parse
import urllib.request
import urllib.error

CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "@pravdairina").strip()


def telegram(method, token, params=None):
    query = urllib.parse.urlencode(params or {})
    url = f"https://api.telegram.org/bot{token}/{method}"
    if query:
        url += "?" + query
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", errors="replace")
        except Exception:
            detail = ""
        raise RuntimeError(f"Telegram API HTTP {exc.code}: {detail[:300]}") from exc
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram API error: {payload.get('description', 'unknown error')}")
    return payload["result"]


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token and os.environ.get("GITHUB_ACTIONS") == "true":
        print("ОШИБКА: GitHub Secret TELEGRAM_BOT_TOKEN не передан в workflow. Ничего не отправлено.")
        return 2
    if not token:
        token = getpass.getpass("Введите токен Telegram-бота (ввод скрыт): ").strip()
    if not token:
        print("ОШИБКА: токен не введён. Ничего не отправлено.")
        return 2

    try:
        bot = telegram("getMe", token)
        chat = telegram("getChat", token, {"chat_id": CHAT_ID})
        print(f"ТОКЕН: действителен — @{bot.get('username', 'без username')}")
        print(f"КАНАЛ: доступен — {chat.get('title', CHAT_ID)}")
        print("ПРАВА ПУБЛИКАЦИИ: не проверены программно.")
        print("РУЧНАЯ ПРОВЕРКА: откройте канал → Управление каналом → Администраторы.")
        print("Убедитесь, что именно этот бот добавлен администратором и включено право «Публикация сообщений».")
        print("Ничего не опубликовано и никаких сообщений не отправлено.")
        return 0
    except Exception as exc:
        print(f"ПРОВЕРКА НЕ ПРОШЛА: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
