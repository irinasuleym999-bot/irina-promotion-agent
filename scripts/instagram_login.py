"""Open a visible Instagram browser and keep its login in a local persistent profile.

Run from the repository root:
    python scripts/instagram_login.py

The profile is stored under %LOCALAPPDATA%\\IrinaAgent\\InstagramProfile,
outside the Git repository. No passwords or session cookies are written to source files.
"""
import asyncio
import os
from pathlib import Path

from playwright.async_api import async_playwright


def profile_directory() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        base = Path(local_app_data)
    else:
        base = Path.home() / "AppData" / "Local"
    return base / "IrinaAgent" / "InstagramProfile"


async def main() -> None:
    profile = profile_directory()
    profile.mkdir(parents=True, exist_ok=True)

    print("Открываю Instagram в отдельном окне Chromium.", flush=True)
    print(f"Локальный профиль браузера: {profile}", flush=True)
    print("Войди в свой аккаунт вручную. Не отправляй пароль или коды в чат.", flush=True)
    print("Когда Instagram откроется после входа, вернись в это окно и нажми Enter.", flush=True)

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            headless=False,
            viewport={"width": 1280, "height": 900},
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto("https://www.instagram.com/", wait_until="domcontentloaded")

        try:
            await asyncio.to_thread(input, "После успешного входа нажми Enter здесь, чтобы закрыть браузер и сохранить профиль: ")
        finally:
            await context.close()

    print("Браузер закрыт. Профиль входа сохранён локально.", flush=True)
    print("Для повторного открытия запусти эту же команду; повторный вход обычно не требуется.", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
