"""Check Telegram channel publishing permissions without sending a message.

Required local environment variables:
  TELEGRAM_BOT_TOKEN  - bot token (never commit or share it)
Optional:
  TELEGRAM_CHAT_ID    - defaults to @pravdairina

This script is read-only: it calls getMe, getChat and getChatMember.
It never publishes a post. If Telegram does not expose the member list,
it reports that manual admin verification is required instead of failing
with an opaque API error.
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
    if not token:
        token = getpass.getpass("Введите токен Telegram-бота (ввод скрыт): ").strip()
    if not token:
        print("ОШИБКА: токен не введён. Ничего не отправлено.")
        return 2

    try:
        bot = telegram("getMe", token)
        chat = telegram("getChat", token, {"chat_id": CHAT_ID})
        print(f"Бот: @{bot.get('username', 'без username')}")
        print(f"Канал: {chat.get('title', CHAT_ID)}")

        try:
            member = telegram("getChatMember", token, {
                "chat_id": CHAT_ID,
                "user_id": bot["id"],
            })
        except RuntimeError as exc:
            message = str(exc)
            if "member list is inaccessible" in message.lower():
                print("РЕЗУЛЬТАТ: бот и канал доступны, но Telegram не разрешил проверить список администраторов.")
                print("НУЖНА РУЧНАЯ ПРОВЕРКА: в канале откройте Управление каналом → Администраторы.")
                print("Убедитесь, что этот бот добавлен администратором и включено право «Публикация сообщений».")
                print("После проверки повторите запуск. Ничего не опубликовано.")
                return 2
            raise

        status = member.get("status")
        can_post = member.get("can_post_messages")
        print(f"Статус бота: {status}")
        print(f"Право публикации: {'да' if status == 'creator' or (status == 'administrator' and can_post is True) else 'не подтверждено'}")

        if status not in {"creator", "administrator"}:
            print("РЕЗУЛЬТАТ: бот не является администратором канала.")
            return 1
        if status != "creator" and can_post is not True:
            print("РЕЗУЛЬТАТ: у бота нет подтверждённого права публикации. Включите «Публикация сообщений» в правах администратора.")
            return 1

        print("РЕЗУЛЬТАТ: Telegram API подтверждает, что бот может публиковать сообщения.")
        print("Ничего не опубликовано: это была только проверка прав.")
        return 0
    except Exception as exc:
        print(f"ПРОВЕРКА НЕ ПРОШЛА: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
