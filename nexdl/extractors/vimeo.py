"""Vimeo extractor using the public player config endpoint."""

from __future__ import annotations

from typing import Any
from re import Match

from ..exceptions import ExtractorError
from ..models import Format, MediaInfo
from ..utils import int_or_none, str_or_none, url_or_none
from .common import InfoExtractor

_CONFIG = "https://player.vimeo.com/video/{id}/config"


class VimeoIE(InfoExtractor):
    IE_NAME = "vimeo"
    IE_DESC = "Vimeo videos"
    _VALID_URL = r"(?ix)^https?://(?:(?:www|player)\.)?vimeo\.com/(?:video/)?(?P<id>\d+)(?:[?#/]|$)"

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        video_id = match.group("id")
        config = self._json(_CONFIG.format(id=video_id), headers={"Referer": url})
        request = config.get("request") or {}
        files = request.get("files") or {}
        video = config.get("video") or {}

        formats: list[Format] = []
        for entry in files.get("progressive") or []:
            media_url = url_or_none(entry.get("url"))
            if not media_url:
                continue
            formats.append(
                self._format(
                    media_url,
                    format_id=str(entry.get("quality") or len(formats)),
                    ext="mp4",
                    width=int_or_none(entry.get("width")),
                    height=int_or_none(entry.get("height")),
                    fps=entry.get("fps"),
                    tbr=int_or_none(entry.get("bitrate")),
                    format_note=str_or_none(entry.get("quality")),
                    source="vimeo:config",
                )
            )
        for name, hls in (files.get("hls") or {}).get("cdns", {}).items():
            media_url = url_or_none(hls.get("url"))
            if media_url:
                formats.append(
                    self._format(media_url, format_id=f"hls-{name}", ext="m3u8", protocol="hls", format_note=f"HLS {name}", source="vimeo:config")
                )
        if not formats:
            raise ExtractorError("Vimeo returned no playable formats (the video may be private)")

        subtitles: dict[str, list[dict[str, Any]]] = {}
        tracks = files.get("textTracks") or {}
        if isinstance(tracks, dict):
            tracks = list(tracks.values())
        for track in tracks:
            track_url = url_or_none(track.get("url"))
            lang = str_or_none(track.get("language") or track.get("lang")) or "und"
            if track_url:
                subtitles.setdefault(lang, []).append(
                    {
                        "url": track_url,
                        "ext": "vtt",
                        "name": str_or_none(track.get("label")) or lang,
                    }
                )

        thumbs = video.get("thumbs") or {}
        thumb = url_or_none(thumbs.get("large")) or url_or_none(thumbs.get("medium")) or url_or_none(thumbs.get("small"))
        return self._build_info(
            match,
            url,
            video_id,
            str_or_none(video.get("title")) or f"Vimeo {video_id}",
            formats,
            webpage_url=video.get("url") or url,
            thumbnail=thumb,
            duration=int_or_none(video.get("duration")),
            uploader=str_or_none(video.get("owner", {}).get("name")),
            subtitles=subtitles,
        )
