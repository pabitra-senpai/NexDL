"""Offline tests for Phase 2 (post-processing, sidecars, selector DSL)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from typing import Any, Match
from unittest.mock import patch

from nexdl.cli import build_parser
from nexdl.downloader import Downloader, select_formats
from nexdl.extractors.common import InfoExtractor
from nexdl.models import Format, MediaInfo
from nexdl.utils import parse_chapters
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


class ChapterTests(unittest.TestCase):
    def test_parse_and_populate(self) -> None:
        chapters = parse_chapters("00:00 Intro\n01:02 Topic")
        self.assertEqual(chapters[0]["title"], "Intro")
        self.assertEqual(chapters[0]["end_time"], 62)
        info = _MetaIE().extract("https://meta.invalid/x")
        self.assertEqual(len(info.chapters), 2)
        self.assertEqual(info.chapters[1]["start_time"], 62)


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


if __name__ == "__main__":
    unittest.main()
