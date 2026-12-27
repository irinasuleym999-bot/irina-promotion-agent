import csv
import json
import tempfile
import unittest
from pathlib import Path

from marketing_report import build_report, render_markdown


class MarketingReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.reports = self.root / "reports"
        self.reports.mkdir()
        self.tasks = self.root / "tasks.json"
        self.day = "2026-12-27"

    def tearDown(self):
        self.temp.cleanup()

    def write_csv(self, name, fields, rows):
        with (self.reports / name).open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    def test_builds_normalized_report_with_provenance(self):
        self.write_csv(f"discoveries-{self.day}.csv",
                       ["platform", "url", "likes", "comments", "views"],
                       [{"platform": "VK", "url": "https://vk.ru/wall1_2",
                         "likes": "12", "comments": "3", "views": ""}])
        self.write_csv(f"search-diagnostics-{self.day}.csv",
                       ["platform", "query", "diagnostic"],
                       [{"platform": "Instagram", "query": "hashtags",
                         "diagnostic": "Instagram пропущено: нет токена"}])
        self.tasks.write_text(json.dumps({"schema_version": 1, "tasks": [
            {"task_id": "x", "platform": "VK", "status": "pending_approval"},
            {"task_id": "y", "platform": "VK", "status": "approved"},
        ]}), encoding="utf-8")
        (self.reports / f"audience-insights-{self.day}.json").write_text(
            json.dumps({"source_count": 7, "limitations": ["только выборка"]}),
            encoding="utf-8")
        result = build_report(self.reports, self.tasks, self.day,
                              "2026-12-27T00:00:00+00:00", "run-123")
        self.assertEqual(result["schema_version"], "marketing_report.v1")
        self.assertEqual(result["discovered_count"], 1)
        self.assertEqual(result["prepared_count"], 1)
        self.assertEqual(result["metrics"]["public_likes"]["value"], 12)
        self.assertIsNone(result["metrics"]["public_views"]["value"])
        self.assertEqual(result["metrics"]["public_views"]["available_count"], 0)
        self.assertEqual(result["metrics"]["audience_text_sources"]["value"], 7)
        self.assertIsNone(result["missing_data"][0]["value"])
        self.assertEqual(result["source_run_id"], "run-123")
        self.assertEqual(result["evidence_links"], ["https://vk.ru/wall1_2"])
        self.assertIn("только выборка", result["limitations"])

    def test_missing_files_are_not_reported_as_zero_business_metrics(self):
        result = build_report(self.reports, self.tasks, self.day,
                              "2026-12-27T00:00:00+00:00")
        self.assertEqual(result["discovered_count"], 0)
        self.assertIsNone(result["metrics"]["audience_text_sources"]["value"])
        metrics = {item["metric"]: item for item in result["missing_data"]}
        self.assertIsNone(metrics["revenue"]["value"])
        self.assertIn("не подключён", metrics["revenue"]["reason"])

    def test_markdown_explains_missing_data_and_limits(self):
        result = build_report(self.reports, self.tasks, self.day,
                              "2026-12-27T00:00:00+00:00")
        markdown = render_markdown(result)
        self.assertIn("Данные, которых пока нет", markdown)
        self.assertIn("охват", markdown.lower())
        self.assertIn("marketing_report.v1", markdown)


if __name__ == "__main__":
    unittest.main()
