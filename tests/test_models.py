"""Offline tests split from test_improvements.py by subject."""

from __future__ import annotations
import unittest
from collections.abc import Iterator
from nexdl.models import Format, MediaInfo
from nexdl.networking import StreamResponse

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

class ModelTests(unittest.TestCase):
    def test_to_dict_is_deep(self) -> None:
        info = MediaInfo(
            id="x",
            title="t",
            webpage_url="https://example.com",
            subtitles={"en": [{"url": "https://example.com/en.vtt"}]},
            formats=[
                Format(
                    "https://example.com/v.mp4",
                    "0",
                    http_headers={"Referer": "https://example.com"},
                )
            ],
        )
        data = info.to_dict()
        data["formats"][0]["http_headers"]["Referer"] = "changed"
        data["subtitles"]["en"][0]["url"] = "changed"
        self.assertEqual(info.formats[0].http_headers["Referer"], "https://example.com")
        self.assertEqual(info.subtitles["en"][0]["url"], "https://example.com/en.vtt")
