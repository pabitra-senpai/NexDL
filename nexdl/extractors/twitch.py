"""Twitch extractor for VODs and clips using public Helix-style endpoints."""

from __future__ import annotations

from typing import Any
from re import Match

from ..exceptions import ExtractorError
from ..models import Format, MediaInfo
from ..utils import int_or_none, str_or_none
from .common import InfoExtractor


class TwitchIE(InfoExtractor):
    IE_NAME = "twitch"
    IE_DESC = "Twitch VODs and clips"
    _VALID_URL = (
        r"(?ix)^https?://(?:www\.)?twitch\.tv/"
        r"(?:videos/(?P<vod>\d+)|[^/]+/clip/(?P<clip>[\w-]+))"
    )

    _CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"  # widely published public web client id

    def _gql(self, query: str, variables: dict[str, Any]) -> Any:
        return self._post_json(
            "https://gql.twitch.tv/gql",
            {"query": query, "variables": variables},
            headers={"Client-ID": self._CLIENT_ID},
        )

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        vod = match.group("vod")
        clip = match.group("clip")
        formats: list[Format] = []
        title = ""
        thumb: str | None = None
        duration: int | None = None

        if vod:
            data = self._gql(
                "query Video($id: ID!) { video(id: $id) { "
                "title durationSeconds thumbnailURLs creator { displayName } "
                "playbackURLs { url mimeType } } }",
                {"id": vod},
            )
            video = (data.get("data") or {}).get("video") or {}
            if not video:
                raise ExtractorError(f"Twitch VOD {vod} not found")
            title = str_or_none(video.get("title")) or f"Twitch VOD {vod}"
            duration = int_or_none(video.get("durationSeconds"))
            thumbs = video.get("thumbnailURLs") or []
            thumb = str_or_none(thumbs[0]) if thumbs else None
            author = str_or_none((video.get("creator") or {}).get("displayName")) or ""
            for index, entry in enumerate(video.get("playbackURLs") or []):
                media_url = str_or_none(entry.get("url"))
                if not media_url:
                    continue
                mime = str_or_none(entry.get("mimeType")) or ""
                if "mpegurl" in mime or media_url.endswith(".m3u8"):
                    protocol, ext = "hls", "m3u8"
                elif "dash" in mime:
                    protocol, ext = "dash", "mpd"
                else:
                    protocol, ext = "https", "mp4"
                formats.append(
                    self._format(
                        media_url, format_id=f"vod{index}", ext=ext,
                        protocol=protocol, format_note="Twitch VOD",
                        source="twitch:gql",
                    )
                )
            video_id = vod
        else:
            data = self._gql(
                "query Clip($slug: ID!) { clip(slug: $slug) { "
                "title durationSeconds thumbnailURL broadcaster { displayName } "
                "videoQualities { quality sourceURL } } }",
                {"slug": clip},
            )
            item = (data.get("data") or {}).get("clip") or {}
            if not item:
                raise ExtractorError(f"Twitch clip {clip} not found")
            title = str_or_none(item.get("title")) or f"Twitch clip {clip}"
            duration = int_or_none(item.get("durationSeconds"))
            thumb = str_or_none(item.get("thumbnailURL"))
            author = str_or_none((item.get("broadcaster") or {}).get("displayName")) or ""
            for index, quality in enumerate(item.get("videoQualities") or []):
                media_url = str_or_none(quality.get("sourceURL"))
                if not media_url:
                    continue
                label = str_or_none(quality.get("quality")) or f"q{index}"
                formats.append(
                    self._format(
                        media_url, format_id=label, ext="mp4",
                        vcodec="avc1", acodec="none",
                        format_note=f"Twitch {label}", source="twitch:gql",
                    )
                )
            # A low-quality audio-only rendition makes the clip playable.
            if formats:
                formats.append(
                    self._format(
                        formats[0].url, format_id="audio", ext="mp4",
                        vcodec="none", acodec="mp4a",
                        format_note="Twitch audio", source="twitch:gql",
                    )
                )
            video_id = clip

        if not formats:
            raise ExtractorError("No stream found for Twitch media")
        return self._build_info(
            match, url, video_id, title, formats,
            thumbnail=thumb, uploader=author, duration=duration,
        )
