"""TikTok extractor using the public item-detail endpoint and page fallbacks."""

from __future__ import annotations

import html
import json
import re
from typing import Any, Match

from ..exceptions import ExtractorError
from ..models import Format, MediaInfo
from ..utils import int_or_none, parse_duration, str_or_none, url_or_none
from .common import InfoExtractor

_DETAIL = "https://www.tiktok.com/api/item/detail/?itemId={id}&aid=1988"
_HEADERS = {
    "Referer": "https://www.tiktok.com/",
    "Accept": "application/json, text/plain, */*",
}


class TikTokIE(InfoExtractor):
    IE_NAME = "tiktok"
    IE_DESC = "TikTok videos and photo posts"
    _VALID_URL = (
        r"(?ix)^https?://(?:(?:www|m|vt|vm)\.)?tiktok\.com/"
        r"(?:@[^/?#]+/(?:video|photo)/(?P<id>\d+)"
        r"|t/(?P<token>[A-Za-z0-9_-]+)"
        r"|(?P<short>[A-Za-z0-9_-]{6,})/?(?:[?#].*)?$)"
    )

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        video_id = match.group("id")
        if not video_id:
            try:
                final = self.http.get(url)
                resolved = final.url
            except Exception as exc:
                raise ExtractorError(f"Could not resolve TikTok short URL: {exc}") from exc
            found = re.search(r"/(?:video|photo)/(\d+)", resolved)
            if not found:
                raise ExtractorError(f"Could not find a TikTok video id in {resolved}")
            video_id = found.group(1)
            url = resolved

        data: dict[str, Any] = {}
        try:
            data = self._json(_DETAIL.format(id=video_id), headers=_HEADERS) or {}
        except ExtractorError:
            page = self._page(url, headers={"Referer": "https://www.tiktok.com/"})
            for key in ("__UNIVERSAL_DATA_FOR_REHYDRATION__", "SIGI_STATE"):
                blob = self._search(page, rf'<script[^>]+id\s*=\s*["\']{key}["\'][^>]*>(.*?)</script>')
                if blob:
                    try:
                        parsed = json.loads(html.unescape(blob))
                        data = parsed.get("__DEFAULT_SCOPE__", parsed)
                        break
                    except Exception:
                        continue

        item = (((data.get("itemInfo") or {}).get("itemStruct")) or data.get("ItemModule", {}).get(video_id) or {})
        if not item:
            raise ExtractorError("TikTok returned no item data (the video may be private or removed)")

        formats: list[Format] = []
        video = item.get("video") or {}
        candidates: list[tuple[Any, str]] = []
        for entry in video.get("bitrateInfo") or []:
            play = entry.get("PlayAddr") or {}
            for media_url in play.get("UrlList") or []:
                candidates.append((media_url, str(entry.get("Bitrate") or "")))
        for media_url in (video.get("downloadAddr"),):
            if media_url:
                candidates.append((media_url, "download"))
        play_addr = video.get("playAddr") or {}
        for media_url in play_addr.get("UrlList") or ([play_addr] if isinstance(play_addr, str) else []):
            if isinstance(media_url, str):
                candidates.append((media_url, "play"))
        for entry in video.get("bitrateInfo") or []:
            play = entry.get("PlayAddr") or {}
            for media_url in play.get("UrlList") or []:
                candidates.append((media_url, str(entry.get("Bitrate") or "")))
        seen: set[str] = set()
        for media_url, note in candidates:
            if not isinstance(media_url, str) or media_url in seen:
                continue
            seen.add(media_url)
            formats.append(
                self._format(
                    media_url,
                    format_id=note or str(len(formats)),
                    ext="mp4",
                    width=int_or_none(video.get("width")),
                    height=int_or_none(video.get("height")),
                    tbr=int_or_none(note, scale=0.001) if note.isdigit() else None,
                    format_note=note or "video",
                    source="tiktok:api",
                )
            )

        images = (((item.get("imagePost") or {}).get("images")) or [])
        for index, image in enumerate(images):
            urls = ((image.get("imageURL") or {}).get("urlList")) or []
            if urls:
                formats.append(
                    self._format(urls[0], format_id=f"image{index + 1}", ext="jpeg", format_note="photo post", source="tiktok:api")
                )

        if not formats:
            raise ExtractorError("TikTok item has no playable media")

        author = item.get("author") or {}
        return self._build_info(
            match,
            url,
            video_id,
            str_or_none(item.get("desc")) or f"TikTok {video_id}",
            formats,
            webpage_url=f"https://www.tiktok.com/@{author.get('uniqueId', 'user')}/video/{video_id}",
            thumbnail=url_or_none((video.get("cover") or video.get("originCover") or video.get("dynamicCover")) if isinstance(video.get("cover"), str) else None)
            or url_or_none((video.get("cover") or {}).get("urlList", [None])[0] if isinstance(video.get("cover"), dict) else None),
            duration=int_or_none(item.get("video", {}).get("duration")),
            uploader=str_or_none(author.get("nickname") or author.get("uniqueId")),
            timestamp=int_or_none(item.get("createTime")),
        )
