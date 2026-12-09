"""Offline tests for SoundCloud, Twitch and Bilibili extractors."""

from __future__ import annotations

import unittest
from typing import Any

from nexdl.extractors import BilibiliIE, SoundCloudIE, TwitchIE
from nexdl.extractors import get_extractor
from tests.fakes import FakeHttpClient


class SoundCloudTests(unittest.TestCase):
    def test_track(self) -> None:
        def handler(url: str) -> Any:
            if "oembed" in url:
                return {
                    "title": "Cool Track",
                    "author_name": "DJ Test",
                    "thumbnail_url": "https://cdn.soundcloud.com/art.jpg",
                }
            return '<script>{"url":"https://cdn.soundcloud.com/track.mp3"}</script>'

        http = FakeHttpClient(handler=handler)
        info = SoundCloudIE(http=http).extract(
            "https://soundcloud.com/dj-test/cool-track"
        )
        self.assertEqual(info.title, "Cool Track")
        self.assertEqual(info.uploader, "DJ Test")
        self.assertEqual(info.extractor, "soundcloud")
        self.assertTrue(any(f.ext == "mp3" for f in info.formats))


class TwitchTests(unittest.TestCase):
    def test_vod(self) -> None:
        post_data = {
            "data": {
                "video": {
                    "title": "My Stream",
                    "durationSeconds": 3600,
                    "thumbnailURLs": ["https://cdn.twitch.tv/thumb.jpg"],
                    "creator": {"displayName": "Streamer"},
                    "playbackURLs": [
                        {"url": "https://cdn.twitch.tv/vod.m3u8", "mimeType": "application/x-mpegURL"}
                    ],
                }
            }
        }
        http = FakeHttpClient(post_data=post_data)
        info = TwitchIE(http=http).extract("https://www.twitch.tv/videos/12345")
        self.assertEqual(info.title, "My Stream")
        self.assertEqual(info.duration, 3600)
        self.assertEqual(info.formats[0].protocol, "hls")
        self.assertEqual(info.extractor, "twitch")

    def test_clip(self) -> None:
        post_data = {
            "data": {
                "clip": {
                    "title": "Funny Clip",
                    "durationSeconds": 30,
                    "thumbnailURL": "https://cdn.twitch.tv/clip.jpg",
                    "broadcaster": {"displayName": "Streamer"},
                    "videoQualities": [
                        {"quality": "1080p", "sourceURL": "https://cdn.twitch.tv/clip.mp4"}
                    ],
                }
            }
        }
        http = FakeHttpClient(post_data=post_data)
        info = TwitchIE(http=http).extract("https://www.twitch.tv/streamer/clip/Abc123")
        self.assertEqual(info.title, "Funny Clip")
        self.assertGreaterEqual(len(info.formats), 2)
        self.assertTrue(any(f.is_audio_only for f in info.formats))


class BilibiliTests(unittest.TestCase):
    def test_video(self) -> None:
        def handler(url: str) -> Any:
            if "view" in url:
                return {
                    "data": {
                        "aid": 12345,
                        "title": "Bili Video",
                        "duration": 600,
                        "pic": "https://cdn.bilibili.com/pic.jpg",
                        "owner": {"name": "Uploader"},
                    }
                }
            if "playurl" in url:
                return {
                    "data": {
                        "durl": [
                            {"url": "https://cdn.bilibili.com/v1.mp4", "bandwidth": 1000000},
                            {"url": "https://cdn.bilibili.com/v2.mp4", "bandwidth": 500000},
                        ]
                    }
                }
            return {}

        http = FakeHttpClient(handler=handler)
        info = BilibiliIE(http=http).extract("https://www.bilibili.com/video/BV1xx411c7mD")
        self.assertEqual(info.title, "Bili Video")
        self.assertEqual(info.duration, 600)
        self.assertEqual(len(info.formats), 2)
        self.assertEqual(info.extractor, "bilibili")

    def test_av_id(self) -> None:
        def handler(url: str) -> Any:
            if "view" in url:
                return {"data": {"title": "AV Video", "duration": 10, "owner": {}}}
            return {"data": {"durl": [{"url": "https://cdn.bilibili.com/v.mp4"}]}}

        info = BilibiliIE(http=FakeHttpClient(handler=handler)).extract(
            "https://www.bilibili.com/video/av12345"
        )
        self.assertEqual(info.title, "AV Video")
        self.assertEqual(info.id, "12345")


class RoutingTests(unittest.TestCase):
    def test_new_extractors_route(self) -> None:
        self.assertEqual(
            get_extractor("https://soundcloud.com/a/b").IE_NAME, "soundcloud"
        )
        self.assertEqual(
            get_extractor("https://www.twitch.tv/videos/1").IE_NAME, "twitch"
        )
        self.assertEqual(
            get_extractor("https://www.bilibili.com/video/BV1xx411c7mD").IE_NAME,
            "bilibili",
        )


if __name__ == "__main__":
    unittest.main()
