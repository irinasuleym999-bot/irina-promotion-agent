import json
import os
import unittest
from unittest.mock import patch, MagicMock

from monitor_senler_subscriptions import fetch_subscription_events


class SenlerMonitorTests(unittest.TestCase):
    def test_missing_token_does_not_call_api(self):
        with patch.dict(os.environ, {}, clear=True):
            result = fetch_subscription_events()
        self.assertFalse(result["ok"])
        self.assertIn("not configured", result["message"])

    def test_invalid_group_id(self):
        with patch.dict(os.environ, {"SENLER_ACCESS_TOKEN": "dummy", "SENLER_GROUP_ID": "oops"}, clear=True):
            result = fetch_subscription_events()
        self.assertFalse(result["ok"])
        self.assertIn("Invalid SENLER_GROUP_ID", result["message"])

    def test_reads_events_and_classifies_actions(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({
            "success": True,
            "items": [
                {"date": "22.12.2026 10:00:00", "action": 1, "vk_user_id": 101,
                 "first_name": "Анна", "last_name": "Иванова", "source": "subscription"},
                {"date": "22.12.2026 11:00:00", "action": 2, "vk_user_id": 202,
                 "first_name": "Мария", "last_name": "Петрова", "source": "keyword"}
            ]
        }).encode("utf-8")
        env = {"SENLER_ACCESS_TOKEN": "dummy", "SENLER_GROUP_ID": "1149528"}
        with patch.dict(os.environ, env, clear=True), patch(
            "monitor_senler_subscriptions.urllib.request.urlopen", return_value=response
        ) as call:
            result = fetch_subscription_events()
        self.assertTrue(result["ok"])
        self.assertEqual([x["action"] for x in result["items"]], ["subscription", "unsubscription"])
        self.assertEqual(call.call_args.args[0].full_url, "https://senler.ru/api/subscribers/statSubscribe")

    def test_api_error_is_safe(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({
            "success": False, "error_code": 14
        }).encode("utf-8")
        with patch.dict(os.environ, {"SENLER_ACCESS_TOKEN": "dummy"}, clear=True), patch(
            "monitor_senler_subscriptions.urllib.request.urlopen", return_value=response
        ):
            result = fetch_subscription_events()
        self.assertFalse(result["ok"])
        self.assertIn("code 14", result["message"])


if __name__ == "__main__":
    unittest.main()
