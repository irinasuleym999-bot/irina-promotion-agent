"""Read-only Instagram hashtag discovery through a saved browser session.

Used as a fallback for GitHub Actions when the official Graph API token is
not available. Reads only public hashtag pages and post captions visible to
the signed-in account. Never likes, follows, comments, sends DMs or publishes.
"""
import base64
import json
import os
import re
from urllib.parse import urlparse

from platform_adapters import make_comment, matches_topic

MAX_POSTS_PER_TAG = 4
MAX_TOTAL_POSTS = 15
MAX_CANDIDATES_PER_TAG = 10


def hashtags_from_env():
    raw = os.environ.get(
        "IG_HASHTAGS",
        "личныеграницы,отношения,чувствовины,самооценка,психологияотношений",
    )
    tags = []
    for value in raw.split(","):
        tag = re.sub(r"[^\w]", "", value.strip().lstrip("#"), flags=re.UNICODE)
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def load_storage_state():
    raw = os.environ.get("IG_STORAGE_STATE_B64", "").strip()
    if not raw:
        return None
    try:
        return json.loads(base64.b64decode(raw).decode("utf-8"))
    except Exception:
        return None


def post_url_ok(url):
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    return (
        parsed.scheme == "https"
        and parsed.netloc.lower() in {"instagram.com", "www.instagram.com"}
        and parsed.path.startswith(("/p/", "/reel/", "/tv/"))
    )


async def extract_post(page):
    caption = ""
    try:
        article = page.locator("article").first
        if await article.count():
            value = " ".join((await article.inner_text(timeout=5000)).split())
            if value:
                caption = value[:3000]
    except Exception:
        pass
    if not caption:
        try:
            value = await page.locator('meta[property="og:description"]').get_attribute(
                "content", timeout=3000
            )
            if value:
                caption = value[:3000]
        except Exception:
            pass
    source_date = None
    try:
        source_date = await page.locator("time").first.get_attribute(
            "datetime", timeout=3000
        )
    except Exception:
        pass
    return caption, source_date


async def search_instagram_web(page):
    """Return rows and diagnostics in the same shape as the Graph adapter."""
    rows, notes = [], []
    for tag in hashtags_from_env():
        if len(rows) >= MAX_TOTAL_POSTS:
            break
        print(f"Instagram Web: ищу публичные публикации по #{tag}…", flush=True)
        tag_added = 0
        try:
            await page.goto(
                f"https://www.instagram.com/explore/tags/{tag}/",
                wait_until="domcontentloaded",
                timeout=45000,
            )
            await page.wait_for_timeout(2500)
            if "/accounts/login" in page.url or "/challenge" in page.url:
                notes.append(
                    "Instagram Web: сессия не принята — Instagram просит повторный вход."
                )
                break
            links = await page.locator(
                'a[href*="/p/"], a[href*="/reel/"], a[href*="/tv/"]'
            ).evaluate_all(
                "(els) => [...new Set(els.map(a => new URL(a.getAttribute('href'), location.origin).href))]"
            )
            links = [url for url in links if post_url_ok(url)]
            candidates = links[:MAX_CANDIDATES_PER_TAG]
            for url in candidates:
                if len(rows) >= MAX_TOTAL_POSTS or tag_added >= MAX_POSTS_PER_TAG:
                    break
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    await page.wait_for_timeout(1200)
                    caption, source_date = await extract_post(page)
                    if len(caption) < 30 or not matches_topic(caption):
                        continue
                    rows.append(
                        {
                            "platform": "Instagram",
                            "title": caption[:180].replace("\n", " "),
                            "url": url,
                            "snippet": caption[:1200],
                            "search_query": "#" + tag,
                            "draft_comment": make_comment(caption),
                            "source_date": source_date,
                            "review_status": "human_review_required",
                            "likes": 0,
                            "comments": 0,
                            "reposts": None,
                            "views": None,
                        }
                    )
                    tag_added += 1
                except Exception as exc:
                    notes.append(f"Instagram Web {url}: {type(exc).__name__}: {str(exc)[:120]}")
            notes.append(
                f"Instagram Web #{tag}: ссылок {len(links)}, проверено {len(candidates)}, релевантных {tag_added}."
            )
        except Exception as exc:
            notes.append(f"Instagram Web #{tag}: {type(exc).__name__}: {str(exc)[:160]}")
    return rows, notes
