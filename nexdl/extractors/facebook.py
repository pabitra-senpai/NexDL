"""Facebook extractor: HTML metadata, data-video-url and embedded DASH manifests."""

from __future__ import annotations

import html
import json
import re
from typing import Any, Match

from ..exceptions import ExtractorError
from ..models import Format, MediaInfo
from ..utils import int_or_none, parse_duration, parse_mpd, str_or_none, url_or_none
from .common import InfoExtractor


class FacebookIE(InfoExtractor):
    IE_NAME = "facebook"
    IE_DESC = "Facebook videos, reels and fb.watch links"
    _VALID_URL = (
        r"(?ix)^https?://(?:(?:www|m)\.)?facebook\.com/(?:[^\?&#]*?/(?:videos|reel|watch)/|watch/?\?(?:[^#]*&)?v=|story\.php\?(?:[^#]*&)?story_fbid=|photo\.php\?(?:[^#]*&)?fbid=)"
        r"(?P<id>\d+)"
        r"|^https?://fb\.watch/(?P<token>[A-Za-z0-9_-]+)"
    )

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        page = self._page(url)
        formats: list[Format] = []
        title = self._og(page, "og:title") or self._og(page, "twitter:title")
        thumb = self._og(page, "og:image") or self._og(page, "twitter:image")
        duration: int | None = None

        dash_blob = self._search(page, r'"dash_manifest"\s*:\s*"((?:\\.|[^"\\])*)"')
        if dash_blob:
            try:
                manifest = json.loads('"' + dash_blob + '"')
            except Exception:
                manifest = html.unescape(dash_blob)
            for entry in parse_mpd(manifest, url):
                entry["source"] = "facebook:dash"
                formats.append(Format(**entry))

        for key in (
            "playable_url_quality_hd",
            "browser_native_hd_url",
            "playable_url",
            "browser_native_sd_url",
            "video_url",
        ):
            raw = self._search(page, rf'"{key}"\s*:\s*"((?:\\.|[^"\\])*)"')
            if raw:
                try:
                    media_url = json.loads('"' + raw + '"')
                except Exception:
                    media_url = html.unescape(raw)
                media_url = html.unescape(media_url).replace("\\/", "/")
                if url_or_none(media_url):
                    formats.append(
                        self._format(
                            media_url,
                            format_id=key.replace("playable_url", "hd" if "hd" in key else "sd"),
                            ext="mp4",
                            format_note=key,
                            source="facebook:html",
                        )
                    )

        for media_url in re.findall(r'data-video-url\s*=\s*["\']([^"\']+)["\']', page, re.I):
            media_url = html.unescape(media_url)
            if url_or_none(media_url):
                formats.append(
                    self._format(media_url, format_id=f"html{len(formats)}", ext="mp4", format_note="data-video-url", source="facebook:html")
                )

        for ld in self._json_ld(page):
            title = title or self._title_from_ld(ld)
            thumb = thumb or self._thumbnail_from_ld(ld)
            duration = duration or self._duration_from_ld(ld)
            content = ld.get("contentUrl")
            media_url = url_or_none(content)
            if media_url:
                formats.append(
                    self._format(media_url, format_id=f"ld{len(formats)}", ext="mp4", format_note="json-ld", source="facebook:json-ld")
                )
            break

        # De-duplicate while preferring earlier (higher quality) entries.
        unique: list[Format] = []
        seen: set[str] = set()
        for fmt in formats:
            if fmt.url not in seen:
                seen.add(fmt.url)
                unique.append(fmt)
        formats = unique
        if not formats:
            raise ExtractorError("No Facebook video URL found (the post may be private)")

        fallback = re.search(r"\d+", url) or re.search(r"[^/]+", url)
        video_id = (
            match.group("id") or match.group("token")
            or (fallback.group(0) if fallback else "video")
        )
        return self._build_info(
            match,
            url,
            video_id,
            html.unescape(title) if title else f"Facebook {video_id}",
            formats,
            thumbnail=html.unescape(thumb) if thumb else None,
            duration=duration or int_or_none(self._search(page, r'"duration"\s*:\s*(\d+)')),
        )
