"""Offline tests split from test_phase2.py by subject."""

from __future__ import annotations
import unittest
from typing import Any
from re import Match
from nexdl.extractors.common import InfoExtractor
from nexdl.models import Format, MediaInfo
from nexdl.utils import parse_chapters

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

class ChapterTests(unittest.TestCase):
    def test_parse_and_populate(self) -> None:
        chapters = parse_chapters("00:00 Intro\n01:02 Topic")
        self.assertEqual(chapters[0]["title"], "Intro")
        self.assertEqual(chapters[0]["end_time"], 62)
        info = _MetaIE().extract("https://meta.invalid/x")
        self.assertEqual(len(info.chapters), 2)
        self.assertEqual(info.chapters[1]["start_time"], 62)
