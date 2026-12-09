"""Offline tests split from test_improvements.py by subject."""

from __future__ import annotations
import http.cookiejar
import unittest
import zlib
from typing import Any
from collections.abc import Iterator
from unittest.mock import patch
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

class NetworkingTests(unittest.TestCase):
    def test_deflate_body_is_decompressed(self) -> None:
        raw = zlib.compress(b"hello deflate")
        self.assertEqual(HttpClient._decode_body(raw, "deflate"), b"hello deflate")

        class _Resp:
            status = 200
            headers = {"Content-Encoding": "deflate", "Content-Type": "text/plain"}

            def read(self) -> bytes:
                return raw

            def geturl(self) -> str:
                return "https://example.com/"

            def __enter__(self) -> _Resp:
                return self

            def __exit__(self, *args: Any) -> None:
                pass

        with patch("urllib.request.urlopen", return_value=_Resp()):
            self.assertEqual(HttpClient().get_text("https://example.com/"), "hello deflate")

    def test_cookiejar_builds_opener(self) -> None:
        client = HttpClient(cookiejar=http.cookiejar.CookieJar())
        self.assertIsNotNone(client._opener)
        self.assertIsNone(HttpClient()._opener)

    def test_open_honours_per_call_timeout(self) -> None:
        class _Raw:
            status = 200
            headers: dict[str, str] = {}

            def geturl(self) -> str:
                return "https://example.com/"

            def close(self) -> None:
                pass

        with patch.object(HttpClient, "_urlopen", return_value=_Raw()) as mocked:
            HttpClient().open("https://example.com/", timeout=3.5)
        self.assertEqual(mocked.call_args[0][1], 3.5)
