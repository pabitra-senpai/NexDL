import unittest

from nexdl.extractors import DailymotionIE, GenericIE, InstagramIE, TikTokIE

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
         "author":{"name":"bob"}}
        </script></head></html>"""
        http = FakeHttpClient(text=page)
        info = InstagramIE(http=http).extract("https://www.instagram.com/reel/ABC123/")
        self.assertEqual(info.title, "My reel")
        self.assertEqual(info.duration, 30)
        self.assertEqual(info.formats[0].ext, "mp4")
        self.assertEqual(info.uploader, "bob")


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


if __name__ == "__main__":
    unittest.main()
