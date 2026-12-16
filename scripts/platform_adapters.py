"""Platform-specific discovery adapters.

VK: official wall.search API (requires a user/service token with wall access).
Telegram: reads public preview pages only for channels explicitly listed in targets.csv.
MAX: no global public-post search is exposed by the documented Bot API; report this
limitation rather than pretending that a bot can search all public MAX content.
"""
import asyncio
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html import unescape
from urllib.parse import urlparse

TOPICS = [
    "личные границы", "чувство вины", "быть удобной",
    "отношения", "боюсь отказать", "не могу сказать нет",
    "страх перемен", "самооценка",
]

def matches_topic(text):
    value = (text or "").lower()
    return any(term in value for term in TOPICS)

def make_comment(text):
    value = (text or "").lower()
    if "границ" in value or "сказать нет" in value or "отказ" in value:
        return "Иногда самое сложное — не произнести отказ, а выдержать чувство вины после него. В такой ситуации полезно спросить себя: я действительно хочу согласиться или боюсь чужого недовольства?"
    if "отнош" in value:
        return "В отношениях важно замечать не только чувства другого человека, но и свои потребности. Иногда стоит спросить себя: я сейчас говорю о том, чего хочу, или снова молчу ради тишины?"
    if "вины" in value or "виноват" in value:
        return "Чувство вины не всегда означает, что мы поступили неправильно. Иногда оно появляется, когда мы перестаём делать всё так, как удобно другим."
    if "удоб" in value:
        return "Привычка быть удобной может скрывать страх разочаровать. Первый шаг — дать себе время понять, чего вы действительно хотите."
    return "Полезно остановиться и спросить себя: чего я действительно хочу в этой ситуации?"

def _request_json(url, data=None, headers=None, timeout=25):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))

def search_vk(query, count=30):
    token = os.environ.get("VK_ACCESS_TOKEN", "").strip()
    if not token:
        return [], "VK: пропущено — не задан VK_ACCESS_TOKEN (токен не хранится в проекте)."
    params = urllib.parse.urlencode({
        "access_token": token, "v": "5.199", "q": query,
        "count": min(max(int(count), 1), 100), "extended": 0,
    }).encode()
    payload = _request_json("https://api.vk.com/method/wall.search", data=params,
                            headers={"Content-Type": "application/x-www-form-urlencoded"})
    if "error" in payload:
        err = payload["error"]
        return [], f"VK API error {err.get('error_code')}: {err.get('error_msg')}"
    items = payload.get("response", {}).get("items", [])
    results = []
    for post in items:
        text = (post.get("text") or "").strip()
        if not text or not matches_topic(text):
            continue
        owner = post.get("owner_id")
        post_id = post.get("id")
        if owner is None or post_id is None:
            continue
        results.append({
            "platform": "VK",
            "title": text[:180].replace("\n", " "),
            "url": f"https://vk.com/wall{owner}_{post_id}",
            "snippet": text[:1200],
            "search_query": query,
            "draft_comment": make_comment(text),
            "source_date": datetime.fromtimestamp(post["date"], timezone.utc).isoformat() if post.get("date") else None,
            "review_status": "human_review_required",
            "likes": (post.get("likes") or {}).get("count", 0),
            "comments": (post.get("comments") or {}).get("count", 0),
            "reposts": (post.get("reposts") or {}).get("count", 0),
            "views": (post.get("views") or {}).get("count", 0),
        })
    return results, f"VK API wall.search: {len(results)} relevant posts."

async def search_telegram_channels(page, channel_urls):
    results, diagnostics = [], []
    for channel_url in channel_urls:
        parsed = urlparse(channel_url)
        if parsed.hostname not in {"t.me", "www.t.me", "telegram.me"}:
            continue
        channel = parsed.path.strip("/").split("/")[0]
        if not channel or channel == "s":
            continue
        preview_url = f"https://t.me/s/{channel}"
        try:
            await page.goto(preview_url, wait_until="domcontentloaded", timeout=25000)
            cards = page.locator(".tgme_widget_message_wrap")
            count = min(await cards.count(), 100)
            matched = 0
            for index in range(count):
                card = cards.nth(index)
                text = " ".join((await card.inner_text()).split())
                if not matches_topic(text):
                    continue
                anchors = card.locator("a.tgme_widget_message_date")
                href = await anchors.first.get_attribute("href") if await anchors.count() else None
                if not href:
                    continue
                results.append({
                    "platform": "Telegram",
                    "title": text[:180],
                    "url": href,
                    "snippet": text[:1200],
                    "search_query": f"public channel:{channel}",
                    "draft_comment": make_comment(text),
                    "source_date": None,
                    "review_status": "human_review_required",
                })
                matched += 1
            diagnostics.append(f"Telegram {channel}: прочитано {count}, совпадений {matched}.")
        except Exception as exc:
            diagnostics.append(f"Telegram {channel}: {type(exc).__name__}: {str(exc)[:160]}")
    return results, diagnostics

def search_max():
    # The official MAX Bot API is scoped to chats/channels where the bot participates;
    # it is not a global public-post search API.
    if os.environ.get("MAX_BOT_TOKEN"):
        return [], "MAX: токен обнаружен, но глобальный поиск не предоставляется Bot API; нужен ID чата/канала и права бота для чтения."
    return [], "MAX: пропущено — официальный Bot API не выполняет глобальный поиск публичных обсуждений; требуется добавленный бот и ID разрешённого чата/канала."

