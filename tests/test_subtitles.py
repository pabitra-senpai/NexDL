"""Offline tests split from test_improvements.py, test_improvements2.py, test_improvements3.py by subject."""

from __future__ import annotations
import copy
import os
import tempfile
import unittest
from typing import Any, Iterator
from nexdl.downloader import Downloader
from nexdl.extractors import GenericIE, YouTubeIE
from nexdl.models import Format, MediaInfo
from nexdl.networking import StreamResponse
from tests.fakes import FakeHttpClient
from tests.test_youtube import PLAYER_RESPONSE
from typing import Any
from nexdl.downloader import Downloader
from nexdl.extractors.youtube import YouTubeIE
from tests.test_networking import _PayloadStream
from nexdl.extractors.generic import GenericIE
from nexdl.extractors.vimeo import VimeoIE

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

class MoreSubtitleSourcesTests(unittest.TestCase):
    def test_vimeo_text_tracks(self) -> None:
        data = {
            "request": {
                "files": {
                    "progressive": [{"url": "https://cdn.vimeo.com/v.mp4", "quality": "hd"}],
                    "textTracks": [
                        {
                            "url": "https://cdn.vimeo.com/en.vtt",
                            "language": "en",
                            "label": "English",
                        }
                    ],
                }
            },
            "video": {"title": "V"},
        }
        info = VimeoIE(http=FakeHttpClient(json_data=data)).extract(
            "https://vimeo.com/12345"
        )
        self.assertEqual(info.subtitles["en"][0]["name"], "English")

    def test_generic_track_tag(self) -> None:
        page = """<html><body>
          <video src="/media/v.mp4"></video>
          <track src="/subs/en.vtt" srclang="en" label="English">
        </body></html>"""
        info = GenericIE(http=FakeHttpClient(text=page)).extract(
            "https://example.com/page"
        )
        self.assertEqual(info.subtitles["en"][0]["url"], "https://example.com/subs/en.vtt")


class SubtitleLanguageTests(unittest.TestCase):
    def test_prefix_match(self) -> None:
        info = MediaInfo(
            id="s",
            title="t",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/v.mp4", "0", ext="mp4")],
            subtitles={
                "en-US": [{"url": "https://example.com/en.vtt", "ext": "vtt"}],
                "fr": [{"url": "https://example.com/fr.vtt", "ext": "vtt"}],
            },
        )
        client = _SubClient({"https://example.com/en.vtt": "EN"})
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.mp4")
            dl = Downloader(http=client, ffmpeg=None)
            dl.download(info, path, subtitles=True, sub_langs=["en"])
            self.assertTrue(os.path.exists(path.rpartition(".")[0] + ".en-US.vtt"))
            self.assertEqual(len(dl.last_subtitles), 1)
