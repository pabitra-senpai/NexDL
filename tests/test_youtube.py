import unittest
from datetime import datetime, timezone
from typing import Any

from nexdl.exceptions import ExtractorError
from nexdl.extractors import YouTubeIE

from tests.fakes import FakeHttpClient

PLAYER_RESPONSE = {
    "playabilityStatus": {"status": "OK"},
    "videoDetails": {
        "videoId": "dQw4w9WgXcQ",
        "title": "Never Gonna Give You Up",
        "author": "Rick Astley",
        "lengthSeconds": "212",
        "shortDescription": "Official video",
        "thumbnail": {"thumbnails": [{"url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"}]},
    },
    "microformat": {
        "playerMicroformatRenderer": {
            "title": "Never Gonna Give You Up",
            "uploadDate": "2025-03-12T10:00:00Z",
        }
    },
    "streamingData": {
        "formats": [
            {
                "itag": 18,
                "url": "https://rr1---sn.example.googlevideo.com/videoplayback?n=xx",
                "mimeType": 'video/mp4; codecs="avc1.42001E, mp4a.40.2"',
                "width": 640,
                "height": 360,
                "bitrate": 800000,
                "contentLength": "1000000",
                "qualityLabel": "360p",
            }
        ],
        "adaptiveFormats": [
            {
                "itag": 140,
                "url": "https://rr1---sn.example.googlevideo.com/audioplayback?n=xx",
                "mimeType": 'audio/mp4; codecs="mp4a.40.2"',
                "bitrate": 128000,
                "contentLength": "300000",
            }
        ],
    },
}


class _FallbackClient(FakeHttpClient):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.post_calls = 0

    def post_json(self, url: str, payload: Any, **kwargs: Any) -> Any:
        self.calls.append(("POST", url, payload))
        self.post_calls += 1
        if self.post_calls == 1:
            return {"playabilityStatus": {"status": "LOGIN_REQUIRED", "reason": "Sign in"}}
        return PLAYER_RESPONSE


class YouTubeTests(unittest.TestCase):
    def test_extract(self) -> None:
        http = FakeHttpClient(
            text='"INNERTUBE_API_KEY":"TEST_KEY","VISITOR_DATA":"visitor123"',
            post_data=PLAYER_RESPONSE,
        )
        info = YouTubeIE(http=http).extract("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(info.id, "dQw4w9WgXcQ")
        self.assertEqual(info.title, "Never Gonna Give You Up")
        self.assertEqual(info.duration, 212)
        self.assertEqual(
            info.timestamp,
            int(datetime(2025, 3, 12, 10, 0, tzinfo=timezone.utc).timestamp()),
        )
        self.assertEqual(len(info.formats), 2)
        self.assertTrue(info.formats[0].is_video_only is False)
        self.assertTrue(info.formats[1].is_audio_only)
        self.assertIn("key=TEST_KEY", http.calls[-1][1])

    def test_client_fallback(self) -> None:
        http = _FallbackClient(text='"INNERTUBE_API_KEY":"TEST_KEY"')
        info = YouTubeIE(http=http).extract("https://youtu.be/dQw4w9WgXcQ")
        self.assertEqual(http.post_calls, 2)
        payload = http.calls[-1][2]
        self.assertEqual(payload["context"]["client"]["clientName"], "IOS")
        self.assertEqual(info.id, "dQw4w9WgXcQ")

    def test_playability_error(self) -> None:
        http = FakeHttpClient(post_data={"playabilityStatus": {"status": "LOGIN_REQUIRED", "reason": "Sign in"}})
        with self.assertRaises(ExtractorError):
            YouTubeIE(http=http).extract("https://youtu.be/dQw4w9WgXcQ")

    def test_ciphered_formats(self) -> None:
        response = {
            "playabilityStatus": {"status": "OK"},
            "videoDetails": {"videoId": "dQw4w9WgXcQ", "title": "t"},
            "streamingData": {"formats": [{"itag": 18, "signatureCipher": "s=abc&sp=sig&url=https://x"}]},
        }
        http = FakeHttpClient(post_data=response)
        with self.assertRaises(ExtractorError):
            YouTubeIE(http=http).extract("https://youtu.be/dQw4w9WgXcQ")

    def test_ciphered_formats_with_callback(self) -> None:
        response = {
            "playabilityStatus": {"status": "OK"},
            "videoDetails": {"videoId": "dQw4w9WgXcQ", "title": "t"},
            "streamingData": {
                "formats": [
                    {
                        "itag": 18,
                        "signatureCipher": "s=abc&sp=sig&url=https%3A%2F%2Fx%2Fv.mp4",
                    }
                ]
            },
        }
        http = FakeHttpClient(post_data=response)
        seen: list[int] = []

        def decipher(entry: dict) -> str:
            seen.append(entry["itag"])
            return "https://x/videoplayback?sig=ok"

        info = YouTubeIE(http=http).extract(
            "https://youtu.be/dQw4w9WgXcQ", format_decipher=decipher
        )
        self.assertEqual(seen, [18])
        self.assertEqual(info.formats[0].url, "https://x/videoplayback?sig=ok")

    def test_ciphered_formats_with_legacy_callback(self) -> None:
        response = {
            "playabilityStatus": {"status": "OK"},
            "videoDetails": {"videoId": "dQw4w9WgXcQ", "title": "t"},
            "streamingData": {
                "formats": [
                    {"itag": 18, "signatureCipher": "s=abc&sp=sig&url=https://x"}
                ]
            },
        }
        http = FakeHttpClient(post_data=response)

        def decipher(url: str, cipher: str) -> str:
            self.assertIn("s=abc", cipher)
            return "https://x/videoplayback?sig=legacy"

        info = YouTubeIE(http=http).extract(
            "https://youtu.be/dQw4w9WgXcQ", format_decipher=decipher
        )
        self.assertEqual(info.formats[0].url, "https://x/videoplayback?sig=legacy")


if __name__ == "__main__":
    unittest.main()
