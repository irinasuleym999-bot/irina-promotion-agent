import unittest
from datetime import datetime, timezone, timedelta
from platform_adapters import is_promotional, is_recent_source, make_comment, parse_source_datetime

class TelegramQualityTests(unittest.TestCase):
    def test_missing_or_invalid_date_is_not_recent(self):
        self.assertFalse(is_recent_source(None))
        self.assertFalse(is_recent_source("not-a-date"))

    def test_recent_window_and_future_dates(self):
        now = datetime(2026, 12, 23, tzinfo=timezone.utc)
        self.assertTrue(is_recent_source((now - timedelta(days=2)).isoformat(), now=now))
        self.assertFalse(is_recent_source((now - timedelta(days=20)).isoformat(), now=now))
        self.assertFalse(is_recent_source((now + timedelta(days=1)).isoformat(), now=now))

    def test_promotional_posts_are_filtered(self):
        self.assertTrue(is_promotional("Приглашаю на консультацию, осталось 2 места"))
        self.assertTrue(is_promotional("Скидка на мой курс до пятницы"))
        self.assertFalse(is_promotional("Мне трудно отказать маме и я чувствую вину"))

    def test_comments_are_contextual(self):
        first = make_comment("Мне трудно отказать и потом справляться с чувством вины")
        second = make_comment("Как выстраивать личные границы с близкими")
        self.assertTrue(first)
        self.assertTrue(second)
        self.assertNotEqual(first, second)
        self.assertIn("вины", first.lower())

    def test_date_normalized_to_utc(self):
        parsed = parse_source_datetime("2026-12-22T10:00:00+0300")
        self.assertEqual(parsed.utcoffset(), timedelta(0))

if __name__ == "__main__":
    unittest.main()
