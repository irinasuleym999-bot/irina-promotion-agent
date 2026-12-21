import asyncio
import csv
import html
import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import async_playwright
from platform_adapters import search_vk, search_telegram_channels, search_instagram, search_max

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

def score_lead(item):
    text = (item.get("snippet") or "").lower()
    topic_hits = sum(term in text for term in [
        "границ", "вины", "винов", "удоб", "отнош", "отказ",
        "сказать нет", "страх", "самооцен"
    ])
    comments = int(item.get("comments") or 0)
    likes = int(item.get("likes") or 0)
    views = int(item.get("views") or 0)
    # This is a transparent triage score, not a claim that the post is currently active.
    score = min(topic_hits * 15, 60) + min(comments, 20) + min(likes // 5, 10) + (10 if views else 0)
    reasons = []
    if topic_hits:
        reasons.append(f"совпадений по теме: {topic_hits}")
    if comments:
        reasons.append(f"комментариев: {comments}")
    if likes:
        reasons.append(f"лайков: {likes}")
    if views:
        reasons.append(f"просмотров: {views}")
    item["relevance_score"] = min(score, 100)
    item["relevance_reasons"] = "; ".join(reasons) if reasons else "требуется ручная оценка"
    item["activity_label"] = "есть публичные сигналы вовлечённости" if comments or likes or views else "активность не подтверждена метриками"
    return item

def build_tasks(discoveries):
    tasks = []
    for index, item in enumerate(discoveries, start=1):
        tasks.append({
            "task_id": f"{DAY.replace('-', '')}-{hashlib.sha256(item['url'].encode('utf-8')).hexdigest()[:10]}",
            "platform": item["platform"], "post_url": item["url"],
            "action": "prepare_comment", "comment": item["draft_comment"],
            "pause_seconds": 300, "status": "pending_approval",
            "source_title": item["title"], "source_date": item.get("source_date"),
            "relevance_score": item.get("relevance_score", 0),
            "created_at": datetime.now(timezone.utc).isoformat()
        })
    return {"schema_version": 1, "generated_at": datetime.now(timezone.utc).isoformat(),
            "safety_note": "Drafts only. Every comment needs human review; no publishing occurs in research.",
            "tasks": tasks}

def merge_task_queue(existing_path, generated_payload):
    """Append discoveries without deleting existing tasks or resetting their statuses."""
    existing = {"schema_version": 1, "generated_at": None, "safety_note": "", "tasks": []}
    if existing_path.exists():
        raw = existing_path.read_text(encoding="utf-8-sig")
        try:
            loaded = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"{existing_path.name} содержит повреждённый JSON; очередь не перезаписана. "
                "Сначала восстановите файл из резервной копии."
            ) from exc
        if loaded.get("schema_version") != 1 or not isinstance(loaded.get("tasks"), list):
            raise RuntimeError(
                f"{existing_path.name} имеет неизвестную структуру; очередь не перезаписана."
            )
        existing = loaded

    known_urls = {
        task.get("post_url") for task in existing["tasks"]
        if isinstance(task, dict) and task.get("post_url")
    }
    known_ids = {
        task.get("task_id") for task in existing["tasks"]
        if isinstance(task, dict) and task.get("task_id")
    }
    appended = 0
    for task in generated_payload.get("tasks", []):
        url = task.get("post_url")
        task_id = task.get("task_id")
        if not url or url in known_urls or (task_id and task_id in known_ids):
            continue
        existing["tasks"].append(task)
        known_urls.add(url)
        if task_id:
            known_ids.add(task_id)
        appended += 1

    existing["generated_at"] = generated_payload.get("generated_at") or existing.get("generated_at")
    existing["safety_note"] = (
        "Новые находки добавляются в очередь; существующие статусы и задания сохраняются. "
        "Публикация зависит от отдельного подключённого адаптера и его разрешений."
    )
    return existing, appended


def write_csv(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

def make_html_report(discoveries, diagnostics, task_count):
    esc = lambda value: html.escape(str(value or ""), quote=True)
    cards = []
    for index, item in enumerate(discoveries, start=1):
        metrics = []
        for label, key in [("Комментарии", "comments"), ("Лайки", "likes"), ("Просмотры", "views"), ("Репосты", "reposts")]:
            value = item.get(key)
            if value is not None:
                metrics.append(f"<span>{label}: <b>{int(value)}</b></span>")
        metric_html = " ".join(metrics) or "<span>Метрики не предоставлены площадкой</span>"
        cards.append(f"""
        <article class="lead">
          <div class="top"><b>#{index} · {esc(item.get('platform'))}</b><span class="score">Релевантность: {int(item.get('relevance_score', 0))}/100</span></div>
          <h2>{esc(item.get('title'))}</h2>
          <p class="meta">{esc(item.get('source_date') or 'Дата публикации не указана')} · {esc(item.get('activity_label'))}</p>
          <div class="metrics">{metric_html}</div>
          <p class="why"><b>Почему попало в подборку:</b> {esc(item.get('relevance_reasons'))}</p>
          <div class="context"><b>Текст публикации:</b><p>{esc(item.get('snippet'))}</p></div>
          <div class="draft"><b>Черновик комментария — обязательно прочитать и отредактировать:</b><p>{esc(item.get('draft_comment'))}</p></div>
          <p><a href="{esc(item.get('url'))}" target="_blank" rel="noopener noreferrer">Открыть исходную публикацию ↗</a></p>
          <p class="notice">Статус: требуется ручная проверка контекста и правил сообщества. Автопубликации нет.</p>
        </article>""")
    diag_rows = "".join(
        f"<tr><td>{esc(row.get('platform'))}</td><td>{esc(row.get('query'))}</td><td>{esc(row.get('diagnostic'))}</td></tr>"
        for row in diagnostics
    )
    body = "".join(cards) if cards else "<p>В этой подборке нет извлечённых публикаций. Смотри диагностику платформ ниже.</p>"
    page = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Подборка крауд-обсуждений Ирины — {DAY}</title>
<style>
body{{font:16px/1.5 Arial,sans-serif;background:#f5f3ef;color:#242424;margin:0;padding:24px}}
main{{max-width:920px;margin:auto}}h1{{font-size:28px}}.summary,.lead{{background:#fff;border:1px solid #e4e0d9;border-radius:14px;padding:20px;margin:16px 0}}
.lead h2{{font-size:19px;margin:12px 0}}.top,.metrics{{display:flex;gap:14px;flex-wrap:wrap;justify-content:space-between}}
.score{{font-weight:bold}}.meta,.notice{{color:#666;font-size:13px}}.context,.draft{{padding:12px;border-radius:9px;margin:12px 0;white-space:pre-wrap}}
.context{{background:#f4f4f4}}.draft{{background:#fff7e8;border:1px solid #f0dfbd}}.why{{font-size:14px}}
a{{color:#1558a6}}table{{width:100%;border-collapse:collapse;background:white}}td,th{{border:1px solid #ddd;padding:9px;text-align:left;vertical-align:top}}.small{{font-size:13px;color:#666}}
</style></head><body><main>
<h1>Подборка обсуждений для крауд-продвижения</h1>
<p>Дата отчёта: {DAY} · Подготовлено заданий: {task_count} · Найдено публикаций: {len(discoveries)}</p>
<div class="summary"><b>Как читать отчёт</b><p>Оценка релевантности — техническая сортировка по совпадениям темы и публичным счётчикам. Она не доказывает, что обсуждение активно сейчас или что комментарий уместен. Открой каждую публикацию, проверь свежесть, контекст и правила сообщества. Черновики не публикуются автоматически.</p></div>
{body}
<h2>Диагностика площадок</h2><table><thead><tr><th>Площадка</th><th>Запрос / источник</th><th>Результат</th></tr></thead><tbody>{diag_rows}</tbody></table>
<p class="small">Создано локальным агентом Ирины. Публикация, вступление в сообщества и личные сообщения автоматически не выполняются.</p>
</main></body></html>"""
    (OUT / f"review-{DAY}.html").write_text(page, encoding="utf-8")

async def main():
    print("Starting modular platform research...", flush=True)
    targets = read_targets()
    discoveries, diagnostics = [], []

    # Keep VK API discovery enabled; report a clear diagnostic when its token is absent.
    for query in VK_QUERIES:
        print(f"VK API search: {query}", flush=True)
        try:
            rows, note = search_vk(query, count=40)
            discoveries.extend(rows)
            diagnostics.append({"platform": "VK", "query": query, "diagnostic": note})
        except Exception as exc:
            diagnostics.append({"platform": "VK", "query": query,
                                "diagnostic": f"{type(exc).__name__}: {str(exc)[:240]}"})

    telegram_channels = [row["url"] for row in targets
                         if row.get("platform") == "Telegram"
                         and row.get("verification_status") == "needs_review"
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

    # Instagram public hashtag discovery via Graph API, when credentials are configured.
    print("Instagram Graph API hashtag search...", flush=True)
    try:
        instagram_rows, instagram_notes = search_instagram()
        discoveries.extend(instagram_rows)
        diagnostics.extend({"platform": "Instagram", "query": "configured hashtags", "diagnostic": note}
                           for note in instagram_notes)
        if not instagram_notes:
            diagnostics.append({"platform": "Instagram", "query": "configured hashtags",
                                "diagnostic": "No hashtag diagnostics returned; check IG_HASHTAGS."})
    except Exception as exc:
        diagnostics.append({"platform": "Instagram", "query": "configured hashtags",
                            "diagnostic": f"{type(exc).__name__}: {str(exc)[:240]}"})

    # MAX Bot API has no global public search; retain the capability/auth diagnostic.
    try:
        _, max_note = search_max()
    except Exception as exc:
        max_note = f"{type(exc).__name__}: {str(exc)[:240]}"
    diagnostics.append({"platform": "MAX", "query": "official Bot API capability check", "diagnostic": max_note})

    unique = {}
    for item in discoveries:
        unique.setdefault(item["url"], item)
    discoveries = [score_lead(item) for item in unique.values()]
    discoveries.sort(key=lambda item: item.get("relevance_score", 0), reverse=True)

    generated_tasks = build_tasks(discoveries)
    tasks_payload, appended_tasks = merge_task_queue(TASKS_FILE, generated_tasks)
    temp_tasks = TASKS_FILE.with_suffix(".json.tmp")
    temp_tasks.write_text(json.dumps(tasks_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp_tasks.replace(TASKS_FILE)
    fields = ["platform", "title", "url", "search_query", "snippet", "source_date",
              "likes", "comments", "views", "reposts", "relevance_score",
              "relevance_reasons", "activity_label", "draft_comment", "review_status"]
    write_csv(OUT / f"discoveries-{DAY}.csv", fields, discoveries)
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
        lines += [f"### {item['platform']}: {item['title']}",
                  f"- {item['url']}", f"- Relevance: {item['relevance_score']}/100 ({item['relevance_reasons']})",
                  f"- Context: {item['snippet'][:700]}",
                  f"- Draft (review/edit): {item['draft_comment']}", ""]
    if not discoveries:
        lines.append("No leads extracted. Check platform diagnostics for missing credentials or API limitations.")
    (OUT / f"report-{DAY}.md").write_text("\n".join(lines), encoding="utf-8")
    make_html_report(discoveries, diagnostics, len(tasks_payload["tasks"]))
    print(f"Finished. Found {len(discoveries)} leads.", flush=True)
    print(f"Новых заданий добавлено в очередь: {appended_tasks}", flush=True)
    print(f"Всего заданий в очереди: {len(tasks_payload['tasks'])}", flush=True)
    print(f"JSON tasks saved to: {TASKS_FILE}", flush=True)
    print(f"HTML review report: {OUT / f'review-{DAY}.html'}", flush=True)
    print(f"Reports saved in: {OUT}", flush=True)

if __name__ == "__main__":
    asyncio.run(main())
