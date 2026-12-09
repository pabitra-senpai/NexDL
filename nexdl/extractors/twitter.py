"""Twitter/X extractor using the public syndication endpoint.

The optional third-party fallback is disabled by default; pass
``allow_third_party_fallback=True`` to opt in.
"""

from __future__ import annotations

import re
from typing import Any
from re import Match

from ..exceptions import ExtractorError
from ..models import Format, MediaInfo
from ..utils import int_or_none, str_or_none, url_or_none
from .common import InfoExtractor

_SYNDICATION = "https://cdn.syndication.twimg.com/tweet-result?id={id}&lang=en"
_FALLBACK = "https://api.vxtwitter.com/i/status/{id}"
_GUEST_TOKEN = "https://api.twitter.com/1.1/guest/activate.json"


class TwitterIE(InfoExtractor):
    IE_NAME = "twitter"
    IE_DESC = "Twitter / X videos"
    _VALID_URL = r"(?ix)^https?://(?:(?:www|mobile|m)\.)?(?:twitter|x)\.com/[^/?#]+/status/(?P<id>\d+)"

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        tweet_id = match.group("id")
        page = ""
        try:
            page = self._page(url)
        except ExtractorError:
            pass
        token = self._search(page, r'"token"\s*:\s*"([^"]{10,})"')
        if not token and opts.get("twitter_bearer"):
            try:
                guest = self._post_json(
                    _GUEST_TOKEN,
                    None,
                    headers={"Authorization": f"Bearer {opts['twitter_bearer']}"},
                )
                token = str_or_none(guest.get("guest_token") or guest.get("guestToken"))
            except ExtractorError:
                token = None
        endpoint = _SYNDICATION.format(id=tweet_id) + (f"&token={token}" if token else "")

        data: dict[str, Any] = {}
        try:
            data = self._json(endpoint, headers={"Referer": url}) or {}
        except ExtractorError as exc:
            if not opts.get("allow_third_party_fallback"):
                raise ExtractorError(
                    "Could not fetch tweet media from X syndication. Pass "
                    "allow_third_party_fallback=True to use the optional "
                    "third-party fallback."
                ) from exc
            try:
                data = self._json(_FALLBACK.format(id=tweet_id)) or {}
            except ExtractorError as fallback_exc:
                raise ExtractorError(
                    "Could not fetch tweet media (syndication and fallback both failed)"
                ) from fallback_exc

        formats: list[Format] = []
        variants = ((data.get("video") or {}).get("variants")) or []
        for variant in variants:
            media_url = url_or_none(variant.get("src") or variant.get("url"))
            if not media_url or "mp4" not in str(variant.get("type", "")):
                continue
            formats.append(
                self._format(
                    media_url,
                    format_id=str(variant.get("bitrate") or len(formats)),
                    ext="mp4",
                    tbr=int_or_none(variant.get("bitrate"), scale=0.001),
                    width=int_or_none(variant.get("width")),
                    height=int_or_none(variant.get("height")),
                    format_note="mp4",
                    source="twitter:syndication",
                )
            )
        for media in data.get("mediaDetails") or []:
            media_url = url_or_none(media.get("video_info", {}).get("variants", [{}])[0].get("url")) if media.get("video_info") else None
            media_url = media_url or url_or_none(media.get("url") or media.get("media_url"))
            if media_url and re.search(r"\.(mp4|m3u8)", media_url, re.I):
                formats.append(
                    self._format(media_url, format_id=f"media{len(formats)}", ext="mp4", format_note="media", source="twitter:fallback")
                )
        if not formats:
            raise ExtractorError("Tweet has no playable video")

        text = str_or_none(data.get("text")) or str_or_none(data.get("tweet_text")) or f"Twitter {tweet_id}"
        return self._build_info(
            match,
            url,
            tweet_id,
            text,
            formats,
            thumbnail=url_or_none((data.get("user") or {}).get("profile_image_url")),
            uploader=str_or_none((data.get("user") or {}).get("name") or (data.get("user") or {}).get("screen_name")),
        )
