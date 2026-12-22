import json
import os
import unittest
from unittest.mock import patch, MagicMock

from check_senler_api import check_senler


class SenlerApiTests(unittest.TestCase):
    def test_missing_token_skips(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIn("не задан SENLER_ACCESS_TOKEN", check_senler())

    def test_invalid_group_id(self):
        with patch.dict(os.environ, {"SENLER_ACCESS_TOKEN": "dummy", "SENLER_GROUP_ID": "abc"}, clear=True):
            self.assertIn("должен быть числом", check_senler())

    def test_successful_read_only_channel_check(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({
            "success": True,
            "item": {"group_id": "1149528", "name": "Личные границы", "type_name": "vk"}
        }).encode("utf-8")
        with patch.dict(os.environ, {"SENLER_ACCESS_TOKEN": "dummy", "SENLER_GROUP_ID": "1149528"}, clear=True), \
             patch("check_senler_api.urllib.request.urlopen", return_value=response):
            result = check_senler()
        self.assertIn("подключение подтверждено", result)
        self.assertIn("1149528", result)

    def test_rejects_mismatched_channel(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({
            "success": True,
            "item": {"group_id": "999", "name": "Other"}
        }).encode("utf-8")
        with patch.dict(os.environ, {"SENLER_ACCESS_TOKEN": "dummy", "SENLER_GROUP_ID": "1149528"}, clear=True), \
             patch("check_senler_api.urllib.request.urlopen", return_value=response):
            self.assertIn("другому каналу", check_senler())


if __name__ == "__main__":
    unittest.main()
