"""Fallback extractor for arbitrary pages with embedded media.

Mirrors the *idea* of browser-side download buttons (scan JSON-LD, meta tags and
<video>/<source> elements) without bundling any site-specific JavaScript.
"""

from __future__ import annotations

import html
import re
import urllib.parse
from typing import Any, Match

from ..exceptions import ExtractorError
from ..models import Format, MediaInfo
from ..utils import determine_ext, int_or_none, parse_duration, str_or_none, url_or_none
from .common import InfoExtractor


class GenericIE(InfoExtractor):
    IE_NAME = "generic"
    IE_DESC = "Any page with a direct media URL, JSON-LD video or <video> tag"
    _VALID_URL = r"(?ix)^https?://"

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        page = self._page(url)
        formats: list[Format] = []
        title = self._og(page, "og:title") or self._title_from_html(page)
        thumb = self._og(page, "og:image") or self._og(page, "twitter:image")
        duration = None

        for ld in self._json_ld(page):
            title = title or self._title_from_ld(ld)
            thumb = thumb or self._thumbnail_from_ld(ld)
            duration = duration or self._duration_from_ld(ld)
            content = ld.get("contentUrl") or ld.get("embedUrl")
            if isinstance(content, list):
                content = content[0] if content else None
            media_url = url_or_none(content)
            if media_url:
                formats.append(
                    self._format(media_url, format_id="jsonld", ext=determine_ext(media_url), format_note="json-ld", source="generic:json-ld")
                )
            for key in ("video", "image"):
                entry = ld.get(key)
                entries = entry if isinstance(entry, list) else ([entry] if isinstance(entry, dict) else [])
                for index, item in enumerate(entries):
                    media_url = url_or_none(item.get("contentUrl") or item.get("url"))
                    if media_url:
                        formats.append(
                            self._format(
                                media_url,
                                format_id=f"{key}{index + 1}",
                                ext=determine_ext(media_url),
                                format_note=key,
                                source="generic:json-ld",
                            )
                        )

        for prop in ("og:video:secure_url", "og:video:url", "og:video", "twitter:player:stream", "twitter:image"):
            media_url = url_or_none(html.unescape(self._og(page, prop) or ""))
            if media_url and (prop != "twitter:image" or re.search(r"\.(mp4|m3u8|webm)", media_url, re.I)):
                formats.append(
                    self._format(media_url, format_id=prop.replace(":", "_"), ext=determine_ext(media_url), format_note=prop, source="generic:meta")
                )

        for found in re.finditer(
            r'"(?:videoUrl|streamUrl|mediaUrl|playbackUrl|contentUrl|file)"'
            r'\s*:\s*"([^"\s]+)"',
            page,
            re.I,
        ):
            raw = html.unescape(found.group(1)).replace("\\/", "/")
            media_url = url_or_none(urllib.parse.urljoin(url, raw))
            if media_url:
                formats.append(
                    self._format(
                        media_url,
                        format_id=f"json{len(formats)}",
                        ext=determine_ext(media_url),
                        format_note="json blob",
                        source="generic:json",
                    )
                )

        for tag in re.findall(r"<(?:video|source|audio)\b[^>]*>", page, re.I):
            src = self._search(tag, r'\bsrc\s*=\s*["\']([^"\']+)["\']')
            if not src:
                continue
            media_url = url_or_none(urllib.parse.urljoin(url, html.unescape(src)))
            if media_url:
                formats.append(
                    self._format(media_url, format_id=f"html{len(formats)}", ext=determine_ext(media_url), format_note="html media", source="generic:html")
                )

        subtitles: dict[str, list[dict[str, Any]]] = {}
        for tag in re.findall(r"<track\b[^>]*>", page, re.I):
            src = self._search(tag, r'\bsrc\s*=\s*["\']([^"\']+)["\']')
            if not src:
                continue
            track_url = url_or_none(urllib.parse.urljoin(url, html.unescape(src)))
            if not track_url:
                continue
            lang = self._search(tag, r'\bsrclang\s*=\s*["\']([^"\']+)["\']', default="und") or "und"
            label = self._search(tag, r'\blabel\s*=\s*["\']([^"\']+)["\']') or lang
            subtitles.setdefault(lang, []).append(
                {"url": track_url, "ext": "vtt", "name": label}
            )

        if not formats:
            for media_url in re.findall(r'https?://[^\s"\'<>\\]+\.(?:mp4|m3u8|webm|m4a|mp3)(?:\?[^\s"\'<>]*)?', page, re.I):
                media_url = html.unescape(media_url)
                formats.append(
                    self._format(media_url, format_id=f"regex{len(formats)}", ext=determine_ext(media_url), format_note="found in page", source="generic:regex")
                )

        if not formats:
            raise ExtractorError("No media found on the page")

        unique: list[Format] = []
        seen: set[str] = set()
        for fmt in formats:
            if fmt.url not in seen:
                seen.add(fmt.url)
                unique.append(fmt)
        page_id = urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1] or urllib.parse.urlsplit(url).netloc
        return self._build_info(
            match,
            url,
            page_id,
            html.unescape(title) if title else f"Media from {urllib.parse.urlsplit(url).netloc}",
            unique,
            thumbnail=html.unescape(thumb) if thumb else None,
            duration=duration,
            subtitles=subtitles,
        )

    @staticmethod
    def _title_from_html(page: str) -> str | None:
        title = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.DOTALL)
        if title:
            cleaned = html.unescape(re.sub(r"\s+", " ", title.group(1))).strip()
            if cleaned:
                return cleaned
        return None
