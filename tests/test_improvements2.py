"""Offline regression tests for the 0.2.0 feature batch."""

from __future__ import annotations

import copy
import os
import tempfile
import unittest
from typing import Any
from unittest.mock import patch

from nexdl import __version__, extract_playlist, is_playlist_url
from nexdl.cli import _Archive, build_parser, main
from nexdl.downloader import Downloader
from nexdl.exceptions import DownloadError
from nexdl.extractors.twitter import TwitterIE
from nexdl.extractors.youtube import YouTubeIE
from nexdl.models import Format, MediaInfo
from nexdl.networking import HttpClient, StreamResponse
from tests.fakes import FakeHttpClient
from tests.test_improvements import _PayloadStream
from tests.test_youtube import PLAYER_RESPONSE


class _SubClient(FakeHttpClient):
    def __init__(self, texts: dict[str, str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.texts = texts

    def get_text(self, url: str, **kwargs: Any) -> str:
        self.calls.append(("GET", url, kwargs))
        return self.texts.get(url, self.text)

    def open(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        method: str = "GET",
        start: int = 0,
        timeout: float | None = None,
    ) -> StreamResponse:
        return _PayloadStream(b"video")


class SubtitleRegressionTests(unittest.TestCase):
    def test_duplicate_languages_get_numbered_files(self) -> None:
        info = MediaInfo(
            id="x",
            title="t",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/v.mp4", "0", ext="mp4")],
            subtitles={
                "en": [
                    {"url": "https://example.com/a.vtt", "ext": "vtt"},
                    {"url": "https://example.com/b.vtt", "ext": "vtt"},
                ]
            },
        )
        client = _SubClient(
            {
                "https://example.com/v.mp4": "",
                "https://example.com/a.vtt": "A",
                "https://example.com/b.vtt": "B",
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "clip.mp4")
            downloader = Downloader(http=client, ffmpeg=None)
            downloader.download(info, path, subtitles=True)
            base = path.rpartition(".")[0]
            with open(base + ".en.vtt", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "A")
            with open(base + ".en.2.vtt", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "B")
            self.assertEqual(
                [os.path.basename(p) for p in downloader.last_subtitles],
                ["clip.en.vtt", "clip.en.2.vtt"],
            )

    def test_caption_name_as_runs_list(self) -> None:
        response = copy.deepcopy(PLAYER_RESPONSE)
        response["captions"] = {
            "playerCaptionsTracklistRenderer": {
                "captionTracks": [
                    {
                        "baseUrl": "https://www.youtube.com/api/timedtext?v=x&lang=bn",
                        "languageCode": "bn",
                        "name": [{"text": "Bangla"}, {"text": " (auto)"}],
                    }
                ]
            }
        }
        info = YouTubeIE(http=FakeHttpClient(post_data=response)).extract(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )
        self.assertEqual(info.subtitles["bn"][0]["name"], "Bangla (auto)")


class CliRegressionTests(unittest.TestCase):
    def test_new_flags_parse(self) -> None:
        args = build_parser().parse_args(
            [
                "--list-extractors", "--flat-playlist", "--playlist-end", "2",
                "--download-archive", "done.txt", "--no-playlist",
                "--proxy", "http://127.0.0.1:8080", "--cookies", "cookies.txt",
                "--add-headers", "X-Test:one", "--add-headers", "X-Other:two",
                "--sleep-requests", "0.5", "https://x",
            ]
        )
        self.assertTrue(args.list_extractors and args.flat_playlist)
        self.assertEqual(args.playlist_end, 2)
        self.assertEqual(args.download_archive, "done.txt")
        self.assertEqual(args.add_headers, ["X-Test:one", "X-Other:two"])
        self.assertEqual(args.sleep_requests, 0.5)

    def test_list_extractors_exits_early(self) -> None:
        with patch("builtins.print") as printed:
            code = main(["--list-extractors"])
        self.assertEqual(code, 0)
        self.assertIn("youtube", printed.call_args[0][0])

    def test_cookies_and_proxy_flags_build_client(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cookie_path = os.path.join(tmp, "cookies.txt")
            with open(cookie_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "# Netscape HTTP Cookie File\n"
                    "# http://www.netscape.com/newsref/std/cookie_spec.html\n"
                    ".example.com\tTRUE\t/\tFALSE\t0\tsid\tvalue\n"
                )
            with patch("nexdl.cli._process", return_value=0) as processed:
                code = main(
                    [
                        "--cookies", cookie_path,
                        "--proxy", "http://127.0.0.1:8080",
                        "https://example.com/watch?v=dQw4w9WgXcQ",
                    ]
                )
            self.assertEqual(code, 0)
            http = processed.call_args[0][2]
            self.assertEqual(http.proxies["https"], "http://127.0.0.1:8080")
            self.assertIsNotNone(http.cookiejar)

    def test_archive_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "done.txt")
            archive = _Archive(path)
            archive.load()
            archive.add("abc")
            restored = _Archive(path)
            restored.load()
            self.assertTrue(restored.has("abc"))


class PlaylistTests(unittest.TestCase):
    RESPONSE = {
        "contents": {
            "twoColumnBrowseResultsRenderer": {
                "tabs": [
                    {
                        "tabRenderer": {
                            "content": {
                                "sectionListRenderer": {
                                    "contents": [
                                        {
                                            "itemSectionRenderer": {
                                                "contents": [
                                                    {
                                                        "playlistVideoRenderer": {
                                                            "videoId": "aaaaaaaaaaa",
                                                            "title": {"runs": [{"text": "One"}]},
                                                        }
                                                    },
                                                    {
                                                        "playlistVideoRenderer": {
                                                            "videoId": "bbbbbbbbbbb",
                                                            "title": {"simpleText": "Two"},
                                                        }
                                                    },
                                                ]
                                            }
                                        }
                                    ]
                                }
                            }
                        }
                    }
                ]
            }
        }
    }

    def test_routing_and_flat_entries(self) -> None:
        self.assertTrue(is_playlist_url("https://www.youtube.com/playlist?list=PL123"))
        self.assertTrue(is_playlist_url("https://www.youtube.com/@somechannel"))
        self.assertFalse(is_playlist_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))

        http = FakeHttpClient(post_data=self.RESPONSE)
        info = extract_playlist(
            "https://www.youtube.com/playlist?list=PL123", http=http, playlist_end=1
        )
        self.assertEqual(info.id, "PL123")
        self.assertEqual(len(info.entries), 1)
        self.assertEqual(info.entries[0]["title"], "One")
        self.assertIn("playlist?key=", http.calls[-1][1])


class EncryptedHlsTests(unittest.TestCase):
    PLAYLIST = (
        "#EXTM3U\n"
        '#EXT-X-KEY:METHOD=AES-128,URI="key.bin"\n'
        "#EXTINF:4,\nseg1.ts\n"
    )

    class _Client(FakeHttpClient):
        def get_text(self, url: str, **kwargs: Any) -> str:
            return EncryptedHlsTests.PLAYLIST

        def open(
            self,
            url: str,
            headers: dict[str, str] | None = None,
            method: str = "GET",
            start: int = 0,
            timeout: float | None = None,
        ) -> StreamResponse:
            return _PayloadStream(b"abc")

    def test_decrypt_callback_and_rejection(self) -> None:
        info = MediaInfo(
            id="e1",
            title="Enc",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/p.m3u8", "0", ext="m3u8", protocol="hls")],
        )
        seen: list[dict[str, str]] = []

        def decrypt(data: bytes, attrs: dict[str, str]) -> bytes:
            seen.append(attrs)
            return bytes(byte ^ 1 for byte in data)

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "enc.mp4")
            Downloader(http=self._Client(), ffmpeg=None, decrypt_segment=decrypt).download(
                info, path
            )
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), b"`cb")
            self.assertEqual(seen[0]["URI"], "https://example.com/key.bin")

            with self.assertRaisesRegex(
                DownloadError, "decrypt_segment|AES-128|decryption"
            ):
                Downloader(http=self._Client(), ffmpeg=None).download(
                    info, os.path.join(tmp, "reject.mp4")
                )


class TwitterGuestTests(unittest.TestCase):
    class _Client(FakeHttpClient):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            self.seen: list[str] = []

        def get_json(self, url: str, **kwargs: Any) -> Any:
            self.seen.append(url)
            return {
                "video": {
                    "variants": [
                        {
                            "src": "https://example.com/clip.mp4",
                            "type": "video/mp4",
                            "bitrate": 1000,
                        }
                    ]
                }
            }

        def post_json(self, url: str, payload: Any, **kwargs: Any) -> Any:
            self.seen.append(url)
            return {"guest_token": "guest-123"}

    def test_guest_token_uses_caller_bearer(self) -> None:
        http = self._Client()
        info = TwitterIE(http=http).extract(
            "https://x.com/user/status/1234567890", twitter_bearer="caller-token"
        )
        self.assertEqual(len(info.formats), 1)
        self.assertTrue(any("activate" in url for url in http.seen))
        self.assertTrue(any("token=guest-123" in url for url in http.seen))


class YoutubeFallbackTests(unittest.TestCase):
    class _Client(FakeHttpClient):
        def __init__(self) -> None:
            super().__init__()
            self.calls_count = 0

        def post_json(self, url: str, payload: Any, **kwargs: Any) -> Any:
            self.calls_count += 1
            if self.calls_count == 1:
                return {"playabilityStatus": {"status": "ERROR", "reason": "temporary"}}
            return PLAYER_RESPONSE

    def test_recoverable_error_tries_next_client(self) -> None:
        http = self._Client()
        info = YouTubeIE(http=http).extract("https://youtu.be/dQw4w9WgXcQ")
        self.assertEqual(http.calls_count, 2)
        self.assertEqual(info.id, "dQw4w9WgXcQ")


class HygieneTests(unittest.TestCase):
    def test_version_and_typed_marker(self) -> None:
        self.assertEqual(__version__, "0.3.1")
        import nexdl

        marker = os.path.join(os.path.dirname(nexdl.__file__), "py.typed")
        self.assertTrue(os.path.exists(marker))

    def test_sleep_requests_is_honoured(self) -> None:
        class _Resp:
            status = 200
            headers: dict[str, str] = {}

            def read(self) -> bytes:
                return b"ok"

            def geturl(self) -> str:
                return "https://example.com/"

            def __enter__(self) -> "_Resp":
                return self

            def __exit__(self, *args: Any) -> None:
                pass

        with patch("urllib.request.urlopen", return_value=_Resp()), patch(
            "nexdl.networking.time.sleep"
        ) as slept:
            HttpClient(sleep_requests=0.25).get_text("https://example.com/")
        slept.assert_called_once_with(0.25)


if __name__ == "__main__":
    unittest.main()
