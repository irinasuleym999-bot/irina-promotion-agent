import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from notion_workspace import NotionClient, idempotency_key, sync_local_queue


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class NotionWorkspaceTests(unittest.TestCase):
    def test_idempotency_key_is_stable(self):
        task = {"post_url": "https://example.com/post/1"}
        self.assertEqual(idempotency_key(task), idempotency_key(task))
        self.assertTrue(idempotency_key(task).startswith("irina-"))

    def test_explicit_task_id_is_used_as_idempotency_key(self):
        self.assertEqual(idempotency_key({"task_id": "abc-123"}), "abc-123")

    def test_query_then_create_uses_existing_page(self):
        calls = []

        def opener(request, timeout=20):
            calls.append(request)
            return FakeResponse({"results": [{"id": "page-existing", "url": "https://notion.test/p"}]})

        client = NotionClient("test-token", "source-id", opener=opener)
        result = client.create_task({
            "task_id": "local-1", "platform": "Instagram",
            "post_url": "https://instagram.com/p/abc/", "comment": "Draft",
            "status": "pending_approval",
        })
        self.assertFalse(result["created"])
        self.assertEqual(result["page"]["id"], "page-existing")
        self.assertEqual(len(calls), 1)

    def test_new_task_is_created_as_pending_approval(self):
        calls = []

        def opener(request, timeout=20):
            calls.append(request)
            if request.full_url.endswith("/query"):
                return FakeResponse({"results": []})
            body = json.loads(request.data.decode("utf-8"))
            self.assertEqual(body["parent"]["data_source_id"], "sourceid")
            self.assertEqual(body["properties"]["Execution Status"]["select"]["name"], "pending_approval")
            self.assertEqual(body["properties"]["Approval Status"]["select"]["name"], "Pending")
            return FakeResponse({"id": "created-page"})

        client = NotionClient("test-token", "source-id", opener=opener)
        result = client.create_task({
            "task_id": "local-2", "platform": "VK",
            "post_url": "https://vk.com/wall-1_2", "comment": "Draft comment",
            "status": "pending_approval",
        })
        self.assertTrue(result["created"])
        self.assertEqual(result["page"]["id"], "created-page")
        self.assertEqual(len(calls), 2)

    def test_imported_approved_task_is_downgraded_to_pending_approval(self):
        def opener(request, timeout=20):
            if request.full_url.endswith("/query"):
                return FakeResponse({"results": []})
            body = json.loads(request.data.decode("utf-8"))
            self.assertEqual(body["properties"]["Execution Status"]["select"]["name"], "pending_approval")
            self.assertEqual(body["properties"]["Approval Status"]["select"]["name"], "Pending")
            return FakeResponse({"id": "safe-page"})

        client = NotionClient("test-token", "source-id", opener=opener)
        result = client.create_task({
            "task_id": "already-approved-locally", "platform": "Instagram",
            "post_url": "https://instagram.com/p/abc/", "comment": "Review me",
            "status": "approved",
        })
        self.assertTrue(result["created"])

    def test_invalid_platform_is_rejected(self):
        client = NotionClient("test-token", "source-id", opener=lambda *a, **k: FakeResponse({"results": []}))
        with self.assertRaisesRegex(ValueError, "Неизвестная площадка"):
            client.create_task({"platform": "Unknown"})

    def test_sync_does_not_modify_source_queue(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tasks.json"
            original = {
                "schema_version": 1,
                "tasks": [{
                    "task_id": "sync-1", "platform": "Telegram",
                    "post_url": "https://t.me/channel/1", "comment": "Draft",
                    "status": "pending_approval",
                }],
            }
            path.write_text(json.dumps(original), encoding="utf-8")
            before = path.read_bytes()
            client = NotionClient("test-token", "source-id", opener=lambda request, timeout=20: FakeResponse({"results": []}))
            with patch("notion_workspace.single_worker_lock", return_value=nullcontext()):
                with patch.object(client, "create_task", return_value={"created": True, "page": {}}):
                    result = sync_local_queue(client, path, dry_run=False)
            self.assertEqual(result["created"], 1)
            self.assertEqual(path.read_bytes(), before)

    def test_sync_dry_run_never_creates_pages(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tasks.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "tasks": [{
                    "task_id": "dry-1", "platform": "Instagram",
                    "post_url": "https://instagram.com/p/abc/", "comment": "Draft",
                    "status": "pending_approval",
                }],
            }), encoding="utf-8")
            client = NotionClient("test-token", "source-id", opener=lambda *a, **k: self.fail("Dry run must not create or query pages in this mocked path"))
            with patch("notion_workspace.single_worker_lock", return_value=nullcontext()):
                with patch.object(client, "query_by_idempotency_key", return_value=[]):
                    with patch.object(client, "create_task", side_effect=AssertionError("Must not create")):
                        result = sync_local_queue(client, path, dry_run=True)
            self.assertEqual(result["created"], 1)
            self.assertTrue(result["dry_run"])

    def test_empty_credentials_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "NOTION_API_KEY"):
            NotionClient("", "source-id")


if __name__ == "__main__":
    unittest.main()
