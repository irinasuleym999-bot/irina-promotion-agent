import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from process_tasks import load_queue, validate_task


class ProcessTaskTests(unittest.TestCase):
    def make_task(self, platform="Instagram", status="pending_approval"):
        return {
            "task_id": "test-001",
            "platform": platform,
            "post_url": "https://www.instagram.com/p/ABC123/",
            "action": "prepare_comment",
            "comment": "Возможно, здесь важно заметить свои желания.",
            "pause_seconds": 300,
            "status": status,
        }

    def test_instagram_task_is_accepted(self):
        validate_task(self.make_task(), 1)

    def test_all_supported_platforms_are_accepted(self):
        for platform in ("Instagram", "VK", "Telegram", "MAX"):
            with self.subTest(platform=platform):
                validate_task(self.make_task(platform), 1)

    def test_known_statuses_are_accepted_and_preserved(self):
        for status in ("pending_approval", "approved", "completed", "rejected", "failed"):
            with self.subTest(status=status):
                task = self.make_task(status=status)
                validate_task(task, 1)
                self.assertEqual(task["status"], status)

    def test_unknown_platform_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "неизвестная площадка"):
            validate_task(self.make_task("Unknown"), 1)

    def test_empty_comment_is_rejected(self):
        task = self.make_task()
        task["comment"] = "   "
        with self.assertRaisesRegex(ValueError, "текст комментария пуст"):
            validate_task(task, 1)

    def test_missing_task_id_is_rejected(self):
        task = self.make_task()
        task["task_id"] = ""
        with self.assertRaisesRegex(ValueError, "task_id"):
            validate_task(task, 1)

    def test_boolean_pause_is_rejected(self):
        task = self.make_task()
        task["pause_seconds"] = True
        with self.assertRaisesRegex(ValueError, "pause_seconds"):
            validate_task(task, 1)

    def test_local_queue_is_used_when_supabase_is_not_configured(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.json"
            payload = {"schema_version": 1, "tasks": [self.make_task(status="approved")]}
            path.write_text(json.dumps(payload), encoding="utf-8")
            with patch("process_tasks.TASKS_FILE", path), \
                 patch("process_tasks.task_store_configured", return_value=False):
                loaded, source = load_queue()
            self.assertEqual(source, "local tasks.json")
            self.assertEqual(loaded["tasks"][0]["status"], "approved")

    def test_supabase_queue_is_used_when_configured(self):
        payload = {"schema_version": 1, "tasks": [self.make_task(status="approved")]}
        with patch("process_tasks.task_store_configured", return_value=True), \
             patch("process_tasks.load_durable_tasks", return_value=payload) as load:
            loaded, source = load_queue()
        load.assert_called_once_with()
        self.assertEqual(source, "Supabase")
        self.assertEqual(loaded["tasks"][0]["status"], "approved")

    def test_supabase_error_fails_closed_without_local_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.json"
            path.write_text(json.dumps({"schema_version": 1, "tasks": []}), encoding="utf-8")
            with patch("process_tasks.TASKS_FILE", path), \
                 patch("process_tasks.task_store_configured", return_value=True), \
                 patch("process_tasks.load_durable_tasks", side_effect=RuntimeError("database unavailable")):
                with self.assertRaisesRegex(RuntimeError, "database unavailable"):
                    load_queue()

    def test_invalid_queue_envelope_is_rejected(self):
        with patch("process_tasks.task_store_configured", return_value=True), \
             patch("process_tasks.load_durable_tasks", return_value={"tasks": []}):
            with self.assertRaisesRegex(ValueError, "Неверная структура очереди"):
                load_queue()


if __name__ == "__main__":
    unittest.main()
