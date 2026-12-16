import asyncio
import base64
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus, urlparse, parse_qs

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
TARGETS_FILE = ROOT / "config" / "targets.csv"
OUT = ROOT / "reports"
TASKS_FILE = ROOT / "tasks.json"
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
    if "vk.com" in host or "vk.ru" in host: return "VK"
    if "t.me" in host or "telegram.me" in host: return "Telegram"
    if "max.ru" in host: return "MAX"
    return ""

def unwrap_search_url(href):
    """Resolve common Google, Bing and DuckDuckGo result redirects."""
    try:
        if href.startswith("//"):
            href = "https:" + href
        parsed = urlparse(href)
        params = parse_qs(parsed.query)

        # Google and DuckDuckGo redirects.
        for key in ("uddg", "url", "q"):
            for candidate in params.get(key, []):
                candidate = candidate.strip()
                if candidate.startswith(("https://", "http://")):
                    return candidate

        # Bing's /ck/a redirect stores the destination as URL-safe base64 in u=a1...
        if parsed.hostname and "bing.com" in parsed.hostname and params.get("u"):
            encoded = params["u"][0]
            if encoded.startswith("a1"):
                encoded = encoded[2:]
            try:
                padded = encoded + "=" * (-len(encoded) % 4)
                decoded = base64.urlsafe_b64decode(padded).decode("utf-8", errors="ignore")
                if decoded.startswith(("https://", "http://")):
                    return decoded
            except Exception:
                pass

        # Google /url?q=... is covered above; retain direct URLs otherwise.
    except Exception:
        pass
    return href

def is_public_target_url(url, expected_platform):
    actual = platform_for(url)
    if actual != expected_platform:
        return False
    parsed = urlparse(url)
    return parsed.scheme == "https" and bool(parsed.netloc)

async def search_engine(page, engine, query):
    q = quote_plus(query)
    if engine == "DuckDuckGo":
        url = "https://html.duckduckgo.com/html/?q=" + q
        selectors = ["a.result__a", "a[data-testid='result-title-a']"]
    elif engine == "Google":
        url = "https://www.google.com/search?q=" + q
        selectors = ["div.MjjYud a:has(h3)", "a:has(h3)"]
    else:
        url = "https://www.bing.com/search?q=" + q
        selectors = ["li.b_algo h2 a", "h2 a"]
    await page.goto(url, wait_until="domcontentloaded", timeout=30000)
    await page.wait_for_timeout(1000)
    found, seen = [], set()
    for selector in selectors:
        links = page.locator(selector)
        count = min(await links.count(), 30)
        for i in range(count):
            link = links.nth(i)
            href = unwrap_search_url(await link.get_attribute("href") or "")
            title = " ".join((await link.inner_text()).split())
            actual = platform_for(href)
            if not is_public_target_url(href, actual) or href in seen or not title:
                continue
            seen.add(href)
            found.append({"platform": actual, "title": title[:240], "url": href,
                          "search_query": query, "snippet": "",
                          "draft_comment": make_comment(title),
                          "review_status": "human_review_required"})
        if found:
            break
    body = " ".join((await page.locator("body").inner_text())[:900].split())
    return found, body

def build_tasks(discoveries):
    tasks = []
    for index, item in enumerate(discoveries, start=1):
        tasks.append({
            "task_id": f"{DAY.replace('-', '')}-{index:03d}",
            "platform": item["platform"],
            "post_url": item["url"],
            "action": "prepare_comment",
            "comment": item["draft_comment"],
            "pause_seconds": 300,
            "status": "pending_approval",
            "source_title": item["title"],
            "created_at": datetime.now(timezone.utc).isoformat()
        })
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "safety_note": "Tasks are drafts. No comment is published or message sent automatically.",
        "tasks": tasks
    }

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
            print("Searching:", platform, "-", query, flush=True)
            got, notes = [], []
            for engine in ("Bing", "DuckDuckGo", "Google"):
                try:
                    results, body = await search_engine(page, engine, query)
                    matches = [x for x in results if x["platform"] == platform]
                    got.extend(matches)
                    notes.append(engine + ": " + str(len(matches)) + " matching links; page text: " + body[:220])
                    if matches:
                        break
                except Exception as exc:
                    notes.append(engine + ": " + type(exc).__name__ + " - " + str(exc)[:180])
            diagnostics.append({"platform": platform, "query": query, "diagnostic": " | ".join(notes)})
            discoveries.extend(got)
        await browser.close()

    discoveries = list({x["url"]: x for x in discoveries}.values())
    tasks_payload = build_tasks(discoveries)
    TASKS_FILE.write_text(json.dumps(tasks_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def write_csv(name, fields, rows):
        with (OUT / name).open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
    write_csv(f"discoveries-{DAY}.csv",
              ["platform","title","url","search_query","snippet","draft_comment","review_status"], discoveries)
    write_csv(f"targets-{DAY}.csv", ["platform","name","url","http_status"], checks)
    write_csv(f"search-diagnostics-{DAY}.csv", ["platform","query","diagnostic"], diagnostics)
    lines = [f"# Daily promotion research — {DAY}", "",
             f"Public discussion leads found: {len(discoveries)}", "",
             f"Prepared JSON tasks: {len(tasks_payload['tasks'])} (saved to tasks.json)",
             "All tasks start as pending_approval. No comments are posted and no messages are sent.",
             "Search results are leads only. Review page activity, relevance and group rules manually.",
             "No login, joining, posting, messaging, personal-data collection or CAPTCHA bypass is performed.",
             "Search engines may omit or block platform pages; zero results means no indexed leads were extracted, not that no discussions exist.",
             "Subscriber growth, clicks and conversions are not verified by public search.", "", "## Results", ""]
    for item in discoveries:
        lines += [f"### {item['platform']}: {item['title']}", f"- {item['url']}",
                  f"- Draft only: {item['draft_comment']}", "- Approval required before any use.", ""]
    if not discoveries:
        lines += ["No matching indexed pages were returned. See search-diagnostics CSV for each search engine's response.", ""]
    lines += ["## Search diagnostics", ""]
    for d in diagnostics:
        lines.append(f"- {d['platform']} / {d['query']}: {d['diagnostic']}")
    (OUT / f"report-{DAY}.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Finished. Found {len(discoveries)} leads.")
    print("JSON tasks saved to:", TASKS_FILE)
    print("Reports saved in:", OUT)

if __name__ == "__main__":
    asyncio.run(main())
