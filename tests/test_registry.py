import unittest

from nexdl.extractors import (
    BlueskyIE,
    DailymotionIE,
    FacebookIE,
    GenericIE,
    InstagramIE,
    RedditIE,
    TikTokIE,
    TwitterIE,
    VimeoIE,
    YouTubeIE,
    get_extractor,
    list_extractors,
)


class RegistryTests(unittest.TestCase):
    def test_routing(self) -> None:
        cases = [
            ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", YouTubeIE),
            ("https://youtu.be/dQw4w9WgXcQ", YouTubeIE),
            ("https://youtube.com/shorts/dQw4w9WgXcQ", YouTubeIE),
            ("https://www.tiktok.com/@user/video/7123456789012345678", TikTokIE),
            ("https://vm.tiktok.com/ZMabcdef/", TikTokIE),
            ("https://www.tiktok.com/t/ZMabcdef/", TikTokIE),
            ("https://www.tiktok.com/terms-of-service", GenericIE),
            ("https://www.instagram.com/reel/ABC123xyz/", InstagramIE),
            ("https://www.facebook.com/watch?v=123456789", FacebookIE),
            ("https://fb.watch/abcXYZ/", FacebookIE),
            ("https://www.dailymotion.com/video/x8abcde", DailymotionIE),
            ("https://vimeo.com/123456789", VimeoIE),
            ("https://www.reddit.com/r/funny/comments/abc123/title/", RedditIE),
            ("https://twitter.com/user/status/1234567890", TwitterIE),
            ("https://x.com/user/status/1234567890", TwitterIE),
            ("https://bsky.app/profile/alice.bsky.social/post/3labc", BlueskyIE),
            ("https://example.com/video", GenericIE),
        ]
        for url, expected in cases:
            with self.subTest(url=url):
                self.assertIsInstance(get_extractor(url), expected)

    def test_generic_is_last(self) -> None:
        names = list_extractors()
        self.assertEqual(names[-1], "generic")
        self.assertEqual(len(names), len(set(names)))


if __name__ == "__main__":
    unittest.main()
