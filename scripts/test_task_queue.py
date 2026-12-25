import json
import tempfile
import unittest
from pathlib import Path

from task_queue import QueueCorruptionError, mutate_queue, read_queue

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
