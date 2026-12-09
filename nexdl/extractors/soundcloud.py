"""SoundCloud extractor using public oEmbed / widget endpoints."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any
from re import Match

from ..exceptions import ExtractorError
from ..models import Format, MediaInfo
from ..utils import determine_ext, str_or_none
from .common import InfoExtractor


class SoundCloudIE(InfoExtractor):
    IE_NAME = "soundcloud"
    IE_DESC = "SoundCloud tracks"
    _VALID_URL = (
        r"(?ix)^https?://(?:www\.)?soundcloud\.com/"
        r"(?P<uploader>[^/]+)/(?P<title>[^/?#]+)"
    )

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        uploader = match.group("uploader")
        slug = match.group("title")
        track_url = f"https://soundcloud.com/{uploader}/{slug}"

        # oEmbed gives us authoritative title/author/artwork.
        oembed = self._json(
            "https://soundcloud.com/oembed?"
            + urllib.parse.urlencode({"format": "json", "url": track_url})
        )
        title = str_or_none(oembed.get("title")) or slug.replace("-", " ").title()
        author = str_or_none(oembed.get("author_name")) or uploader
        thumb = str_or_none(oembed.get("thumbnail_url"))

        # Widget page embeds a JSON blob with the stream URL.
        page = self._page(
            "https://w.soundcloud.com/player/?url="
            + urllib.parse.quote(track_url, safe="")
        )
        formats: list[Format] = []
        for pattern in (
            r'"url"\s*:\s*"([^"]+\.mp3[^"]*)"',
            r'"mp3Url"\s*:\s*"([^"]+)"',
            r'"streamUrl"\s*:\s*"([^"]+)"',
            r'https?://[^\s"\'<>]+\.mp3[^\s"\'<>]*',
        ):
            for found in re.findall(pattern, page, re.I):
                media_url = found.replace("\\/", "/")
                if not media_url.startswith("http"):
                    continue
                formats.append(
                    self._format(
                        media_url,
                        format_id=f"mp3{len(formats)}",
                        ext=determine_ext(media_url),
                        vcodec="none",
                        acodec="mp3",
                        format_note="SoundCloud",
                        source="soundcloud:widget",
                    )
                )
            if formats:
                break
        if not formats:
            raise ExtractorError("No stream found for SoundCloud track")
        return self._build_info(
            match, url, f"{uploader}/{slug}", title, formats,
            thumbnail=thumb, uploader=author,
        )
