"""Offline tests split from test_phase2.py by subject."""

from __future__ import annotations
import json
import os
import tempfile
import unittest
from typing import Any
from re import Match
from nexdl.downloader import Downloader
from nexdl.extractors.common import InfoExtractor
from nexdl.models import Format, MediaInfo
from tests.test_downloader import _StreamClient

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

class SidecarTests(unittest.TestCase):
    def test_info_json_description_thumbnail(self) -> None:
        class _Client(_StreamClient):
            def get(self, url: str, **kwargs: Any) -> Any:
                return type(
                    "Resp",
                    (),
                    {
                        "content": b"JPEG",
                        "status": 200,
                        "headers": {},
                        "text": lambda self, *a: "x",
                        "json": lambda self: {},
                    },
                )()

        info = MediaInfo(
            id="s",
            title="t",
            webpage_url="https://x",
            description="a description",
            thumbnail="https://x/cover.jpg",
            formats=[Format("https://x/v.mp4", "0", ext="mp4")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "v.mp4")
            dl = Downloader(http=_Client(PAYLOAD), ffmpeg=None)
            dl.download(
                info,
                path,
                write_info_json=True,
                write_description=True,
                write_thumbnail=True,
            )
            base = path.rpartition(".")[0]
            with open(base + ".info.json", encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["title"], "t")
            with open(base + ".description", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "a description")
            with open(base + ".jpg", "rb") as handle:
                self.assertEqual(handle.read(), b"JPEG")
            self.assertEqual(len(dl.last_sidecars), 3)
