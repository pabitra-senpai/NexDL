"""Extractor registry and URL routing.

Built-in extractors are registered first; external extractors advertised under
the ``nexdl.extractors`` entry-point group are inserted before ``GenericIE``.
"""

from __future__ import annotations

import urllib.parse
from importlib.metadata import entry_points
from typing import Any
from collections.abc import Iterable

from ..declarative import load_rules, make_extractor
from ..exceptions import UnsupportedURL
from ..models import MediaInfo
from ..networking import HttpClient
from .bilibili import BilibiliIE
from .bluesky import BlueskyIE
from .common import InfoExtractor
from .dailymotion import DailymotionIE
from .facebook import FacebookIE
from .generic import GenericIE
from .instagram import InstagramIE
from .reddit import RedditIE
from .soundcloud import SoundCloudIE
from .tiktok import TikTokIE
from .twitch import TwitchIE
from .twitter import TwitterIE
from .vimeo import VimeoIE
from .youtube import YouTubeIE

# Order matters: the first suitable extractor wins; GenericIE must stay last.
_BUILTIN_EXTRACTORS: list[type[InfoExtractor]] = [
    YouTubeIE,
    TikTokIE,
    InstagramIE,
    FacebookIE,
    DailymotionIE,
    VimeoIE,
    RedditIE,
    TwitterIE,
    BlueskyIE,
    SoundCloudIE,
    TwitchIE,
    BilibiliIE,
]


EXTRACTOR_LOAD_ERRORS: list[str] = []


def _load_external_extractors(
    eps: Iterable[Any] | None = None,
) -> list[type[InfoExtractor]]:
    """Load ``InfoExtractor`` subclasses from plugin entry points.

    An entry point may resolve to a single class or a list/tuple of classes.
    Broken or unrelated entry points are skipped so a bad plugin cannot break
    the registry. Pass ``eps`` to inject entry points (used by tests).
    """
    if eps is None:
        try:
            eps = entry_points(group="nexdl.extractors")
        except Exception:
            return []
    found: list[type[InfoExtractor]] = []
    for ep in eps:
        try:
            loaded = ep.load()
        except Exception as exc:
            EXTRACTOR_LOAD_ERRORS.append(f"{getattr(ep, 'name', ep)}: {exc}")
            continue
        candidates = loaded if isinstance(loaded, (list, tuple)) else [loaded]
        for cls in candidates:
            if (
                isinstance(cls, type)
                and issubclass(cls, InfoExtractor)
                and cls is not GenericIE
                and cls not in _BUILTIN_EXTRACTORS
                and cls not in found
            ):
                found.append(cls)
    return found


_BUILTIN_NAMES = {cls.IE_NAME for cls in _BUILTIN_EXTRACTORS}
_RULE_EXTRACTORS = [
    make_extractor(rule)
    for rule in load_rules()
    if rule.get("name") not in _BUILTIN_NAMES
]

EXTRACTORS: list[type[InfoExtractor]] = (
    _BUILTIN_EXTRACTORS
    + _load_external_extractors()
    + _RULE_EXTRACTORS
    + [GenericIE]
)

__all__ = [
    "EXTRACTORS",
    "EXTRACTOR_LOAD_ERRORS",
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
    "SoundCloudIE",
    "TwitchIE",
    "BilibiliIE",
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
    allowed = opts.get("allowed_hosts")
    hosts: list[str] | None = None
    if allowed:
        if isinstance(allowed, str):
            allowed = allowed.split(",")
        hosts = [str(host).strip().lower().lstrip(".") for host in allowed]
        hostname = (urllib.parse.urlsplit(url).hostname or "").lower()
        if not any(hostname == host or hostname.endswith("." + host) for host in hosts):
            raise UnsupportedURL(f"Host not allowed: {hostname or url}")
    if http is None and (timeout is not None or hosts):
        http = HttpClient(
            timeout=float(timeout) if timeout is not None else 20.0,
            allowed_hosts=hosts,
        )
    elif http is not None and hosts:
        http.allowed_hosts = hosts
    extractor = get_extractor(url, http=http)
    return extractor.extract(url, **opts)
