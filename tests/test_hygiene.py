"""Offline tests split from test_improvements2.py by subject."""

from __future__ import annotations
import os
import unittest
from typing import Any
from unittest.mock import patch
from nexdl import __version__
from nexdl.networking import HttpClient, StreamResponse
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

class HygieneTests(unittest.TestCase):
    def test_version_and_typed_marker(self) -> None:
        self.assertEqual(__version__, "0.4.0")
        import nexdl

        marker = os.path.join(os.path.dirname(nexdl.__file__), "py.typed")
        self.assertTrue(os.path.exists(marker))

    def test_sleep_requests_is_honoured(self) -> None:
        class _Resp:
            status = 200
            headers: dict[str, str] = {}

            def read(self) -> bytes:
                return b"ok"

            def geturl(self) -> str:
                return "https://example.com/"

            def __enter__(self) -> "_Resp":
                return self

            def __exit__(self, *args: Any) -> None:
                pass

        with patch("urllib.request.urlopen", return_value=_Resp()), patch(
            "nexdl.networking.time.sleep"
        ) as slept:
            HttpClient(sleep_requests=0.25).get_text("https://example.com/")
        slept.assert_called_once_with(0.25)
