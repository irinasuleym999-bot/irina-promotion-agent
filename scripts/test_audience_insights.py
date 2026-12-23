import unittest
from scripts.audience_insights import analyse, render_markdown


class AudienceInsightsTests(unittest.TestCase):
    def test_counts_topics_platforms_and_literal_questions(self):
        rows = [
            {"platform": "Instagram", "url": "https://instagram.com/p/1",
             "text": "Почему мне так трудно сказать нет? Я испытываю чувство вины."},
            {"platform": "VK", "url": "https://vk.com/wall1_2",
             "text": "Личные границы важны в отношениях."},
        ]
        result = analyse(rows)
        self.assertEqual(result["source_count"], 2)
        self.assertEqual(result["platform_counts"], {"Instagram": 1, "VK": 1})
        self.assertEqual(result["topic_counts"]["чувство вины"], 1)
        self.assertEqual(result["topic_counts"]["отказ и слово «нет»"], 1)
        self.assertTrue(any("Почему мне так трудно сказать нет?" in q["question"]
                            for q in result["question_fragments"]))

    def test_empty_report_is_explicit(self):
        result = analyse([])
        self.assertEqual(result["source_count"], 0)
        self.assertIn("не обнаружено", render_markdown(result))


if __name__ == "__main__":
    unittest.main()
