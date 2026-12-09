"""Bilibili extractor using public playurl / view endpoints."""

from __future__ import annotations

from typing import Any
from re import Match

from ..exceptions import ExtractorError
from ..models import Format, MediaInfo
from ..utils import int_or_none, str_or_none
from .common import InfoExtractor


class BilibiliIE(InfoExtractor):
    IE_NAME = "bilibili"
    IE_DESC = "Bilibili videos"
    _VALID_URL = (
        r"(?ix)^https?://(?:www\.)?bilibili\.com/video/"
        r"(?:BV[\w]+|av(?P<aid>\d+))"
    )

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        # Resolve BV id to aid via the public view API when needed.
        path = url.split("/video/", 1)[-1].split("?", 1)[0].strip("/")
        aid = match.group("aid")
        headers = {"Referer": "https://www.bilibili.com/"}
        if not aid:
            view = self._json(
                f"https://api.bilibili.com/x/web-interface/view?bvid={path}",
                headers=headers,
            )
            aid = str_or_none((view.get("data") or {}).get("aid"))
            if not aid:
                raise ExtractorError(f"Could not resolve Bilibili id for {path}")

        play = self._json(
            f"https://api.bilibili.com/x/player/playurl?avid={aid}&cid=0&qn=64&fnval=0",
            headers=headers,
        )
        data = play.get("data") or {}
        downloads = data.get("durl") or []
        if not downloads:
            raise ExtractorError("No downloadable formats found on Bilibili")

        view = self._json(
            f"https://api.bilibili.com/x/web-interface/view?aid={aid}",
            headers=headers,
        )
        meta = view.get("data") or {}
        title = str_or_none(meta.get("title")) or f"Bilibili {aid}"
        duration = int_or_none(meta.get("duration"))
        thumb = str_or_none(meta.get("pic"))
        owner = str_or_none((meta.get("owner") or {}).get("name")) or ""

        formats: list[Format] = []
        for index, entry in enumerate(downloads):
            media_url = str_or_none(entry.get("url")) or str_or_none(entry.get("backup_url"))
            if isinstance(media_url, list):
                media_url = media_url[0] if media_url else None
            if not media_url:
                continue
            formats.append(
                self._format(
                    media_url, format_id=str(index + 1), ext="mp4",
                    tbr=int_or_none(entry.get("bandwidth"), scale=0.001),
                    vcodec="avc1", acodec="mp4a",
                    format_note=f"Bilibili part {index + 1}",
                    source="bilibili:playurl",
                    http_headers=headers,
                )
            )
        if not formats:
            raise ExtractorError("No usable Bilibili stream URL")
        return self._build_info(
            match, url, str(aid), title, formats,
            thumbnail=thumb, duration=duration, uploader=owner,
        )
