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
from datetime import datetime, timezone, timedelta
from hashlib import sha1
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

PROMO_PATTERNS = (
    r"запиш(ись|итесь|ь)", r"консультаци\w* за", r"стоимость\s*[:—-]",
    r"скидк\w*", r"акци\w*", r"мест\w* осталось", r"успейте",
    r"покуп\w*", r"оплат\w*", r"прода\w*", r"мой курс", r"набор в группу",
    r"приглашаю на консультацию",
)

def is_promotional(text):
    value = (text or "").lower()
    return any(re.search(pattern, value) for pattern in PROMO_PATTERNS)

def parse_source_datetime(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None

def is_recent_source(value, now=None, max_age_days=14):
    published = parse_source_datetime(value)
    if published is None:
        return False
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    age = current.astimezone(timezone.utc) - published
    return timedelta(0) <= age <= timedelta(days=max_age_days)

def is_comment_candidate(text, source_date, now=None, max_age_days=14):
    """Allow draft preparation only for recent, non-promotional public discussions."""
    if not (text or "").strip() or is_promotional(text):
        return False
    return is_recent_source(source_date, now=now, max_age_days=max_age_days)


def make_comment(text):
    if is_promotional(text):
        return ""
    value = (text or "").lower()
    angles = (
        ("границ", "личных границах"),
        ("не могу сказать нет", "отказе и чувстве вины"),
        ("сказать нет", "отказе и чувстве вины"),
        ("отказать", "отказе и чувстве вины"),
        ("отказ", "отказе и реакции окружающих"),
        ("вины", "чувстве вины после своего решения"),
        ("винов", "чувстве вины и ответственности"),
        ("отнош", "отношениях и возможности говорить о желаниях"),
        ("удоб", "привычке быть удобной"),
        ("страх", "страхе перемен"),
        ("самооцен", "отношении к себе"),
    )
    angle = next((label for term, label in angles if term in value), None)
    if not angle:
        return ""
    variant = int(sha1((text or "").encode("utf-8")).hexdigest()[:2], 16) % 3
    variants = (
        f"Вы затронули тему {angle}. Кажется, здесь важно заметить: что человек пытается сохранить — отношения, спокойствие или собственное удобство?",
        f"В вашем примере про {angle} есть важный нюанс: решение может быть верным, даже если после него неловко. Что помогает вам понять, где проходит эта граница?",
        f"Когда речь о {angle}, легко сосредоточиться только на реакции других. Но чего хочется самому человеку и на что он действительно согласен?"
    )
    return variants[variant]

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
        source_date = datetime.fromtimestamp(post["date"], timezone.utc).isoformat() if post.get("date") else None
        if not is_comment_candidate(text, source_date):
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
            "source_date": source_date,
            "review_status": "human_review_required",
            "likes": (post.get("likes") or {}).get("count", 0),
            "comments": (post.get("comments") or {}).get("count", 0),
            "reposts": (post.get("reposts") or {}).get("count", 0),
            "views": (post.get("views") or {}).get("count", 0),
        })
    return results, f"VK API wall.search: {len(results)} relevant posts."

async def search_telegram_channels(page, channel_urls):
    """Read configured public Telegram previews with isolated, retryable pages.

    Telegram sometimes aborts a navigation while redirecting its preview page.
    Using a fresh page per attempt and waiting for the initial response commit
    avoids treating a transient ERR_ABORTED as a permanent channel failure.
    """
    results, diagnostics = [], []
    for channel_url in channel_urls:
        parsed = urlparse(channel_url)
        if parsed.hostname not in {"t.me", "www.t.me", "telegram.me"}:
            continue
        channel = parsed.path.strip("/").split("/")[0]
        if not channel or channel == "s":
            continue
        preview_url = f"https://t.me/s/{channel}"
        last_error = None
        completed = False

        for attempt in range(2):
            # browser.new_page() creates a dedicated context for this page.
            # The incoming page was also created with browser.new_page(), so
            # its owned context cannot be used to create additional pages.
            browser = page.context.browser
            if browser is None:
                raise RuntimeError("Telegram search requires a browser-backed Playwright page")
            working_page = await browser.new_page()
            try:
                await working_page.goto(preview_url, wait_until="commit", timeout=30000)
                try:
                    await working_page.wait_for_load_state("domcontentloaded", timeout=12000)
                except Exception:
                    # The response may already be usable even if DOMContentLoaded
                    # is delayed or interrupted by Telegram's redirect behavior.
                    pass

                cards = working_page.locator(".tgme_widget_message_wrap")
                count = min(await cards.count(), 100)
                if count == 0 and attempt == 0:
                    await working_page.wait_for_timeout(1500)
                    count = min(await cards.count(), 100)
                if count == 0 and attempt == 0:
                    last_error = RuntimeError("preview opened but no message cards appeared; retrying")
                    continue

                matched = 0
                for index in range(count):
                    card = cards.nth(index)
                    text = " ".join((await card.inner_text()).split())
                    if not matches_topic(text):
                        continue
                    anchors = card.locator("a.tgme_widget_message_date")
                    href = await anchors.first.get_attribute("href") if await anchors.count() else None
                    time_node = card.locator("time")
                    raw_date = await time_node.first.get_attribute("datetime") if await time_node.count() else None
                    published = parse_source_datetime(raw_date)
                    if not href or published is None:
                        continue
                    if not is_recent_source(published.isoformat()) or is_promotional(text):
                        continue
                    comment = make_comment(text)
                    if not comment:
                        continue
                    results.append({
                        "platform": "Telegram",
                        "title": text[:180],
                        "url": href,
                        "snippet": text[:1200],
                        "search_query": f"public channel:{channel}",
                        "draft_comment": comment,
                        "source_date": published.isoformat(),
                        "review_status": "human_review_required",
                    })
                    matched += 1
                diagnostics.append(
                    f"Telegram {channel}: прочитано {count}, совпадений {matched}."
                )
                completed = True
                break
            except Exception as exc:
                last_error = exc
            finally:
                try:
                    await working_page.close()
                except Exception:
                    pass

        if not completed:
            diagnostics.append(
                f"Telegram {channel}: не удалось загрузить превью после 2 попыток — "
                f"{type(last_error).__name__}: {str(last_error)[:160]}"
            )
    return results, diagnostics


def search_instagram():
    """Search public hashtag media through Instagram Graph API.

    Requires an Instagram professional account connected to a Facebook Page,
    an access token with the required Instagram permissions, and IG_USER_ID.
    This endpoint discovers hashtag media only; it cannot publish comments on
    arbitrary third-party posts.
    """
    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    user_id = os.environ.get("IG_USER_ID", "").strip()
    if not token or not user_id:
        return [], ["Instagram: пропущено — нужны IG_ACCESS_TOKEN и IG_USER_ID профессионального Instagram-аккаунта."]
    version = os.environ.get("IG_GRAPH_API_VERSION", "v22.0").strip()
    hashtags = os.environ.get(
        "IG_HASHTAGS",
        "личныеграницы,отношения,чувствовины,самооценка,психологияотношений"
    )
    results, diagnostics = [], []
    for raw_tag in hashtags.split(","):
        tag = re.sub(r"[^\w]", "", raw_tag.strip().lstrip("#"), flags=re.UNICODE)
        if not tag:
            continue
        try:
            search_url = "https://graph.facebook.com/{}/ig_hashtag_search?{}".format(
                version, urllib.parse.urlencode({
                    "user_id": user_id, "q": tag, "access_token": token
                })
            )
            found = _request_json(search_url)
            if found.get("error"):
                diagnostics.append(f"Instagram #{tag}: API {found['error'].get('code')}: {found['error'].get('message')}")
                continue
            hashtag_rows = found.get("data", [])
            if not hashtag_rows:
                diagnostics.append(f"Instagram #{tag}: хештег не найден.")
                continue
            hashtag_id = hashtag_rows[0]["id"]
            media_url = "https://graph.facebook.com/{}/{}/recent_media?{}".format(
                version, hashtag_id, urllib.parse.urlencode({
                    "user_id": user_id,
                    "fields": "id,caption,permalink,timestamp,like_count,comments_count",
                    "limit": 50,
                    "access_token": token,
                })
            )
            media = _request_json(media_url)
            if media.get("error"):
                diagnostics.append(f"Instagram #{tag}: API {media['error'].get('code')}: {media['error'].get('message')}")
                continue
            matched = 0
            for post in media.get("data", []):
                caption = (post.get("caption") or "").strip()
                if not caption or not matches_topic(caption):
                    continue
                source_date = post.get("timestamp")
                if not is_comment_candidate(caption, source_date):
                    continue
                permalink = post.get("permalink")
                if not permalink:
                    continue
                results.append({
                    "platform": "Instagram",
                    "title": caption[:180].replace("\n", " "),
                    "url": permalink,
                    "snippet": caption[:1200],
                    "search_query": "#" + tag,
                    "draft_comment": make_comment(caption),
                    "source_date": source_date,
                    "review_status": "human_review_required",
                    "likes": post.get("like_count", 0),
                    "comments": post.get("comments_count", 0),
                    "reposts": None,
                    "views": None,
                })
                matched += 1
            diagnostics.append(f"Instagram #{tag}: просмотрено {len(media.get('data', []))}, релевантных {matched}.")
        except Exception as exc:
            diagnostics.append(f"Instagram #{tag}: {type(exc).__name__}: {str(exc)[:180]}")
    return results, diagnostics

def search_max():
    """Validate a MAX bot token against the official API.

    A personal MAX messenger login is not an API credential. The bot token is
    created separately in MAX for partners after bot registration/moderation.
    The API can only access chats/channels where the bot has been added and
    granted the required rights; it does not offer global public-post search.
    """
    token = os.environ.get("MAX_BOT_TOKEN", "").strip()
    if not token:
        return [], (
            "MAX: не подключён. Нужен токен чат-бота из MAX для партнёров "
            "(Чат-боты → выбрать бота → Настройки → скопировать токен). "
            "Обычный вход в MAX не заменяет токен API."
        )
    try:
        req = urllib.request.Request(
            "https://platform-api2.max.ru/me",
            headers={"Authorization": token, "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
        bot_name = payload.get("name") or payload.get("username") or "бот"
        return [], f"MAX: токен принят, API авторизовал бота «{bot_name}». Глобального поиска нет; добавьте бота в нужный канал/чат и настройте права."
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return [], "MAX: токен отклонён (401). Проверьте токен в настройках чат-бота MAX."
        if exc.code == 403:
            return [], "MAX: API отказал в доступе (403). Проверьте права бота."
        return [], f"MAX: ошибка API HTTP {exc.code}."
    except Exception as exc:
        return [], f"MAX: не удалось проверить токен: {type(exc).__name__}: {str(exc)[:160]}."
