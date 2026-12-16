import os
import unittest
from unittest.mock import patch
from platform_adapters import matches_topic, make_comment, search_instagram

class AdapterTests(unittest.TestCase):
    def test_topic_detection(self):
        self.assertTrue(matches_topic("Не могу сказать нет и чувствую вину"))
        self.assertTrue(matches_topic("Как выстраивать личные границы"))
        self.assertFalse(matches_topic("Рецепт яблочного пирога"))

    def test_comment_is_contextual(self):
        self.assertIn("чувство вины", make_comment("Не могу сказать нет"))
        self.assertIn("отношениях", make_comment("Проблемы в отношениях"))

    def test_instagram_reports_missing_credentials(self):
        with patch.dict(os.environ, {}, clear=True):
            rows, notes = search_instagram()
        self.assertEqual(rows, [])
        self.assertIn("IG_ACCESS_TOKEN", notes[0])

    def test_instagram_parses_hashtag_media(self):
        responses = [
            {"data": [{"id": "12345"}]},
            {"data": [{
                "id": "post1",
                "caption": "Как научиться выстраивать личные границы без чувства вины",
                "permalink": "https://www.instagram.com/p/ABC123/",
                "timestamp": "2026-12-16T08:00:00+0000",
                "like_count": 17,
                "comments_count": 4
            }]}
        ]
        with patch.dict(os.environ, {
            "IG_ACCESS_TOKEN": "test-token",
            "IG_USER_ID": "test-user",
            "IG_HASHTAGS": "личныеграницы"
        }, clear=True), patch("platform_adapters._request_json", side_effect=responses):
            rows, notes = search_instagram()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["platform"], "Instagram")
        self.assertEqual(rows[0]["comments"], 4)
        self.assertIn("Instagram #", notes[0])

if __name__ == "__main__":
    unittest.main()
