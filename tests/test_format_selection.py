"""Offline tests split from test_improvements.py, test_phase2.py by subject."""

from __future__ import annotations
import unittest
from typing import Any
from collections.abc import Iterator
from nexdl.downloader import select_formats
from nexdl.extractors.common import InfoExtractor
from nexdl.models import Format, MediaInfo
from nexdl.networking import StreamResponse
from re import Match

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
PAYLOAD = b"video-data"
class _MetaIE(InfoExtractor):
    IE_NAME = "meta-demo"
    _VALID_URL = r"https?://meta\.invalid/(?P<id>\w+)"

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        return MediaInfo(
            id=match.group("id"),
            title="Demo",
            webpage_url=url,
            description="00:00 Intro\n01:02 Topic",
            formats=[Format("https://x/v.mp4", "0")],
        )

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

class SelectorDslTests(unittest.TestCase):
    def setUp(self) -> None:
        self.info = MediaInfo(
            id="x",
            title="t",
            webpage_url="https://x",
            formats=[
                Format("https://x/720.mp4", "a", height=720, ext="mp4", vcodec="avc1", acodec="mp4a", tbr=2000),
                Format("https://x/360.webm", "b", height=360, ext="webm", vcodec="vp9", acodec="mp4a", tbr=800),
                Format("https://x/720.webm", "c", height=720, ext="webm", vcodec="vp9", acodec="mp4a", tbr=1500),
            ],
        )

    def test_multiple_brackets_and_inequality(self) -> None:
        self.assertEqual(select_formats(self.info, "best[height<=720][ext=mp4]")[0].format_id, "a")
        self.assertEqual(select_formats(self.info, "best[height!=720]")[0].format_id, "b")

    def test_slash_fallback(self) -> None:
        chosen = select_formats(self.info, "best[height<=100]/best[height<=720]")
        self.assertEqual(chosen[0].format_id, "a")
