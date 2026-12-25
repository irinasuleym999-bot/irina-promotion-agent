"""Conservative recovery for concatenated or partially damaged tasks.json files.

Default mode is a read-only preview. Use --output to write a separate recovered
file. Replacing tasks.json requires --apply; if any source fragment or task is
skipped, --accept-loss is additionally required. A timestamped backup is made
before an atomic replacement.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "tasks.json"


def _next_root_object(raw: str, start: int) -> int | None:
    """Find a likely next top-level object, never an indented nested object."""
    pos = start
    while True:
        pos = raw.find("\n", pos)
        if pos < 0:
            return None
        pos += 1
        line_end = raw.find("\n", pos)
        if line_end < 0:
            line_end = len(raw)
        line = raw[pos:line_end]
        if line.startswith("{"):
            return pos
        pos = line_end


def parse_documents(raw: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Read sequential JSON documents; resync only at column-zero root objects."""
    decoder = json.JSONDecoder()
    documents: list[dict[str, Any]] = []
    warnings: list[str] = []
    pos = 0

    while pos < len(raw):
        while pos < len(raw) and raw[pos].isspace():
            pos += 1
        if pos >= len(raw):
            break
        try:
            value, end = decoder.raw_decode(raw, pos)
            if not isinstance(value, dict):
                warnings.append(f"Документ в позиции {pos} пропущен: корень не объект.")
            elif not isinstance(value.get("tasks", []), list):
                warnings.append(f"Документ в позиции {pos} пропущен: поле tasks не является списком.")
            else:
                documents.append(value)
            pos = end
        except json.JSONDecodeError as exc:
            warnings.append(
                f"Повреждённый фрагмент около позиции {pos} "
                f"(строка {exc.lineno}, столбец {exc.colno}): {exc.msg}"
            )
            next_pos = _next_root_object(raw, pos)
            if next_pos is None:
                break
            pos = next_pos

    return documents, warnings


def merge_documents(documents: list[dict[str, Any]]) -> tuple[dict[str, Any], list[str]]:
    merged: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": None,
        "safety_note": "Drafts only; every comment requires human approval.",
        "tasks": [],
    }
    warnings: list[str] = []
    seen: set[str] = set()

    for doc_index, doc in enumerate(documents, start=1):
        if doc.get("generated_at") is not None:
            merged["generated_at"] = doc["generated_at"]
        if isinstance(doc.get("safety_note"), str) and doc["safety_note"].strip():
            merged["safety_note"] = doc["safety_note"]

        for task_index, task in enumerate(doc.get("tasks", []), start=1):
            if not isinstance(task, dict):
                warnings.append(f"Документ {doc_index}, задача {task_index}: пропущена, это не объект.")
                continue

            task_id = task.get("task_id")
            post_url = task.get("post_url")
            if task_id is not None and not isinstance(task_id, str):
                warnings.append(f"Документ {doc_index}, задача {task_index}: некорректный task_id.")
                task_id = None
            if post_url is not None and not isinstance(post_url, str):
                warnings.append(f"Документ {doc_index}, задача {task_index}: некорректный post_url.")
                post_url = None

            # Prefer explicit stable identifiers; hash anonymous tasks to avoid
            # collapsing unrelated entries that merely lack identifiers.
            if task_id:
                key = "id:" + task_id
            elif post_url:
                key = "url:" + post_url
            else:
                canonical = json.dumps(task, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                key = "anon:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()

            if key in seen:
                warnings.append(f"Дубликат пропущен: {key[:100]}.")
                continue
            seen.add(key)
            merged["tasks"].append(task)

    return merged, warnings


def _write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def recover(source: Path, *, apply: bool = False, output: Path | None = None,
            accept_loss: bool = False, allow_empty: bool = False) -> dict[str, Any]:
    if not source.exists():
        raise FileNotFoundError(f"Файл не найден: {source}")

    raw = source.read_text(encoding="utf-8-sig")
    documents, parse_warnings = parse_documents(raw)
    if not documents:
        raise ValueError("Не найдено ни одного целого JSON-объекта с корректным массивом tasks. Исходник не изменён.")

    merged, merge_warnings = merge_documents(documents)
    warnings = parse_warnings + merge_warnings
    if not merged["tasks"] and not allow_empty:
        raise ValueError("После восстановления не осталось задач. Для пустой очереди требуется --allow-empty.")

    serialized = json.dumps(merged, ensure_ascii=False, indent=2) + "\n"
    # Verify the exact output before it can be written anywhere.
    verified = json.loads(serialized)
    if not isinstance(verified, dict) or not isinstance(verified.get("tasks"), list):
        raise ValueError("Внутренняя проверка результата не пройдена.")

    if output is not None:
        _write_atomic(output, serialized)
    elif apply:
        if warnings and not accept_loss:
            raise ValueError(
                f"Обнаружено предупреждений: {len(warnings)}. "
                "Сначала проверьте preview; для осознанного применения используйте --accept-loss."
            )
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = source.with_name(f"{source.name}.backup-{stamp}")
        if backup.exists():
            raise FileExistsError(f"Резервная копия уже существует: {backup}")
        shutil.copy2(source, backup)
        _write_atomic(source, serialized)
        return {
            "documents": len(documents), "tasks": len(merged["tasks"]),
            "warnings": warnings, "backup": str(backup), "written": str(source),
        }

    return {
        "documents": len(documents), "tasks": len(merged["tasks"]),
        "warnings": warnings, "written": str(output) if output else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Безопасное восстановление tasks.json")
    parser.add_argument("--source", type=Path, default=TARGET, help="Исходный JSON-файл")
    parser.add_argument("--output", type=Path, help="Записать результат в отдельный файл, не меняя исходник")
    parser.add_argument("--apply", action="store_true", help="Заменить исходник после проверок и резервного копирования")
    parser.add_argument("--accept-loss", action="store_true", help="Разрешить применение при наличии предупреждений")
    parser.add_argument("--allow-empty", action="store_true", help="Разрешить результат без задач")
    args = parser.parse_args()

    try:
        result = recover(args.source, apply=args.apply, output=args.output,
                         accept_loss=args.accept_loss, allow_empty=args.allow_empty)
    except (OSError, ValueError) as exc:
        print(f"ВОССТАНОВЛЕНИЕ НЕ ВЫПОЛНЕНО: {exc}")
        return 2

    print(f"Целых JSON-документов: {result['documents']}")
    print(f"Сохранено задач: {result['tasks']}")
    print(f"Предупреждений: {len(result['warnings'])}")
    for warning in result["warnings"]:
        print(f"- {warning}")
    if result.get("backup"):
        print(f"Резервная копия: {result['backup']}")
    if result.get("written"):
        print(f"Записан файл: {result['written']}")
    elif not args.apply:
        print("РЕЖИМ ПРОСМОТРА: исходный файл не изменён.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
