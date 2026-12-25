"""Cross-process safe access to the legacy tasks.json queue.

All queue readers/writers that mutate tasks must use mutate_queue or
locked_queue. Corrupt input is never auto-repaired or overwritten.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

class QueueCorruptionError(RuntimeError):
    pass

@contextmanager
def _file_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            if handle.read(1) == b"":
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()

def _default_payload():
    return {
        "schema_version": 1,
        "generated_at": None,
        "safety_note": "Drafts only; every comment requires human approval.",
        "tasks": [],
    }

def _read_unlocked(path: Path):
    if not path.exists():
        return _default_payload()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise QueueCorruptionError(
            f"{path} is unreadable; it was not changed. Make a backup and inspect it manually: {exc}"
        ) from exc
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("tasks"), list):
        raise QueueCorruptionError(
            f"{path} has an unsupported structure; it was not changed."
        )
    if any(not isinstance(task, dict) for task in data["tasks"]):
        raise QueueCorruptionError(f"{path} contains a non-object task; it was not changed.")
    return data

def _write_unlocked(path: Path, payload):
    if not isinstance(payload, dict) or payload.get("schema_version") != 1 or not isinstance(payload.get("tasks"), list):
        raise ValueError("Queue payload must contain schema_version=1 and a tasks list.")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        backup = path.with_suffix(path.suffix + ".bak")
        shutil.copy2(path, backup)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)

@contextmanager
def locked_queue(path):
    """Lock, load and expose the queue; writes are atomic on context exit."""
    path = Path(path)
    with _file_lock(path.with_suffix(path.suffix + ".lock")):
        payload = _read_unlocked(path)
        original = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        yield payload
        if json.dumps(payload, ensure_ascii=False, sort_keys=True) != original:
            _write_unlocked(path, payload)

def mutate_queue(path, mutator):
    """Apply a mutation to the latest queue snapshot under an exclusive lock."""
    with locked_queue(path) as payload:
        return mutator(payload)

def read_queue(path):
    path = Path(path)
    with _file_lock(path.with_suffix(path.suffix + ".lock")):
        return _read_unlocked(path)
