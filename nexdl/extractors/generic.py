"""Universal fallback extractor for arbitrary pages with embedded media.

The last extractor in the registry. It scans every common place a media URL can
hide: JSON-LD, meta tags, HTML elements, inline JSON blobs, JavaScript
variables, obfuscated/eval-packed scripts, base64 strings, API endpoints,
iframes (known and unknown) and raw URLs.

Nothing site-specific is bundled; detection is generic and safe.
"""

from __future__ import annotations

import base64
import html
import json
import re
import urllib.parse
from typing import Any, Iterator, Match

from ..exceptions import ExtractorError
from ..models import Format, MediaInfo
from ..utils import (
    determine_ext,
    parse_m3u8_master,
    str_or_none,
    url_or_none,
)
from .common import InfoExtractor

# Extensions accepted as real media candidates in raw page scans.
_MEDIA_EXT = (
    r"mp4|m4v|webm|mkv|mov|avi|flv|wmv|mpg|mpeg|3gp|ogv|"
    r"mp3|m4a|aac|flac|wav|opus|ogg|weba|ts|m3u8|mpd"
)

# JSON/JS keys that commonly hold media URLs.
_URL_KEYS = (
    r"videoUrl|streamUrl|mediaUrl|playbackUrl|contentUrl|downloadUrl|"
    r"video_url|stream_url|media_url|playback_url|content_url|download_url|"
    r"src|file|url|uri|source|video|audio|playlist|manifest|hls|dash"
)

# Known embed hosts (these get a dedicated second extraction pass).
_EMBED_HOSTS = {
    "youtube.com": "youtube", "youtu.be": "youtube",
    "player.vimeo.com": "vimeo", "vimeo.com": "vimeo",
    "dailymotion.com": "dailymotion", "dai.ly": "dailymotion",
    "facebook.com": "facebook", "fb.watch": "facebook",
    "tiktok.com": "tiktok", "instagram.com": "instagram",
    "reddit.com": "reddit", "redd.it": "reddit",
    "twitter.com": "twitter", "x.com": "twitter",
    "bsky.app": "bluesky",
}

_DRM_MARKERS = (
    "widevine", "playready", "fairplay", "sample-aes", "contentprotection",
    "com.widevine.alpha", "com.microsoft.playready", "com.apple.fps",
)

# Source priority: higher wins when formats are ranked.
_SOURCE_SCORE = {
    "generic:json-ld": 100,
    "generic:meta": 90,
    "generic:html": 85,
    "generic:json": 80,
    "generic:iframe": 78,
    "generic:js": 70,
    "generic:api": 60,
    "generic:embed": 55,
    "generic:regex": 20,
}

# Patterns for endpoints called from JavaScript.
_API_PATTERNS = (
    r"fetch\(\s*[\"']([^\"']+)[\"']",
    r"axios\.(?:get|post)\(\s*[\"']([^\"']+)[\"']",
    r"\$\.ajax\(\s*(?:\{\s*)?url\s*:\s*[\"']([^\"']+)[\"']",
    r"[\"'](/api/[^\"']+)[\"']",
    r"[\"'](/ajax/[^\"']+)[\"']",
)


class GenericIE(InfoExtractor):
    IE_NAME = "generic"
    IE_DESC = "Any page with a direct media URL, JSON-LD video or <video> tag"
    _VALID_URL = r"(?ix)^https?://"

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        page = self._page(url)
        parts = urllib.parse.urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        notes: list[str] = []

        def note(message: str) -> None:
            notes.append(message)
            diagnostics = getattr(self.http, "diagnostics", None)
            if isinstance(diagnostics, list):
                diagnostics.append(f"generic: {message}")

        def source_of(text_source: str, default: str) -> str:
            """Propagate 'generic:api' when a candidate came from an endpoint."""
            return text_source if text_source.startswith("generic:") else default

        # ---- DRM guard: report clearly, never attempt to bypass ----------
        lowered = page.lower()
        if any(marker in lowered for marker in _DRM_MARKERS):
            raise ExtractorError(
                "This media is DRM-protected (Widevine/PlayReady/FairPlay/"
                "SAMPLE-AES). NexDL does not decrypt or bypass DRM."
            )

        # ---- 0. Preprocess obfuscated scripts ----------------------------
        expanded = self._expand_scripts(page)
        if expanded != page:
            note("decoded obfuscated JavaScript (eval/atob/escape/unquote)")

        # ---- 1. Follow JS-discovered API endpoints -----------------------
        aux_texts: list[tuple[str, str]] = []
        endpoint_urls: list[str] = []
        for pattern in _API_PATTERNS:
            for found in re.findall(pattern, expanded, re.I):
                endpoint = urllib.parse.urljoin(url, html.unescape(found))
                if endpoint not in endpoint_urls and len(endpoint_urls) < 4:
                    endpoint_urls.append(endpoint)
        for endpoint in endpoint_urls:
            try:
                text = self.http.get_text(
                    endpoint, headers={"Referer": url, "Origin": origin}
                )
                if text:
                    aux_texts.append((text, "generic:api"))
                    note(f"fetched API endpoint {endpoint}")
            except Exception as exc:
                note(f"API endpoint failed: {endpoint} ({exc})")

        # All scanning operates on the original page, the decoded text and
        # any auxiliary endpoint responses.
        scan_targets = [(page, "page")] + [
            (expanded, "decoded")
        ] + aux_texts

        formats: list[Format] = []
        title = self._og(page, "og:title") or self._title_from_html(page)
        thumb = self._og(page, "og:image") or self._og(page, "twitter:image")
        duration: int | None = None

        # ---- 2. JSON-LD (including nested @graph) ------------------------
        jsonld_count = 0
        for ld in self._json_ld(page):
            title = title or self._title_from_ld(ld)
            thumb = thumb or self._thumbnail_from_ld(ld)
            duration = duration or self._duration_from_ld(ld)
            for content in self._jsonld_media(ld):
                media_url = url_or_none(content)
                if media_url:
                    formats.append(
                        self._format(
                            media_url, format_id=f"jsonld{len(formats)}",
                            ext=determine_ext(media_url), format_note="json-ld",
                            source="generic:json-ld",
                        )
                    )
                    jsonld_count += 1
        note(f"JSON-LD: {jsonld_count} candidate(s)")

        # ---- 3. Structured JSON blobs (recursive walk) -------------------
        blob_count = 0
        for text, text_source in scan_targets:
            for blob in self._json_blobs(text):
                for media_url in self._walk_json_urls(blob, url):
                    formats.append(
                        self._format(
                            media_url, format_id=f"blob{len(formats)}",
                            ext=determine_ext(media_url), format_note="json blob",
                            source=source_of(text_source, "generic:json"),
                        )
                    )
                    blob_count += 1
        note(f"inline JSON: {blob_count} candidate(s)")

        # ---- 4. Meta tags ------------------------------------------------
        meta_count = 0
        for prop in (
            "og:video:secure_url", "og:video:url", "og:video", "og:audio",
            "twitter:player:stream", "twitter:player", "twitter:image",
        ):
            for text, text_source in scan_targets:
                raw = self._og(text, prop) or ""
                media_url = url_or_none(html.unescape(raw))
                if not media_url:
                    continue
                if prop in {"twitter:image", "og:image"} and not re.search(
                    rf"\.({_MEDIA_EXT})(?:\?|$)", media_url, re.I
                ):
                    continue
                formats.append(
                    self._format(
                        media_url, format_id=prop.replace(":", "_"),
                        ext=determine_ext(media_url), format_note=prop,
                        source=source_of(text_source, "generic:meta"),
                    )
                )
                meta_count += 1
                break
        note(f"meta tags: {meta_count} candidate(s)")

        # ---- 5. HTML media elements --------------------------------------
        html_count = 0
        for text, text_source in scan_targets:
            for tag in re.findall(
                r"<(?:video|source|audio|embed)\b[^>]*>", text, re.I
            ):
                src = self._search(
                    tag, r'\b(?:src|data-src|data-url)\s*=\s*["\']([^"\']+)["\']'
                )
                if not src:
                    continue
                media_url = url_or_none(
                    urllib.parse.urljoin(url, html.unescape(src))
                )
                if media_url:
                    formats.append(
                        self._format(
                            media_url, format_id=f"html{len(formats)}",
                            ext=determine_ext(media_url), format_note="html media",
                            source=source_of(text_source, "generic:html"),
                        )
                    )
                    html_count += 1
        note(f"HTML media: {html_count} candidate(s)")

        # ---- 6. JavaScript variable assignments --------------------------
        js_count = 0
        for text, text_source in scan_targets:
            for found in re.finditer(
                rf"(?:var|let|const)?\s*(?:{_URL_KEYS})\s*[:=]\s*"
                r"[\"']([^\"']+\.(?:" + _MEDIA_EXT + r")[^\"']*)[\"']",
                text,
                re.I,
            ):
                raw = html.unescape(found.group(1)).replace("\\/", "/")
                media_url = url_or_none(urllib.parse.urljoin(url, raw))
                if media_url:
                    formats.append(
                        self._format(
                            media_url, format_id=f"js{len(formats)}",
                            ext=determine_ext(media_url), format_note="javascript",
                            source=source_of(text_source, "generic:js"),
                        )
                    )
                    js_count += 1
        note(f"JavaScript: {js_count} candidate(s)")

        # ---- 7. Subtitle tracks ------------------------------------------
        subtitles: dict[str, list[dict[str, Any]]] = {}
        for text, _source in scan_targets:
            for tag in re.findall(r"<track\b[^>]*>", text, re.I):
                src = self._search(tag, r'\bsrc\s*=\s*["\']([^"\']+)["\']')
                if not src:
                    continue
                track_url = url_or_none(
                    urllib.parse.urljoin(url, html.unescape(src))
                )
                if not track_url:
                    continue
                lang = self._search(
                    tag, r'\bsrclang\s*=\s*["\']([^"\']+)["\']', default="und"
                ) or "und"
                label = self._search(
                    tag, r'\blabel\s*=\s*["\']([^"\']+)["\']'
                ) or lang
                subtitles.setdefault(lang, []).append(
                    {"url": track_url, "ext": "vtt", "name": label}
                )

        # ---- 8. Iframes: auto re-extract known, recurse into unknown -----
        embed_urls: list[str] = []
        iframe_formats: list[Format] = []
        seen_iframes: set[str] = set()

        def collect_iframes(text: str) -> list[str]:
            found: list[str] = []
            for tag in re.findall(r"<iframe\b[^>]*>", text, re.I):
                src = self._search(tag, r'\bsrc\s*=\s*["\']([^"\']+)["\']')
                if not src:
                    continue
                embed = url_or_none(
                    urllib.parse.urljoin(url, html.unescape(src))
                )
                if embed and embed not in found:
                    found.append(embed)
            return found

        def follow_unknown(embed_url: str, depth: int = 1) -> None:
            if depth > 2 or embed_url in seen_iframes:
                return
            seen_iframes.add(embed_url)
            try:
                frame_page = self.http.get_text(
                    embed_url, headers={"Referer": url, "Origin": origin}
                )
            except Exception as exc:
                note(f"iframe fetch failed: {embed_url} ({exc})")
                return
            if not frame_page:
                return
            # Scan the iframe page with the same generic scanner.
            local: list[Format] = []
            for content in self._jsonld_media_from_page(frame_page):
                media_url = url_or_none(content)
                if media_url:
                    local.append(
                        self._format(media_url, format_id=f"iframe{len(local)}",
                                     ext=determine_ext(media_url),
                                     format_note="iframe media",
                                     source="generic:iframe")
                    )
            for blob in self._json_blobs(frame_page):
                for media_url in self._walk_json_urls(blob, embed_url):
                    local.append(
                        self._format(media_url, format_id=f"iframe{len(local)}",
                                     ext=determine_ext(media_url),
                                     format_note="iframe json",
                                     source="generic:iframe")
                    )
            for tag in re.findall(
                r"<(?:video|source|audio)\b[^>]*>", frame_page, re.I
            ):
                src = self._search(
                    tag, r'\b(?:src|data-src|data-url)\s*=\s*["\']([^"\']+)["\']'
                )
                if src:
                    media_url = url_or_none(
                        urllib.parse.urljoin(embed_url, html.unescape(src))
                    )
                    if media_url:
                        local.append(
                            self._format(media_url, format_id=f"iframe{len(local)}",
                                         ext=determine_ext(media_url),
                                         format_note="iframe media",
                                         source="generic:iframe")
                        )
            iframe_formats.extend(local)
            note(f"unknown iframe {embed_url}: {len(local)} candidate(s)")
            for nested in collect_iframes(frame_page):
                follow_unknown(nested, depth + 1)

        known_embeds: list[str] = []
        unknown_embeds: list[str] = []
        for text, _source in scan_targets:
            for embed in collect_iframes(text):
                if embed in embed_urls:
                    continue
                embed_urls.append(embed)
                host = (urllib.parse.urlsplit(embed).hostname or "").lower()
                if any(host == name or host.endswith("." + name) for name in _EMBED_HOSTS):
                    known_embeds.append(embed)
                else:
                    unknown_embeds.append(embed)
        note(f"iframes: {len(known_embeds)} known, {len(unknown_embeds)} unknown")
        for embed in unknown_embeds:
            follow_unknown(embed)
        formats.extend(iframe_formats)

        # ---- 9. Raw URL fallback -----------------------------------------
        raw_count = 0
        if not formats:
            for text, text_source in scan_targets:
                for media_url in re.findall(
                    rf'https?://[^\s"\'<>\\]+\.(?:{_MEDIA_EXT})(?:\?[^\s"\'<>]*)?',
                    text,
                    re.I,
                ):
                    media_url = html.unescape(media_url)
                    formats.append(
                        self._format(
                            media_url, format_id=f"regex{len(formats)}",
                            ext=determine_ext(media_url),
                            format_note="found in page",
                            source=source_of(text_source, "generic:regex"),
                        )
                    )
                    raw_count += 1
        note(f"raw URL fallback: {raw_count} candidate(s)")

        # ---- 10. Master manifest variants at detection time ---------------
        for fmt in list(formats):
            if fmt.ext == "m3u8" and fmt.protocol != "hls":
                continue
            if fmt.ext != "m3u8" and "m3u8" not in fmt.url:
                continue
            try:
                manifest = self.http.get_text(
                    fmt.url, headers={"Referer": url, "Origin": origin}
                )
            except Exception:
                continue
            for variant in parse_m3u8_master(manifest, fmt.url):
                media_url = url_or_none(variant["url"])
                if not media_url or any(f.url == media_url for f in formats):
                    continue
                formats.append(
                    self._format(
                        media_url,
                        format_id=f"variant-{variant.get('format_id', len(formats))}",
                        ext="m3u8",
                        protocol="hls",
                        width=variant.get("width"),
                        height=variant.get("height"),
                        tbr=variant.get("tbr"),
                        format_note=variant.get("format_note") or "HLS variant",
                        source="generic:variant",
                    )
                )

        # If only embeds were found, keep the player URL as a re-extractable
        # format even when the automatic second pass fails.
        if not formats and embed_urls:
            for embed in embed_urls:
                formats.append(
                    self._format(
                        embed, format_id=f"embed{len(formats)}", ext="html",
                        format_note="embedded player (re-extract this URL)",
                        source="generic:embed",
                    )
                )

        if not formats:
            raise ExtractorError(
                "No media found on the page "
                f"({'; '.join(notes) if notes else 'all detectors returned 0'})"
            )

        # ---- 11. Deduplicate, score, validate ----------------------------
        unique: list[Format] = []
        seen: set[str] = set()
        for fmt in formats:
            if fmt.url not in seen:
                seen.add(fmt.url)
                unique.append(fmt)

        if opts.get("validate_urls"):
            unique = self._validate(unique, url, origin)

        def score(fmt: Format) -> int:
            value = _SOURCE_SCORE.get(fmt.source or "", 10)
            if fmt.ext in {"mp4", "webm", "mkv", "m4a", "mp3", "m3u8", "mpd"}:
                value += 30
            if fmt.height:
                value += min(fmt.height, 2160) // 100
            if fmt.tbr:
                value += min(int(fmt.tbr), 20000) // 1000
            return value

        unique.sort(key=score, reverse=True)
        note(f"final formats: {len(unique)}")

        # ---- 12. Default Referer / Origin on every format ----------------
        for fmt in unique:
            headers = dict(fmt.http_headers or {})
            headers.setdefault("Referer", url)
            headers.setdefault("Origin", origin)
            fmt.http_headers = headers

        # ---- 13. Build result --------------------------------------------
        page_id = (
            urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
            or parts.netloc
        )
        info = self._build_info(
            match,
            url,
            page_id,
            html.unescape(title) if title else f"Media from {parts.netloc}",
            unique,
            thumbnail=html.unescape(thumb) if thumb else None,
            duration=duration,
            subtitles=subtitles,
        )
        if embed_urls:
            info.embed_urls = list(dict.fromkeys(embed_urls))

        # ---- 14. Auto re-extract known embeds ----------------------------
        if known_embeds and opts.get("follow_embeds", True):
            try:
                from . import extract_info as _extract_info  # local: avoid cycle
            except ImportError:  # pragma: no cover
                _extract_info = None
            if _extract_info is not None:
                for embed in known_embeds:
                    try:
                        embedded = _extract_info(embed, http=self.http, **opts)
                        for fmt in embedded.formats:
                            if fmt.url not in seen:
                                seen.add(fmt.url)
                                fmt.http_headers.setdefault("Referer", url)
                                fmt.http_headers.setdefault("Origin", origin)
                                info.formats.append(fmt)
                                note(f"re-extracted embed {embed}")
                    except Exception as exc:
                        note(f"embed re-extraction failed: {embed} ({exc})")
        return info

    # ---- helpers --------------------------------------------------------
    def _validate(
        self, formats: list[Format], referer: str, origin: str
    ) -> list[Format]:
        """Drop candidates that do not look like media (opt-in HEAD check)."""
        kept: list[Format] = []
        for fmt in formats[:24]:
            try:
                response = self.http.head(
                    fmt.url,
                    headers={"Referer": referer, "Origin": origin, **fmt.http_headers},
                )
                ctype = (response.headers.get("content-type") or "").lower()
                allowed = (
                    ctype.startswith("video/")
                    or ctype.startswith("audio/")
                    or "mpegurl" in ctype
                    or "dash+xml" in ctype
                    or "octet-stream" in ctype
                )
                if ctype and not allowed:
                    continue
            except Exception:
                pass  # HEAD unsupported: keep the candidate
            kept.append(fmt)
        return kept or formats

    @staticmethod
    def _decode_escapes(text: str) -> str:
        def hex_repl(match: re.Match[str]) -> str:
            try:
                return chr(int(match.group(1), 16))
            except ValueError:
                return match.group(0)

        def uni_repl(match: re.Match[str]) -> str:
            try:
                return chr(int(match.group(1), 16))
            except ValueError:
                return match.group(0)

        text = re.sub(r"\\x([0-9a-fA-F]{2})", hex_repl, text)
        text = re.sub(r"\\u([0-9a-fA-F]{4})", uni_repl, text)
        return text

    @classmethod
    def _expand_scripts(cls, page: str) -> str:
        """Decode common obfuscation so the regex scanners can see URLs."""
        extra: list[str] = []

        # atob("base64") -> decoded text
        for found in re.finditer(
            r"\batob\(\s*[\"']([A-Za-z0-9+/=]{8,})[\"']\s*\)", page
        ):
            try:
                extra.append(
                    base64.b64decode(found.group(1)).decode("utf-8", "replace")
                )
            except Exception:
                pass

        # eval(function(p,a,c,k,e,d)...) Dean-Edwards style packer
        pattern = re.compile(
            r"eval\s*\(\s*function\s*\(\s*p\s*,\s*a\s*,\s*c\s*,\s*k\s*,\s*e\s*,\s*d\s*\)"
            r"\s*\{.*?\}\s*\(\s*['\"]([^'\"]*)['\"]\s*,\s*(\d+)\s*,\s*(\d+)\s*,"
            r"\s*['\"]([^'\"]*)['\"]\s*\.split\(\s*['\"]\|['\"]\s*\)\s*\)\s*\)",
            re.S,
        )
        for match in pattern.finditer(page):
            payload, base, words = match.group(1), int(match.group(2)), match.group(4)
            dictionary = words.split("|")

            def repl(token: re.Match[str]) -> str:
                value = token.group(0)
                try:
                    index = int(value, base)
                    return dictionary[index] if 0 <= index < len(dictionary) else value
                except ValueError:
                    return value

            extra.append(cls._decode_escapes(re.sub(r"\w+", repl, payload)))

        # Percent-encoded JSON / URLs
        for found in re.finditer(r"(%7B[0-9A-Fa-f%]+%7D)", page):
            extra.append(urllib.parse.unquote(found.group(1)))

        text = cls._decode_escapes(page)
        if extra:
            text += "\n" + "\n".join(extra)
        return text

    @staticmethod
    def _json_blobs(text: str) -> Iterator[Any]:
        """Yield parsed objects from <script> JSON and window.__X__ blobs."""
        decoder = json.JSONDecoder()
        for script in re.findall(
            r"<script[^>]*>(.*?)</script>", text, re.I | re.S
        ):
            stripped = script.strip()
            if stripped[:1] in "{[":
                try:
                    yield json.loads(stripped)
                except Exception:
                    pass
        pattern = re.compile(
            r"(?:window\.)?(__[A-Za-z0-9_]+__|ytInitial[A-Za-z]+)\s*=\s*"
        )
        for match in pattern.finditer(text):
            start = match.end()
            while start < len(text) and text[start].isspace():
                start += 1
            if start >= len(text) or text[start] not in "{[":
                continue
            try:
                value, _ = decoder.raw_decode(text[start:])
                yield value
            except Exception:
                pass

    @classmethod
    def _walk_json_urls(cls, obj: Any, base: str) -> Iterator[str]:
        """Recursively find media URLs inside arbitrary JSON structures."""
        if isinstance(obj, str):
            candidate = html.unescape(obj).replace("\\/", "/")
            if re.search(rf"\.({_MEDIA_EXT})(?:\?|$)", candidate, re.I):
                media_url = url_or_none(urllib.parse.urljoin(base, candidate))
                if media_url:
                    yield media_url
        elif isinstance(obj, dict):
            for value in obj.values():
                yield from cls._walk_json_urls(value, base)
        elif isinstance(obj, list):
            for item in obj:
                yield from cls._walk_json_urls(item, base)

    @staticmethod
    def _jsonld_media(ld: dict[str, Any]) -> list[Any]:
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

    def _jsonld_media_from_page(self, page: str) -> list[Any]:
        found: list[Any] = []
        for ld in self._json_ld(page):
            found.extend(self._jsonld_media(ld))
        return found

    @staticmethod
    def _title_from_html(page: str) -> str | None:
        title = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.DOTALL)
        if title:
            cleaned = html.unescape(re.sub(r"\s+", " ", title.group(1))).strip()
            if cleaned:
                return cleaned
        return None
