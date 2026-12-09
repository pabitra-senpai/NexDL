"""Bluesky extractor using public AT Protocol XRPC endpoints."""

from __future__ import annotations

import urllib.parse
from typing import Any
from re import Match

from ..exceptions import ExtractorError
from ..models import MediaInfo
from ..utils import int_or_none, parse_iso_timestamp, str_or_none, url_or_none
from .common import InfoExtractor

_PDS = "https://public.api.bsky.app/xrpc"


class BlueskyIE(InfoExtractor):
    IE_NAME = "bluesky"
    IE_DESC = "Bluesky video posts"
    _VALID_URL = r"(?ix)^https?://(?:www\.)?bsky\.app/profile/(?P<handle>[^/?#]+)/post/(?P<rkey>[A-Za-z0-9]+)"

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        handle = urllib.parse.unquote(match.group("handle"))
        rkey = match.group("rkey")
        identity = self._json(f"{_PDS}/com.atproto.identity.resolveHandle?handle={urllib.parse.quote(handle)}")
        did = identity.get("did")
        if not did:
            raise ExtractorError(f"Could not resolve Bluesky handle {handle}")
        uri = f"at://{did}/app.bsky.feed.post/{rkey}"
        thread = self._json(
            f"{_PDS}/app.bsky.feed.getPostThread?uri={urllib.parse.quote(uri, safe='')}&depth=0"
        )
        post = ((thread.get("thread") or {}).get("post") or {})
        record = post.get("record") or {}
        embed = record.get("embed") or {}
        if embed.get("$type") == "app.bsky.embed.recordWithMedia":
            embed = embed.get("media") or {}
        video = embed.get("video") or {}

        formats = []
        playlist = url_or_none(video.get("playlist"))
        if playlist:
            formats.append(
                self._format(playlist, format_id="hls", ext="m3u8", protocol="hls", format_note="HLS", source="bluesky:xrpc")
            )
        blob = video.get("file") or {}
        cid = blob.get("cid")
        if cid:
            formats.append(
                self._format(
                    f"https://cdn.bsky.app/video/{did}/{cid}",
                    format_id="video",
                    ext="mp4",
                    width=int_or_none(video.get("aspectRatio", {}).get("width")),
                    height=int_or_none(video.get("aspectRatio", {}).get("height")),
                    format_note="video blob",
                    source="bluesky:xrpc",
                )
            )
        if not formats:
            raise ExtractorError("Bluesky post has no video")

        author = post.get("author") or {}
        return self._build_info(
            match,
            url,
            rkey,
            str_or_none(record.get("text")) or f"Bluesky {rkey}",
            formats,
            webpage_url=f"https://bsky.app/profile/{handle}/post/{rkey}",
            uploader=str_or_none(author.get("displayName") or author.get("handle")),
            timestamp=parse_iso_timestamp(record.get("createdAt")),
        )

