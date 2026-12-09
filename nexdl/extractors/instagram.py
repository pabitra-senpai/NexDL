"""Instagram extractor using public page metadata / JSON-LD."""

from __future__ import annotations

import html
import re
from typing import Any, Match

from ..exceptions import ExtractorError
from ..models import Format, MediaInfo
from ..utils import int_or_none, parse_duration, parse_iso_timestamp, str_or_none, url_or_none
from .common import InfoExtractor

_API_INFO = "https://www.instagram.com/api/v1/media/{id}/info/"
_API_HEADERS = {
    "X-IG-App-ID": "936619743392459",
    "Referer": "https://www.instagram.com/",
}


class InstagramIE(InfoExtractor):
    IE_NAME = "instagram"
    IE_DESC = "Instagram posts, reels, TV clips and stories"
    _VALID_URL = r"(?ix)^https?://(?:www\.)?instagram\.com/(?:p|reel|reels|tv|stories)/(?P<id>[A-Za-z0-9_-]+)"

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        shortcode = match.group("id")
        page = self._page(url)
        formats: list[Format] = []
        title: str | None = None
        thumb: str | None = None
        duration: int | None = None
        timestamp: int | None = None

        ld_list = self._json_ld(page)
        for ld in ld_list:
            title = title or self._title_from_ld(ld)
            thumb = thumb or self._thumbnail_from_ld(ld)
            duration = duration or self._duration_from_ld(ld)
            direct = url_or_none(ld.get("contentUrl") or ld.get("embedUrl"))
            if direct:
                formats.append(
                    self._format(direct, format_id="video", ext="mp4", format_note="video", source="instagram:json-ld")
                )
            for key in ("video", "image"):
                value = ld.get(key)
                entries = value if isinstance(value, list) else ([value] if isinstance(value, dict) else [])
                for index, entry in enumerate(entries):
                    media_url = url_or_none(entry.get("contentUrl") or entry.get("url"))
                    if media_url:
                        formats.append(
                            self._format(
                                media_url,
                                format_id=f"{key}{index + 1}",
                                ext="mp4" if key == "video" else "jpg",
                                format_note=key,
                                source="instagram:json-ld",
                            )
                        )
            upload = ld.get("uploadDate")
            if upload:
                timestamp = timestamp or parse_iso_timestamp(upload)

        if not formats:
            media_id = self._search(page, r'"media_id"\s*:\s*"?(\d+)"?')
            if media_id:
                try:
                    data = self._json(_API_INFO.format(id=media_id), headers=_API_HEADERS)
                except ExtractorError:
                    data = {}
                item = (data.get("items") or [{}])[0] if isinstance(data, dict) else {}
                versions = item.get("video_versions") or []
                media_url = url_or_none(versions[0].get("url")) if versions else None
                if media_url:
                    version = versions[0]
                    formats.append(
                        self._format(
                            media_url,
                            format_id="video",
                            ext="mp4",
                            width=int_or_none(version.get("width")),
                            height=int_or_none(version.get("height")),
                            tbr=int_or_none(version.get("bitrate"), scale=0.001),
                            source="instagram:api",
                        )
                    )
                for index, image in enumerate((item.get("image_versions2") or {}).get("candidates", [])):
                    image_url = url_or_none(image.get("url"))
                    if image_url:
                        formats.append(
                            self._format(image_url, format_id=f"image{index + 1}", ext="jpg", source="instagram:api")
                        )
                title = title or str_or_none((item.get("caption") or {}).get("text"))
                candidates = (item.get("image_versions2") or {}).get("candidates") or []
                thumb = thumb or url_or_none(candidates[0].get("url") if candidates else None)
                duration = duration or int_or_none(item.get("video_duration"), scale=0.001)
                timestamp = timestamp or int_or_none(item.get("taken_at"))
                uploader = str_or_none(item.get("user", {}).get("username"))
            else:
                uploader = None
        else:
            uploader = None
            for ld in ld_list:
                author = ld.get("author") or {}
                if isinstance(author, dict):
                    uploader = str_or_none(author.get("name"))
                    if uploader:
                        break

        if not formats:
            raise ExtractorError(
                "Instagram page contains no public media. Login is likely required: "
                "pass your session with --cookies-from-browser firefox|chrome|... "
                "or --cookie-string 'sessionid=...; ...' (copy from browser DevTools)."
            )

        canonical = self._search(page, r'<link[^>]+rel\s*=\s*["\']canonical["\'][^>]+href\s*=\s*["\']([^"\']+)')
        return self._build_info(
            match,
            url,
            shortcode,
            html.unescape(title) if title else f"Instagram {shortcode}",
            formats,
            webpage_url=html.unescape(canonical) if canonical else f"https://www.instagram.com/p/{shortcode}/",
            thumbnail=html.unescape(thumb) if thumb else None,
            description=html.unescape(title) if title else None,
            duration=duration,
            uploader=uploader,
            timestamp=timestamp,
        )
