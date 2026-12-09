"""Offline tests that broad exceptions no longer hide programming errors."""

from __future__ import annotations

import os
import tempfile
import unittest
from typing import Any
from collections.abc import Iterator

from nexdl.downloader import Downloader
from nexdl.models import Format, MediaInfo
from nexdl.networking import HttpClient, StreamResponse


class _Stream(StreamResponse):
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.status = 200
        self.headers: dict[str, str] = {}
        self.url = "https://example.com/seg.ts"
        self._response = type("_Noop", (), {"close": lambda self: None})()

    def iter_content(self, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
        yield self.payload


class _BuggyClient(HttpClient):
    def get_text(self, url: str, **kwargs: Any) -> str:
        return "#EXTM3U\n#EXTINF:4,\nseg1.ts\n"

    def open(self, url: str, **kwargs: Any) -> StreamResponse:
        raise AttributeError("real programming bug")


class ExceptionNarrowingTests(unittest.TestCase):
    def test_segment_attribute_error_is_not_swallowed(self) -> None:
        info = MediaInfo(
            id="bug", title="bug", webpage_url="https://example.com/p",
            formats=[Format("https://example.com/p.m3u8", "0", protocol="hls")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(AttributeError, "programming bug"):
                Downloader(http=_BuggyClient(), ffmpeg=None).download(
                    info, os.path.join(tmp, "out.mp4")
                )

    def test_cancel_callback_error_is_logged(self) -> None:
        client = HttpClient()
        downloader = Downloader(
            http=client, cancel_check=lambda: 1 / 0, ffmpeg=None
        )
        self.assertFalse(downloader._cancelled())
        self.assertTrue(any("cancel_check failed" in line for line in client.diagnostics or []))


if __name__ == "__main__":
    unittest.main()
