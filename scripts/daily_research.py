import asyncio
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import async_playwright
from platform_adapters import search_vk, search_telegram_channels, search_max

ROOT = Path(__file__).resolve().parents[1]
TARGETS_FILE = ROOT / "config" / "targets.csv"
OUT = ROOT / "reports"
TASKS_FILE = ROOT / "tasks.json"
OUT.mkdir(exist_ok=True)
DAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")

VK_QUERIES = [
    "личные границы", "чувство вины отказать", "быть удобной отношения",
    "не могу сказать нет", "страх перемен отношения",
]

def read_targets():
    with TARGETS_FILE.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))

def build_tasks(discoveries):
    tasks = []
    for index, item in enumerate(discoveries, start=1):
        tasks.append({
            "task_id": f"{DAY.replace('-', '')}-{index:03d}",
            "platform": item["platform"], "post_url": item["url"],
            "action": "prepare_comment", "comment": item["draft_comment"],
            "pause_seconds": 300, "status": "pending_approval",
            "source_title": item["title"], "source_date": item.get("source_date"),
            "created_at": datetime.now(timezone.utc).isoformat()
        })
    return {"schema_version": 1, "generated_at": datetime.now(timezone.utc).isoformat(),
            "safety_note": "Drafts only. Posting is not automatic; every task requires review and approval.",
            "tasks": tasks}

def write_csv(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

async def main():
    print("Starting modular platform research...", flush=True)
    targets = read_targets()
    discoveries, diagnostics = [], []

    # VK global wall search through official API, if user has configured a token locally.
    for query in VK_QUERIES:
        print(f"VK API search: {query}", flush=True)
        try:
            rows, note = search_vk(query, count=40)
            discoveries.extend(rows)
            diagnostics.append({"platform": "VK", "query": query, "diagnostic": note})
        except Exception as exc:
            diagnostics.append({"platform": "VK", "query": query,
                                "diagnostic": f"{type(exc).__name__}: {str(exc)[:240]}"})

    # Telegram is limited to public channels explicitly listed for review.
    telegram_channels = [row["url"] for row in targets
                         if row.get("platform") == "Telegram"
                         and row.get("verification_status") != "owned"
                         and row.get("url", "").strip()]
    if telegram_channels:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            page = await browser.new_page()
            rows, notes = await search_telegram_channels(page, telegram_channels)
            discoveries.extend(rows)
            diagnostics.extend({"platform": "Telegram", "query": "configured public channels", "diagnostic": note}
                               for note in notes)
            await browser.close()
    else:
        diagnostics.append({"platform": "Telegram", "query": "configured public channels",
                            "diagnostic": "No public Telegram channels marked needs_review in config/targets.csv."})

    _, max_note = search_max()
    diagnostics.append({"platform": "MAX", "query": "official Bot API capability check", "diagnostic": max_note})

    unique = {}
    for item in discoveries:
        unique.setdefault(item["url"], item)
    discoveries = list(unique.values())

    tasks_payload = build_tasks(discoveries)
    TASKS_FILE.write_text(json.dumps(tasks_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_csv(OUT / f"discoveries-{DAY}.csv",
              ["platform", "title", "url", "search_query", "snippet", "source_date", "draft_comment", "review_status"],
              discoveries)
    write_csv(OUT / f"search-diagnostics-{DAY}.csv", ["platform", "query", "diagnostic"], diagnostics)

    lines = [f"# Daily crowd research — {DAY}", "",
             f"Relevant public posts found: {len(discoveries)}",
             f"JSON tasks prepared: {len(tasks_payload['tasks'])}",
             "All tasks require review; this script does not publish or message.",
             "", "## Platform capabilities and results", ""]
    for row in diagnostics:
        lines.append(f"- **{row['platform']}** — {row['query']}: {row['diagnostic']}")
    lines += ["", "## Leads", ""]
    for item in discoveries:
        lines += [f"### {item['platform']}: {item['title']}", f"- {item['url']}",
                  f"- Context: {item['snippet'][:500]}", f"- Draft: {item['draft_comment']}", ""]
    if not discoveries:
        lines.append("No leads extracted. Check platform diagnostics for missing credentials or API limitations.")
    (OUT / f"report-{DAY}.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Finished. Found {len(discoveries)} leads.", flush=True)
    print(f"JSON tasks saved to: {TASKS_FILE}", flush=True)
    print(f"Reports saved in: {OUT}", flush=True)

if __name__ == "__main__":
    asyncio.run(main())
