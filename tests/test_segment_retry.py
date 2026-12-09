"""Offline tests split from test_improvements.py by subject."""

from __future__ import annotations
import os
import tempfile
import unittest
from typing import Any
from collections.abc import Iterator
from nexdl.downloader import Downloader
from nexdl.exceptions import NetworkError
from nexdl.models import Format, MediaInfo
from nexdl.networking import HttpClient, StreamResponse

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
