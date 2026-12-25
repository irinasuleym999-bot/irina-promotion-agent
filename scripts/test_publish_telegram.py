import tempfile
import unittest
from pathlib import Path

from scripts.publish_telegram import load_journal, publish


class TelegramPublisherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.journal_path = Path(self.temp.name) / "journal.json"
        self.journal = load_journal(self.journal_path)
        self.posts = [
            {"post_id": "approved-1", "text": "Тестовый текст", "status": "approved"},
            {"post_id": "draft-1", "text": "Черновик", "status": "draft"},
        ]

    def tearDown(self):
        self.temp.cleanup()

    def test_dry_run_never_calls_sender(self):
        def sender(*args):
            raise AssertionError("sender must not be called in dry run")
        publish(self.posts, "", "@pravdairina", self.journal,
                self.journal_path, publish=False, sender=sender)
        self.assertFalse(self.journal_path.exists())

    def test_only_approved_post_is_sent_and_journaled(self):
        calls = []
        def sender(token, chat_id, text):
            calls.append((token, chat_id, text))
            return {"message_id": 123}
        count = publish(self.posts, "fake-token", "@pravdairina", self.journal,
                        self.journal_path, publish=True, sender=sender)
        self.assertEqual(count, 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2], "Тестовый текст")
        saved = load_journal(self.journal_path)
        self.assertEqual(saved["posts"]["approved-1"]["status"], "sent")
        self.assertEqual(saved["posts"]["approved-1"]["message_id"], 123)

    def test_sent_post_is_not_sent_twice(self):
        calls = []
        def sender(*args):
            calls.append(args)
            return {"message_id": 456}
        publish(self.posts, "fake-token", "@pravdairina", self.journal,
                self.journal_path, publish=True, sender=sender)
        publish(self.posts, "fake-token", "@pravdairina", self.journal,
                self.journal_path, publish=True, sender=sender)
        self.assertEqual(len(calls), 1)

    def test_ambiguous_result_is_not_retried(self):
        calls = []
        def sender(*args):
            calls.append(args)
            raise ConnectionError("timeout")
        publish(self.posts, "fake-token", "@pravdairina", self.journal,
                self.journal_path, publish=True, sender=sender)
        publish(self.posts, "fake-token", "@pravdairina", self.journal,
                self.journal_path, publish=True, sender=sender)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.journal["posts"]["approved-1"]["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
