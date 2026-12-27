"""Build a read-only, normalized marketing_report.v1 from existing daily outputs."""
import csv
import json
import os
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
TASKS = ROOT / "tasks.json"
COUNTERS = ("likes", "comments", "views", "reposts")
UNAVAILABLE_METRICS = {
    "reach": "Проверяемый источник охватов не подключён.",
    "impressions": "Проверяемый источник показов не подключён.",
    "follower_growth": "Динамика подписчиков не поступает из подключённого источника.",
    "leads": "Подтверждённый источник заявок/лидов не подключён.",
    "sales": "Подтверждённый источник продаж не подключён.",
    "revenue": "Подтверждённый источник выручки не подключён.",
    "conversion_rate": "Нет согласованных данных о переходах и целевых действиях.",
}


def _read_csv(path):
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _read_json(path, default):
    if not path.exists():
        return default
    with path.open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def _metric(value, unit, source, period, available_count=None):
    result = {"value": value, "unit": unit, "source": source, "period": period}
    if available_count is not None:
        result["available_count"] = available_count
    return result


def build_report(reports_dir=REPORTS, tasks_path=TASKS, day=None,
                 generated_at=None, source_run_id=None):
    reports_dir = Path(reports_dir)
    tasks_path = Path(tasks_path)
    generated = generated_at or datetime.now(timezone.utc).isoformat()
    day = day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    discoveries_path = reports_dir / f"discoveries-{day}.csv"
    diagnostics_path = reports_dir / f"search-diagnostics-{day}.csv"
    audience_path = reports_dir / f"audience-insights-{day}.json"

    discoveries = _read_csv(discoveries_path)
    diagnostics = _read_csv(diagnostics_path)
    tasks_payload = _read_json(tasks_path, {"schema_version": 1, "tasks": []})
    audience = _read_json(audience_path, {})
    tasks = tasks_payload.get("tasks", []) if isinstance(tasks_payload, dict) else []
    if not isinstance(tasks, list):
        tasks = []

    platform_discoveries = Counter(row.get("platform") or "unknown" for row in discoveries)
    platform_tasks = Counter(task.get("platform") or "unknown"
                             for task in tasks if isinstance(task, dict))
    status_counts = Counter(task.get("status") or "unknown"
                            for task in tasks if isinstance(task, dict))
    prepared_statuses = {"pending_approval", "prepared"}
    prepared_count = sum(count for status, count in status_counts.items()
                         if status in prepared_statuses)

    metrics = {
        "public_post_discoveries": _metric(
            len(discoveries), "posts", discoveries_path.name, day),
        "audience_text_sources": _metric(
            audience.get("source_count") if audience else None,
            "texts", audience_path.name if audience else None, day),
        "prepared_tasks": _metric(
            prepared_count, "tasks", tasks_path.name, day),
    }
    for key in COUNTERS:
        values = []
        for row in discoveries:
            raw = row.get(key)
            if raw not in (None, ""):
                try:
                    values.append(max(0, int(float(raw))))
                except (TypeError, ValueError):
                    continue
        metrics[f"public_{key}"] = _metric(
            sum(values) if values else None, "count",
            discoveries_path.name, day, len(values))

    missing_data = [
        {"metric": name, "value": None, "reason": reason}
        for name, reason in UNAVAILABLE_METRICS.items()
    ]
    errors = []
    for row in diagnostics:
        detail = row.get("diagnostic", "")
        lowered = detail.lower()
        if any(marker in lowered for marker in ("ошибка", "error", "exception", "http 4", "http 5")):
            errors.append({"platform": row.get("platform"), "source": row.get("query"),
                           "detail": detail})

    platforms = {}
    for platform in sorted(set(platform_discoveries) | set(platform_tasks)):
        platforms[platform] = {
            "discovered_count": platform_discoveries.get(platform, 0),
            "prepared_task_count": platform_tasks.get(platform, 0),
        }

    sources = []
    for path in (discoveries_path, diagnostics_path, tasks_path, audience_path):
        if path.exists():
            sources.append({"name": path.name, "available": True})
    limitations = list(audience.get("limitations", [])) if isinstance(audience, dict) else []
    limitations.extend([
        "Число найденных публикаций отражает только доступную этой конфигурации выборку, а не весь рынок или охват.",
        "Публичные счётчики суммируются только по публикациям, где площадка вернула значение; это не метрики аккаунта Ирины.",
        "Подготовленные задания не означают одобрение, публикацию, подписку, заявку или продажу.",
    ])
    evidence_links = list(dict.fromkeys(
        row.get("url", "").strip() for row in discoveries if row.get("url", "").strip()
    ))[:100]

    return {
        "schema_version": "marketing_report.v1",
        "report_id": f"marketing-report-{day}",
        "generated_at": generated,
        "period": {"start": day, "end": day, "timezone": "UTC"},
        "source_run_id": source_run_id or os.environ.get("GITHUB_RUN_ID") or None,
        "sources": sources,
        "platforms": platforms,
        "discovered_count": len(discoveries),
        "selected_count": len(discoveries),
        "prepared_count": prepared_count,
        "task_status_counts": dict(status_counts),
        "metrics": metrics,
        "errors": errors,
        "missing_data": missing_data,
        "limitations": list(dict.fromkeys(limitations)),
        "evidence_links": evidence_links,
    }


def render_markdown(report):
    lines = [
        "# Единый маркетинговый отчёт Ирины",
        "",
        f"- Версия: {report['schema_version']}",
        f"- Сформирован: {report['generated_at']}",
        f"- Период: {report['period']['start']} — {report['period']['end']} (UTC)",
        f"- Run ID: {report['source_run_id'] or 'не указан'}",
        "",
        "## Сводка",
        f"- Найдено публикаций: {report['discovered_count']}",
        f"- Отобрано для рассмотрения: {report['selected_count']}",
        f"- Подготовлено заданий: {report['prepared_count']}",
        "",
        "## Метрики",
    ]
    for name, item in report["metrics"].items():
        value = item["value"] if item["value"] is not None else "нет данных"
        coverage = (f"; доступно значений: {item['available_count']}"
                    if "available_count" in item else "")
        lines.append(f"- {name}: {value} {item['unit']} (источник: {item['source']}; период: {item['period']}{coverage})")
    lines += ["", "## Данные, которых пока нет"]
    lines.extend(f"- {item['metric']}: {item['reason']}" for item in report["missing_data"])
    lines += ["", "## Ограничения"]
    lines.extend(f"- {item}" for item in report["limitations"])
    lines += ["", "## Диагностика"]
    lines.extend(f"- {item['platform']} / {item['source']}: {item['detail']}"
                 for item in report["errors"])
    if not report["errors"]:
        lines.append("- Ошибки по диагностическим сообщениям не классифицированы.")
    lines += ["", "## Источники"]
    lines.extend(f"- {item['name']}" for item in report["sources"])
    lines += ["", "## Ссылки на исходные публикации"]
    lines.extend(f"- {url}" for url in report["evidence_links"])
    if not report["evidence_links"]:
        lines.append("- Ссылки отсутствуют.")
    return "\n".join(lines) + "\n"


def main():
    REPORTS.mkdir(exist_ok=True)
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    report = build_report(day=day)
    json_path = REPORTS / f"marketing-report-{day}.json"
    md_path = REPORTS / f"marketing-report-{day}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    print(f"Marketing report created: {json_path} and {md_path}")


if __name__ == "__main__":
    main()
