"""Read-only Senler subscription event monitor.

Only calls subscribers/statSubscribe. It never writes to Senler and never sends messages.
"""
import json
import os
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

API_URL = "https://senler.ru/api/subscribers/statSubscribe"
ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "reports"


def _date_window():
    tz_name = os.environ.get("SENLER_MONITOR_TIMEZONE", "Europe/Moscow")
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")
    now = datetime.now(tz)
    start = now - timedelta(hours=24)
    return start.strftime("%d.%m.%Y %H:%M:%S"), now.strftime("%d.%m.%Y %H:%M:%S"), now


def fetch_subscription_events():
    token = os.environ.get("SENLER_ACCESS_TOKEN", "").strip()
    group_id = os.environ.get("SENLER_GROUP_ID", "1149528").strip()
    if not token:
        return {"ok": False, "message": "Senler monitor skipped: SENLER_ACCESS_TOKEN is not configured.", "items": []}
    if not group_id.isdigit():
        return {"ok": False, "message": "Invalid SENLER_GROUP_ID.", "items": []}

    date_from, date_to, now = _date_window()
    raw_items = []
    offset = 0
    try:
        # Senler documents a maximum page size of 1000 for statSubscribe.
        # Bound pagination to avoid runaway requests if the API behaves unexpectedly.
        for _page in range(10):
            params = {
                "group_id": group_id,
                "access_token": token,
                "v": 2,
                "date_from": date_from,
                "date_to": date_to,
                "count": 1000,
                "offset": offset,
            }
            request = urllib.request.Request(
                API_URL,
                data=urllib.parse.urlencode(params).encode("utf-8"),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=25) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if payload.get("success") is not True:
                code = payload.get("error_code", payload.get("code", "unknown"))
                return {"ok": False, "message": f"Senler subscription monitor API rejected request, code {code}.", "items": []}
            page_items = payload.get("items") or []
            raw_items.extend(page_items)
            if len(page_items) < 1000:
                break
            offset += len(page_items)
        else:
            return {"ok": False, "message": "Senler subscription monitor stopped at the 10-page safety limit; report may be incomplete.", "items": []}
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
            code = body.get("error_code", body.get("code", "HTTP"))
        except Exception:
            code = "HTTP"
        return {"ok": False, "message": f"Senler subscription monitor HTTP {exc.code}, code {code}.", "items": []}
    except (urllib.error.URLError, TimeoutError) as exc:
        return {"ok": False, "message": f"Senler subscription monitor connection error: {type(exc).__name__}.", "items": []}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {"ok": False, "message": "Senler subscription monitor received invalid JSON.", "items": []}

    events = []
    for item in raw_items:
        # Keep only fields needed for an operator's activity report.
        events.append({
            "date": item.get("date"),
            "action": "subscription" if str(item.get("action")) == "1" else
                      "unsubscription" if str(item.get("action")) == "2" else "other",
            "vk_user_id": item.get("vk_user_id"),
            "first_name": item.get("first_name"),
            "last_name": item.get("last_name"),
            "subscription_id": item.get("subscription_id"),
            "source": item.get("source"),
            "utm_source": item.get("utm_source"),
            "utm_campaign": item.get("utm_campaign"),
        })
    return {
        "ok": True,
        "message": f"Read-only Senler events loaded for the last 24 hours ({date_from} — {date_to}).",
        "items": events,
        "checked_at": now.isoformat(),
    }


def write_report(result):
    REPORT_DIR.mkdir(exist_ok=True)
    path = REPORT_DIR / "senler-subscription-events.json"
    # This report is an ephemeral run artifact, not written back to Senler.
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


if __name__ == "__main__":
    result = fetch_subscription_events()
    path = write_report(result)
    print(result["message"], flush=True)
    if result["ok"]:
        subscriptions = sum(1 for x in result["items"] if x["action"] == "subscription")
        unsubscriptions = sum(1 for x in result["items"] if x["action"] == "unsubscription")
        print(f"New subscriptions/events: {subscriptions}; unsubscriptions: {unsubscriptions}.", flush=True)
    print(f"Report: {path}", flush=True)
    if not result["ok"]:
        raise SystemExit(1)
