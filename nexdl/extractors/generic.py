"""Universal fallback extractor for arbitrary pages with embedded media.

Scans JSON-LD, meta tags, <video>/<audio>/<source>/<track> elements, inline
JSON blobs, JavaScript variables, data-* attributes and raw media URLs. It is
the last extractor in the registry: any supported site is handled by a
dedicated extractor first, and this one catches everything else.

No site-specific JavaScript is bundled — detection is generic and safe.
"""

from __future__ import annotations

import html
import re
import urllib.parse
from typing import Any, Match

from ..exceptions import ExtractorError
from ..models import Format, MediaInfo
from ..utils import determine_ext, url_or_none
from .common import InfoExtractor

# Media file extensions recognised in raw page scans.
_MEDIA_EXT = (
    r"mp4|m4v|webm|mkv|mov|avi|flv|wmv|mpg|mpeg|3gp|ogv|ogg|ogx|"
    r"mp3|m4a|aac|flac|wav|opus|ogg|weba|webm|ts|m3u8|mpd"
)

# Keys in inline JSON/JS that commonly hold a media URL.
_URL_KEYS = (
    r"videoUrl|streamUrl|mediaUrl|playbackUrl|contentUrl|downloadUrl|"
    r"video_url|stream_url|media_url|playback_url|content_url|download_url|"
    r"src|file|url|uri|source|video|audio|playlist|manifest|hls|dash"
)

# Known embed hosts and the extractor name they map to.
_EMBED_HOSTS = {
    "youtube.com": "youtube",
    "youtu.be": "youtube",
    "player.vimeo.com": "vimeo",
    "vimeo.com": "vimeo",
    "dailymotion.com": "dailymotion",
    "dai.ly": "dailymotion",
    "facebook.com": "facebook",
    "fb.watch": "facebook",
    "tiktok.com": "tiktok",
    "instagram.com": "instagram",
    "reddit.com": "reddit",
    "redd.it": "reddit",
    "twitter.com": "twitter",
    "x.com": "twitter",
    "bsky.app": "bluesky",
}


class GenericIE(InfoExtractor):
    IE_NAME = "generic"
    IE_DESC = "Any page with a direct media URL, JSON-LD video or <video> tag"
    _VALID_URL = r"(?ix)^https?://"

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        page = self._page(url)
        formats: list[Format] = []
        title = self._og(page, "og:title") or self._title_from_html(page)
        thumb = self._og(page, "og:image") or self._og(page, "twitter:image")
        duration: int | None = None

        # ---- 1. JSON-LD (including nested @graph) -----------------------
        for ld in self._json_ld(page):
            title = title or self._title_from_ld(ld)
            thumb = thumb or self._thumbnail_from_ld(ld)
            duration = duration or self._duration_from_ld(ld)
            for content in self._jsonld_media(ld):
                media_url = url_or_none(content)
                if media_url:
                    formats.append(
                        self._format(
                            media_url,
                            format_id=f"jsonld{len(formats)}",
                            ext=determine_ext(media_url),
                            format_note="json-ld",
                            source="generic:json-ld",
                        )
                    )

        # ---- 2. Open Graph / Twitter Card meta tags ---------------------
        for prop in (
            "og:video:secure_url",
            "og:video:url",
            "og:video",
            "og:audio",
            "twitter:player:stream",
            "twitter:player",
            "twitter:image",
        ):
            raw = self._og(page, prop) or ""
            media_url = url_or_none(html.unescape(raw))
            if not media_url:
                continue
            # twitter:image and og:image are thumbnails unless they point to media.
            if prop in {"twitter:image", "og:image"} and not re.search(
                rf"\.({_MEDIA_EXT})(?:\?|$)", media_url, re.I
            ):
                continue
            formats.append(
                self._format(
                    media_url,
                    format_id=prop.replace(":", "_"),
                    ext=determine_ext(media_url),
                    format_note=prop,
                    source="generic:meta",
                )
            )

        # ---- 3. Inline JSON blobs ---------------------------------------
        for found in re.finditer(
            rf'"(?:{_URL_KEYS})"\s*:\s*"([^"\s]+)"',
            page,
            re.I,
        ):
            raw = html.unescape(found.group(1)).replace("\\/", "/")
            media_url = url_or_none(urllib.parse.urljoin(url, raw))
            if media_url:
                formats.append(
                    self._format(
                        media_url,
                        format_id=f"json{len(formats)}",
                        ext=determine_ext(media_url),
                        format_note="json blob",
                        source="generic:json",
                    )
                )

        # ---- 4. HTML media elements -------------------------------------
        for tag in re.findall(r"<(?:video|source|audio|embed)\b[^>]*>", page, re.I):
            src = self._search(tag, r'\b(?:src|data-src|data-url)\s*=\s*["\']([^"\']+)["\']')
            if not src:
                continue
            media_url = url_or_none(urllib.parse.urljoin(url, html.unescape(src)))
            if media_url:
                formats.append(
                    self._format(
                        media_url,
                        format_id=f"html{len(formats)}",
                        ext=determine_ext(media_url),
                        format_note="html media",
                        source="generic:html",
                    )
                )

        # ---- 5. JavaScript variable assignments -------------------------
        for found in re.finditer(
            rf"(?:var|let|const)?\s*(?:{_URL_KEYS})\s*[:=]\s*"
            r"[\"']([^\"']+\.(?:" + _MEDIA_EXT + r")[^\"']*)[\"']",
            page,
            re.I,
        ):
            raw = html.unescape(found.group(1)).replace("\\/", "/")
            media_url = url_or_none(urllib.parse.urljoin(url, raw))
            if media_url:
                formats.append(
                    self._format(
                        media_url,
                        format_id=f"js{len(formats)}",
                        ext=determine_ext(media_url),
                        format_note="javascript",
                        source="generic:js",
                    )
                )

        # ---- 6. Subtitle tracks -----------------------------------------
        subtitles: dict[str, list[dict[str, Any]]] = {}
        for tag in re.findall(r"<track\b[^>]*>", page, re.I):
            src = self._search(tag, r'\bsrc\s*=\s*["\']([^"\']+)["\']')
            if not src:
                continue
            track_url = url_or_none(urllib.parse.urljoin(url, html.unescape(src)))
            if not track_url:
                continue
            lang = self._search(tag, r'\bsrclang\s*=\s*["\']([^"\']+)["\']', default="und") or "und"
            label = self._search(tag, r'\blabel\s*=\s*["\']([^"\']+)["\']') or lang
            subtitles.setdefault(lang, []).append(
                {"url": track_url, "ext": "vtt", "name": label}
            )

        # ---- 7. Embedded iframes from known hosts -----------------------
        # If a page only embeds a known player, surface that player's URL so
        # callers can feed it back into extract_info() for full extraction.
        embed_urls: list[str] = []
        for tag in re.findall(r"<iframe\b[^>]*>", page, re.I):
            src = self._search(tag, r'\bsrc\s*=\s*["\']([^"\']+)["\']')
            if not src:
                continue
            embed_url = url_or_none(urllib.parse.urljoin(url, html.unescape(src)))
            if not embed_url:
                continue
            host = (urllib.parse.urlsplit(embed_url).hostname or "").lower()
            for known, name in _EMBED_HOSTS.items():
                if host == known or host.endswith("." + known):
                    embed_urls.append(embed_url)
                    break

        # ---- 8. Raw URL fallback ----------------------------------------
        if not formats:
            for media_url in re.findall(
                rf'https?://[^\s"\'<>\\]+\.(?:{_MEDIA_EXT})(?:\?[^\s"\'<>]*)?',
                page,
                re.I,
            ):
                media_url = html.unescape(media_url)
                formats.append(
                    self._format(
                        media_url,
                        format_id=f"regex{len(formats)}",
                        ext=determine_ext(media_url),
                        format_note="found in page",
                        source="generic:regex",
                    )
                )

        # If the page has no direct media but embeds a known player, surface
        # the embed URL as a format so callers can re-run extract_info() on it.
        if not formats and embed_urls:
            for embed_url in embed_urls:
                formats.append(
                    self._format(
                        embed_url,
                        format_id=f"embed{len(formats)}",
                        ext="html",
                        format_note="embedded player (re-extract this URL)",
                        source="generic:embed",
                    )
                )

        if not formats:
            raise ExtractorError("No media found on the page")

        # ---- Deduplicate --------------------------------------------------
        unique: list[Format] = []
        seen: set[str] = set()
        for fmt in formats:
            if fmt.url not in seen:
                seen.add(fmt.url)
                unique.append(fmt)

        page_id = (
            urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
            or urllib.parse.urlsplit(url).netloc
        )
        page_title = html.unescape(title) if title else f"Media from {urllib.parse.urlsplit(url).netloc}"
        info = self._build_info(
            match,
            url,
            page_id,
            page_title,
            unique,
            thumbnail=html.unescape(thumb) if thumb else None,
            duration=duration,
            subtitles=subtitles,
        )
        # Expose discovered embeds for callers (e.g. a "detect" CLI mode).
        if embed_urls:
            info.embed_urls = list(dict.fromkeys(embed_urls))
        return info

    # ---- helpers --------------------------------------------------------
    @classmethod
    def _jsonld_media(cls, ld: dict[str, Any]) -> list[Any]:
        """Collect every media URL from one JSON-LD object."""
        found: list[Any] = []
        for key in ("contentUrl", "embedUrl", "videoUrl"):
            value = ld.get(key)
            if isinstance(value, list):
                found.extend(value)
            elif value:
                found.append(value)
        for key in ("video", "audio"):
            entry = ld.get(key)
            entries = entry if isinstance(entry, list) else ([entry] if isinstance(entry, dict) else [])
            for item in entries:
                if isinstance(item, dict):
                    for inner in ("contentUrl", "url", "embedUrl"):
                        if item.get(inner):
                            found.append(item[inner])
        return found

    @staticmethod
    def _title_from_html(page: str) -> str | None:
        title = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.DOTALL)
        if title:
            cleaned = html.unescape(re.sub(r"\s+", " ", title.group(1))).strip()
            if cleaned:
                return cleaned
        return None
