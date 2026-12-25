"""Analyse Metricool Instagram content exports without inventing missing metrics.

Drop a CSV export in reports/metricool-content.csv. Column names may be English
or Russian; unknown/missing metrics remain unavailable rather than becoming zero.
"""
import csv
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
INPUT = REPORTS / "metricool-content.csv"

ALIASES = {
    "title": ("post", "title", "text", "caption", "публикация", "название", "текст"),
    "date": ("date", "published", "publication date", "дата", "дата публикации"),
    "format": ("type", "format", "content type", "тип", "формат"),
    "reach": ("reach", "accounts reached", "охват", "аккаунты охвачены"),
    "views": ("views", "plays", "video views", "просмотры", "воспроизведения"),
    "likes": ("likes", "лайки", "отметки нравится"),
    "comments": ("comments", "комментарии"),
    "saves": ("saves", "saved", "сохранения"),
    "shares": ("shares", "репосты", "поделились"),
    "interactions": ("interactions", "engagements", "взаимодействия", "вовлечения"),
    "profile_visits": ("profile visits", "profile activity", "посещения профиля"),
    "follows": ("follows", "follows from post", "подписки", "подписки с публикации"),
    "watch_time": ("watch time", "average watch time", "время просмотра"),
}

def _key(value):
    return " ".join(str(value or "").strip().lower().replace("_", " ").split())

def _number(value):
    if value is None or str(value).strip() == "":
        return None
    raw = str(value).strip().replace("\u00a0", "").replace(" ", "").replace("%", "").replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return None

def _pick(row, aliases):
    normalized = {_key(k): v for k, v in row.items()}
    for alias in aliases:
        if _key(alias) in normalized:
            return normalized[_key(alias)]
    return None

def normalize_row(row):
    item = {}
    for field, aliases in ALIASES.items():
        raw = _pick(row, aliases)
        item[field] = raw.strip() if isinstance(raw, str) else raw
    for field in ("reach", "views", "likes", "comments", "saves", "shares",
                  "interactions", "profile_visits", "follows"):
        item[field] = _number(item[field])
    item["format"] = (str(item["format"] or "не указан").strip().lower())
    return item

def _rate(numerator, denominator):
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return round(100 * numerator / denominator, 2)

def analyse(rows):
    items = [normalize_row(row) for row in rows]
    for item in items:
        interaction = item["interactions"]
        if interaction is None:
            components = [item[k] for k in ("likes", "comments", "saves", "shares")]
            item["interactions"] = sum(v for v in components if v is not None) if any(v is not None for v in components) else None
        item["engagement_rate_reach_pct"] = _rate(item["interactions"], item["reach"])
        item["save_rate_reach_pct"] = _rate(item["saves"], item["reach"])
        item["share_rate_reach_pct"] = _rate(item["shares"], item["reach"])
        item["follow_rate_reach_pct"] = _rate(item["follows"], item["reach"])
        item["profile_visit_rate_reach_pct"] = _rate(item["profile_visits"], item["reach"])

    by_format = {}
    formats = sorted({item["format"] for item in items})
    for fmt in formats:
        group = [x for x in items if x["format"] == fmt]
        metrics = {}
        for key in ("reach", "views", "interactions", "saves", "shares", "profile_visits", "follows",
                    "engagement_rate_reach_pct", "save_rate_reach_pct", "share_rate_reach_pct"):
            vals = [x[key] for x in group if x.get(key) is not None]
            metrics[key] = round(statistics.median(vals), 2) if vals else None
        by_format[fmt] = {"content_count": len(group), "median_metrics": metrics}

    ranked = sorted(
        [x for x in items if x["engagement_rate_reach_pct"] is not None],
        key=lambda x: (x["engagement_rate_reach_pct"], x["save_rate_reach_pct"] or 0,
                       x["share_rate_reach_pct"] or 0), reverse=True
    )
    limitations = []
    if not items:
        limitations.append("В CSV нет строк с публикациями.")
    if not any(x["reach"] is not None for x in items):
        limitations.append("Нет данных об охвате: показатели вовлечённости на охват не рассчитаны.")
    if not any(x["saves"] is not None for x in items):
        limitations.append("Нет данных о сохранениях; это неизвестно, а не ноль.")
    if not any(x["follows"] is not None for x in items):
        limitations.append("Нет данных о подписках с публикаций; конверсию в подписку оценить нельзя.")
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_file": INPUT.name,
        "content_count": len(items),
        "by_format": by_format,
        "top_content_by_engagement_rate": ranked[:10],
        "items": items,
        "limitations": limitations,
        "method": "Сравнение внутри выгруженной выборки; медианы по форматам. Это не причинная оценка и не прогноз будущих охватов."
    }

def render(data):
    lines = ["# Instagram: аналитика контента из Metricool", "",
             f"Обработано публикаций: {data['content_count']}", "",
             "## Сравнение форматов (медианы)", ""]
    for fmt, summary in data["by_format"].items():
        m = summary["median_metrics"]
        lines += [f"### {fmt} — {summary['content_count']} публикаций",
                  f"- Медианный охват: {m['reach'] if m['reach'] is not None else 'нет данных'}",
                  f"- Медианные просмотры: {m['views'] if m['views'] is not None else 'нет данных'}",
                  f"- Вовлечённость на охват: {m['engagement_rate_reach_pct']}%" if m['engagement_rate_reach_pct'] is not None else "- Вовлечённость на охват: нет данных",
                  f"- Сохранения: {m['saves'] if m['saves'] is not None else 'нет данных'}",
                  f"- Репосты: {m['shares'] if m['shares'] is not None else 'нет данных'}", ""]
    lines += ["## Лучшие публикации по вовлечённости на охват", ""]
    for i, item in enumerate(data["top_content_by_engagement_rate"], 1):
        lines.append(f"{i}. {item['title'] or 'Без названия'} — {item['format']}, {item['engagement_rate_reach_pct']}% охвата; сохранения: {item['saves'] if item['saves'] is not None else 'нет данных'}; репосты: {item['shares'] if item['shares'] is not None else 'нет данных'}.")
    lines += ["", "## Ограничения", ""]
    lines.extend("- " + x for x in data["limitations"])
    lines += ["", data["method"], ""]
    return "\n".join(lines)

def main():
    REPORTS.mkdir(exist_ok=True)
    if not INPUT.exists():
        print(f"Metricool CSV не найден: {INPUT.relative_to(ROOT)}. Анализ пропущен, нулевые метрики не создаются.")
        return
    with INPUT.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    data = analyse(rows)
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    (REPORTS / f"instagram-performance-{day}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (REPORTS / f"instagram-performance-{day}.md").write_text(render(data), encoding="utf-8")
    print(f"Metricool content analytics: {data['content_count']} publications analysed.")

if __name__ == "__main__":
    main()
