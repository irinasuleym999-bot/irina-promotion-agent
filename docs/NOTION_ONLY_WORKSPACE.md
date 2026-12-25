# Notion-only workspace — first safe integration

Status: implementation branch; not merged or deployed.

## Decision

Use the existing Notion data source **Задачи на неделю** as the shared task board and task record store for the first stage. Do not provision Supabase, Railway, PostgreSQL, or another paid database for this stage.

- Notion is the shared workspace and task store.
- One local Windows agent is the only executor.
- GitHub stores source code and tests.
- Local browser profiles and platform credentials stay on the workstation or in existing GitHub Actions secrets; never write them to Notion.
- Every new task starts as `pending_approval`; this adapter does not publish or send messages.

## Existing Notion schema

Data source: `collection://b3ba177f-4bc9-4079-bde0-5044363ce1d4`

Database page: https://app.notion.com/p/24d06006e146484285aa77a4be0ea335

The adapter uses the existing properties: `Task`, `Platform`, `Execution Status`, `Approval Status`, `Source URL`, `Draft Text`, `Idempotency Key`, `Agent ID`, `Publication Result`, `Published URL`, and `Published At`. It does not write the read-only `Task ID` property or alter existing weekly planning properties.

## Local configuration (Windows CMD)

Set the Notion integration secret only in the current CMD session. Do not paste it into ChatGPT, commit it, or put it in a file.

```cmd
set NOTION_API_KEY=YOUR_NOTION_INTERNAL_INTEGRATION_SECRET
set NOTION_DATA_SOURCE_ID=b3ba177f-4bc9-4079-bde0-5044363ce1d4
```

The integration must be explicitly shared with the Notion database. The token must have read and update content capabilities.

## Commands

From `C:\\IrinaAgent\\irina-promotion-agent`:

```cmd
python -m unittest discover -s scripts -p "test_*.py"
python scripts\\notion_workspace.py list
python scripts\\notion_workspace.py sync
python scripts\\notion_workspace.py sync --apply
```

- `list` reads up to 50 tasks from Notion.
- `sync` is preview-only by default: it counts missing records and does not create pages.
- `sync --apply` adds tasks from the existing local `tasks.json` that do not already have a matching Idempotency Key.
- Even if a local task is marked approved, the Notion record is always created as `pending_approval` / `Pending`; review and approval must happen again in Notion.
- The source `tasks.json` is read-only for this command and is not deleted, rewritten, or migrated.
- The local lock prevents overlapping sync processes on this one workstation.

## Safety and known limitations

- The Notion Idempotency Key property is ordinary text, not a unique constraint. The adapter checks for an existing key before creating a page, but Notion cannot make this check-and-create atomic. Concurrent workers or a sync from multiple devices can still race. Keep one executor and one sync process.
- Notion API pagination/rate limits apply. The first adapter version deliberately handles one query page and does not promise instant event delivery.
- A local file lock only coordinates processes on this computer; it is not a distributed lock across devices.
- The adapter does not change task statuses automatically based on an unverified external event and has no publishing method.
- This is a staged bridge, not yet a full replacement of every script that reads/writes `tasks.json`. Daily research continues to use the existing queue until a later tested migration step.
- Existing Notion rows and the synthetic API smoke-test row are not modified or deleted.

## Acceptance checks

1. Python unit tests pass.
2. Notion read-only `list` returns the existing database rows.
3. A dry-run / controlled sync creates only missing pending-approval records.
4. Repeating sync does not create duplicates in sequential single-worker use.
5. Existing `tasks.json` bytes remain unchanged.
6. No publication or messaging occurs.

Do not merge this branch or enable automated publishing until the owner reviews the diff and local Windows test results.
