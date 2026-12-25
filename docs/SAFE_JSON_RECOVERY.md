# Safe JSON recovery

Run from the repository root:

```cmd
python scripts\repair_tasks.py
```

The default is a read-only preview. It never changes `tasks.json`.

To write a separate candidate file:

```cmd
python scripts\repair_tasks.py --output tasks.recovered.json
python -m json.tool tasks.recovered.json
```

Only after reviewing the candidate, replace the original:

```cmd
python scripts\repair_tasks.py --apply
```

If the preview reports skipped damaged fragments or invalid tasks, the tool refuses replacement unless the operator explicitly adds `--accept-loss`. Use `--allow-empty` only when an empty queue is intended.

Before replacement, the tool creates a timestamped backup beside the source and writes through a temporary file followed by an atomic replace. Recovery is conservative: it parses concatenated JSON documents and resynchronizes only at a new root object beginning at column zero. It does not attempt to guess or reconstruct missing characters inside a broken JSON object.

The merge preserves task objects as-is, deduplicates by `task_id`, then `post_url`, and uses a canonical content hash only for tasks without either identifier. Review warnings and task counts before applying. This is a local recovery utility; it does not sync Notion or publish anything.
