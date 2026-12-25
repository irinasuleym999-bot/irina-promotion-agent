# Telegram approved-post publishing

The publisher is deliberately separate from `tasks.json`, which is used for
comment tasks. Posts live in `telegram_posts.json` and must have status
`approved` before they can be considered.

## Safety

- Default mode is dry-run; it never sends a Telegram message.
- Real sending requires the explicit `--publish` flag and
  `TELEGRAM_BOT_TOKEN`.
- One post per run by default; use `--limit N` to raise the cap.
- A durable journal records each attempt and Telegram message ID.
- A post already marked `sent`, `sending`, or `unknown` is not retried.
  An ambiguous network failure must be reconciled manually in the channel
  before any retry, because Telegram sendMessage has no idempotency key.
- This module is not wired into the scheduled workflow. No automatic
  publication is enabled by this change.

## Local checks

```bash
python -m unittest scripts.test_publish_telegram
python scripts/publish_telegram.py
```

Only after bot admin/posting permission is confirmed and the operator
explicitly approves a live test should a real send be attempted:

```bash
python scripts/publish_telegram.py --publish --limit 1
```


## Scheduled workflow integration

The daily workflow always runs a dry-run. It sends at most one `approved` post only when the repository Actions variable `TELEGRAM_AUTO_PUBLISH_ENABLED` is exactly `true`. A manual `workflow_dispatch` run can publish one approved post only when its `publish_telegram` input is explicitly checked. All runs share a global concurrency group. The journal is committed back to the repository after a live publishing run so duplicate protection survives ephemeral GitHub runners.

Before enabling the repository variable, add `@pravdairina_bot` as a channel administrator with only the **Post Messages** permission and confirm that it can publish. Keep `TELEGRAM_BOT_TOKEN` in Actions secrets; never put the token in files or logs. Queue items must be explicitly marked `approved` in `telegram_posts.json`.
