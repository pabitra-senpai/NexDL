"""Offline tests for hardened generic media detection (1-8)."""

from __future__ import annotations

import base64
import json
import unittest
from typing import Any
from unittest.mock import patch

from nexdl.extractors.generic import GenericIE
from tests.fakes import FakeHttpClient


def _page_handler(pages: dict[str, str], apis: dict[str, str] | None = None):
    apis = apis or {}

    def handler(url: str) -> Any:
        if url in apis:
            return apis[url]
        return pages.get(url, "")

    return handler


class ObfuscationTests(unittest.TestCase):
    def test_atob_decoding(self) -> None:
        encoded = base64.b64encode(
            b'{"url":"https://cdn.example.com/clip.mp4"}'
        ).decode()
        page = f'<html><script>var d = atob("{encoded}");</script></html>'
        info = GenericIE(http=FakeHttpClient(text=page)).extract(
            "https://example.com/page"
        )
        self.assertTrue(any("clip.mp4" in f.url for f in info.formats))

    def test_hex_escape_decoding(self) -> None:
        page = (
            "<html><script>var u = "
            '"\\x68\\x74\\x74\\x70\\x73://cdn.example.com/song.mp3";'
            "</script></html>"
        )
        info = GenericIE(http=FakeHttpClient(text=page)).extract(
            "https://example.com/page"
        )
        self.assertTrue(any("song.mp3" in f.url for f in info.formats))

    def test_next_data_json_blob(self) -> None:
        data = {
            "__NEXT_DATA__": {
                "props": {
                    "pageProps": {
                        "video": {"src": "https://cdn.example.com/next.mp4"}
                    }
                }
            }
        }
        page = (
            '<html><script id="__NEXT_DATA__" type="application/json">'
            + json.dumps(data)
            + "</script></html>"
        )
        info = GenericIE(http=FakeHttpClient(text=page)).extract(
            "https://example.com/page"
        )
        self.assertTrue(any("next.mp4" in f.url for f in info.formats))

    def test_window_initial_state(self) -> None:
        page = (
            "<html><script>window.__INITIAL_STATE__ = "
            + json.dumps({"media": {"file": "https://cdn.example.com/state.m3u8"}})
            + ";</script></html>"
        )
        info = GenericIE(http=FakeHttpClient(text=page)).extract(
            "https://example.com/page"
        )
        self.assertTrue(any("state.m3u8" in f.url for f in info.formats))


class ApiFollowTests(unittest.TestCase):
    def test_fetch_endpoint_followed(self) -> None:
        page = (
            "<html><script>fetch('/api/source?id=1').then(r=>r.json())</script></html>"
        )
        api = json.dumps({"video": "https://cdn.example.com/api.mp4"})
        http = FakeHttpClient(
            handler=_page_handler(
                {"https://example.com/page": page},
                {"https://example.com/api/source?id=1": api},
            )
        )
        info = GenericIE(http=http).extract("https://example.com/page")
        self.assertTrue(any("api.mp4" in f.url for f in info.formats))
        self.assertTrue(any(f.source == "generic:api" for f in info.formats))


class HeaderTests(unittest.TestCase):
    def test_referer_and_origin_on_formats(self) -> None:
        page = '<meta property="og:video" content="https://cdn.example.com/v.mp4">'
        info = GenericIE(http=FakeHttpClient(text=page)).extract(
            "https://example.com/watch/1"
        )
        headers = info.formats[0].http_headers
        self.assertEqual(headers["Referer"], "https://example.com/watch/1")
        self.assertEqual(headers["Origin"], "https://example.com")


class UnknownIframeTests(unittest.TestCase):
    def test_unknown_iframe_recursed_with_referer(self) -> None:
        outer = '<html><iframe src="https://player.other.invalid/embed/1"></iframe></html>'
        inner = '<html><video src="/media/inner.mp4"></video></html>'
        seen_headers: list[dict[str, str]] = []

        http = FakeHttpClient(
            handler=_page_handler(
                {
                    "https://example.com/page": outer,
                    "https://player.other.invalid/embed/1": inner,
                }
            )
        )
        original = http.get_text

        def tracked(url: str, **kwargs: Any) -> str:
            seen_headers.append(kwargs.get("headers") or {})
            return original(url, **kwargs)

        http.get_text = tracked  # type: ignore[method-assign]
        info = GenericIE(http=http).extract("https://example.com/page")
        self.assertTrue(any("inner.mp4" in f.url for f in info.formats))
        self.assertTrue(any(f.source == "generic:iframe" for f in info.formats))
        self.assertTrue(any(h.get("Referer") == "https://example.com/page" for h in seen_headers))


class DiagnosticsTests(unittest.TestCase):
    def test_error_explains_attempts(self) -> None:
        with self.assertRaises(Exception) as ctx:
            GenericIE(http=FakeHttpClient(text="<html></html>")).extract(
                "https://example.com/page"
            )
        message = str(ctx.exception)
        self.assertIn("JSON-LD: 0", message)
        self.assertIn("meta tags: 0", message)
        self.assertIn("iframes:", message)


if __name__ == "__main__":
    unittest.main()
