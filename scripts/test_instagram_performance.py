import unittest
from instagram_performance import analyse, normalize_row


class InstagramPerformanceTests(unittest.TestCase):
    def test_rates_and_missing_values(self):
        data = analyse([
            {"Title": "A", "Type": "Reel", "Reach": "1000", "Likes": "50",
             "Comments": "10", "Saves": "20", "Shares": "10", "Follows": "5"},
            {"Title": "B", "Type": "Reel", "Reach": "500", "Likes": "10",
             "Comments": "2", "Saves": "3", "Shares": "1"},
        ])
        first = data["items"][0]
        self.assertEqual(first["engagement_rate_reach_pct"], 9.0)
        self.assertEqual(first["save_rate_reach_pct"], 2.0)
        self.assertIsNone(data["items"][1]["follow_rate_reach_pct"])
        self.assertIn("Нет данных о подписках с публикаций; конверсию в подписку оценить нельзя.", data["limitations"])

    def test_russian_headers(self):
        row = normalize_row({"Публикация": "Тест", "Формат": "Reels", "Охват": "1 200", "Сохранения": "24"})
        self.assertEqual(row["reach"], 1200)
        self.assertEqual(row["saves"], 24)

    def test_zero_reach_does_not_divide(self):
        data = analyse([{"Title": "Zero", "Format": "Reel", "Reach": "0", "Likes": "5"}])
        self.assertIsNone(data["items"][0]["engagement_rate_reach_pct"])

    def test_empty_input_is_explicit(self):
        data = analyse([])
        self.assertEqual(data["content_count"], 0)
        self.assertIn("В CSV нет строк с публикациями.", data["limitations"])


if __name__ == "__main__":
    unittest.main()
