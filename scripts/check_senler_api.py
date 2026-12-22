"""Read-only Senler API connection check for the configured channel."""
import json
import os
import urllib.parse
import urllib.request
import urllib.error


API_URL = "https://senler.ru/api/groups/get"


def check_senler():
    token = os.environ.get("SENLER_ACCESS_TOKEN", "").strip()
    group_id = os.environ.get("SENLER_GROUP_ID", "1149528").strip()
    if not token:
        return "Senler: пропущено — не задан SENLER_ACCESS_TOKEN."

    if not group_id.isdigit():
        return "Senler: ошибка конфигурации — SENLER_GROUP_ID должен быть числом."

    payload = urllib.parse.urlencode({
        "group_id": group_id,
        "access_token": token,
        "v": 2,
    }).encode("utf-8")
    request = urllib.request.Request(
        API_URL,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Do not print request details or credentials.
        try:
            body = json.loads(exc.read().decode("utf-8"))
            code = body.get("error_code", body.get("code", "HTTP"))
        except Exception:
            code = "HTTP"
        return f"Senler API: HTTP {exc.code}, код ошибки {code}."
    except (urllib.error.URLError, TimeoutError) as exc:
        return f"Senler API: ошибка соединения ({type(exc).__name__})."
    except (json.JSONDecodeError, UnicodeDecodeError):
        return "Senler API: получен некорректный JSON-ответ."

    if result.get("success") is not True:
        error_code = result.get("error_code", result.get("code", "unknown"))
        return f"Senler API: запрос отклонён, код ошибки {error_code}."

    item = result.get("item") or {}
    returned_id = str(item.get("group_id", ""))
    if returned_id and returned_id != group_id:
        return "Senler API: ответ относится к другому каналу; проверка остановлена."

    channel_name = str(item.get("name") or "название не возвращено")
    channel_type = str(item.get("type_name") or "тип не возвращён")
    return f"Senler API: подключение подтверждено; канал {group_id}, {channel_name}, тип {channel_type}."


if __name__ == "__main__":
    print(check_senler(), flush=True)
