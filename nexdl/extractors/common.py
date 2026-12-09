"""Base class with the small set of helpers every extractor needs."""

from __future__ import annotations

import html
import re
import time
from abc import ABC, abstractmethod
from typing import Any
from re import Match

from ..exceptions import ExtractorError, NexDLError, UnsupportedURL
from ..models import Format, MediaInfo
from ..networking import HttpClient
from ..utils import (
    determine_ext,
    int_or_none,
    parse_chapters,
    parse_json_ld,
    search_regex,
    str_or_none,
    url_or_none,
)


class InfoExtractor(ABC):
    IE_NAME = "common"
    IE_DESC = ""
    _VALID_URL: str | None = None

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http or HttpClient()

    @classmethod
    def suitable(cls, url: str) -> bool:
        return bool(cls._VALID_URL and re.search(cls._VALID_URL, url, re.I))

    def extract(self, url: str, **opts: Any) -> MediaInfo:
        match = re.search(self._VALID_URL or "", url, re.I)
        if not match:
            raise UnsupportedURL(f"{self.IE_NAME} cannot handle: {url}")
        retries = max(0, int(opts.get("extractor_retries") or 0))
        info: Any = None
        last: Exception | None = None
        for attempt in range(retries + 1):
            try:
                info = self._extract(match, url, **opts)
                break
            except NexDLError:
                raise
            except Exception as exc:
                last = exc
                if attempt < retries:
                    time.sleep(0.3 * (attempt + 1))
        else:
            assert last is not None
            raise ExtractorError(f"{self.IE_NAME} failed for {url}: {last}") from last
        if not isinstance(info, MediaInfo):
            raise ExtractorError(f"{self.IE_NAME} returned an invalid result")
        info.extractor = info.extractor or self.IE_NAME
        info.webpage_url = info.webpage_url or url
        if not info.chapters and info.description:
            info.chapters = parse_chapters(info.description)
        if not info.formats:
            raise ExtractorError("No downloadable formats were found")
        return info

    @abstractmethod
    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        """Implement the site-specific extraction logic."""

    # ---- helpers -------------------------------------------------------
    def _page(self, url: str, headers: dict[str, str] | None = None) -> str:
        try:
            return self.http.get_text(url, headers=headers)
        except Exception as exc:  # NetworkError or urllib edge cases
            raise ExtractorError(f"Could not fetch {url}: {exc}") from exc

    def _json(self, url: str, headers: dict[str, str] | None = None) -> Any:
        try:
            return self.http.get_json(url, headers=headers)
        except Exception as exc:
            raise ExtractorError(f"Could not fetch JSON from {url}: {exc}") from exc

    def _post_json(self, url: str, payload: Any, headers: dict[str, str] | None = None) -> Any:
        try:
            return self.http.post_json(url, payload, headers=headers)
        except Exception as exc:
            raise ExtractorError(f"Could not POST JSON to {url}: {exc}") from exc

    def _search(self, text: str, pattern: str, name: str = "value", default: Any = None, group: int | str = 1) -> Any:
        return search_regex(pattern, text, name, default, group)

    def _og(self, html_text: str, prop: str) -> str | None:
        pattern = (
            r'<meta[^>]+(?:property|name)\s*=\s*["\']' + re.escape(prop) + r'["\'][^>]+content\s*=\s*["\']([^"\']+)["\']'
            r'|<meta[^>]+content\s*=\s*["\']([^"\']+)["\'][^>]+(?:property|name)\s*=\s*["\']' + re.escape(prop) + r'["\']'
        )
        value = search_regex(pattern, html_text, prop, group=1) or search_regex(pattern, html_text, prop, group=2)
        return html.unescape(value) if value else None

    def _json_ld(self, html_text: str) -> list[dict[str, Any]]:
        return parse_json_ld(html_text)

    def _format(self, url: str, **kwargs: Any) -> Format:
        url = html.unescape(url or "")
        kwargs.setdefault("format_id", kwargs.get("format_id") or "0")
        kwargs.setdefault("ext", determine_ext(url))
        kwargs.setdefault("http_headers", {})
        return Format(url=url, **kwargs)

    @staticmethod
    def _first(value: Any, *keys: str) -> Any:
        if isinstance(value, dict):
            for key in keys:
                if key in value and value[key] not in (None, "", {}):
                    return value[key]
        return None

    def _title_from_ld(self, ld: dict[str, Any]) -> str | None:
        for key in ("headline", "name", "title", "description"):
            value = str_or_none(ld.get(key))
            if value:
                return value
        return None

    def _thumbnail_from_ld(self, ld: dict[str, Any]) -> str | None:
        thumb = ld.get("thumbnailUrl") or ld.get("thumbnail")
        if isinstance(thumb, dict):
            thumb = url_or_none(thumb.get("url")) or url_or_none(thumb.get("contentUrl"))
        if isinstance(thumb, list):
            for item in thumb:
                candidate = url_or_none(item) or (url_or_none(item.get("url")) if isinstance(item, dict) else None)
                if candidate:
                    return candidate
            return None
        return url_or_none(thumb)

    def _build_info(self, match: Match[str], url: str, video_id: str, title: str, formats: list[Format], **extra: Any) -> MediaInfo:
        if not title:
            title = f"{self.IE_NAME} video {video_id}"
        return MediaInfo(
            id=str(video_id),
            title=title.strip(),
            webpage_url=extra.pop("webpage_url", url),
            formats=[f for f in formats if f.url],
            **extra,
        )

    def _duration_from_ld(self, ld: dict[str, Any]) -> int | None:
        from ..utils import parse_duration

        return parse_duration(ld.get("duration"))

    def _int(self, value: Any, scale: float = 1) -> int | None:
        return int_or_none(value, scale)
