"""Collect a small set of relevant public Instagram posts into the approval queue.

Run from repository root:
    python scripts/instagram_collect.py

Uses the locally saved Playwright profile. It reads public post links and
captions visible to the signed-in account, then creates draft comments only.
It never likes, follows, comments, sends DMs, or publishes.
"""
import asyncio
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import async_playwright
from platform_adapters import make_comment, matches_topic

ROOT = Path(__file__).resolve().parents[1]
TASKS_FILE = ROOT / "tasks.json"
PROFILE = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "IrinaAgent" / "InstagramProfile"
HASHTAGS = [
    "личныеграницы", "чувствовины", "бытьудобной",
    "отношения", "самооценка", "страхперемен",
]
MAX_POSTS_PER_TAG = 4
MAX_TOTAL_POSTS = 15


def write_tasks_atomic(payload):
    """Write valid JSON atomically so an interrupted run cannot corrupt the queue."""
    temp_file = TASKS_FILE.with_suffix(".json.tmp")
    temp_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    temp_file.replace(TASKS_FILE)


def load_tasks():
    if not TASKS_FILE.exists():
        return {"schema_version": 1, "generated_at": None, "safety_note": "Drafts only; every comment requires human approval.", "tasks": []}
    try:
        data = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
        if not isinstance(data.get("tasks"), list):
            raise ValueError("tasks must be a list")
        return data
    except Exception as exc:
        raise SystemExit(f"Не удалось прочитать tasks.json: {exc}")


def post_url_ok(url):
    parsed = urlparse(url)
    return parsed.scheme == "https" and parsed.netloc.lower() in {"instagram.com", "www.instagram.com"} and parsed.path.startswith(("/p/", "/reel/", "/tv/"))


async def extract_caption(page):
    # Prefer the post's accessible article text; fall back to Open Graph description.
    try:
        article = page.locator("article").first
        if await article.count():
            value = " ".join((await article.inner_text(timeout=5000)).split())
            if value:
                return value[:3000]
    except Exception:
        pass
    try:
        value = await page.locator('meta[property="og:description"]').get_attribute("content", timeout=3000)
        if value:
            return value[:3000]
    except Exception:
        pass
    return ""


async def main():
    if not PROFILE.exists():
        raise SystemExit(f"Не найден сохранённый профиль: {PROFILE}. Сначала выполни scripts/instagram_login.py.")
    payload = load_tasks()
    seen = {task.get("post_url") for task in payload["tasks"]}
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    added = 0
    diagnostics = []

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE), headless=False,
            viewport={"width": 1280, "height": 900},
        )
        page = context.pages[0] if context.pages else await context.new_page()
        try:
            for tag in HASHTAGS:
                if added >= MAX_TOTAL_POSTS:
                    break
                print(f"Ищу публичные публикации по #{tag}…", flush=True)
                try:
                    await page.goto(f"https://www.instagram.com/explore/tags/{tag}/", wait_until="domcontentloaded", timeout=45000)
                    await page.wait_for_timeout(2500)
                    if "/accounts/login" in page.url:
                        diagnostics.append(f"#{tag}: Instagram запросил повторный вход.")
                        print("Instagram просит войти снова. Остановила сбор; повтори вход вручную.", flush=True)
                        break
                    links = await page.locator('a[href*="/p/"], a[href*="/reel/"], a[href*="/tv/"]').evaluate_all(
                        "(els) => [...new Set(els.map(a => new URL(a.getAttribute('href'), location.origin).href))]"
                    )
                    links = [url for url in links if post_url_ok(url) and url not in seen]
                    tag_added = 0
                    for url in links:
                        if tag_added >= MAX_POSTS_PER_TAG or added >= MAX_TOTAL_POSTS:
                            break
                        try:
                            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                            await page.wait_for_timeout(1200)
                            caption = await extract_caption(page)
                            if len(caption) < 30 or not matches_topic(caption):
                                continue
                            index = len(payload["tasks"]) + 1
                            payload["tasks"].append({
                                "task_id": f"{today}-IG-{index:03d}",
                                "platform": "Instagram",
                                "post_url": url,
                                "action": "prepare_comment",
                                "comment": make_comment(caption),
                                "pause_seconds": 300,
                                "status": "pending_approval",
                                "source_title": re.sub(r"\\s+", " ", caption)[:180],
                                "source_date": None,
                                "relevance_score": 0,
                                "created_at": datetime.now(timezone.utc).isoformat(),
                                "collection_method": "playwright_public_post_review",
                            })
                            seen.add(url)
                            added += 1
                            tag_added += 1
                            payload["generated_at"] = datetime.now(timezone.utc).isoformat()
                            payload["safety_note"] = "Instagram drafts require human review. No likes, follows, comments, DMs, or publishing are automated."
                            write_tasks_atomic(payload)
                            print(f"Добавлен черновик {added}: {url}", flush=True)
                        except Exception as exc:
                            diagnostics.append(f"{url}: {type(exc).__name__}: {str(exc)[:120]}")
                    diagnostics.append(f"#{tag}: ссылок-кандидатов {len(links)}, добавлено {tag_added}.")
                except Exception as exc:
                    diagnostics.append(f"#{tag}: {type(exc).__name__}: {str(exc)[:160]}")
            payload["generated_at"] = datetime.now(timezone.utc).isoformat()
            payload["safety_note"] = "Instagram drafts require human review. No likes, follows, comments, DMs, or publishing are automated."
            TASKS_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
            print(f"Готово: добавлено новых черновиков {added}; всего заданий Instagram в очереди {sum(t.get('platform') == 'Instagram' for t in payload['tasks'])}.", flush=True)
            for note in diagnostics:
                print(note, flush=True)
        finally:
            await context.close()


if __name__ == "__main__":
    asyncio.run(main())
