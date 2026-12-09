"""Offline tests split from test_improvements2.py by subject."""

from __future__ import annotations
import os
import tempfile
import unittest
from typing import Any
from unittest.mock import patch
from nexdl.cli import _Archive, build_parser, main
from nexdl.networking import StreamResponse
from tests.fakes import FakeHttpClient
from tests.test_networking import _PayloadStream

class _SubClient(FakeHttpClient):
    def __init__(self, texts: dict[str, str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.texts = texts

    def get_text(self, url: str, **kwargs: Any) -> str:
        self.calls.append(("GET", url, kwargs))
        return self.texts.get(url, self.text)

    def open(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        method: str = "GET",
        start: int = 0,
        timeout: float | None = None,
    ) -> StreamResponse:
        return _PayloadStream(b"video")

class CliRegressionTests(unittest.TestCase):
    def test_new_flags_parse(self) -> None:
        args = build_parser().parse_args(
            [
                "--list-extractors", "--flat-playlist", "--playlist-end", "2",
                "--download-archive", "done.txt", "--no-playlist",
                "--proxy", "http://127.0.0.1:8080", "--cookies", "cookies.txt",
                "--add-headers", "X-Test:one", "--add-headers", "X-Other:two",
                "--sleep-requests", "0.5", "https://x",
            ]
        )
        self.assertTrue(args.list_extractors and args.flat_playlist)
        self.assertEqual(args.playlist_end, 2)
        self.assertEqual(args.download_archive, "done.txt")
        self.assertEqual(args.add_headers, ["X-Test:one", "X-Other:two"])
        self.assertEqual(args.sleep_requests, 0.5)

    def test_list_extractors_exits_early(self) -> None:
        with patch("builtins.print") as printed:
            code = main(["--list-extractors"])
        self.assertEqual(code, 0)
        self.assertIn("youtube", printed.call_args[0][0])

    def test_cookies_and_proxy_flags_build_client(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cookie_path = os.path.join(tmp, "cookies.txt")
            with open(cookie_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "# Netscape HTTP Cookie File\n"
                    "# http://www.netscape.com/newsref/std/cookie_spec.html\n"
                    ".example.com\tTRUE\t/\tFALSE\t0\tsid\tvalue\n"
                )
            with patch("nexdl.cli._process", return_value=0) as processed:
                code = main(
                    [
                        "--cookies", cookie_path,
                        "--proxy", "http://127.0.0.1:8080",
                        "https://example.com/watch?v=dQw4w9WgXcQ",
                    ]
                )
            self.assertEqual(code, 0)
            http = processed.call_args[0][2]
            self.assertEqual(http.proxies["https"], "http://127.0.0.1:8080")
            self.assertIsNotNone(http.cookiejar)

    def test_archive_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "done.txt")
            archive = _Archive(path)
            archive.load()
            archive.add("abc")
            restored = _Archive(path)
            restored.load()
            self.assertTrue(restored.has("abc"))
