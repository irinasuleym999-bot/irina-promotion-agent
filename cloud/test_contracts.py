"""Contract tests for the cloud API models; no database connection is required."""
import os
import unittest

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
os.environ.setdefault("DASHBOARD_API_TOKEN", "test-dashboard-token")
os.environ.setdefault("AGENT_API_TOKEN", "test-agent-token")

from pydantic import ValidationError
from app import Heartbeat, Report, Status, TaskIn


class CloudContractTests(unittest.TestCase):
    def valid_task(self, **overrides):
        data = {
            "platform": "telegram",
            "post_url": "https://t.me/example/1",
            "draft_text": "Черновик",
            "idempotency_key": "test-key-0001",
        }
        data.update(overrides)
        return data

    def test_task_rejects_unknown_top_level_fields(self):
        with self.assertRaises(ValidationError):
            TaskIn(**self.valid_task(access_token="must-not-be-accepted"))

    def test_task_rejects_nested_credential_fields(self):
        with self.assertRaises(ValidationError):
            TaskIn(**self.valid_task(payload={"nested": [{"session_cookie": "secret"}]}))

    def test_task_accepts_normal_draft_payload(self):
        task = TaskIn(**self.valid_task(payload={"source": "public_post", "score": 82}))
        self.assertEqual(task.platform, "telegram")

    def test_heartbeat_rejects_credential_metrics(self):
        with self.assertRaises(ValidationError):
            Heartbeat(agent_name="worker-1", metrics={"browser_profile": "local-profile"})

    def test_heartbeat_rejects_unknown_fields(self):
        with self.assertRaises(ValidationError):
            Heartbeat(agent_name="worker-1", api_key="not-allowed")

    def test_report_requires_agent_identity(self):
        with self.assertRaises(ValidationError):
            Report(status=Status.completed, expected_version=2)

    def test_report_accepts_assigned_agent_identity(self):
        report = Report(agent_name="worker-1", status=Status.completed, expected_version=2)
        self.assertEqual(report.agent_name, "worker-1")


if __name__ == "__main__":
    unittest.main()
