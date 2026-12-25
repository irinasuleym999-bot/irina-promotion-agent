import asyncio
import csv
import html
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import async_playwright
from platform_adapters import search_vk, search_telegram_channels, search_instagram, search_max
from instagram_web import load_storage_state, search_instagram_web
from task_store import is_configured as task_store_configured, load_tasks as load_durable_tasks, save_tasks as save_durable_tasks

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

def _safe_count(item, key):
    try:
        return max(0, int(item.get(key) or 0))
    except (TypeError, ValueError):
        return 0


def score_lead(item, now=None):
    """Three-factor relevance score plus a separate freshness gate."""
    now = now or datetime.now(timezone.utc)
    source_date = item.get("source_date")
    age_days = None
    freshness_label = "дата не указана"
    if source_date:
        try:
            parsed_date = datetime.fromisoformat(str(source_date).replace("Z", "+00:00"))
            if parsed_date.tzinfo is None:
                parsed_date = parsed_date.replace(tzinfo=timezone.utc)
            age_days = max(0, (now.astimezone(timezone.utc).date() - parsed_date.astimezone(timezone.utc).date()).days)
            freshness_label = (f"свежая публикация ({age_days} дн.)" if age_days <= 3
                               else f"устаревшая публикация ({age_days} дн.)")
        except (TypeError, ValueError):
            freshness_label = "дата публикации не распознана"

    text = " ".join(str(item.get(key) or "") for key in ("title", "snippet")).lower()
    topic_groups = {
        "личные границы": ("границ", "личное пространство"),
        "чувство вины": ("вин", "стыдно"),
        "быть удобной": ("удоб", "угожд", "не хочу обидеть"),
        "отношения": ("отношен", "партнёр", "партнер", "муж", "любимый"),
        "самооценка": ("самооцен", "ценность себя", "неуверен"),
        "страх перемен": ("страх перемен", "боюсь менять", "страшно уйти", "боюсь уйти"),
        "отказ": ("отказать", "сказать нет", "не могу отказать", "не умею отказывать"),
        "предательство и доверие": ("предатель", "измена", "довер", "обманул"),
    }
    matched_topics = [topic for topic, terms in topic_groups.items()
                      if any(term in text for term in terms)]
    topic_score = min(len(matched_topics) * 10, 40)

    comments = _safe_count(item, "comments")
    likes = _safe_count(item, "likes")
    activity_score = min(comments, 20) + min(likes // 10, 10)
    activity_data_available = any(item.get(key) not in (None, "") for key in ("comments", "likes"))
    activity_metrics = []
    if item.get("comments") not in (None, ""):
        activity_metrics.append(f"комментариев: {comments}")
    if item.get("likes") not in (None, ""):
        activity_metrics.append(f"лайков: {likes}")
    activity_label = ("есть публичные сигналы вовлечённости" if activity_score
                      else "активность не подтверждена доступными счётчиками")

    opportunity_signals = []
    if "?" in text:
        opportunity_signals.append(("есть вопросительная формулировка", 10))
    if any(term in text for term in ("я не могу", "мне трудно", "мне сложно", "боюсь", "не знаю как")):
        opportunity_signals.append(("описана личная трудность", 8))
    if any(term in text for term in ("но", "почему", "как перестать", "что делать", "как сказать")):
        opportunity_signals.append(("есть конфликт или запрос на решение", 7))
    opportunity_score = min(sum(weight for _, weight in opportunity_signals), 25)

    total = topic_score + activity_score + opportunity_score
    reasons = []
    reasons.append("темы: " + (", ".join(matched_topics) if matched_topics
                                else "прямое совпадение не найдено"))
    reasons.append("активность: " + (", ".join(activity_metrics) if activity_metrics
                                     else "счётчики недоступны"))
    reasons.append("потенциал: " + (", ".join(label for label, _ in opportunity_signals)
                                    if opportunity_signals else "явный повод не распознан"))
    item["topic_fit_score"] = topic_score
    item["discussion_activity_score"] = activity_score
    item["content_opportunity_score"] = opportunity_score
    item["relevance_score"] = total
    item["matched_topics"] = matched_topics
    item["relevance_reasons"] = "; ".join(reasons)
    item["activity_label"] = activity_label
    item["activity_data_available"] = activity_data_available
    item["freshness_age_days"] = age_days
    item["freshness_label"] = freshness_label
    base_triage = ("приоритетная ручная проверка" if total >= 55
                   else "стоит проверить" if total >= 30 else "низкий приоритет")
    if age_days is not None and age_days > 3:
        item["triage_label"] = "не рекомендовать для комментария — " + freshness_label
    else:
        item["triage_label"] = base_triage
    return item

def build_tasks(discoveries, existing_payload=None):
    existing = (existing_payload or {}).get("tasks", [])
    by_url = {task.get("post_url"): task for task in existing
              if isinstance(task, dict) and task.get("post_url")}
    tasks = []
    for item in discoveries:
        url = item["url"]
        prior = by_url.get(url)
        if prior:
            task = dict(prior)
            task.update({"source_title": item["title"], "source_date": item.get("source_date"),
                         "relevance_score": item.get("relevance_score", 0),
                         "topic_fit_score": item.get("topic_fit_score", 0),
                         "discussion_activity_score": item.get("discussion_activity_score", 0),
                         "content_opportunity_score": item.get("content_opportunity_score", 0),
                         "triage_label": item.get("triage_label", ""),
                         "freshness_age_days": item.get("freshness_age_days"),
                         "freshness_label": item.get("freshness_label", "дата не указана"),
                         "last_seen_at": datetime.now(timezone.utc).isoformat()})
        else:
            stable_id = __import__("hashlib").sha1(url.encode("utf-8")).hexdigest()[:12]
            task = {"task_id": f"lead-{stable_id}", "platform": item["platform"],
                    "post_url": url, "action": "prepare_comment", "comment": item["draft_comment"],
                    "pause_seconds": 300, "status": "pending_approval",
                    "source_title": item["title"], "source_date": item.get("source_date"),
                    "relevance_score": item.get("relevance_score", 0),
                    "topic_fit_score": item.get("topic_fit_score", 0),
                    "discussion_activity_score": item.get("discussion_activity_score", 0),
                    "content_opportunity_score": item.get("content_opportunity_score", 0),
                    "triage_label": item.get("triage_label", ""),
                    "freshness_age_days": item.get("freshness_age_days"),
                    "freshness_label": item.get("freshness_label", "дата не указана"),
                    "created_at": datetime.now(timezone.utc).isoformat()}
        tasks.append(task)
    seen_urls = {task.get("post_url") for task in tasks}
    tasks.extend(task for task in existing
                 if isinstance(task, dict) and task.get("post_url") not in seen_urls)
    return {"schema_version": 1, "generated_at": datetime.now(timezone.utc).isoformat(),
            "safety_note": "Drafts only. Every comment needs human review; no publishing occurs in research.",
            "tasks": tasks}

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
            if value not in (None, ""):
                metrics.append(f"<span>{label}: <b>{_safe_count(item, key)}</b></span>")
        metric_html = " ".join(metrics) or "<span>Метрики не предоставлены площадкой</span>"
        cards.append(f"""
        <article class="lead">
          <div class="top"><b>#{index} · {esc(item.get('platform'))}</b><span class="score">Релевантность: {int(item.get('relevance_score', 0))}/95</span></div>
          <h2>{esc(item.get('title'))}</h2>
          <p class="meta">{esc(item.get('source_date') or 'Дата публикации не указана')} · {esc(item.get('freshness_label'))} · {esc(item.get('activity_label'))}</p>
          <div class="metrics">{metric_html}</div>
          <p class="why"><b>Три критерия:</b> темы {int(item.get('topic_fit_score', 0))}/40 · активность {int(item.get('discussion_activity_score', 0)) if item.get('activity_data_available') else 'нет данных'}/30 · потенциал контента {int(item.get('content_opportunity_score', 0))}/25.</p>
          <p class="why"><b>Приоритет:</b> {esc(item.get('triage_label'))}. {esc(item.get('relevance_reasons'))}</p>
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
<div class="summary"><b>Как читать отчёт</b><p>Сортировка складывается из трёх критериев: совпадение с темами блога (до 40), доступные сигналы активности (до 30) и потенциал для содержательного комментария/темы контента (до 25). Это эвристика, а не прогноз охватов или конверсии. Лайки сами по себе не доказывают наличие обсуждения. Открой каждую публикацию, проверь свежесть, контекст и правила сообщества. Черновики не публикуются автоматически.</p></div>
{body}
<h2>Диагностика площадок</h2><table><thead><tr><th>Площадка</th><th>Запрос / источник</th><th>Результат</th></tr></thead><tbody>{diag_rows}</tbody></table>
<p class="small">Создано локальным агентом Ирины. Публикация, вступление в сообщества и личные сообщения автоматически не выполняются.</p>
</main></body></html>"""
    (OUT / f"review-{DAY}.html").write_text(page, encoding="utf-8")

async def main():
    print("Starting modular platform research...", flush=True)
    targets = read_targets()
    discoveries, diagnostics = [], []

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

    storage_state = load_storage_state()
    # Instagram public hashtag discovery via Graph API, when credentials are configured.
    if os.environ.get("IG_ACCESS_TOKEN", "").strip():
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
    elif not storage_state:
        diagnostics.append({"platform": "Instagram", "query": "configured hashtags",
                            "diagnostic": "Instagram: пропущено — нужны IG_ACCESS_TOKEN и IG_USER_ID или сохранённая сессия."})

    # Fallback when Graph API token is absent: use the saved Instagram browser
    # session (read-only: hashtag pages and public captions only).
    if storage_state and not os.environ.get("IG_ACCESS_TOKEN", "").strip():
        print("Instagram web session hashtag search...", flush=True)
        try:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True)
                context = await browser.new_context(
                    storage_state=storage_state,
                    viewport={"width": 1280, "height": 900},
                    locale="ru-RU",
                )
                page = await context.new_page()
                web_rows, web_notes = await search_instagram_web(page)
                await browser.close()
            discoveries.extend(web_rows)
            diagnostics.extend(
                {"platform": "Instagram", "query": "session hashtags", "diagnostic": note}
                for note in web_notes
            )
        except Exception as exc:
            diagnostics.append(
                {"platform": "Instagram", "query": "session hashtags",
                 "diagnostic": f"{type(exc).__name__}: {str(exc)[:240]}"}
            )

    _, max_note = search_max()
    diagnostics.append({"platform": "MAX", "query": "official Bot API capability check", "diagnostic": max_note})

    unique = {}
    for item in discoveries:
        unique.setdefault(item["url"], item)
    discoveries = [score_lead(item) for item in unique.values()]
    discoveries.sort(key=lambda item: item.get("relevance_score", 0), reverse=True)

    # Read both the local queue and the durable queue. Database state wins for
    # matching task IDs/URLs so approvals and completion statuses survive runs.
    local_payload = None
    if TASKS_FILE.exists():
        try:
            local_payload = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise RuntimeError(f"Existing tasks.json is unreadable; refusing destructive overwrite: {exc}")

    existing_payload = local_payload
    if task_store_configured():
        durable_payload = load_durable_tasks()  # Fail closed on DB errors; never silently fall back.
        merged = {}
        for task in (local_payload or {}).get("tasks", []):
            if isinstance(task, dict) and task.get("post_url"):
                merged[task["post_url"]] = task
        for task in durable_payload.get("tasks", []):
            if isinstance(task, dict) and task.get("post_url"):
                merged[task["post_url"]] = task
        existing_payload = {"schema_version": 1, "tasks": list(merged.values())}
        diagnostics.append({"platform": "Storage", "query": "Supabase",
                            "diagnostic": f"Подключено; загружено заданий из постоянной очереди: {len(durable_payload.get('tasks', []))}."})
    else:
        diagnostics.append({"platform": "Storage", "query": "Local JSON",
                            "diagnostic": "Supabase не настроен: используется локальный tasks.json. Для постоянной облачной очереди добавьте SUPABASE_URL и SUPABASE_SERVICE_ROLE_KEY в GitHub Secrets."})

    tasks_payload = build_tasks(discoveries, existing_payload)
    if task_store_configured():
        saved_count = save_durable_tasks(tasks_payload["tasks"])
        print(f"Supabase task store: upserted {saved_count} tasks.", flush=True)
    temp_tasks = TASKS_FILE.with_suffix(".json.tmp")
    temp_tasks.write_text(json.dumps(tasks_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp_tasks.replace(TASKS_FILE)
    fields = ["platform", "title", "url", "search_query", "snippet", "source_date",
              "likes", "comments", "views", "reposts", "topic_fit_score", "discussion_activity_score",
              "content_opportunity_score", "relevance_score", "matched_topics",
              "relevance_reasons", "activity_label", "activity_data_available", "freshness_age_days", "freshness_label", "triage_label", "draft_comment", "review_status"]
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
                  f"- {item['url']}", f"- Три оценки: темы {item['topic_fit_score']}/40; активность {item['discussion_activity_score']}/30; потенциал {item['content_opportunity_score']}/25.",
                  f"- Свежесть: {item['freshness_label']}. Приоритет: {item['triage_label']} (итого {item['relevance_score']}/95). {item['relevance_reasons']}",
                  f"- Context: {item['snippet'][:700]}",
                  f"- Draft (review/edit): {item['draft_comment']}", ""]
    if not discoveries:
        lines.append("No leads extracted. Check platform diagnostics for missing credentials or API limitations.")
    (OUT / f"report-{DAY}.md").write_text("\n".join(lines), encoding="utf-8")
    make_html_report(discoveries, diagnostics, len(tasks_payload["tasks"]))
    print(f"Finished. Found {len(discoveries)} leads.", flush=True)
    print(f"JSON tasks saved to: {TASKS_FILE}", flush=True)
    print(f"HTML review report: {OUT / f'review-{DAY}.html'}", flush=True)
    print(f"Reports saved in: {OUT}", flush=True)

if __name__ == "__main__":
    asyncio.run(main())
