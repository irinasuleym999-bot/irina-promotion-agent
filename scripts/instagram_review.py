"""Open Instagram post URLs from the local task queue for human review.

Run from repository root:
    python scripts/instagram_review.py

This uses the persistent browser profile created by instagram_login.py.
It does not scrape Instagram, like, follow, comment, or publish anything.
"""
import asyncio
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import async_playwright
from instagram_collect import load_tasks

ROOT = Path(__file__).resolve().parents[1]
TASKS_FILE = ROOT / "tasks.json"


def profile_directory() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return base / "IrinaAgent" / "InstagramProfile"


def load_instagram_tasks():
    if not TASKS_FILE.exists():
        raise SystemExit(f"Файл заданий не найден: {TASKS_FILE}")
    payload = load_tasks()
    tasks = payload.get("tasks", [])
    selected = []
    for task in tasks:
        if task.get("platform") != "Instagram":
            continue
        if task.get("status") not in {"pending_approval", "approved"}:
            continue
        url = task.get("post_url", "")
        parsed = urlparse(url)
        if parsed.scheme == "https" and parsed.netloc.lower() in {"instagram.com", "www.instagram.com"}:
            selected.append(task)
    return selected


async def main():
    profile = profile_directory()
    if not profile.exists():
        raise SystemExit("Сохранённый профиль Instagram не найден. Сначала выполни вход через instagram_login.py.")

    tasks = load_instagram_tasks()
    if not tasks:
        print("В tasks.json пока нет заданий Instagram со статусом pending_approval или approved.", flush=True)
        print("Сначала сформируй подборку публикаций или добавь ссылки в очередь заданий.", flush=True)
        return

    print(f"Найдено публикаций Instagram для ручной проверки: {len(tasks)}", flush=True)
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            headless=False,
            viewport={"width": 1280, "height": 900},
        )
        page = context.pages[0] if context.pages else await context.new_page()
        try:
            for index, task in enumerate(tasks, start=1):
                print("\n" + "=" * 60, flush=True)
                print(f"{index}/{len(tasks)} · {task.get('source_title', 'Публикация Instagram')}", flush=True)
                print("Черновик комментария:", task.get("comment", ""), flush=True)
                print("Открываю:", task["post_url"], flush=True)
                await page.goto(task["post_url"], wait_until="domcontentloaded")
                await asyncio.to_thread(
                    input,
                    "Проверь публикацию вручную. Нажми Enter для следующей; Ctrl+C для остановки: "
                )
        finally:
            await context.close()


if __name__ == "__main__":
    asyncio.run(main())
