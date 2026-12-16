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

SEARCHES = [
    ("VK", 'site:vk.com/wall "личные границы" женщины'),
    ("VK", 'site:vk.com/wall "чувство вины" отказать'),
    ("VK", 'site:vk.com "быть удобной" отношения'),
    ("Telegram", 'site:t.me/s "личные границы"'),
    ("Telegram", 'site:t.me/s "чувство вины"'),
    ("Telegram", 'site:t.me/s психология отношения женщины'),
    ("MAX", 'site:max.ru "личные границы"'),
    ("MAX", 'site:max.ru психология отношения'),
]

COMMENTS = {
    "границ": "Здесь важно не только сказать «нет», но и выдержать чувство вины, которое иногда появляется после отказа. Полезно спросить себя: я действительно хочу согласиться или боюсь чужого недовольства?",
    "вины": "Чувство вины не всегда означает, что мы поступили неправильно. Иногда оно появляется, когда мы перестаём делать всё так, как удобно другим.",
    "отнош": "В отношениях важно замечать не только чувства другого человека, но и свои потребности. Иногда полезно спросить себя: я сейчас говорю о том, чего хочу, или снова молчу ради тишины?",
    "удоб": "Привычка быть удобной может скрывать страх разочаровать. Первый шаг — не отвечать согласием автоматически, а дать себе время понять, чего вы хотите.",
}
def make_comment(text):
    s = (text or "").lower()
    return next((v for k, v in COMMENTS.items() if k in s), "Полезно остановиться и спросить себя: чего я действительно хочу в этой ситуации?")

def platform_for(url):
    host = urlparse(url).netloc.lower()
    if "vk.com" in host: return "VK"
    if "t.me" in host or "telegram.me" in host: return "Telegram"
    if "max.ru" in host: return "MAX"
    return ""

async def search_engine(page, engine, query):
    if engine == "DuckDuckGo":
        url = "https://html.duckduckgo.com/html/?q=" + quote_plus(query)
        selectors = ["a.result__a", "a[data-testid='result-title-a']"]
    else:
        url = "https://www.google.com/search?q=" + quote_plus(query)
        selectors = ["div.MjjYud a:has(h3)", "a:has(h3)"]
    await page.goto(url, wait_until="domcontentloaded", timeout=30000)
    await page.wait_for_timeout(1200)
    found = []
    seen = set()
    for selector in selectors:
        links = page.locator(selector)
        count = min(await links.count(), 20)
        for i in range(count):
            link = links.nth(i)
            href = await link.get_attribute("href") or ""
            title = (await link.inner_text()).strip().replace("\\n", " ")
            actual = platform_for(href)
            if not actual or actual in ("") or href in seen or not title:
                continue
            seen.add(href)
            found.append({"platform": actual, "title": title[:240], "url": href,
                          "search_query": query, "snippet": "",
                          "draft_comment": make_comment(title),
                          "review_status": "human_review_required"})
        if found:
            break
    body = (await page.locator("body").inner_text())[:700].replace("\\n", " ")
    return found, body

async def main():
    print("Starting public-page research...")
    targets = list(csv.DictReader(TARGETS_FILE.open(encoding="utf-8-sig")))
    checks, discoveries, diagnostics = [], [], []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        for target in targets:
            if target.get("verification_status") == "owned":
                continue
            try:
                response = await page.goto(target["url"], wait_until="domcontentloaded", timeout=20000)
                checks.append({"platform": target.get("platform",""), "name": target.get("name",""),
                               "url": target["url"], "http_status": str(response.status) if response else "no response"})
            except Exception as exc:
                checks.append({"platform": target.get("platform",""), "name": target.get("name",""),
                               "url": target["url"], "http_status": "error: " + type(exc).__name__})
        for platform, query in SEARCHES:
            print("Searching:", platform, "-", query)
            got = []
            notes = []
            for engine in ("DuckDuckGo", "Google"):
                try:
                    results, body = await search_engine(page, engine, query)
                    got.extend(results)
                    notes.append(engine + ": " + (str(len(results)) + " links" if results else "no matching platform links") +
                                 "; page says: " + body[:220])
                    if results:
                        break
                except Exception as exc:
                    notes.append(engine + ": " + type(exc).__name__ + " - " + str(exc)[:180])
            diagnostics.append({"platform": platform, "query": query, "diagnostic": " | ".join(notes)})
            discoveries.extend([x for x in got if x["platform"] == platform])
        await browser.close()

    unique = {x["url"]: x for x in discoveries}
    discoveries = list(unique.values())
    def write_csv(name, fields, rows):
        with (OUT / name).open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
    write_csv(f"discoveries-{DAY}.csv",
              ["platform","title","url","search_query","snippet","draft_comment","review_status"], discoveries)
    write_csv(f"targets-{DAY}.csv",
              ["platform","name","url","http_status"], checks)
    write_csv(f"search-diagnostics-{DAY}.csv",
              ["platform","query","diagnostic"], diagnostics)
    lines = [f"# Daily promotion research — {DAY}", "",
             f"Public discussion leads found: {len(discoveries)}", "",
             "Search results are leads only. Review page activity, relevance and group rules manually.",
             "No login, joining, posting, messaging, personal-data collection or CAPTCHA bypass is performed.",
             "Subscriber growth, clicks and conversions are not verified by public search.", "",
             "## Results", ""]
    for item in discoveries:
        lines += [f"### {item['platform']}: {item['title']}", f"- {item['url']}",
                  f"- Draft only: {item['draft_comment']}", "- Approval required before any use.", ""]
    if not discoveries:
        lines += ["No matching indexed pages were returned. See search-diagnostics CSV for the search-engine response.", ""]
    lines += ["## Search diagnostics", ""]
    for d in diagnostics:
        lines.append(f"- {d['platform']} / {d['query']}: {d['diagnostic']}")
    (OUT / f"report-{DAY}.md").write_text("\\n".join(lines), encoding="utf-8")
    print(f"Finished. Found {len(discoveries)} leads.")
    print("Reports saved in:", OUT)

if __name__ == "__main__":
    asyncio.run(main())
