"""Reopen the saved Instagram Playwright profile to verify the session.

Run from the repository root:
    python scripts/instagram_session_check.py

This uses the profile created by scripts/instagram_login.py. It does not publish,
send messages, or modify Instagram content.
"""
import asyncio
import os
from pathlib import Path

from playwright.async_api import async_playwright


def profile_directory() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return base / "IrinaAgent" / "InstagramProfile"


async def main() -> None:
    profile = profile_directory()
    if not profile.exists():
        raise SystemExit(
            f"Профиль не найден: {profile}. Сначала запусти scripts/instagram_login.py"
        )

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            headless=False,
            viewport={"width": 1280, "height": 900},
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto("https://www.instagram.com/", wait_until="domcontentloaded")
        await page.wait_for_timeout(5000)

        current_url = page.url
        print(f"Открыта страница: {current_url}", flush=True)
        if "/accounts/login" in current_url:
            print(
                "Instagram просит войти снова: сохранённая сессия не подтверждена. "
                "Войди вручную в открытом окне и затем проверь ещё раз.",
                flush=True,
            )
        else:
            print(
                "Страница Instagram открыта. Проверь в окне браузера, что виден твой аккаунт "
                "и нет формы входа. Это визуальная проверка, не автоматическое подтверждение профиля.",
                flush=True,
            )

        try:
            await asyncio.to_thread(input, "Когда закончишь проверку, нажми Enter здесь: ")
        finally:
            await context.close()


if __name__ == "__main__":
    asyncio.run(main())
