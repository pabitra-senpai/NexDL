"""YouTube extractor using the public InnerTube player endpoint.

No proprietary token data is bundled. Callers that can generate a PoToken / visitor
data (for example from their own WebView) may pass them via ``opts``.
"""

from __future__ import annotations

import inspect
from typing import Any
from re import Match

from ..exceptions import ExtractorError, FormatError
from ..models import Format, MediaInfo
from ..utils import codecs_from_mime, int_or_none, parse_iso_timestamp, str_or_none
from .common import InfoExtractor

_API = "https://www.youtube.com/youtubei/v1/player"
# YouTube's *public* web-client API key, identical to the INNERTUBE_API_KEY
# value served in YouTube's own HTML. It is not a private credential; the
# extractor prefers the key read from the page (or --api-key) at runtime.
_FALLBACK_KEY = "AIzaSyAO_FJ2SlqU8Q4STEHLGCilw_Y9_11qcW8"
_CLIENTS: dict[str, dict[str, Any]] = {
    "android": {
        "clientName": "ANDROID",
        "clientVersion": "20.10.38",
        "androidSdkVersion": 35,
        "osName": "Android",
        "osVersion": "14",
        "userAgent": "com.google.android.youtube/20.10.38 (Linux; U; Android 14) gzip",
        "header_name": "X-Youtube-Client-Name",
        "header_value": "3",
    },
    "ios": {
        "clientName": "IOS",
        "clientVersion": "20.10.4",
        "deviceMake": "Apple",
        "deviceModel": "iPhone16,2",
        "osName": "iPhone",
        "osVersion": "18.3.1.22D72",
        "userAgent": "com.google.ios.youtube/20.10.4 (iPhone16,2; U; CPU iOS 18_3_1 like Mac OS X;)",
        "header_name": "X-Youtube-Client-Name",
        "header_value": "5",
    },
    "web": {
        "clientName": "WEB",
        "clientVersion": "2.20250312.04.00",
        "userAgent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        "header_name": "X-Youtube-Client-Name",
        "header_value": "1",
    },
    "tv": {
        "clientName": "TVHTML5",
        "clientVersion": "7.20250312",
        "userAgent": "Mozilla/5.0 (ChromiumStylePlatform) Cobalt/Version",
        "header_name": "X-Youtube-Client-Name",
        "header_value": "7",
    },
}


class YouTubeIE(InfoExtractor):
    IE_NAME = "youtube"
    IE_DESC = "YouTube videos, shorts and live streams"
    _VALID_URL = (
        r"(?ix)^(?:https?://)?(?:(?:www|m|music)\.)?(?:youtube\.com/"
        r"(?:(?:watch|embed|shorts|live|v)/(?:[^\?&]*?)(?:v=|/)?(?P<id>[\w-]{11})"
        r"|watch\?(?:[^#]*&)?v=(?P<vid>[\w-]{11}))|youtu\.be/(?P<short>[\w-]{11}))"
    )

    @staticmethod
    def _decipher(decipher: Any, entry: dict[str, Any]) -> str | None:
        """Resolve a ciphered entry with a caller-supplied callback.

        Supported signatures: ``callback(entry) -> url`` (or a dict with a
        ``url`` key) and the legacy ``callback(url, cipher) -> url``.
        """
        cipher = str_or_none(entry.get("signatureCipher")) or ""
        media_url = str_or_none(entry.get("url")) or ""
        legacy = False
        try:
            required = [
                param
                for param in inspect.signature(decipher).parameters.values()
                if param.kind
                in (
                    inspect.Parameter.POSITIONAL_ONLY,
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                )
                and param.default is inspect.Parameter.empty
            ]
            legacy = len(required) >= 2
        except (TypeError, ValueError):
            pass
        if legacy:
            resolved = decipher(media_url, cipher)
        else:
            try:
                resolved = decipher(entry)
            except TypeError:
                resolved = decipher(media_url, cipher)
        if isinstance(resolved, dict):
            return str_or_none(resolved.get("url"))
        return str_or_none(resolved)

    def _player_response(
        self,
        video_id: str,
        api_key: str,
        visitor_data: str | None,
        client_key: str,
        opts: dict[str, Any],
    ) -> dict[str, Any]:
        """Issue one InnerTube player request with the given client profile."""
        client = _CLIENTS.get(client_key, _CLIENTS["android"])
        context_client = dict(client)
        for noisy in ("header_name", "header_value"):
            context_client.pop(noisy, None)
        if opts.get("client_version"):
            context_client["clientVersion"] = opts["client_version"]
        context: dict[str, Any] = {
            "client": context_client,
            "hl": opts.get("hl", "en"),
            "gl": opts.get("gl", "US"),
        }
        payload: dict[str, Any] = {
            "context": context,
            "videoId": video_id,
            "contentCheckOk": True,
            "racyCheckOk": True,
        }
        potoken = opts.get("po_token")
        if potoken:
            content_context: dict[str, Any] = {"poToken": potoken}
            if visitor_data:
                content_context["visitorData"] = visitor_data
            payload["playbackContext"] = {"contentPlaybackContext": content_context}
        if opts.get("params"):
            payload["params"] = opts["params"]
        headers = {
            "Content-Type": "application/json",
            client["header_name"]: client["header_value"],
            "X-Youtube-Client-Version": context_client["clientVersion"],
            "Origin": "https://www.youtube.com",
            "Referer": f"https://www.youtube.com/watch?v={video_id}",
        }
        result = self._post_json(f"{_API}?key={api_key}", payload, headers=headers)
        return result if isinstance(result, dict) else {}

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        video_id = next((g for g in match.groups() if g), None)
        if not video_id:
            raise ExtractorError("Could not find a YouTube video id")
        video_id = video_id[:11]

        page = ""
        try:
            page = self._page(f"https://www.youtube.com/watch?v={video_id}")
        except ExtractorError:
            pass
        api_key = (
            str_or_none(opts.get("api_key"))
            or self._search(page, r'"INNERTUBE_API_KEY"\s*:\s*"([^"]+)"')
            or _FALLBACK_KEY
        )
        visitor_data = opts.get("visitor_data") or self._search(page, r'"VISITOR_DATA"\s*:\s*"([^"]+)"')

        requested_client = str(opts.get("client") or "android").lower()
        candidates = [requested_client] + [
            key for key in ("ios", "web", "tv", "android") if key != requested_client
        ]
        response: dict[str, Any] = {}
        client_key = requested_client
        tried: list[str] = []
        reason = "unknown reason"
        for candidate in candidates:
            tried.append(candidate)
            response = self._player_response(
                video_id, api_key, visitor_data, candidate, opts
            )
            status = response.get("playabilityStatus") or {}
            if status.get("status") == "OK":
                client_key = candidate
                break
            reason = (
                str_or_none(status.get("reason"))
                or str_or_none(status.get("messages", [None])[0])
                or reason
            )
            # Other non-OK statuses can be client-specific too; try the next
            # profile before giving up. The combined error is raised below.
        else:
            raise ExtractorError(
                "YouTube refused playback on clients " + ", ".join(tried)
                + f": {reason}. Try po_token/visitor_data or opts['client']."
            )

        details = response.get("videoDetails") or {}
        micro = ((response.get("microformat") or {}).get("playerMicroformatRenderer") or {})
        streaming = response.get("streamingData") or {}

        formats: list[Format] = []
        ciphered = 0
        decipher = opts.get("format_decipher")
        for entry in list(streaming.get("formats") or []) + list(streaming.get("adaptiveFormats") or []):
            media_url = str_or_none(entry.get("url"))
            if not media_url and callable(decipher):
                media_url = self._decipher(decipher, entry)
            if not media_url:
                ciphered += 1
                continue
            mime = str_or_none(entry.get("mimeType")) or ""
            ext, codecs = codecs_from_mime(mime)
            parts = [part.strip() for part in codecs.split(",") if part.strip()]
            vcodec: str | None = None
            acodec: str | None = None
            if mime.startswith("audio/"):
                vcodec, acodec = "none", (parts[0] if parts else None)
            elif mime.startswith("video/"):
                vcodec = parts[0] if parts else None
                acodec = parts[1] if len(parts) > 1 else "none"
            else:
                vcodec = parts[0] if parts else None
                acodec = parts[1] if len(parts) > 1 else None
            fmt = self._format(
                media_url,
                format_id=str(entry.get("itag") or len(formats)),
                ext=ext,
                width=int_or_none(entry.get("width")),
                height=int_or_none(entry.get("height")),
                fps=entry.get("fps"),
                tbr=int_or_none(entry.get("bitrate"), scale=0.001) or int_or_none(entry.get("averageBitrate"), scale=0.001),
                vcodec=vcodec,
                acodec=acodec,
                filesize=int_or_none(entry.get("contentLength")),
                format_note=str_or_none(entry.get("qualityLabel")) or str_or_none(entry.get("quality")),
                source=f"youtube:{client_key}",
            )
            formats.append(fmt)

        manifest = streaming.get("hlsManifestUrl") or streaming.get("dashManifestUrl")
        if manifest:
            formats.append(
                self._format(
                    manifest,
                    format_id="hls" if "hls" in str(manifest) else "dash",
                    ext="m3u8" if "hls" in str(manifest) else "mpd",
                    protocol="hls" if "hls" in str(manifest) else "dash",
                    format_note="live manifest",
                    source=f"youtube:{client_key}",
                )
            )

        captions = ((response.get("captions") or {}).get(
            "playerCaptionsTracklistRenderer"
        ) or {})
        subtitles: dict[str, list[dict[str, Any]]] = {}
        for track in captions.get("captionTracks") or []:
            base_url = str_or_none(track.get("baseUrl"))
            lang = str_or_none(track.get("languageCode")) or "und"
            if not base_url:
                continue
            joiner = "&" if "?" in base_url else "?"
            name = track.get("name")
            if isinstance(name, dict):
                name = str_or_none(name.get("simpleText")) or "".join(
                    str(run.get("text") or "") for run in name.get("runs") or []
                )
            elif isinstance(name, list):
                name = "".join(
                    str(item.get("text") or "")
                    for item in name
                    if isinstance(item, dict)
                )
            subtitles.setdefault(lang, []).append(
                {
                    "url": f"{base_url}{joiner}fmt=vtt",
                    "ext": "vtt",
                    "name": str_or_none(name) or lang,
                    "automatic": bool(track.get("kind") == "asr"),
                }
            )

        if not formats:
            if ciphered:
                raise FormatError(
                    f"{ciphered} YouTube formats are signature-ciphered. "
                    "Pass opts['format_decipher'] (callback(entry) -> URL) "
                    "or choose another client."
                )
            raise ExtractorError("YouTube returned no streaming formats")

        thumbnails = (((details.get("thumbnail") or {}).get("thumbnails")) or [])
        thumb = thumbnails[-1].get("url") if thumbnails else None
        return self._build_info(
            match,
            url,
            details.get("videoId") or video_id,
            str_or_none(details.get("title")) or str_or_none(micro.get("title")) or f"YouTube {video_id}",
            formats,
            thumbnail=str_or_none(thumb),
            description=str_or_none(details.get("shortDescription")),
            duration=int_or_none(details.get("lengthSeconds")),
            uploader=str_or_none(details.get("author")),
            timestamp=parse_iso_timestamp(micro.get("uploadDate")),
            is_live=bool(details.get("isLiveContent")),
            subtitles=subtitles,
        )
