"""Offline tests split from test_phase2.py by subject."""

from __future__ import annotations
import os
import tempfile
import unittest
from typing import Any
from re import Match
from unittest.mock import patch
from nexdl.cli import build_parser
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

class PostprocessTests(unittest.TestCase):
    def test_metadata_and_convert(self) -> None:
        info = MediaInfo(
            id="p",
            title="T",
            webpage_url="https://x",
            uploader="Channel",
            chapters=[{"start_time": 0, "end_time": 5, "title": "Intro"}],
            formats=[Format("https://x/v.mp4", "0", ext="mp4")],
        )
        commands: list[list[str]] = []

        def fake_run(command: list[str], **kwargs: Any) -> Any:
            commands.append(command)
            with open(command[-1], "wb") as handle:
                handle.write(b"processed")
            return type("Result", (), {"returncode": 0, "stderr": ""})()

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "v.mp4")
            with patch("nexdl.downloader.shutil.which", return_value="/usr/bin/ffmpeg"), patch(
                "nexdl.downloader.subprocess.run", side_effect=fake_run
            ):
                Downloader(http=_StreamClient(PAYLOAD), ffmpeg="ffmpeg").download(
                    info, path, add_metadata=True, convert_format="mkv"
                )
            self.assertTrue(os.path.exists(path.rpartition(".")[0] + ".mkv"))
            self.assertTrue(any("-map_chapters" in command for command in commands))

    def test_flags_parse(self) -> None:
        args = build_parser().parse_args(
            [
                "--write-info-json", "--write-thumbnail", "--write-description",
                "--add-metadata", "--embed-thumbnail", "--convert-format", "mkv",
                "https://x",
            ]
        )
        self.assertTrue(args.add_metadata and args.embed_thumbnail)
        self.assertEqual(args.convert_format, "mkv")
