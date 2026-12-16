import asyncio
import csv
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus, urlparse

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
TARGETS_FILE = ROOT / "config" / "targets.csv"
OUT = ROOT / "reports"
OUT.mkdir(exist_ok=True)
DAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")

# Public search only. No account login, posting, messaging, or collection of personal data.
SEARCHES = [
    ("VK", 'site:vk.com/wall "личные границы" женщины обсуждение'),
    ("VK", 'site:vk.com/wall "чувство вины" отказать обсуждение'),
    ("VK", 'site:vk.com/wall отношения "быть удобной" женщины'),
    ("Telegram", 'site:t.me/s "личные границы" отношения женщины'),
    ("Telegram", 'site:t.me/s "чувство вины" "говорить нет"'),
    ("Telegram", 'site:t.me/s психология отношения женщины обсуждение'),
    ("MAX", 'site:max.ru "личные границы" женщины'),
    ("MAX", 'site:max.ru психология отношения женщины'),
    ("Collaboration", 'психолог отношения женская аудитория предложить сотрудничество администратор сообщество'),
]

TOPIC_COMMENTS = {
    "границ": (
        "В этой теме важно не только научиться говорить «нет», но и выдерживать чувство вины, "
        "которое иногда появляется после отказа. Полезный вопрос для себя: я действительно хочу согласиться "
        "или боюсь чьего-то недовольства?"
    ),
    "вины": (
        "Чувство вины не всегда означает, что мы поступили неправильно. Иногда оно появляется просто потому, "
        "что мы впервые перестали делать так, как удобно другим. Здесь полезно отделить реальную ответственность "
        "от привычки всем угождать."
    ),
    "отнош": (
        "В отношениях важно замечать не только то, что чувствует другой человек, но и что происходит с вами. "
        "Можно попробовать спросить себя: я сейчас говорю о своей потребности или снова молчу, чтобы избежать конфликта?"
    ),
    "удоб": (
        "Привычка быть удобной часто выглядит как доброта, но за ней может скрываться страх разочаровать. "
        "Небольшой первый шаг — не отвечать согласием автоматически, а дать себе время понять, чего вы хотите."
    ),
    "default": (
        "В подобных ситуациях полезно на минуту остановиться и отделить факт от своей тревожной догадки. "
        "А затем спросить себя: чего я хочу и о чём могу спокойно попросить?"
    ),
}

def make_comment(text):
    s = (text or "").lower()
    for key in ("границ", "вины", "отнош", "удоб"):
        if key in s:
            return TOPIC_COMMENTS[key]
    return TOPIC_COMMENTS["default"]

def platform_for(url, hinted):
    host = urlparse(url).netloc.lower()
    if "vk.com" in host:
        return "VK"
    if "t.me" in host or "telegram.me" in host:
        return "Telegram"
    if "max.ru" in host:
        return "MAX"
    return hinted

async def search_public(page, platform, query):
    url = "https://html.duckduckgo.com/html/?q=" + quote_plus(query)
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=25000)
        await page.wait_for_timeout(900)
        results = await page.locator(".result").all()
        found = []
        for item in results[:8]:
            link = item.locator("a.result__a")
            if await link.count() == 0:
                continue
            title = (await link.first.inner_text()).strip()
            href = await link.first.get_attribute("href") or ""
            snippet_loc = item.locator(".result__snippet")
            snippet = (await snippet_loc.first.inner_text()).strip() if await snippet_loc.count() else ""
            if not href.startswith("http"):
                continue
            actual_platform = platform_for(href, platform)
            if actual_platform not in ("VK", "Telegram", "MAX"):
                continue
            found.append({
                "platform": actual_platform,
                "search_query": query,
                "title": title[:240],
                "url": href,
                "snippet": snippet[:500],
                "draft_comment": make_comment(title + " " + snippet),
                "review_status": "human_review_required",
            })
        return found, ""
    except Exception as exc:
        return [], type(exc).__name__

async def main():
    targets = list(csv.DictReader(TARGETS_FILE.open(encoding="utf-8-sig")))
    checks = []
    discoveries = []
    search_errors = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        page.set_default_timeout(10000)

        # Check known candidate URLs, but do not treat HTTP 200 as proof of audience quality.
        for target in targets:
            if target.get("verification_status") == "owned":
                continue
            try:
                response = await page.goto(target["url"], wait_until="domcontentloaded", timeout=20000)
                status = str(response.status) if response else "no response"
                title = (await page.title())[:160]
                finding = "Page responded; activity, audience fit and promotion rules need manual review."
            except Exception as exc:
                status, title = "error", ""
                finding = "Automatic check failed: " + type(exc).__name__
            checks.append({
                "platform": target.get("platform", ""),
                "name": target.get("name", ""),
                "url": target.get("url", ""),
                "http_status": status,
                "page_title": title,
                "finding": finding,
            })

        # Search public, indexed discussion pages. Results are leads, not verified permissions.
        for platform, query in SEARCHES:
            results, error = await search_public(page, platform, query)
            discoveries.extend(results)
            if error:
                search_errors.append({"platform": platform, "query": query, "error": error})

        await browser.close()

    unique = {}
    for item in discoveries:
        unique[item["url"]] = item
    discoveries = list(unique.values())

    with (OUT / f"discoveries-{DAY}.csv").open("w", newline="", encoding="utf-8-sig") as file:
        fields = ["platform", "title", "url", "search_query", "snippet", "draft_comment", "review_status"]
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(discoveries)

    with (OUT / f"targets-{DAY}.csv").open("w", newline="", encoding="utf-8-sig") as file:
        fields = ["platform", "name", "url", "http_status", "page_title", "finding"]
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(checks)

    lines = [
        f"# Daily promotion research — {DAY}", "",
        "## KPI and measurement", "",
        "- Subscriber growth: not verified by public search; enter platform analytics separately.",
        "- Clicks/conversions: not verified unless tagged links or platform analytics are supplied.",
        "- Search results are discovery leads, not proof of an active audience or permission to promote.", "",
        "## Public discussion leads", "",
        "| Platform | Search result | URL | Review status |",
        "|---|---|---|---|",
    ]
    for item in discoveries:
        safe_title = item["title"].replace("|", "/")
        lines.append(f'| {item["platform"]} | {safe_title} | {item["url"]} | Human review required |')
    if not discoveries:
        lines.append("| — | No usable indexed results returned in this run | — | Check search access manually |")

    lines += ["", "## Draft comments — review before use", ""]
    for index, item in enumerate(discoveries, 1):
        lines += [
            f'### {index}. {item["platform"]}: {item["title"]}',
            f'- Link: {item["url"]}',
            f'- Search snippet: {item["snippet"] or "No snippet returned"}',
            f'- Suggested comment (edit to fit the actual discussion): {item["draft_comment"]}',
            "- Status: not posted; Irina's approval required.", "",
        ]

    lines += ["## Existing candidate page checks", "",
              "| Platform | Name | URL | HTTP status |",
              "|---|---|---|---:|"]
    for item in checks:
        lines.append(f'| {item["platform"]} | {item["name"]} | {item["url"]} | {item["http_status"]} |')

    lines += ["", "## Search errors", ""]
    if search_errors:
        for error in search_errors:
            lines.append(f'- {error["platform"]}: {error["query"]} — {error["error"]}')
    else:
        lines.append("- No search navigation errors recorded.")

    lines += [
        "", "## Safety and next actions", "",
        "- This script searches public indexed pages and checks public URLs only.",
        "- It does not log in, join groups, post comments, message users, scrape personal data, or bypass CAPTCHAs.",
        "- Review each page's current content and rules before using a draft. Do not post repetitive or unsolicited promotional comments.",
        "- Contact admins only through public business/contact channels and only after Irina approves the exact message.",
        "- Count subscribers and conversions only from verified channel analytics or tagged links.",
    ]
    (OUT / f"report-{DAY}.md").write_text("\n".join(lines), encoding="utf-8")

if __name__ == "__main__":
    asyncio.run(main())
