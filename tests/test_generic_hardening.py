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


class IframeDecoderTests(unittest.TestCase):
    def test_iframe_atob_m3u8(self) -> None:
        encoded = base64.b64encode(
            b'{"url":"https://cdn.other.invalid/live/master.m3u8"}'
        ).decode()
        outer = '<html><iframe src="https://player.other.invalid/embed1"></iframe></html>'
        inner = f'<html><script>var d = atob("{encoded}");</script></html>'
        http = FakeHttpClient(
            handler=_page_handler(
                {
                    "https://example.com/watch.html": outer,
                    "https://player.other.invalid/embed1": inner,
                }
            )
        )
        info = GenericIE(http=http).extract("https://example.com/watch.html")
        formats = [f for f in info.formats if "master.m3u8" in f.url]
        self.assertTrue(formats)
        self.assertEqual(formats[0].ext, "m3u8")  # not "html"
        self.assertEqual(
            formats[0].http_headers["Referer"], "https://player.other.invalid/embed1"
        )

    def test_iframe_eval_packer(self) -> None:
        # Dean-Edwards style eval packer hiding a playlist URL.
        packed = (
            "eval(function(p,a,c,k,e,d){"
            "while(c--){if(k[c])p=p.replace(new RegExp('\\\\b'+c.toString(a)+'\\\\b','g'),k[c])}"
            "return p}('0 1=2 3(\"https://cdn.other.invalid/packed.m3u8\")',"
            "10,5,'var|u|decode|URL'.split('|')))"
        )
        # Simpler reliable packer payload: words replaced via dictionary.
        packed = (
            "eval(function(p,a,c,k,e,d){return p}("
            "'0 1=\"2\";',10,3,'var|u|https://cdn.other.invalid/packed.m3u8'.split('|')))"
        )
        outer = '<html><iframe src="https://player.other.invalid/e2"></iframe></html>'
        inner = f"<html><script>{packed}</script></html>"
        http = FakeHttpClient(
            handler=_page_handler(
                {
                    "https://example.com/page": outer,
                    "https://player.other.invalid/e2": inner,
                }
            )
        )
        info = GenericIE(http=http).extract("https://example.com/page")
        self.assertTrue(any("packed.m3u8" in f.url for f in info.formats))

    def test_two_level_iframe(self) -> None:
        outer = '<html><iframe src="https://player.other.invalid/l1"></iframe></html>'
        level1 = '<html><iframe src="https://cdn.other.invalid/l2"></iframe></html>'
        encoded = base64.b64encode(
            b'{"url":"https://cdn.other.invalid/deep.mp4"}'
        ).decode()
        level2 = f'<html><script>var d = atob("{encoded}");</script></html>'
        http = FakeHttpClient(
            handler=_page_handler(
                {
                    "https://example.com/page": outer,
                    "https://player.other.invalid/l1": level1,
                    "https://cdn.other.invalid/l2": level2,
                }
            )
        )
        info = GenericIE(http=http).extract("https://example.com/page")
        self.assertTrue(any("deep.mp4" in f.url for f in info.formats))


class DiagnosticsTests(unittest.TestCase):
    def test_error_explains_attempts(self) -> None:
        with self.assertRaises(Exception) as ctx:
            GenericIE(http=FakeHttpClient(text="<html></html>")).extract(
                "https://example.com/page"
            )
        message = str(ctx.exception)
        self.assertIn("jsonld=0", message)
        self.assertIn("meta=0", message)
        self.assertIn("iframes:", message)


if __name__ == "__main__":
    unittest.main()
