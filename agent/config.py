"""Configuration for the local-only FastAPI bridge and worker."""
from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

# Load the agent-specific file first, then fall back to the project's existing root .env.
# Existing process environment variables take precedence; no secrets are printed.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(Path(__file__).with_name(".env"), override=False)
load_dotenv(PROJECT_ROOT / ".env", override=False)


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host.lower() == "localhost"


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    agent_id: str
    api_base_url: str
    api_key: str
    autostart: bool
    dry_run: bool
    poll_seconds: int
    heartbeat_seconds: int
    lease_seconds: int
    supabase_url: str
    supabase_service_role_key: str
    vk_access_token: str
    vk_group_id: str
    vk_api_version: str
    ig_access_token: str
    ig_user_id: str
    ig_graph_version: str
    telegram_bot_token: str
    telegram_chat_id: str
    senler_access_token: str
    senler_group_id: str

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_service_role_key)

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            host=os.getenv("AGENT_HOST", "127.0.0.1").strip(),
            port=_int("AGENT_PORT", 8000),
            agent_id=os.getenv("AGENT_ID", "irina-local").strip() or "irina-local",
            api_base_url=os.getenv("AGENT_API_BASE_URL", "http://127.0.0.1:8000").rstrip("/"),
            api_key=os.getenv("AGENT_API_KEY", "").strip(),
            autostart=_bool("AGENT_AUTOSTART", True),
            dry_run=_bool("AGENT_DRY_RUN", True),
            poll_seconds=_int("AGENT_POLL_SECONDS", 5),
            heartbeat_seconds=_int("AGENT_HEARTBEAT_SECONDS", 30),
            lease_seconds=_int("AGENT_LEASE_SECONDS", 180),
            supabase_url=os.getenv("SUPABASE_URL", "").strip().rstrip("/"),
            supabase_service_role_key=os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip(),
            vk_access_token=os.getenv("VK_ACCESS_TOKEN", "").strip(),
            vk_group_id=os.getenv("VK_GROUP_ID", "").strip(),
            vk_api_version=os.getenv("VK_API_VERSION", "5.199").strip(),
            ig_access_token=os.getenv("IG_ACCESS_TOKEN", "").strip(),
            ig_user_id=os.getenv("IG_USER_ID", "").strip(),
            ig_graph_version=os.getenv("IG_GRAPH_VERSION", "").strip(),
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
            senler_access_token=os.getenv("SENLER_ACCESS_TOKEN", "").strip(),
            senler_group_id=os.getenv("SENLER_GROUP_ID", "").strip(),
        )

    def validate_local_server(self) -> None:
        if not _is_loopback(self.host):
            raise ValueError(
                "AGENT_HOST must be 127.0.0.1 or localhost. "
                "Remote exposure is disabled until a separately reviewed deployment."
            )
        parsed = urlparse(self.api_base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or not _is_loopback(parsed.hostname):
            raise ValueError("AGENT_API_BASE_URL must point to a local loopback address.")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("AGENT_API_BASE_URL must not contain credentials or query parameters.")
        if not self.api_key or len(self.api_key) < 24:
            raise ValueError(
                "Set a local AGENT_API_KEY in agent/.env or the project root .env (at least 24 characters)."
            )
        if not self.dry_run:
            raise ValueError(
                "AGENT_DRY_RUN must remain true. Real publishing is not implemented or enabled."
            )
