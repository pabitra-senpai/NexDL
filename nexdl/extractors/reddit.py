"""Reddit extractor using the public .json endpoint."""

from __future__ import annotations

import html
import re
from typing import Any
from re import Match

from ..exceptions import ExtractorError
from ..models import Format, MediaInfo
from ..utils import int_or_none, str_or_none, url_or_none
from .common import InfoExtractor

_JSON = "https://www.reddit.com/comments/{id}.json?raw_json=1"


class RedditIE(InfoExtractor):
    IE_NAME = "reddit"
    IE_DESC = "Reddit video posts"
    _VALID_URL = (
        r"(?ix)^https?://(?:(?:www|old)\.)?reddit\.com/r/[\w]+/comments/(?P<id>[\w]+)/"
        r"|^https?://redd\.it/(?P<short>[\w]+)/?$"
    )

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        post_id = match.group("id") or match.group("short")
        data = self._json(_JSON.format(id=post_id))
        try:
            post = data[0]["data"]["children"][0]["data"]
        except (TypeError, KeyError, IndexError) as exc:
            raise ExtractorError("Reddit returned an unexpected response") from exc

        formats: list[Format] = []
        for container in (post.get("media"), post.get("secure_media")):
            video = (container or {}).get("reddit_video") or {}
            for key, note in (("fallback_url", "video"), ("dash_audio", "audio")):
                media_url = html.unescape(video.get(key, ""))
                if url_or_none(media_url):
                    formats.append(
                        self._format(
                            media_url,
                            format_id=f"{note}-{len(formats)}",
                            ext="mp4" if note == "video" else "m4a",
                            width=int_or_none(video.get("width")),
                            height=int_or_none(video.get("height")),
                            tbr=int_or_none(video.get("bitrate"), scale=0.001),
                            format_note=note,
                            source="reddit:json",
                        )
                    )
        direct = html.unescape(post.get("url_overridden_by_dest") or "")
        if re.search(r"\.(?:mp4|webm|gifv)(?:\?|$)", direct, re.I):
            formats.append(
                self._format(
                    direct.replace(".gifv", ".mp4"),
                    format_id="direct",
                    ext="mp4",
                    format_note="direct",
                    source="reddit:json",
                )
            )
        # media and secure_media often carry the same URL twice.
        unique = []
        seen_urls: set[str] = set()
        for fmt in formats:
            if fmt.url not in seen_urls:
                seen_urls.add(fmt.url)
                unique.append(fmt)
        formats = unique
        if not formats:
            raise ExtractorError("Reddit post has no playable video")

        thumb = html.unescape(post.get("thumbnail") or "")
        return self._build_info(
            match,
            url,
            post_id,
            html.unescape(str_or_none(post.get("title")) or f"Reddit {post_id}"),
            formats,
            webpage_url=f"https://www.reddit.com{post.get('permalink', '')}",
            thumbnail=thumb if url_or_none(thumb) else None,
            description=html.unescape(str_or_none(post.get("selftext")) or ""),
            uploader=str_or_none(post.get("author")),
            timestamp=int_or_none(post.get("created_utc")),
        )
