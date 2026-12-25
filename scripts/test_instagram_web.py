import unittest

from instagram_web import hashtags_from_env, post_url_ok


class InstagramWebHelpersTest(unittest.TestCase):
    def test_post_url_filter(self):
        self.assertTrue(post_url_ok("https://www.instagram.com/p/ABC123/"))
        self.assertTrue(post_url_ok("https://instagram.com/reel/XYZ/"))
        self.assertFalse(post_url_ok("https://example.com/p/ABC123/"))
        self.assertFalse(post_url_ok("javascript:alert(1)"))

    def test_hashtags_default(self):
        tags = hashtags_from_env()
        self.assertIn("личныеграницы", tags)


if __name__ == "__main__":
    unittest.main()
