"""Offline regression tests for the robustness/feature update batch."""

from __future__ import annotations

import copy
import http.cookiejar
import os
import tempfile
import unittest
import zlib
from typing import Any, Iterator
from unittest.mock import patch

from nexdl.cli import _field_value, build_parser
from nexdl.downloader import Downloader, select_formats
from nexdl.exceptions import NetworkError
from nexdl.extractors import (
    EXTRACTORS,
    GenericIE,
    YouTubeIE,
    _load_external_extractors,
)
from nexdl.extractors.common import InfoExtractor
from nexdl.extractors.facebook import FacebookIE
from nexdl.models import Format, MediaInfo
from nexdl.networking import HttpClient, StreamResponse
from tests.fakes import FakeHttpClient
from tests.test_youtube import PLAYER_RESPONSE


class _PayloadStream(StreamResponse):
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.status = 200
        self.headers = {"content-length": str(len(payload))}
        self.url = "https://example.com/v.mp4"
        self._response = type("_Noop", (), {"close": lambda self: None})()

    def iter_content(self, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
        for i in range(0, len(self.payload), chunk_size):
            yield self.payload[i : i + chunk_size]


class FacebookRegressionTests(unittest.TestCase):
    def test_json_ld_does_not_crash(self) -> None:
        page = """<html><head>
        <script type="application/ld+json">
        {"@type":"VideoObject","name":"Clip","duration":"PT30S",
         "contentUrl":"https://cdn.example.com/v.mp4"}
        </script></head></html>"""
        info = FacebookIE(http=FakeHttpClient(text=page)).extract(
            "https://www.facebook.com/watch?v=123456789"
        )
        self.assertEqual(info.title, "Clip")
        self.assertEqual(info.duration, 30)
        self.assertEqual(len(info.formats), 1)


class CliRegressionTests(unittest.TestCase):
    def test_print_url_uses_webpage_url(self) -> None:
        info = MediaInfo(
            id="x",
            title="Title",
            webpage_url="https://example.com/watch?v=x",
            formats=[Format("https://cdn.example.com/v.mp4", "0")],
        )
        self.assertEqual(
            _field_value(info, "url", "best"), "https://example.com/watch?v=x"
        )

    def test_subtitle_flags(self) -> None:
        args = build_parser().parse_args(
            ["--write-subs", "--sub-langs", "en,bn", "--sub-format", "vtt", "https://x"]
        )
        self.assertTrue(args.write_subs)
        self.assertEqual(args.sub_langs, "en,bn")
        self.assertEqual(args.sub_format, "vtt")


class NetworkingTests(unittest.TestCase):
    def test_deflate_body_is_decompressed(self) -> None:
        raw = zlib.compress(b"hello deflate")
        self.assertEqual(HttpClient._decode_body(raw, "deflate"), b"hello deflate")

        class _Resp:
            status = 200
            headers = {"Content-Encoding": "deflate", "Content-Type": "text/plain"}

            def read(self) -> bytes:
                return raw

            def geturl(self) -> str:
                return "https://example.com/"

            def __enter__(self) -> "_Resp":
                return self

            def __exit__(self, *args: Any) -> None:
                pass

        with patch("urllib.request.urlopen", return_value=_Resp()):
            self.assertEqual(HttpClient().get_text("https://example.com/"), "hello deflate")

    def test_cookiejar_builds_opener(self) -> None:
        client = HttpClient(cookiejar=http.cookiejar.CookieJar())
        self.assertIsNotNone(client._opener)
        self.assertIsNone(HttpClient()._opener)

    def test_open_honours_per_call_timeout(self) -> None:
        class _Raw:
            status = 200
            headers: dict[str, str] = {}

            def geturl(self) -> str:
                return "https://example.com/"

            def close(self) -> None:
                pass

        with patch.object(HttpClient, "_urlopen", return_value=_Raw()) as mocked:
            HttpClient().open("https://example.com/", timeout=3.5)
        self.assertEqual(mocked.call_args[0][1], 3.5)


class ModelTests(unittest.TestCase):
    def test_to_dict_is_deep(self) -> None:
        info = MediaInfo(
            id="x",
            title="t",
            webpage_url="https://example.com",
            subtitles={"en": [{"url": "https://example.com/en.vtt"}]},
            formats=[
                Format(
                    "https://example.com/v.mp4",
                    "0",
                    http_headers={"Referer": "https://example.com"},
                )
            ],
        )
        data = info.to_dict()
        data["formats"][0]["http_headers"]["Referer"] = "changed"
        data["subtitles"]["en"][0]["url"] = "changed"
        self.assertEqual(info.formats[0].http_headers["Referer"], "https://example.com")
        self.assertEqual(info.subtitles["en"][0]["url"], "https://example.com/en.vtt")


class FormatSelectionRegressionTests(unittest.TestCase):
    def test_best_pairs_separate_streams(self) -> None:
        info = MediaInfo(
            id="x",
            title="t",
            webpage_url="https://example.com",
            formats=[
                Format("https://x/v.mp4", "137", height=1080, vcodec="avc1", acodec="none"),
                Format("https://x/a.m4a", "140", vcodec="none", acodec="mp4a"),
            ],
        )
        chosen = select_formats(info, "best")
        self.assertEqual([f.format_id for f in chosen], ["137", "140"])
        self.assertEqual(len(select_formats(info, "worst")), 2)


class SubtitleTests(unittest.TestCase):
    def test_youtube_caption_tracks(self) -> None:
        response = copy.deepcopy(PLAYER_RESPONSE)
        response["captions"] = {
            "playerCaptionsTracklistRenderer": {
                "captionTracks": [
                    {
                        "baseUrl": "https://www.youtube.com/api/timedtext?v=x&lang=en",
                        "languageCode": "en",
                        "name": {"simpleText": "English"},
                    }
                ]
            }
        }
        info = YouTubeIE(http=FakeHttpClient(post_data=response)).extract(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )
        entry = info.subtitles["en"][0]
        self.assertEqual(entry["ext"], "vtt")
        self.assertTrue(entry["url"].endswith("fmt=vtt"))
        self.assertEqual(entry["name"], "English")

    def test_downloader_writes_subtitles(self) -> None:
        class _SubClient(FakeHttpClient):
            def open(
                self,
                url: str,
                headers: dict[str, str] | None = None,
                method: str = "GET",
                start: int = 0,
                timeout: float | None = None,
            ) -> StreamResponse:
                return _PayloadStream(b"video")

        info = MediaInfo(
            id="s1",
            title="Subs",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/v.mp4", "0", ext="mp4")],
            subtitles={"en": [{"url": "https://example.com/en.vtt", "ext": "vtt"}]},
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "clip.mp4")
            Downloader(http=_SubClient(text="WEBVTT\n"), ffmpeg=None).download(
                info, path, subtitles=True
            )
            subtitle_path = path.rpartition(".")[0] + ".en.vtt"
            with open(subtitle_path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "WEBVTT\n")

            path2 = os.path.join(tmp, "skip.mp4")
            Downloader(http=_SubClient(text="WEBVTT\n"), ffmpeg=None).download(
                info, path2, subtitles=True, sub_langs=["fr"]
            )
            self.assertFalse(os.path.exists(path2.rpartition(".")[0] + ".en.vtt"))


class PluginTests(unittest.TestCase):
    def test_external_extractors_load_before_generic(self) -> None:
        class _PluginIE(InfoExtractor):
            IE_NAME = "plugin"

            def _extract(self, match: Any, url: str, **opts: Any) -> MediaInfo:
                return MediaInfo(id="x", title="t", webpage_url=url)

        class _EP:
            def __init__(self, obj: Any) -> None:
                self.obj = obj

            def load(self) -> Any:
                return self.obj

        loaded = _load_external_extractors(
            [_EP(_PluginIE), _EP(YouTubeIE), _EP("not an extractor")]
        )
        self.assertEqual(loaded, [_PluginIE])
        self.assertIs(EXTRACTORS[-1], GenericIE)


class SegmentRetryTests(unittest.TestCase):
    def test_flaky_segment_is_retried(self) -> None:
        class _FlakyClient(HttpClient):
            def __init__(self) -> None:
                super().__init__()
                self.attempts = 0

            def get_text(self, url: str, **kwargs: Any) -> str:
                return "#EXTM3U\nseg1.ts\n"

            def open(
                self,
                url: str,
                headers: dict[str, str] | None = None,
                method: str = "GET",
                start: int = 0,
                timeout: float | None = None,
            ) -> StreamResponse:
                self.attempts += 1
                if self.attempts <= 2:
                    raise NetworkError("temporary failure")
                return _PayloadStream(b"OK")

        info = MediaInfo(
            id="r1",
            title="Retry",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/p.m3u8", "0", ext="m3u8", protocol="hls")],
        )
        client = _FlakyClient()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "retry.mp4")
            Downloader(http=client, ffmpeg=None).download(info, path)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), b"OK")
        self.assertEqual(client.attempts, 3)


if __name__ == "__main__":
    unittest.main()
