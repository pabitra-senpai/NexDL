"""Dailymotion extractor using the public player metadata endpoint."""

from __future__ import annotations

from typing import Any
from re import Match

from ..exceptions import ExtractorError
from ..models import MediaInfo
from ..utils import codecs_from_mime, int_or_none, str_or_none, url_or_none
from .common import InfoExtractor

_METADATA = "https://www.dailymotion.com/player/metadata/video/{id}"


class DailymotionIE(InfoExtractor):
    IE_NAME = "dailymotion"
    IE_DESC = "Dailymotion videos"
    _VALID_URL = r"(?ix)^https?://(?:(?:www|m)\.)?(?:dailymotion\.com/(?:video|embed/video|embed)/|dai\.ly/)(?P<id>[A-Za-z0-9_-]+)"

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        video_id = match.group("id")
        data = self._json(_METADATA.format(id=video_id))
        if not isinstance(data, dict):
            raise ExtractorError("Dailymotion returned invalid metadata")
        if data.get("error"):
            raise ExtractorError(f"Dailymotion error: {data.get('error')}")

        formats = []
        for quality, entries in (data.get("qualities") or {}).items():
            for entry in entries or []:
                media_url = url_or_none(entry.get("url"))
                if not media_url:
                    continue
                mime = entry.get("type", "")
                ext, _ = codecs_from_mime(mime)
                height = int_or_none(quality.replace("hd_", "").replace("sd_", "").rstrip("p"))
                formats.append(
                    self._format(
                        media_url,
                        format_id=quality,
                        ext=ext,
                        protocol="hls" if ext == "m3u8" else "https",
                        height=height,
                        format_note=quality.replace("_", " "),
                        http_headers={"Referer": "https://www.dailymotion.com/"},
                        source="dailymotion:metadata",
                    )
                )
        if not formats:
            raise ExtractorError("Dailymotion returned no playable formats")

        posters = data.get("posters") or {}
        thumb = url_or_none(posters.get("large")) or url_or_none(posters.get("medium")) or url_or_none(posters.get("default"))
        return self._build_info(
            match,
            url,
            video_id,
            str_or_none(data.get("title")) or f"Dailymotion {video_id}",
            formats,
            webpage_url=data.get("url") or url,
            thumbnail=thumb,
            duration=int_or_none(data.get("duration")),
            uploader=str_or_none((data.get("owner") or {}).get("name")),
        )
