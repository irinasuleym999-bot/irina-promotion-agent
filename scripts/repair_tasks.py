"""Safely repair a tasks.json containing concatenated JSON documents.

Creates a timestamped backup before writing. Merges task arrays from every
complete JSON object found in the file, deduplicating by task_id or post_url.
"""
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "tasks.json"


def main():
    if not TARGET.exists():
        raise SystemExit("tasks.json не найден.")
    raw = TARGET.read_text(encoding="utf-8-sig")
    decoder = json.JSONDecoder()
    objects = []
    pos = 0
    errors = []

    while pos < len(raw):
        while pos < len(raw) and raw[pos].isspace():
            pos += 1
        if pos >= len(raw):
            break
        try:
            obj, end = decoder.raw_decode(raw, pos)
            if isinstance(obj, dict):
                objects.append(obj)
            else:
                errors.append(f"Пропущен JSON-фрагмент не-объект на позиции {pos}.")
            pos = end
        except json.JSONDecodeError as exc:
            errors.append(f"Не удалось прочитать фрагмент с позиции {pos}: {exc}")
            next_pos = raw.find("{", pos + 1)
            if next_pos < 0:
                break
            pos = next_pos

    if not objects:
        raise SystemExit("Не удалось восстановить ни одного JSON-объекта. Исходный файл не изменён.")

    merged = {
        "schema_version": 1,
        "generated_at": None,
        "safety_note": "Drafts only; every comment requires human approval.",
        "tasks": [],
    }
    seen = set()
    for obj in objects:
        if obj.get("generated_at"):
            merged["generated_at"] = obj["generated_at"]
        if obj.get("safety_note"):
            merged["safety_note"] = obj["safety_note"]
        for task in obj.get("tasks", []):
            if not isinstance(task, dict):
                continue
            key = task.get("task_id") or task.get("post_url")
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            merged["tasks"].append(task)

    backup = TARGET.with_name(f"tasks.json.backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
    backup.write_text(raw, encoding="utf-8")
    TARGET.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"Резервная копия: {backup}")
    print(f"Восстановлено заданий: {len(merged['tasks'])}")
    print(f"Прочитано JSON-объектов: {len(objects)}")
    if errors:
        print("Предупреждения:")
        for error in errors:
            print(f"- {error}")
    print("tasks.json восстановлен.")


if __name__ == "__main__":
    main()
