"""Offline tests split from test_improvements3.py by subject."""

from __future__ import annotations
import os
import tempfile
import unittest
from typing import Any
from unittest.mock import patch
from nexdl.downloader import Downloader
from nexdl.models import Format, MediaInfo
from tests.fakes import FakeHttpClient


class MergeFilterTests(unittest.TestCase):
    def test_aac_filter_added_when_merging(self) -> None:
        info = MediaInfo(
            id="m",
            title="t",
            webpage_url="https://example.com",
            formats=[
                Format("https://x/v.mp4", "v", ext="mp4", vcodec="avc1", acodec="none"),
                Format("https://x/a.m4a", "a", ext="m4a", vcodec="none", acodec="mp4a"),
            ],
        )
        downloader = Downloader(http=FakeHttpClient(), ffmpeg="ffmpeg")

        def fake_store(fmt: Any, path: str, overwrite: bool, progress: Any) -> str:
            with open(path, "wb") as handle:
                handle.write(b"x")
            return path

        def fake_run(command: list[str], **kwargs: Any) -> Any:
            with open(command[-1], "wb") as handle:
                handle.write(b"merged")
            return type("Result", (), {"returncode": 0, "stderr": ""})()

        with tempfile.TemporaryDirectory() as tmp:
            with patch("nexdl.downloader.shutil.which", return_value="/usr/bin/ffmpeg"), patch(
                "nexdl.downloader.subprocess.run", side_effect=fake_run
            ) as run, patch.object(downloader, "_store", side_effect=fake_store):
                downloader.download(info, os.path.join(tmp, "out.mp4"))
            command = run.call_args[0][0]
            self.assertIn("aac_adtstoasc", command)
