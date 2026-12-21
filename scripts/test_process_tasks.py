import unittest

from process_tasks import validate_task


class ProcessTaskTests(unittest.TestCase):
    def make_task(self, platform):
        return {
            "task_id": "test-001",
            "platform": platform,
            "post_url": "https://www.instagram.com/p/ABC123/",
            "action": "prepare_comment",
            "comment": "Возможно, здесь важно заметить свои желания.",
            "pause_seconds": 300,
            "status": "pending_approval",
        }

    def test_instagram_task_is_accepted(self):
        validate_task(self.make_task("Instagram"), 1)

    def test_vk_telegram_and_max_tasks_are_accepted(self):
        for platform in ("VK", "Telegram", "MAX"):
            with self.subTest(platform=platform):
                validate_task(self.make_task(platform), 1)

    def test_unknown_platform_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "неизвестная площадка"):
            validate_task(self.make_task("Unknown"), 1)

    def test_empty_comment_is_rejected(self):
        task = self.make_task("Instagram")
        task["comment"] = "   "
        with self.assertRaisesRegex(ValueError, "текст комментария пуст"):
            validate_task(task, 1)


if __name__ == "__main__":
    unittest.main()
