import unittest
from platform_adapters import matches_topic, make_comment

class AdapterTests(unittest.TestCase):
    def test_topic_detection(self):
        self.assertTrue(matches_topic("Не могу сказать нет и чувствую вину"))
        self.assertTrue(matches_topic("Как выстраивать личные границы"))
        self.assertFalse(matches_topic("Рецепт яблочного пирога"))

    def test_comment_is_contextual(self):
        self.assertIn("чувство вины", make_comment("Не могу сказать нет"))
        self.assertIn("отношениях", make_comment("Проблемы в отношениях"))

if __name__ == "__main__":
    unittest.main()
