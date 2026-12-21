import os
import unittest
from unittest.mock import patch

import check_telegram_publishing as checker


class TelegramReadOnlyCheckTests(unittest.TestCase):
    def test_only_checks_identity_and_channel_without_member_lookup_or_post(self):
        calls = []

        def fake_telegram(method, token, params=None):
            calls.append(method)
            if method == "getMe":
                return {"id": 123, "username": "sample_bot"}
            if method == "getChat":
                return {"title": "Sample channel"}
            raise AssertionError(f"Unexpected Telegram API method: {method}")

        output = []
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "test-token"}, clear=True), \
             patch.object(checker, "telegram", side_effect=fake_telegram), \
             patch("builtins.print", side_effect=lambda *args, **kwargs: output.append(" ".join(map(str, args)))):
            result = checker.main()

        self.assertEqual(result, 0)
        self.assertEqual(calls, ["getMe", "getChat"])
        self.assertTrue(any("не проверены программно" in line for line in output))
        self.assertTrue(any("Ничего не опубликовано" in line for line in output))


if __name__ == "__main__":
    unittest.main()
