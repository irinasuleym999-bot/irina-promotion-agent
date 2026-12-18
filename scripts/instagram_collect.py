"""Assisted Instagram lead collection using the user's saved browser profile.

Run from repository root:
    python scripts/instagram_collect.py

The script opens topic hashtag pages for the user to review manually. The user
chooses relevant public posts and pastes their permalink and caption into the
terminal. It does not scrape page contents or perform likes, follows, comments,
DMs, or publishing. Selected items are saved as pending_approval drafts in
tasks.json for the existing review workflow.
"""
import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import async_playwright
from platform_adapters import make_comment

ROOT = Path(__file__).resolve().parents[1]
TASKS_FILE = ROOT / "tasks.json"
PROFILE = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "IrinaAgent" / "InstagramProfile"

HASHTAGS = [
    "личныеграницы",
    "чувствовины",
    "бытьудобной",
    "отношения",
    "самооценка",
    "страхперемен",
]

def valid_instagram_permalink(value: str) -> bool:
    parsed = urlparse(value.strip())
    return (
        parsed.scheme == "https"
        and parsed.netloc.lower() in {"instagram.com", "www.instagram.com"}
        and parsed.path.startswith(("/p/", "/reel/", "/tv/"))
    )

def load_tasks():
    if not TASKS_FILE.exists():
        return {"schema_version": 1, "generated_at": None, "safety_note": "Drafts only; every comment requires human approval.", "tasks": []}
    try:
        payload = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
        if not isinstance(payload.get("tasks"), list):
            raise ValueError("tasks must be a list")
        return payload
    except Exception as exc:
        raise SystemExit(f"Не удалось прочитать tasks.json: {exc}")

async def main():
    if not PROFILE.exists():
        raise SystemExit(f"Не найден сохранённый профиль: {PROFILE}. Сначала выполни вход через instagram_login.py.")

    payload = load_tasks()
    existing_urls = {t.get("post_url") for t in payload["tasks"]}
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    added = 0

    print("Откроется Instagram. Выбирай только публичные публикации, где комментарий действительно уместен.", flush=True)
    print("Вводи ссылку и подпись публикации в командной строке. Пустая ссылка завершает сбор.", flush=True)

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE),
            headless=False,
            viewport={"width": 1280, "height": 900},
        )
        page = context.pages[0] if context.pages else await context.new_page()
        try:
            for tag in HASHTAGS:
                await page.goto(f"https://www.instagram.com/explore/tags/{tag}/", wait_until="domcontentloaded")
                print(f"\nОткрыт хештег #{tag}. Просмотри публикации в браузере.", flush=True)
                while True:
                    url = (await asyncio.to_thread(input, "Ссылка на подходящую публикацию (Enter — следующий хештег): ")).strip()
                    if not url:
                        break
                    if not valid_instagram_permalink(url):
                        print("Нужна полная ссылка Instagram вида https://www.instagram.com/p/... или /reel/...", flush=True)
                        continue
                    if url in existing_urls:
                        print("Эта ссылка уже есть в очереди.", flush=True)
                        continue
                    caption = (await asyncio.to_thread(input, "Вставь текст/подпись публикации для подготовки уместного черновика: ")).strip()
                    if len(caption) < 20:
                        print("Текста мало для осмысленного комментария. Пропускаю эту ссылку.", flush=True)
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
                        "source_title": caption[:180].replace("\n", " "),
                        "source_date": None,
                        "relevance_score": 0,
                        "created_at": datetime.now(timezone.utc).isoformat(),
                        "collection_method": "user_selected_public_post",
                    })
                    existing_urls.add(url)
                    added += 1
                    print("Добавлено в очередь на проверку. Автопубликации нет.", flush=True)
            payload["generated_at"] = datetime.now(timezone.utc).isoformat()
            payload["safety_note"] = "Instagram drafts require human review. No likes, follows, comments, DMs, or publishing are automated."
            TASKS_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"\nГотово. Добавлено публикаций: {added}. Всего заданий в очереди: {len(payload['tasks'])}.", flush=True)
            print(f"Очередь сохранена: {TASKS_FILE}", flush=True)
        finally:
            await context.close()

if __name__ == "__main__":
    asyncio.run(main())
