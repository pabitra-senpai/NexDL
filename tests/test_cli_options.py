"""Offline tests split from test_improvements.py by subject."""

from __future__ import annotations
import unittest
from collections.abc import Iterator
from nexdl.cli import _field_value, build_parser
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

class CliRegressionTests(unittest.TestCase):
    def test_print_url_uses_webpage_url(self) -> None:
        info = MediaInfo(
            id="x",
            title="Title",
            webpage_url="https://example.com/watch?v=x",
            formats=[Format("https://cdn.example.com/v.mp4", "0")],
        )
        self.assertEqual(
            _field_value(info, "url", "best"), "https://example.com/watch?v=x"
        )

    def test_subtitle_flags(self) -> None:
        args = build_parser().parse_args(
            ["--write-subs", "--sub-langs", "en,bn", "--sub-format", "vtt", "https://x"]
        )
        self.assertTrue(args.write_subs)
        self.assertEqual(args.sub_langs, "en,bn")
        self.assertEqual(args.sub_format, "vtt")
