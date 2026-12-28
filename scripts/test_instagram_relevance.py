import unittest
from datetime import datetime, timezone, timedelta

from platform_adapters import is_comment_candidate, make_comment


class CommentCandidateTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)

    def test_recent_relevant_discussion_is_eligible(self):
        published = (self.now - timedelta(days=2)).isoformat()
        self.assertTrue(is_comment_candidate("Не могу сказать нет и чувствую вину", published, now=self.now))

    def test_old_discussion_is_not_eligible(self):
        published = (self.now - timedelta(days=15)).isoformat()
        self.assertFalse(is_comment_candidate("Не могу сказать нет и чувствую вину", published, now=self.now))

    def test_future_timestamp_is_not_eligible(self):
        published = (self.now + timedelta(days=1)).isoformat()
        self.assertFalse(is_comment_candidate("Не могу сказать нет и чувствую вину", published, now=self.now))

    def test_promotional_post_is_not_eligible(self):
        published = (self.now - timedelta(days=1)).isoformat()
        text = "Приглашаю на консультацию, осталось 2 места"
        self.assertFalse(is_comment_candidate(text, published, now=self.now))
        self.assertEqual(make_comment(text), "")

    def test_missing_date_is_not_eligible(self):
        self.assertFalse(is_comment_candidate("Не могу сказать нет и чувствую вину", None, now=self.now))


if __name__ == "__main__":
    unittest.main()
