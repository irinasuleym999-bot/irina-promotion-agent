import unittest
from unittest.mock import patch

import task_store


class TaskStoreTests(unittest.TestCase):
    def test_not_configured_without_both_secrets(self):
        with patch.dict("os.environ", {"SUPABASE_URL": "https://example.supabase.co"}, clear=True):
            self.assertFalse(task_store.is_configured())

    def test_configured_with_both_secrets(self):
        with patch.dict("os.environ", {
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_SERVICE_ROLE_KEY": "test-only",
        }, clear=True):
            self.assertTrue(task_store.is_configured())
            self.assertEqual(task_store.storage_mode(), "supabase")

    def test_save_rejects_task_without_stable_id(self):
        with self.assertRaisesRegex(ValueError, "task_id"):
            task_store.save_tasks([{"platform": "VK", "status": "pending_approval"}])

    def test_save_upserts_complete_payload(self):
        task = {
            "task_id": "lead-123", "platform": "VK",
            "post_url": "https://vk.ru/wall-1_2",
            "status": "pending_approval", "comment": "Черновик",
        }
        with patch.dict("os.environ", {
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_SERVICE_ROLE_KEY": "test-only",
        }, clear=True), patch.object(task_store, "_request", return_value=[]) as request:
            self.assertEqual(task_store.save_tasks([task]), 1)
            args = request.call_args.args
            self.assertEqual(args[0], "POST")
            self.assertEqual(args[1], "on_conflict=task_id")
            self.assertEqual(args[2][0]["task_id"], "lead-123")
            self.assertEqual(args[2][0]["payload"], task)
            self.assertIn("resolution=merge-duplicates", args[3])

    def test_empty_save_does_not_make_request(self):
        with patch.object(task_store, "_request") as request:
            self.assertEqual(task_store.save_tasks([]), 0)
            request.assert_not_called()


if __name__ == "__main__":
    unittest.main()



class TaskStoreConnectivityCheckTests(unittest.TestCase):
    def test_check_reports_missing_secrets(self):
        import check_task_store
        with patch.object(check_task_store, "is_configured", return_value=False):
            with self.assertRaises(SystemExit):
                check_task_store.main()

    def test_check_reads_queue_without_writing(self):
        import check_task_store
        payload = {"schema_version": 1, "tasks": [{"task_id": "a"}]}
        with patch.object(check_task_store, "is_configured", return_value=True), \
             patch.object(check_task_store, "load_tasks", return_value=payload) as load:
            check_task_store.main()
        load.assert_called_once_with()
