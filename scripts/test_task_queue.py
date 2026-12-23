import unittest
from daily_research import build_tasks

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

if __name__ == "__main__":
    unittest.main()
