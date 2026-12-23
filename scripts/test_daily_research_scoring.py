import unittest
from datetime import datetime, timezone

from scripts.daily_research import score_lead, build_tasks


class ThreeFactorTriageTests(unittest.TestCase):
    def test_scores_topic_activity_and_content_opportunity_separately(self):
        item = {
            "platform": "Instagram",
            "title": "Почему мне трудно сказать нет?",
            "snippet": "Я не могу отказать и чувствую вину в отношениях.",
            "comments": 4,
            "likes": 17,
        }
        result = score_lead(item)
        self.assertEqual(result["topic_fit_score"], 30)
        self.assertEqual(result["discussion_activity_score"], 5)
        self.assertEqual(result["content_opportunity_score"], 25)
        self.assertEqual(result["relevance_score"], 60)
        self.assertIn("чувство вины", result["matched_topics"])
        self.assertIn("отказ", result["matched_topics"])

    def test_missing_metrics_are_not_fabricated(self):
        result = score_lead({"title": "О чём молчат?", "snippet": "О личных границах?"})
        self.assertEqual(result["discussion_activity_score"], 0)
        self.assertIn("счётчики недоступны", result["relevance_reasons"])
        self.assertIn("не подтверждена", result["activity_label"])
        self.assertFalse(result["activity_data_available"])

    def test_invalid_metric_values_do_not_crash(self):
        result = score_lead({"title": "Отношения", "comments": "unknown", "likes": None})
        self.assertEqual(result["discussion_activity_score"], 0)

    def test_old_post_is_not_recommended_for_commenting(self):
        now = datetime(2026, 12, 23, tzinfo=timezone.utc)
        result = score_lead({
            "title": "Личные границы и отношения",
            "source_date": "2026-12-17T09:50:11+00:00",
        }, now=now)
        self.assertEqual(result["freshness_age_days"], 5)
        self.assertIn("устаревшая публикация", result["freshness_label"])
        self.assertIn("не рекомендовать для комментария", result["triage_label"])

    def test_fresh_post_keeps_score_based_triage(self):
        now = datetime(2026, 12, 23, tzinfo=timezone.utc)
        result = score_lead({
            "title": "Личные границы",
            "source_date": "2026-12-22T09:00:00+00:00",
        }, now=now)
        self.assertEqual(result["freshness_age_days"], 1)
        self.assertIn("свежая публикация", result["freshness_label"])

    def test_missing_date_is_not_assumed_old(self):
        result = score_lead({"title": "Личные границы"})
        self.assertIsNone(result["freshness_age_days"])
        self.assertEqual(result["freshness_label"], "дата не указана")

    def test_existing_task_status_is_preserved(self):
        existing = {"tasks": [{
            "task_id": "keep-me", "post_url": "https://example.com/post",
            "status": "pending_approval", "comment": "manual draft"
        }]}
        item = {
            "url": "https://example.com/post", "title": "Отношения",
            "platform": "Instagram", "draft_comment": "new generated draft",
            "relevance_score": 40, "topic_fit_score": 10,
            "discussion_activity_score": 20, "content_opportunity_score": 10,
            "triage_label": "стоит проверить",
        }
        payload = build_tasks([item], existing)
        self.assertEqual(payload["tasks"][0]["status"], "pending_approval")
        self.assertEqual(payload["tasks"][0]["comment"], "manual draft")
        self.assertEqual(payload["tasks"][0]["topic_fit_score"], 10)


if __name__ == "__main__":
    unittest.main()
