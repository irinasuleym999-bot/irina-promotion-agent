import json
import tempfile
import unittest
from pathlib import Path

from daily_research import build_tasks
from task_queue import QueueCorruptionError, mutate_queue, read_queue


class TaskQueuePreservationTests(unittest.TestCase):
    def test_existing_decision_and_edited_comment_are_preserved(self):
        old = {"schema_version": 1, "tasks": [{
            "task_id": "keep-1", "post_url": "https://t.me/channel/1",
            "status": "approved", "comment": "Мой проверенный текст",
            "platform": "Telegram", "action": "prepare_comment", "pause_seconds": 300
        }]}
        found = [{"url": "https://t.me/channel/1", "platform": "Telegram",
                  "title": "Обсуждение", "draft_comment": "Новый черновик",
                  "source_date": "2026-12-22T10:00:00+00:00", "relevance_score": 50}]
        result = build_tasks(found, old)
        self.assertEqual(len(result["tasks"]), 1)
        self.assertEqual(result["tasks"][0]["status"], "approved")
        self.assertEqual(result["tasks"][0]["comment"], "Мой проверенный текст")
        self.assertEqual(result["tasks"][0]["task_id"], "keep-1")

    def test_old_queue_items_are_not_dropped(self):
        old_task = {"task_id":"old-1","post_url":"https://t.me/channel/old","status":"pending_approval"}
        result = build_tasks([], {"tasks":[old_task]})
        self.assertEqual(result["tasks"], [old_task])

    def test_new_task_ids_are_stable(self):
        item = {"url":"https://t.me/channel/2","platform":"Telegram","title":"Тема",
                "draft_comment":"Черновик","source_date":None,"relevance_score":10}
        first = build_tasks([item])["tasks"][0]["task_id"]
        second = build_tasks([item])["tasks"][0]["task_id"]
        self.assertEqual(first, second)
        self.assertEqual(first, "lead-" + __import__("hashlib").sha1(item["url"].encode()).hexdigest()[:12])


class TaskQueueSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "tasks.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_mutations_are_based_on_latest_snapshot(self):
        mutate_queue(self.path, lambda data: data["tasks"].append({"task_id": "first"}))
        mutate_queue(self.path, lambda data: data["tasks"].append({"task_id": "second"}))
        self.assertEqual([x["task_id"] for x in read_queue(self.path)["tasks"]], ["first", "second"])

    def test_backup_is_created_before_replace(self):
        mutate_queue(self.path, lambda data: data["tasks"].append({"task_id": "before"}))
        original = self.path.read_text(encoding="utf-8")
        mutate_queue(self.path, lambda data: data["tasks"].append({"task_id": "after"}))
        self.assertEqual(Path(str(self.path) + ".bak").read_text(encoding="utf-8"), original)

    def test_corrupt_queue_is_never_overwritten(self):
        self.path.write_text('{"schema_version": 1, "tasks": [', encoding="utf-8")
        before = self.path.read_bytes()
        with self.assertRaises(QueueCorruptionError):
            mutate_queue(self.path, lambda data: data["tasks"].append({"task_id": "unsafe"}))
        self.assertEqual(self.path.read_bytes(), before)

    def test_unsupported_queue_shape_is_rejected(self):
        self.path.write_text(json.dumps({"schema_version": 2, "tasks": []}), encoding="utf-8")
        with self.assertRaises(QueueCorruptionError):
            read_queue(self.path)


if __name__ == "__main__":
    unittest.main()
