"""Verify the configured Supabase queue is reachable without changing data."""
from task_store import is_configured, load_tasks


def main():
    if not is_configured():
        raise SystemExit(
            "ERROR: SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY is missing. "
            "Configure both in GitHub Actions Secrets; cloud runs must not silently use local JSON."
        )
    payload = load_tasks()
    tasks = payload.get("tasks", [])
    print("Supabase connection: OK")
    print("Table: public.promotion_tasks")
    print(f"Rows readable: {len(tasks)}")
    print("Check is read-only; no tasks were created, changed, or published.")


if __name__ == "__main__":
    main()
