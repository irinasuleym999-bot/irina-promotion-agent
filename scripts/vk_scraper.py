# -*- coding: utf-8 -*-
"""
Безопасный сбор последних публикаций со стен VK через браузер Playwright.

Режим работы:
- Только чтение страниц.
- VK API не используется.
- Никаких публикаций, лайков, комментариев, подписок или сообщений.
- Supabase и другие базы данных не используются.
- Пароли и токены не запрашиваются и не сохраняются скриптом.
- Cookies сохраняются локально в browser_profile/vk/vk_state.json.
- Результаты сохраняются локально в reports/vk_analysis/.

Первый запуск:
    python scripts/vk_scraper.py

Перед запуском установи актуальные ссылки в GROUP_URLS ниже.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse
from typing import Any

from playwright.async_api import (
    async_playwright,
    BrowserContext,
    Page,
    TimeoutError as PlaywrightTimeoutError,
)


# ============================================================
# НАСТРОЙКИ
# ============================================================

ROOT = Path(__file__).resolve().parents[1]

# Подтверждённая ссылка сообщества «Правда Ирина».
# Добавь ниже ссылки на 2–3 сообщества конкурентов, когда они будут готовы.
GROUP_URLS = [
    "https://vk.ru/pravdairina",
    # "https://vk.com/real_competitor_1",
    # "https://vk.com/real_competitor_2",
]

# Количество последних публикаций на одну группу.
MAX_POSTS = 25

# Ограничение количества прокруток, чтобы сбор не зациклился.
MAX_SCROLL_ATTEMPTS = 60
MAX_IDLE_SCROLLS = 7

# Пауза нужна для загрузки динамических публикаций VK.
# Это не попытка обходить защиту или имитировать действия для обхода ограничений.
SCROLL_DELAY_MIN = 1.0
SCROLL_DELAY_MAX = 2.0

PROFILE_DIR = ROOT / "browser_profile" / "vk"
STATE_FILE = PROFILE_DIR / "vk_state.json"

OUTPUT_DIR = ROOT / "reports" / "vk_analysis"

ALLOWED_HOSTS = {
    "vk.com",
    "www.vk.com",
    "m.vk.com",
    "vk.ru",
    "www.vk.ru",
}

POST_SELECTORS = [
    "[data-post-id]",
    ".wall_post",
    "article",
    'div[id^="post"]',
    '[data-testid*="post"]',
]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("vk_scraper")


# ============================================================
# ОШИБКИ И ОБЩИЕ ФУНКЦИИ
# ============================================================

class ManualInterventionRequired(Exception):
    """VK требует ручного входа, проверки CAPTCHA или другого действия."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\xa0", " ").replace("\u202f", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def safe_group_name(url: str) -> str:
    parsed = urlparse(url)
    name = parsed.path.strip("/").split("/")[0] or parsed.hostname or "vk_group"
    name = re.sub(r"[^a-zA-Z0-9_-]+", "_", name).strip("_")
    return name or "vk_group"


def validate_group_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError(
            f"Недопустимый адрес VK: {url}. Используй прямую HTTPS-ссылку на vk.com или vk.ru."
        )
    if not parsed.path.strip("/"):
        raise ValueError(f"В ссылке не указана группа или страница: {url}")
    if any(marker in parsed.path.lower() for marker in ("your_group", "competitor_1", "competitor_2")):
        raise ValueError(f"В GROUP_URLS осталась заглушка вместо реальной ссылки: {url}")


def parse_metric(value: str | None) -> int | None:
    """Распознаёт 123, 1K, 1.2K, 1,2 тыс., 2 млн. Неизвестное значение — None."""
    if not value:
        return None

    text = normalize_text(value).lower()
    text = text.replace(" ", "")

    match = re.search(
        r"(\d+(?:[.,]\d+)?)\s*(тыс\.?|тысяч[аи]?|млн\.?|миллион\w*|"
        r"млрд\.?|миллиард\w*|[kкmмbб])?",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return None

    try:
        number = Decimal(match.group(1).replace(",", "."))
    except InvalidOperation:
        return None

    suffix = (match.group(2) or "").lower()
    if suffix in {"k", "к"} or suffix.startswith("тыс"):
        multiplier = 1_000
    elif suffix in {"m", "м"} or suffix.startswith("млн") or suffix.startswith("миллион"):
        multiplier = 1_000_000
    elif suffix in {"b", "б"} or suffix.startswith("млрд") or suffix.startswith("миллиард"):
        multiplier = 1_000_000_000
    else:
        multiplier = 1

    return int(number * multiplier)


def extract_post_id(value: str | None) -> str | None:
    if not value:
        return None
    match = re.search(r"(-?\d+_\d+)", str(value))
    return match.group(1) if match else None


def classify_metric(label: str) -> str | None:
    value = label.lower()

    if re.search(r"view|просмотр|глаз|views_count|post_views", value):
        return "views"
    if re.search(r"share|репост|поделит|пересыл", value):
        return "shares"
    if re.search(r"comment|коммент|ответ|reply", value):
        return "comments"
    if re.search(r"like|лайк|нрав|reaction|реакц|heart|postbuttonreactions", value):
        return "likes"

    return None


def save_json(path: Path, payload: dict[str, Any]) -> None:
    """Атомарная запись файла JSON на локальный диск."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")

    with temporary.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)

    temporary.replace(path)


async def ask_user(message: str) -> None:
    """Ожидает Enter, не блокируя цикл asyncio."""
    await asyncio.to_thread(input, message)


# ============================================================
# ПРОВЕРКА ВХОДА И CAPTCHA
# ============================================================

async def detect_interruption(page: Page) -> str | None:
    """
    Возвращает login или captcha, если VK требует вмешательства.
    Защита VK не обходится, CAPTCHA автоматически не решается.
    """
    current_url = page.url.lower()

    login_patterns = (
        "login.vk.com",
        "id.vk.com/auth",
        "vk.com/login",
        "vk.ru/login",
    )
    if any(pattern in current_url for pattern in login_patterns):
        return "login"

    captcha_selectors = (
        'iframe[src*="captcha"]',
        '[class*="captcha"]',
        '[id*="captcha"]',
        'input[name*="captcha"]',
        'input[id*="captcha"]',
        '[data-testid*="captcha"]',
    )

    for selector in captcha_selectors:
        try:
            locator = page.locator(selector)
            count = min(await locator.count(), 3)
            for index in range(count):
                try:
                    if await locator.nth(index).is_visible():
                        return "captcha"
                except Exception:
                    continue
        except Exception:
            continue

    try:
        body_text = (await page.locator("body").inner_text(timeout=4000)).lower()
        phrases = (
            "подтвердите, что вы не робот",
            "введите код с картинки",
            "пройдите проверку",
            "captcha required",
            "security check",
        )
        if any(phrase in body_text for phrase in phrases):
            return "captcha"
    except Exception:
        pass

    return None


async def handle_interruption(page: Page, context: BrowserContext) -> None:
    reason = await detect_interruption(page)
    if reason is None:
        return

    if reason == "login":
        print("\nVK открыл страницу входа.")
        print("Войди вручную в открытом браузере. Пароль и коды вводятся только на сайте VK.")
        prompt = "\nПосле успешного входа нажми Enter в этом чёрном окне..."
    else:
        print("\nVK запросил CAPTCHA или дополнительную проверку.")
        print("Выполни её самостоятельно в открытом браузере. Скрипт не обходит защиту.")
        prompt = "\nПосле завершения проверки нажми Enter в этом чёрном окне..."

    await ask_user(prompt)
    await page.wait_for_timeout(1500)

    reason_after = await detect_interruption(page)
    if reason_after is not None:
        raise ManualInterventionRequired(
            "VK всё ещё требует вход или проверку. Сбор остановлен без обхода защиты."
        )

    await context.storage_state(path=str(STATE_FILE))
    logger.info("Локальная сессия VK обновлена.")


async def initialize_session(context: BrowserContext, page: Page) -> None:
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    first_run = not STATE_FILE.exists()

    await page.goto("https://vk.com/", wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(1500)

    if first_run:
        print("\nПервый запуск VK Scraper.")
        print("В браузере открыта страница VK. Войди в аккаунт вручную.")
        print("Не отправляй логины, пароли и коды подтверждения в ChatGPT.")

        await ask_user("\nКогда вход будет завершён, нажми Enter здесь...")
        await page.wait_for_timeout(1500)

    await handle_interruption(page, context)

    if await detect_interruption(page) is not None:
        raise ManualInterventionRequired("Не удалось подтвердить вход в VK.")

    await context.storage_state(path=str(STATE_FILE))
    logger.info("Сессия сохранена локально: %s", STATE_FILE)


# ============================================================
# СБОР ДАННЫХ ИЗ DOM
# ============================================================

POST_EXTRACTION_JS = r"""
() => {
    const postSelectors = [
        '[data-post-id]',
        '.wall_post',
        'article',
        'div[id^="post"]',
        '[data-testid*="post"]'
    ];

    const textSelectors = [
        '.wall_post_text',
        '.PostText',
        '[data-testid*="post-text"]',
        '[class*="PostText"]',
        '[class*="wall_post_text"]',
        '.wall_text',
        '[class*="wallText"]'
    ];

    const dateSelectors = [
        'time',
        '.post_date',
        '.wall_post_date',
        '[class*="post_date"]',
        '[data-testid*="date"]',
        'a[class*="date"]'
    ];

    const metricSelectors = [
        '.PostButtonReactions__count',
        '[class*="PostButtonReactions__count"]',
        '[class*="like_count"]',
        '[class*="reply_count"]',
        '[class*="comment_count"]',
        '[class*="share_count"]',
        '[class*="views_count"]',
        '[class*="view_count"]',
        '.post_views_count'
    ];

    const clean = value => (value || '')
        .replace(/\u00a0/g, ' ')
        .replace(/[ \t]+/g, ' ')
        .replace(/\n{3,}/g, '\n\n')
        .trim();

    const postIdFrom = value => {
        if (!value) return null;
        const match = String(value).match(/(-?\d+_\d+)/);
        return match ? match[1] : null;
    };

    const getPermalink = root => {
        for (const anchor of root.querySelectorAll('a[href]')) {
            const href = anchor.getAttribute('href') || '';
            if (/\/wall-?\d+_\d+/i.test(href) || /[?&]w=wall-?\d+_\d+/i.test(href)) {
                return new URL(href, location.origin).href;
            }
        }
        return null;
    };

    const getText = root => {
        for (const selector of textSelectors) {
            const node = root.querySelector(selector);
            if (!node) continue;
            const value = clean(node.innerText || node.textContent);
            if (value) return value;
        }
        return clean(root.innerText || root.textContent);
    };

    const getDate = root => {
        for (const selector of dateSelectors) {
            for (const node of root.querySelectorAll(selector)) {
                const value = clean(
                    node.innerText ||
                    node.getAttribute('datetime') ||
                    node.getAttribute('title') ||
                    node.getAttribute('aria-label')
                );
                if (value && value.length < 100) return value;
            }
        }
        return null;
    };

    const getMetrics = root => {
        const nodes = new Set();

        for (const selector of metricSelectors) {
            try {
                for (const node of root.querySelectorAll(selector)) nodes.add(node);
            } catch (_) {}
        }

        for (const node of root.querySelectorAll('button, [role="button"], a')) {
            const label = [
                node.getAttribute('aria-label'),
                node.getAttribute('title'),
                node.getAttribute('data-testid'),
                node.getAttribute('class')
            ].filter(Boolean).join(' ');

            if (/like|comment|share|view|нрав|коммент|репост|просмотр|reaction|reply/i.test(label)) {
                if (/\d/.test(node.innerText || '')) nodes.add(node);
            }
        }

        const result = [];

        for (const node of nodes) {
            let countNode = node;
            const nested = node.querySelector('[class*="count"], [class*="Count"]');
            if (nested) countNode = nested;

            const value = clean(countNode.innerText || countNode.textContent);
            if (!value || !/\d/.test(value)) continue;

            const labels = [];
            let current = node;

            for (let level = 0; level < 4 && current; level++, current = current.parentElement) {
                for (const attr of ['aria-label', 'title', 'data-testid', 'class']) {
                    const item = current.getAttribute && current.getAttribute(attr);
                    if (item) labels.push(item);
                }
            }

            result.push({label: labels.join(' '), value});
        }

        return result;
    };

    const found = [];
    const seenIds = new Set();
    const seenElements = new WeakSet();

    for (const selector of postSelectors) {
        let elements = [];
        try {
            elements = [...document.querySelectorAll(selector)];
        } catch (_) {
            continue;
        }

        for (const element of elements) {
            try {
                const root = element.matches('[data-post-id]')
                    ? element
                    : (element.closest('[data-post-id]') || element);

                if (seenElements.has(root)) continue;

                const permalink = getPermalink(root);
                const id = postIdFrom(root.getAttribute('data-post-id'))
                    || postIdFrom(root.id)
                    || postIdFrom(permalink);

                if (!id || seenIds.has(id)) continue;

                const text = getText(root);
                if (!text) continue;

                seenIds.add(id);
                seenElements.add(root);

                found.push({
                    post_id: id,
                    date: getDate(root),
                    text,
                    url: permalink || ('https://vk.com/wall' + id),
                    metrics: getMetrics(root)
                });
            } catch (_) {
                // Ошибка одного поста не останавливает разбор остальных.
            }
        }
    }

    return found;
}
"""


def parse_metrics(raw_metrics: list[dict[str, Any]]) -> dict[str, int | None]:
    result: dict[str, int | None] = {
        "likes": None,
        "comments": None,
        "shares": None,
        "views": None,
    }

    for metric in raw_metrics:
        try:
            metric_type = classify_metric(str(metric.get("label") or ""))
            if not metric_type:
                continue

            value = parse_metric(str(metric.get("value") or ""))
            if value is None:
                continue

            current = result[metric_type]
            if current is None or value > current:
                result[metric_type] = value
        except Exception as exc:
            logger.debug("Не удалось разобрать счётчик: %s", type(exc).__name__)

    return result


def parse_post(raw_post: dict[str, Any], group_url: str) -> dict[str, Any] | None:
    """Обрабатывает каждый пост отдельно; сбой одного поста не ломает сбор группы."""
    try:
        post_id = extract_post_id(raw_post.get("post_id"))
        text = normalize_text(raw_post.get("text"))

        if not post_id or not text:
            return None

        metrics = parse_metrics(raw_post.get("metrics") or [])

        return {
            "post_id": post_id,
            "date": normalize_text(raw_post.get("date")) or None,
            "text": text[:500],
            "likes": metrics["likes"],
            "comments": metrics["comments"],
            "shares": metrics["shares"],
            "views": metrics["views"],
            "url": raw_post.get("url") or f"https://vk.com/wall{post_id}",
            "source_group": group_url,
        }
    except Exception as exc:
        logger.warning("Ошибка отдельной публикации: %s", type(exc).__name__)
        return None


async def extract_posts(page: Page, group_url: str) -> list[dict[str, Any]]:
    try:
        raw_posts = await page.evaluate(POST_EXTRACTION_JS)
    except Exception as exc:
        logger.warning("Не удалось прочитать публикации: %s", type(exc).__name__)
        return []

    parsed: list[dict[str, Any]] = []
    seen: set[str] = set()

    for raw_post in raw_posts:
        post = parse_post(raw_post, group_url)
        if not post:
            continue
        if post["post_id"] in seen:
            continue
        seen.add(post["post_id"])
        parsed.append(post)

    return parsed


async def scroll_page(page: Page) -> None:
    """Прокручивает страницу для подгрузки следующей порции публикаций."""
    await page.evaluate(
        """
        () => window.scrollBy({
            top: Math.max(window.innerHeight * 0.85, 600),
            behavior: 'smooth'
        })
        """
    )
    delay = random.uniform(SCROLL_DELAY_MIN, SCROLL_DELAY_MAX)
    await page.wait_for_timeout(int(delay * 1000))


# ============================================================
# СБОР ОДНОЙ ГРУППЫ
# ============================================================

async def collect_group(
    page: Page,
    context: BrowserContext,
    group_url: str,
) -> dict[str, Any]:
    validate_group_url(group_url)
    group_name = safe_group_name(group_url)

    logger.info("Открываю сообщество: %s", group_url)
    await page.goto(group_url, wait_until="domcontentloaded", timeout=60000)

    try:
        await page.wait_for_load_state("networkidle", timeout=7000)
    except PlaywrightTimeoutError:
        # VK может продолжать загружать фоновые данные — это не фатальная ошибка.
        pass

    await page.wait_for_timeout(1500)
    await handle_interruption(page, context)

    posts_by_id: dict[str, dict[str, Any]] = {}
    idle_scrolls = 0

    for attempt in range(1, MAX_SCROLL_ATTEMPTS + 1):
        await handle_interruption(page, context)

        current_posts = await extract_posts(page, group_url)
        before = len(posts_by_id)

        for post in current_posts:
            posts_by_id.setdefault(post["post_id"], post)
            if len(posts_by_id) >= MAX_POSTS:
                break

        after = len(posts_by_id)

        if after >= MAX_POSTS:
            break

        if after > before:
            idle_scrolls = 0
            logger.info("%s: собрано %d/%d публикаций", group_name, after, MAX_POSTS)
        else:
            idle_scrolls += 1

        if idle_scrolls >= MAX_IDLE_SCROLLS:
            logger.info("%s: новые публикации больше не появляются.", group_name)
            break

        await scroll_page(page)

    posts = list(posts_by_id.values())[:MAX_POSTS]

    result = {
        "group_name": group_name,
        "group_url": group_url,
        "collected_at": utc_now(),
        "requested_posts": MAX_POSTS,
        "collected_posts": len(posts),
        "posts": posts,
    }

    output_path = OUTPUT_DIR / f"{group_name}.json"
    save_json(output_path, result)

    logger.info("Сохранено публикаций: %d. Файл: %s", len(posts), output_path)

    return {
        "group_name": group_name,
        "group_url": group_url,
        "file": str(output_path.relative_to(ROOT)),
        "posts_count": len(posts),
        "status": "success" if posts else "empty",
    }


# ============================================================
# ЗАПУСК
# ============================================================

async def main() -> None:
    if not GROUP_URLS:
        raise ValueError("Добавь хотя бы одну ссылку VK в GROUP_URLS.")

    for url in GROUP_URLS:
        validate_group_url(url)

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    summary: dict[str, Any] = {
        "project": "Irina VK Content Analysis",
        "collected_at": utc_now(),
        "mode": "read_only",
        "vk_api_used": False,
        "supabase_used": False,
        "publishing_performed": False,
        "likes_performed": False,
        "comments_performed": False,
        "groups": [],
    }

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=False)

        context_options: dict[str, Any] = {
            "viewport": {"width": 1440, "height": 1000},
            "locale": "ru-RU",
        }
        if STATE_FILE.exists():
            context_options["storage_state"] = str(STATE_FILE)

        context = await browser.new_context(**context_options)
        page = await context.new_page()

        try:
            await initialize_session(context, page)

            for group_url in GROUP_URLS:
                try:
                    group_summary = await collect_group(page, context, group_url)
                    summary["groups"].append(group_summary)

                except ManualInterventionRequired as exc:
                    logger.error("Требуется ручное действие: %s", exc)
                    summary["groups"].append({
                        "group_name": safe_group_name(group_url),
                        "group_url": group_url,
                        "status": "manual_intervention_required",
                        "message": str(exc),
                    })
                    break

                except Exception as exc:
                    logger.exception("Ошибка при обработке сообщества %s", group_url)
                    summary["groups"].append({
                        "group_name": safe_group_name(group_url),
                        "group_url": group_url,
                        "status": "error",
                        "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                    })

                # Сохраняем сводку после каждой группы, чтобы не потерять прогресс.
                summary["updated_at"] = utc_now()
                save_json(OUTPUT_DIR / "summary.json", summary)

        finally:
            summary["finished_at"] = utc_now()
            save_json(OUTPUT_DIR / "summary.json", summary)
            await context.close()
            await browser.close()

    successful = sum(1 for item in summary["groups"] if item.get("status") == "success")
    total_posts = sum(int(item.get("posts_count", 0)) for item in summary["groups"])

    print("\n" + "=" * 58)
    print("СБОР ПУБЛИКАЦИЙ VK ЗАВЕРШЁН")
    print("=" * 58)
    print(f"Успешно обработано сообществ: {successful}")
    print(f"Собрано публикаций: {total_posts}")
    print(f"Папка с результатами: {OUTPUT_DIR}")
    print(f"Сводный файл: {OUTPUT_DIR / 'summary.json'}")
    print("Режим: только чтение. Никаких публикаций, лайков и комментариев не выполнялось.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nСбор остановлен пользователем.")
    except ManualInterventionRequired as exc:
        print(f"\nТРЕБУЕТСЯ ДЕЙСТВИЕ ПОЛЬЗОВАТЕЛЯ: {exc}")
        sys.exit(2)
    except Exception as exc:
        logger.exception("Критическая ошибка: %s", type(exc).__name__)
        sys.exit(1)
