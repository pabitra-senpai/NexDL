"""Offline tests for ytsearch: URL transforms and search entries."""

from __future__ import annotations

import importlib
import unittest
from typing import Any
from unittest.mock import patch

from nexdl.cli import main
from nexdl.exceptions import ExtractorError
from nexdl.search import is_search_url, parse_search, search
from tests.fakes import FakeHttpClient


def _response(count: int) -> dict[str, Any]:
    return {
        "contents": {
            "twoColumnSearchResultsRenderer": {
                "primaryContents": {
                    "sectionListRenderer": {
                        "contents": [
                            {
                                "itemSectionRenderer": {
                                    "contents": [
                                        {
                                            "videoRenderer": {
                                                "videoId": f"vid{i:011d}",
                                                "title": {"runs": [{"text": f"Result {i}"}]},
                                                "ownerText": {"runs": [{"text": f"Channel {i}"}]},
                                            }
                                        }
                                        for i in range(count)
                                    ]
                                }
                            }
                        ]
                    }
                }
            }
        }
    }


class SearchUrlTests(unittest.TestCase):
    def test_is_search_url(self) -> None:
        self.assertTrue(is_search_url("ytsearch:python tutorials"))
        self.assertTrue(is_search_url("ytsearch10:lofi"))
        self.assertTrue(is_search_url("ytchannel:music"))
        self.assertTrue(is_search_url("ytmixed:news"))
        self.assertFalse(is_search_url("https://youtube.com/watch?v=x"))

    def test_parse_defaults(self) -> None:
        engine, limit, query = parse_search("ytsearch:hello world")
        self.assertEqual(engine, "ytsearch")
        self.assertEqual(limit, 5)
        self.assertEqual(query, "hello world")

    def test_parse_limit_and_clamp(self) -> None:
        _, limit, _ = parse_search("ytsearch3:abc")
        self.assertEqual(limit, 3)
        _, limit, _ = parse_search("ytsearch999:abc")
        self.assertEqual(limit, 50)
        _, limit, _ = parse_search("ytsearch0:abc")
        self.assertEqual(limit, 1)

    def test_empty_query(self) -> None:
        with self.assertRaises(ExtractorError):
            parse_search("ytsearch:")


class SearchTests(unittest.TestCase):
    def test_search_flat_entries(self) -> None:
        http = FakeHttpClient(post_data=_response(8))
        result = search("ytsearch3:test", http=http)
        self.assertEqual(result.engine, "ytsearch")
        self.assertEqual(result.query, "test")
        self.assertEqual(len(result.entries), 3)
        self.assertEqual(result.entries[0]["title"], "Result 0")
        self.assertEqual(result.entries[1]["uploader"], "Channel 1")
        self.assertTrue(result.entries[0]["url"].startswith("https://www.youtube.com/watch?v="))

    def test_search_dedupes(self) -> None:
        data = _response(2)
        contents = data["contents"]["twoColumnSearchResultsRenderer"]["primaryContents"]["sectionListRenderer"]["contents"]
        contents[0]["itemSectionRenderer"]["contents"].append(
            contents[0]["itemSectionRenderer"]["contents"][0]
        )
        result = search("ytsearch5:test", http=FakeHttpClient(post_data=data))
        self.assertEqual(len(result.entries), 2)

    def test_no_results(self) -> None:
        with self.assertRaisesRegex(ExtractorError, "No results"):
            search("ytsearch:x", http=FakeHttpClient(post_data={}))

    def test_channel_type(self) -> None:
        http = FakeHttpClient(post_data=_response(1))
        search("ytchannel:abc", http=http)
        self.assertIn("key=", http.calls[-1][1])

    def test_cli_flat_search(self) -> None:
        printed: list[str] = []
        # nexdl.search is exported as a function in nexdl/__init__, so patch
        # the module object directly instead of the dotted package path.
        module = importlib.import_module("nexdl.search")
        with patch.object(module, "search") as mocked:
            mocked.return_value = type(
                "Result", (), {
                    "entries": [
                        {"id": "vid1", "title": "T1", "url": "https://youtube.com/watch?v=vid1"}
                    ],
                    "to_dict": lambda self: {"engine": "ytsearch", "query": "q", "entries": self.entries},
                }
            )()
            with patch("builtins.print", side_effect=lambda *a: printed.append(str(a[0]))):
                code = main(["--flat-playlist", "ytsearch1:test"])
        self.assertEqual(code, 0)
        self.assertIn("vid1", printed[0])


if __name__ == "__main__":
    unittest.main()
