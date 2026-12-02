"""Extractor registry and URL routing."""

from __future__ import annotations

from typing import Any

from ..exceptions import UnsupportedURL
from ..models import MediaInfo
from ..networking import HttpClient
from .bluesky import BlueskyIE
from .common import InfoExtractor
from .dailymotion import DailymotionIE
from .facebook import FacebookIE
from .generic import GenericIE
from .instagram import InstagramIE
from .reddit import RedditIE
from .tiktok import TikTokIE
from .twitter import TwitterIE
from .vimeo import VimeoIE
from .youtube import YouTubeIE

# Order matters: the first suitable extractor wins; GenericIE must stay last.
EXTRACTORS: list[type[InfoExtractor]] = [
    YouTubeIE,
    TikTokIE,
    InstagramIE,
    FacebookIE,
    DailymotionIE,
    VimeoIE,
    RedditIE,
    TwitterIE,
    BlueskyIE,
    GenericIE,
]

__all__ = [
    "EXTRACTORS",
    "InfoExtractor",
    "GenericIE",
    "YouTubeIE",
    "TikTokIE",
    "InstagramIE",
    "FacebookIE",
    "DailymotionIE",
    "VimeoIE",
    "RedditIE",
    "TwitterIE",
    "BlueskyIE",
    "get_extractor",
    "extract_info",
    "list_extractors",
]


def list_extractors() -> list[str]:
    return [cls.IE_NAME for cls in EXTRACTORS]


def get_extractor(url: str, http: HttpClient | None = None) -> InfoExtractor:
    for cls in EXTRACTORS:
        if cls.suitable(url):
            return cls(http=http)
    raise UnsupportedURL(f"No extractor matches: {url}")


def extract_info(url: str, http: HttpClient | None = None, **opts: Any) -> MediaInfo:
    """Route ``url`` to the right extractor and return structured metadata.

    ``timeout`` may be passed in ``opts`` to override the default network
    timeout when no custom ``http`` client is supplied.
    """
    timeout = opts.pop("timeout", None)
    if http is None and timeout is not None:
        http = HttpClient(timeout=float(timeout))
    extractor = get_extractor(url, http=http)
    return extractor.extract(url, **opts)
