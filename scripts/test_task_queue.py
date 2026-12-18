import json
import tempfile
import unittest
from pathlib import Path

from daily_research import merge_task_queue


class TaskQueueTests(unittest.TestCase):
    def test_merge_preserves_existing_status_and_skips_duplicate_url(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tasks.json"
            old_task = {
                "task_id": "old-1", "post_url": "https://vk.com/wall1_1",
                "status": "approved", "platform": "VK"
            }
            path.write_text(json.dumps({
                "schema_version": 1, "generated_at": "old-date",
                "tasks": [old_task]
            }), encoding="utf-8")
            generated = {
                "generated_at": "new-date",
                "tasks": [
                    {"task_id": "new-1", "post_url": "https://vk.com/wall1_1", "status": "pending_approval"},
                    {"task_id": "new-2", "post_url": "https://instagram.com/p/ABC/", "status": "pending_approval"}
                ]
            }

            merged, appended = merge_task_queue(path, generated)

            self.assertEqual(appended, 1)
            self.assertEqual(len(merged["tasks"]), 2)
            self.assertEqual(merged["tasks"][0]["status"], "approved")
            self.assertEqual(merged["tasks"][1]["task_id"], "new-2")

    def test_corrupt_queue_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tasks.json"
            original = "{broken json"
            path.write_text(original, encoding="utf-8")

            with self.assertRaises(RuntimeError):
                merge_task_queue(path, {"tasks": []})

            self.assertEqual(path.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
