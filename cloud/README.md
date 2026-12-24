# Cloud control plane — foundation

This directory is an additive cloud backend scaffold. It does not replace tasks.json, reports/, existing scripts, or GitHub Actions.

## Decisions

- PostgreSQL is the durable source of truth. Redis is intentionally not required for the first API slice; add it only for a real background-job/pub-sub requirement.
- Platform credentials, browser cookies, passwords, and Playwright profiles are forbidden in cloud database models and API payloads.
- Dashboard and local-agent API credentials are separate from VK/Instagram/Telegram/Senler/MAX credentials.
- Approval is an owner-only transition from pending_approval to approved. The local agent can claim only approved tasks.
- Every task has a UUID, unique idempotency key, version, and audit events. Row locks and version checks reject conflicting updates.
- Existing local tasks.json is not imported automatically. Migration must be a separate, backed-up, dry-run-first operation with counts and IDs reconciled before apply.

## Local development

1. Create a Python virtual environment inside cloud/.
2. Install cloud/requirements.txt.
3. Copy .env.example to .env and set a PostgreSQL URL plus two different random API tokens.
4. Run: uvicorn app:app --reload --port 8000

The initial schema creation is for development only. Before production, replace create_all with Alembic migrations, configure HTTPS, secure authentication/session handling, backups, monitoring, rate limits, and a one-time WebSocket ticket instead of a long-lived token in the query string.

## API slice

- GET /health
- GET /api/tasks
- POST /api/tasks
- POST /api/tasks/{id}/approve
- POST /api/tasks/{id}/reject
- POST /api/agents/heartbeat
- POST /api/agents/claim
- POST /api/tasks/{id}/report
- POST /api/agents/recover-stale
- WS /ws/events (currently connection handshake only; event fan-out is not yet implemented)

No endpoint publishes to a social platform. The cloud API records approval and assigns work; actual publishing remains an explicit, separately tested local adapter action.
