"""Platform adapters. This foundation intentionally supports dry-run only."""
from __future__ import annotations

from typing import Any

import httpx

from errors import PermanentTaskError


class PlatformAdapter:
    platform = "unknown"

    async def check_authorization(self) -> dict[str, Any]:
        return {"authorized": False, "status": "not_implemented"}

    async def dry_run(self, task: dict[str, Any]) -> dict[str, Any]:
        payload = task.get("payload") if isinstance(task.get("payload"), dict) else {}
        draft = payload.get("draft_text") or payload.get("comment") or ""
        return {
            "platform": self.platform,
            "mode": "dry_run",
            "draft_text": str(draft),
            "publish_attempted": False,
            "note": "The task was inspected only. No external action was performed.",
        }

    async def publish(self, task: dict[str, Any]) -> dict[str, Any]:
        raise PermanentTaskError(
            "Real publishing is disabled in this foundation. Dry-run only."
        )


class VKPlatform(PlatformAdapter):
    platform = "VK"

    def __init__(self, settings):
        self.settings = settings

    async def check_authorization(self) -> dict[str, Any]:
        token = self.settings.vk_access_token
        group_id = self.settings.vk_group_id
        if not token:
            return {"authorized": False, "status": "missing_token"}
        if not group_id:
            return {"authorized": False, "status": "missing_group_id"}
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(
                    "https://api.vk.com/method/groups.getById",
                    data={
                        "access_token": token,
                        "group_id": group_id,
                        "v": self.settings.vk_api_version,
                    },
                )
            body = response.json()
            if "error" in body:
                err = body["error"]
                return {
                    "authorized": False,
                    "status": "api_error",
                    "error_code": err.get("error_code"),
                    "error": str(err.get("error_msg", "VK API error"))[:200],
                }
            return {
                "authorized": True,
                "status": "token_accepted_for_group_read",
                "publishing_permission_verified": False,
            }
        except (httpx.HTTPError, ValueError):
            return {"authorized": False, "status": "network_or_response_error"}


class InstagramPlatform(PlatformAdapter):
    platform = "Instagram"

    def __init__(self, settings):
        self.settings = settings

    async def check_authorization(self) -> dict[str, Any]:
        token = self.settings.ig_access_token
        user_id = self.settings.ig_user_id
        version = self.settings.ig_graph_version
        if not token or not user_id:
            return {"authorized": False, "status": "missing_token_or_user_id"}
        if not version:
            return {"authorized": False, "status": "missing_graph_version"}
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.get(
                    f"https://graph.facebook.com/{version}/{user_id}",
                    params={"fields": "id,username"},
                    headers={"Authorization": f"Bearer {token}"},
                )
            body = response.json()
            if response.is_error or "error" in body:
                return {"authorized": False, "status": "api_rejected_credentials"}
            return {
                "authorized": True,
                "status": "token_accepted_for_account_read",
                "account_id": str(body.get("id", "")),
                "publishing_permission_verified": False,
            }
        except (httpx.HTTPError, ValueError):
            return {"authorized": False, "status": "network_or_response_error"}


class TelegramPlatform(PlatformAdapter):
    platform = "Telegram"

    def __init__(self, settings):
        self.settings = settings

    async def check_authorization(self) -> dict[str, Any]:
        token = self.settings.telegram_bot_token
        if not token:
            return {"authorized": False, "status": "missing_bot_token"}
        try:
            # Telegram requires the bot token in the URL path. Never log this URL.
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.get(
                    f"https://api.telegram.org/bot{token}/getMe"
                )
            body = response.json()
            if response.is_error or not body.get("ok"):
                return {"authorized": False, "status": "telegram_rejected_token"}
            return {
                "authorized": True,
                "status": "bot_token_accepted",
                "bot_username": body.get("result", {}).get("username"),
                "publishing_permission_verified": False,
            }
        except (httpx.HTTPError, ValueError):
            return {"authorized": False, "status": "network_or_response_error"}


class SenlerPlatform(PlatformAdapter):
    platform = "Senler"

    def __init__(self, settings):
        self.settings = settings

    async def check_authorization(self) -> dict[str, Any]:
        token = self.settings.senler_access_token
        group_id = self.settings.senler_group_id
        if not token or not group_id:
            return {"authorized": False, "status": "missing_token_or_group_id"}
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(
                    "https://senler.ru/api/groups/get",
                    data={"access_token": token, "group_id": group_id, "v": "2"},
                )
            body = response.json()
            if response.is_error or body.get("error"):
                return {"authorized": False, "status": "senler_rejected_credentials"}
            return {
                "authorized": True,
                "status": "group_lookup_succeeded",
                "publishing_permission_verified": False,
            }
        except (httpx.HTTPError, ValueError):
            return {"authorized": False, "status": "network_or_response_error"}


class PlatformRegistry:
    def __init__(self, settings):
        self.adapters = {
            "VK": VKPlatform(settings),
            "Instagram": InstagramPlatform(settings),
            "Telegram": TelegramPlatform(settings),
            "Senler": SenlerPlatform(settings),
        }

    def get(self, platform: str) -> PlatformAdapter:
        adapter = self.adapters.get(platform)
        if adapter is None:
            raise PermanentTaskError(f"Unsupported platform: {platform}")
        return adapter
