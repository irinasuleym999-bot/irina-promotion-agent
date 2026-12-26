import unittest
from datetime import datetime, timedelta, timezone

from errors import PermanentTaskError
from platforms import PlatformAdapter, VKPlatform
from tasks import lease_is_active, retry_is_due, task_priority


def make_settings(**overrides):
    values = {
        "host": "127.0.0.1",
        "port": 8000,
        "agent_id": "test-agent",
        "api_base_url": "http://127.0.0.1:8000",
        "api_key": "x" * 32,
        "autostart": False,
        "dry_run": True,
        "poll_seconds": 5,
        "heartbeat_seconds": 30,
        "lease_seconds": 180,
        "supabase_url": "",
        "supabase_service_role_key": "",
        "vk_access_token": "",
        "vk_group_id": "",
        "vk_api_version": "5.199",
        "ig_access_token": "",
        "ig_user_id": "",
        "ig_graph_version": "",
        "telegram_bot_token": "",
        "telegram_chat_id": "",
        "senler_access_token": "",
        "senler_group_id": "",
    }
    values.update(overrides)
    from dataclasses import make_dataclass
    TestSettings = make_dataclass("TestSettings", [(key, type(value)) for key, value in values.items()])
    return TestSettings(**values)


class TaskHelperTests(unittest.TestCase):
    def test_priority_defaults_to_zero(self):
        self.assertEqual(task_priority({"payload": {}}), 0)

    def test_priority_reads_payload(self):
        self.assertEqual(task_priority({"payload": {"priority": "4"}}), 4)

    def test_invalid_priority_defaults_to_zero(self):
        self.assertEqual(task_priority({"payload": {"priority": "high"}}), 0)

    def test_active_lease_is_detected(self):
        now = datetime.now(timezone.utc)
        payload = {"lease_expires_at": (now + timedelta(seconds=30)).isoformat()}
        self.assertTrue(lease_is_active(payload, now))

    def test_expired_lease_is_available(self):
        now = datetime.now(timezone.utc)
        payload = {"lease_expires_at": (now - timedelta(seconds=1)).isoformat()}
        self.assertFalse(lease_is_active(payload, now))

    def test_missing_lease_is_available(self):
        self.assertFalse(lease_is_active({}))

    def test_retry_delay_prevents_immediate_reclaim(self):
        now = datetime.now(timezone.utc)
        payload = {"next_retry_at": (now + timedelta(seconds=5)).isoformat()}
        self.assertFalse(retry_is_due(payload, now))

    def test_retry_becomes_due_after_deadline(self):
        now = datetime.now(timezone.utc)
        payload = {"next_retry_at": (now - timedelta(seconds=1)).isoformat()}
        self.assertTrue(retry_is_due(payload, now))


class DryRunSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_base_platform_dry_run_never_publishes(self):
        adapter = PlatformAdapter()
        result = await adapter.dry_run({
            "payload": {"draft_text": "Черновик без публикации"}
        })
        self.assertEqual(result["mode"], "dry_run")
        self.assertFalse(result["publish_attempted"])

    async def test_real_publish_is_blocked(self):
        adapter = PlatformAdapter()
        with self.assertRaises(PermanentTaskError):
            await adapter.publish({"payload": {"draft_text": "Не публиковать"}})

    async def test_vk_missing_credentials_is_reported_not_assumed(self):
        adapter = VKPlatform(make_settings())
        result = await adapter.check_authorization()
        self.assertFalse(result["authorized"])
        self.assertEqual(result["status"], "missing_token")


if __name__ == "__main__":
    unittest.main()
