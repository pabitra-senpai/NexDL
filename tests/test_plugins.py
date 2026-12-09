"""Offline tests split from test_improvements.py by subject."""

from __future__ import annotations
import unittest
from typing import Any
from collections.abc import Iterator
from nexdl.extractors import (
    EXTRACTORS,
    GenericIE,
    YouTubeIE,
    _load_external_extractors,
)
from nexdl.extractors.common import InfoExtractor
from nexdl.models import MediaInfo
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

class PluginTests(unittest.TestCase):
    def test_external_extractors_load_before_generic(self) -> None:
        class _PluginIE(InfoExtractor):
            IE_NAME = "plugin"

            def _extract(self, match: Any, url: str, **opts: Any) -> MediaInfo:
                return MediaInfo(id="x", title="t", webpage_url=url)

        class _EP:
            def __init__(self, obj: Any) -> None:
                self.obj = obj

            def load(self) -> Any:
                return self.obj

        loaded = _load_external_extractors(
            [_EP(_PluginIE), _EP(YouTubeIE), _EP("not an extractor")]
        )
        self.assertEqual(loaded, [_PluginIE])
        self.assertIs(EXTRACTORS[-1], GenericIE)
