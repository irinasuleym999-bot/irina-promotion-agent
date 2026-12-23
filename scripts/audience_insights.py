"""Build an evidence-based audience-insights report from already collected public material.

This module does not scrape, interact with accounts, publish, or modify tasks.json.
It analyses captions/snippets in the approval queue and the daily discoveries CSV.
"""
import csv
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "tasks.json"
REPORTS = ROOT / "reports"
TOPICS = {
    "личные границы": ("границ", "личное пространство", "нарушают границы"),
    "чувство вины": ("вина", "виноват", "стыдно", "чувство вины"),
    "быть удобной": ("удобн", "угожд", "всем нрав", "не хочу обидеть"),
    "отношения": ("отношен", "партнёр", "муж", "любимый"),
    "самооценка": ("самооцен", "ценность себя", "неуверен", "недостаточно хорош"),
    "страх перемен": ("страх перемен", "боюсь менять", "страшно уйти", "боюсь уйти"),
    "отказ и слово «нет»": ("сказать нет", "отказать", "не могу отказать", "не умею отказывать"),
    "предательство и доверие": ("предатель", "измена", "довер", "обманул"),
}
QUESTION_RE = re.compile(r"[^.!?\n]{8,180}\?")
WORD_RE = re.compile(r"[а-яё]{3,}", re.I)


def load_sources(tasks_path=TASKS, reports_dir=REPORTS):
    rows = []
    if tasks_path.exists():
        payload = json.loads(tasks_path.read_text(encoding="utf-8-sig"))
        for task in payload.get("tasks", []):
            text = " ".join(str(task.get(k) or "") for k in ("source_title", "snippet", "title"))
            if text.strip():
                rows.append({"platform": task.get("platform", "unknown"),
                             "url": task.get("post_url") or task.get("url", ""),
                             "text": text, "source": "approval_queue"})
    if reports_dir.exists():
        for path in sorted(reports_dir.glob("discoveries-*.csv")):
            with path.open(encoding="utf-8-sig", newline="") as stream:
                for item in csv.DictReader(stream):
                    text = " ".join(str(item.get(k) or "") for k in ("title", "snippet"))
                    if text.strip():
                        rows.append({"platform": item.get("platform", "unknown"),
                                     "url": item.get("url", ""),
                                     "text": text, "source": path.name})
    unique = {}
    for row in rows:
        key = row["url"] or (row["platform"], row["text"][:240])
        unique.setdefault(key, row)
    return list(unique.values())


def analyse(rows):
    topic_counts = Counter()
    platform_counts = Counter()
    questions = []
    for row in rows:
        text = row["text"].lower()
        platform_counts[row["platform"]] += 1
        for topic, terms in TOPICS.items():
            if any(term in text for term in terms):
                topic_counts[topic] += 1
        for match in QUESTION_RE.findall(row["text"]):
            q = " ".join(match.split()).strip(" -—")
            if len(q) >= 12:
                questions.append({"question": q, "platform": row["platform"], "url": row["url"]})
    words = Counter()
    stop = {"это", "как", "что", "для", "или", "при", "если", "когда", "только",
            "очень", "можно", "нужно", "чтобы", "быть", "была", "были", "есть",
            "мне", "меня", "себя", "тебя", "они", "она", "его", "так", "все",
            "всего", "уже", "нет", "даже", "свой", "свои", "человек", "люди"}
    for row in rows:
        words.update(w for w in WORD_RE.findall(row["text"].lower()) if w not in stop)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_count": len(rows),
        "platform_counts": dict(platform_counts),
        "topic_counts": dict(topic_counts.most_common()),
        "repeated_terms": [{"term": term, "count": count} for term, count in words.most_common(25)],
        "question_fragments": questions[:100],
        "limitations": [
            "Это анализ только уже собранных открытых текстов; он не означает, что изучены все пользователи или все комментарии.",
            "Вопросы включены только если вопросительная формулировка буквально присутствует в исходном тексте.",
            "Частота темы в выборке не равна охвату, спросу, просмотрам или конверсии.",
            "Локальные Playwright-материалы попадут в анализ после того, как локальная очередь tasks.json окажется в этой среде."
        ]
    }


def render_markdown(data):
    lines = ["# Исследование аудитории — «Правда Ирина»", "",
             f"Сформировано: {data['generated_at']}", "",
             f"**Уникальных текстовых источников: {data['source_count']}**", "",
             "## Источники по площадкам", ""]
    lines.extend(f"- {platform}: {count}" for platform, count in sorted(data["platform_counts"].items()))
    lines += ["", "## Темы в собранной выборке", ""]
    if data["topic_counts"]:
        lines.extend(f"- {topic}: {count} публикаций" for topic, count in data["topic_counts"].items())
    else:
        lines.append("- Совпадений по словарю тем не найдено.")
    lines += ["", "## Вопросительные формулировки из исходных текстов", ""]
    if data["question_fragments"]:
        for item in data["question_fragments"]:
            lines.append(f"- {item['question']} ({item['platform']}) — {item['url']}")
    else:
        lines.append("- Явных вопросов в доступных текстах не обнаружено.")
    lines += ["", "## Повторяющиеся слова", ""]
    lines.extend(f"- {item['term']}: {item['count']}" for item in data["repeated_terms"])
    lines += ["", "## Ограничения интерпретации", ""]
    lines.extend(f"- {item}" for item in data["limitations"])
    lines += ["", "## Что это даёт редакционному плану", "",
              "Используйте часто встречающиеся темы как гипотезы для следующих Reels и каруселей. "
              "Перед выводом о спросе отдельно проверяйте охваты, комментарии и динамику подписок в аналитике аккаунта. "
              "Вопросительные формулировки можно превратить в темы постов, сохраняя исходный контекст."]
    return "\n".join(lines) + "\n"


def main():
    REPORTS.mkdir(exist_ok=True)
    data = analyse(load_sources())
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    (REPORTS / f"audience-insights-{day}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (REPORTS / f"audience-insights-{day}.md").write_text(render_markdown(data), encoding="utf-8")
    print(f"Анализ завершён: источников {data['source_count']}.")
    print(f"Отчёт: reports/audience-insights-{day}.md")


if __name__ == "__main__":
    main()
