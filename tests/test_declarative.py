"""Offline tests for the declarative extractor engine."""

from __future__ import annotations

import unittest
from typing import Any

from nexdl.declarative import get_values, load_rules, make_extractor
from nexdl.exceptions import ExtractorError
from nexdl.extractors import EXTRACTORS, GenericIE
from nexdl.extractors.generic import GenericIE as _GenericIE
from tests.fakes import FakeHttpClient

RULE = {
    "name": "demo-rule",
    "description": "Demo declarative rule",
    "url_pattern": r"https?://demo\.invalid/watch\?v=(?P<id>[\w-]+)",
    "endpoints": [{"url": "https://api.invalid/video/{id}"}],
    "fields": {
        "title": ["data.title", "title"],
        "duration": "data.duration",
        "thumbnail": "data.poster",
        "uploader": "data.author.name",
    },
    "formats": [
        {
            "source": "data.formats.*",
            "url": ["url", "src"],
            "format_id": "id",
            "height": "h",
            "acodec": "acodec",
        }
    ],
    "subtitles": {
        "source": "data.captions.*",
        "url": "url",
        "lang": "lang",
        "name": "label",
    },
}

DATA = {
    "data": {
        "title": "Declarative clip",
        "duration": 42,
        "poster": "https://cdn.invalid/p.jpg",
        "author": {"name": "Alice"},
        "formats": [
            {"url": "https://cdn.invalid/v.mp4", "id": "0", "h": 720, "acodec": "mp4a"}
        ],
        "captions": [
            {"url": "https://cdn.invalid/en.vtt", "lang": "en", "label": "English"}
        ],
    }
}


class PathTests(unittest.TestCase):
    def test_wildcard_paths(self) -> None:
        self.assertEqual(
            get_values(DATA, "data.formats.*.url"), ["https://cdn.invalid/v.mp4"]
        )
        self.assertEqual(get_values(DATA, "data.author.name"), ["Alice"])
        self.assertEqual(get_values(DATA, "data.missing"), [])


class RuleExtractorTests(unittest.TestCase):
    def test_rule_extracts_formats_and_subtitles(self) -> None:
        cls = make_extractor(RULE)
        self.assertEqual(cls.IE_NAME, "demo-rule")
        http = FakeHttpClient(json_data=DATA)
        info = cls(http=http).extract("https://demo.invalid/watch?v=abc123")
        self.assertEqual(info.id, "abc123")
        self.assertEqual(info.title, "Declarative clip")
        self.assertEqual(info.duration, 42)
        self.assertEqual(info.uploader, "Alice")
        self.assertEqual(len(info.formats), 1)
        self.assertEqual(info.formats[0].height, 720)
        self.assertEqual(info.subtitles["en"][0]["name"], "English")
        self.assertIn("{id}", http.calls[-1][1].replace("abc123", "{id}"))

    def test_no_formats_is_extractor_error(self) -> None:
        rule = dict(RULE, formats=[{"source": "data.none", "url": "url"}])
        cls = make_extractor(rule)
        with self.assertRaises(ExtractorError):
            cls(http=FakeHttpClient(json_data=DATA)).extract(
                "https://demo.invalid/watch?v=abc123"
            )


class RegistryTests(unittest.TestCase):
    def test_rules_do_not_break_registry(self) -> None:
        self.assertIs(EXTRACTORS[-1], GenericIE)
        # The bundled template starts with '_' and is intentionally skipped.
        self.assertEqual(list(load_rules()), [])


class GenericBoostTests(unittest.TestCase):
    def test_json_blob_media_url(self) -> None:
        page = '<html><script>{"videoUrl":"https:\\/\\/example.com\\/blob.mp4"}</script></html>'
        info = _GenericIE(http=FakeHttpClient(text=page)).extract(
            "https://example.com/page"
        )
        self.assertTrue(any(f.url.endswith("blob.mp4") for f in info.formats))
        self.assertTrue(any(f.source == "generic:json" for f in info.formats))


if __name__ == "__main__":
    unittest.main()
