"""Offline tests split from test_improvements.py by subject."""

from __future__ import annotations
import unittest
from collections.abc import Iterator
from nexdl.extractors.facebook import FacebookIE
from nexdl.networking import StreamResponse
from tests.fakes import FakeHttpClient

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

class FacebookRegressionTests(unittest.TestCase):
    def test_json_ld_does_not_crash(self) -> None:
        page = """<html><head>
        <script type="application/ld+json">
        {"@type":"VideoObject","name":"Clip","duration":"PT30S",
         "contentUrl":"https://cdn.example.com/v.mp4"}
        </script></head></html>"""
        info = FacebookIE(http=FakeHttpClient(text=page)).extract(
            "https://www.facebook.com/watch?v=123456789"
        )
        self.assertEqual(info.title, "Clip")
        self.assertEqual(info.duration, 30)
        self.assertEqual(len(info.formats), 1)
