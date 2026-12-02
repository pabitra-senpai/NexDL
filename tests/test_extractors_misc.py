import unittest
from datetime import datetime, timezone
from typing import Any

from nexdl.exceptions import ExtractorError
from nexdl.extractors import BlueskyIE, DailymotionIE, GenericIE, InstagramIE, RedditIE, TikTokIE, TwitterIE

from tests.fakes import FakeHttpClient


class TikTokTests(unittest.TestCase):
    def test_item_detail(self) -> None:
        data = {
            "itemInfo": {
                "itemStruct": {
                    "id": "7123456789012345678",
                    "desc": "funny clip",
                    "createTime": 1700000000,
                    "author": {"uniqueId": "alice", "nickname": "Alice"},
                    "video": {
                        "width": 720,
                        "height": 1280,
                        "duration": 15,
                        "bitrateInfo": [
                            {"Bitrate": "1200000", "PlayAddr": {"UrlList": ["https://cdn.tiktok.com/v/1.mp4"]}},
                            {"Bitrate": "800000", "PlayAddr": {"UrlList": ["https://cdn.tiktok.com/v/2.mp4"]}},
                        ],
                    },
                }
            }
        }
        http = FakeHttpClient(json_data=data)
        info = TikTokIE(http=http).extract("https://www.tiktok.com/@alice/video/7123456789012345678")
        self.assertEqual(info.id, "7123456789012345678")
        self.assertEqual(info.title, "funny clip")
        self.assertEqual(len(info.formats), 2)


class InstagramTests(unittest.TestCase):
    def test_json_ld(self) -> None:
        page = """<html><head>
        <script type="application/ld+json">
        {"@type":"VideoObject","headline":"My reel","contentUrl":"https://cdn.instagram.com/v.mp4",
         "thumbnailUrl":"https://cdn.instagram.com/p.jpg","duration":"PT0M30S",
         "uploadDate":"2025-03-12T10:00:00Z",
         "author":{"name":"bob"}}
        </script></head></html>"""
        http = FakeHttpClient(text=page)
        info = InstagramIE(http=http).extract("https://www.instagram.com/reel/ABC123/")
        self.assertEqual(info.title, "My reel")
        self.assertEqual(info.duration, 30)
        self.assertEqual(info.formats[0].ext, "mp4")
        self.assertEqual(info.uploader, "bob")
        self.assertEqual(
            info.timestamp,
            int(datetime(2025, 3, 12, 10, 0, tzinfo=timezone.utc).timestamp()),
        )


class DailymotionTests(unittest.TestCase):
    def test_metadata(self) -> None:
        data = {
            "title": "Demo",
            "duration": 100,
            "qualities": {
                "hd_720": [{"type": "video/mp4", "url": "https://proxy.dailymotion.com/v.mp4"}],
                "sd_240": [{"type": "application/x-mpegURL", "url": "https://proxy.dailymotion.com/v.m3u8"}],
            },
            "posters": {"large": "https://proxy.dailymotion.com/p.jpg"},
        }
        http = FakeHttpClient(json_data=data)
        info = DailymotionIE(http=http).extract("https://www.dailymotion.com/video/x8abcde")
        self.assertEqual(info.title, "Demo")
        self.assertEqual(len(info.formats), 2)
        self.assertEqual(info.formats[1].protocol, "hls")


class RedditTests(unittest.TestCase):
    def test_dedupes_media_sources(self) -> None:
        post = {
            "title": "clip",
            "media": {
                "reddit_video": {
                    "fallback_url": "https://v.mp4",
                    "width": 640, "height": 360, "bitrate": 1000000,
                }
            },
            "secure_media": {
                "reddit_video": {
                    "fallback_url": "https://v.mp4",
                    "width": 640, "height": 360, "bitrate": 1000000,
                }
            },
            "permalink": "/r/x/comments/abc/clip/",
            "thumbnail": "", "author": "bob", "created_utc": 1,
            "url_overridden_by_dest": "",
        }
        http = FakeHttpClient(json_data=[{"data": {"children": [{"data": post}]}}])
        info = RedditIE(http=http).extract(
            "https://www.reddit.com/r/x/comments/abc/clip/"
        )
        self.assertEqual(len(info.formats), 1)


class GenericTests(unittest.TestCase):
    def test_meta_and_video_tag(self) -> None:
        page = """<html><head>
        <meta property="og:title" content=" Example Page ">
        <meta property="og:video" content="https://example.com/media/clip.mp4">
        </head><body><video src="/media/other.mp4"></video></body></html>"""
        http = FakeHttpClient(text=page)
        info = GenericIE(http=http).extract("https://example.com/page")
        self.assertEqual(info.title, "Example Page")
        self.assertEqual(len(info.formats), 2)
        self.assertIn("other.mp4", info.formats[1].url)


class _FailingOnceClient(FakeHttpClient):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.json_calls = 0

    def get_json(self, url: str, **kwargs: Any) -> Any:
        self.json_calls += 1
        if self.json_calls == 1:
            raise ExtractorError("syndication unavailable")
        return super().get_json(url, **kwargs)


FALLBACK_TWEET = {
    "tweet_text": "fallback clip",
    "mediaDetails": [{"url": "https://example.com/clip.mp4"}],
}


class TwitterTests(unittest.TestCase):
    def test_fallback_is_opt_in(self) -> None:
        http = _FailingOnceClient(json_data=FALLBACK_TWEET)
        with self.assertRaisesRegex(ExtractorError, "allow_third_party_fallback"):
            TwitterIE(http=http).extract("https://x.com/user/status/1234567890")
        self.assertEqual(http.json_calls, 1)

        http = _FailingOnceClient(json_data=FALLBACK_TWEET)
        info = TwitterIE(http=http).extract(
            "https://x.com/user/status/1234567890",
            allow_third_party_fallback=True,
        )
        self.assertEqual(info.title, "fallback clip")
        self.assertEqual(http.json_calls, 2)


class BlueskyTests(unittest.TestCase):
    def test_timestamp(self) -> None:
        def handler(url: str) -> Any:
            if "resolveHandle" in url:
                return {"did": "did:plc:test"}
            return {
                "thread": {
                    "post": {
                        "author": {"handle": "alice"},
                        "record": {
                            "text": "video post",
                            "createdAt": "2025-03-12T10:00:00.000Z",
                            "embed": {"video": {"playlist": "https://cdn.bsky.app/x.m3u8"}},
                        },
                    }
                }
            }

        http = FakeHttpClient(handler=handler)
        info = BlueskyIE(http=http).extract("https://bsky.app/profile/alice/post/3labc")
        self.assertEqual(
            info.timestamp,
            int(datetime(2025, 3, 12, 10, 0, tzinfo=timezone.utc).timestamp()),
        )


if __name__ == "__main__":
    unittest.main()
