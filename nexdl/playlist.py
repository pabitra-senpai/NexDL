"""Lightweight YouTube playlist/channel discovery (flat entries only).

Extractors still return one ``MediaInfo`` at a time; this module only resolves a
playlist/channel URL into ordered video entries that the CLI can iterate over.
No credentials are bundled — the public InnerTube key is read from the page at
runtime with the same published fallback used by the YouTube extractor.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from collections.abc import Iterator

from .exceptions import ExtractorError
from .extractors.youtube import _CLIENTS, _FALLBACK_KEY
from .networking import HttpClient
from .utils import str_or_none

_PLAYLIST_RE = re.compile(
    r"(?ix)^https?://(?:www\.)?youtube\.com/(?:playlist\?[^#]*?\blist=(?P<list>[\w-]+)"
    r"|watch\?[^#]*?\blist=(?P<watchlist>[\w-]+))"
)
_CHANNEL_RE = re.compile(
    r"(?ix)^https?://(?:www\.)?youtube\.com/(?:@(?P<handle>[^/?#]+)"
    r"|(?:channel|embed/channel)/(?P<ucid>UC[\w-]+)|(?:c|user)/(?P<slug>[^/?#]+))"
)
_KEY_RE = re.compile(r'"INNERTUBE_API_KEY"\s*:\s*"([^"]+)"')
_ID_RE = re.compile(r'"(?:channelId|browseId)"\s*:\s*"(UC[\w-]+)"')


@dataclass
class PlaylistInfo:
    id: str
    webpage_url: str
    title: str | None = None
    entries: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "webpage_url": self.webpage_url,
            "entries": [dict(entry) for entry in self.entries],
        }


def is_playlist_url(url: str) -> bool:
    return bool(_PLAYLIST_RE.search(url) or _CHANNEL_RE.search(url))


def _title_of(node: dict[str, Any]) -> str | None:
    title = node.get("title")
    if isinstance(title, dict):
        title = str_or_none(title.get("simpleText")) or "".join(
            str(run.get("text") or "") for run in title.get("runs") or []
        )
    elif isinstance(title, list):
        title = "".join(
            str_or_none(item.get("text")) or ""
            for item in title
            if isinstance(item, dict)
        )
    return str_or_none(title)


def _walk(obj: Any) -> Iterator[tuple[str, str | None]]:
    """Yield ``(video_id, title)`` from every known renderer in a response."""
    if isinstance(obj, dict):
        for key in (
            "playlistVideoRenderer",
            "playlistPanelVideoRenderer",
            "videoRenderer",
            "gridVideoRenderer",
            "reelItemRenderer",
            "richItemRenderer",
        ):
            node = obj.get(key)
            if isinstance(node, dict):
                video_id = str_or_none(node.get("videoId"))
                if video_id:
                    yield video_id, _title_of(node)
        for value in obj.values():
            yield from _walk(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk(item)


def extract_playlist(
    url: str,
    http: HttpClient | None = None,
    playlist_end: int | None = None,
    timeout: float | None = None,
    **opts: Any,
) -> PlaylistInfo:
    """Resolve a YouTube playlist/channel URL into flat video entries."""
    http = http or (HttpClient(timeout=float(timeout)) if timeout else HttpClient())
    playlist_match = _PLAYLIST_RE.search(url)
    channel_match = _CHANNEL_RE.search(url)
    if not (playlist_match or channel_match):
        raise ExtractorError(f"Not a YouTube playlist/channel URL: {url}")

    page = ""
    try:
        page = http.get_text(url)
    except Exception:
        pass
    key_match = _KEY_RE.search(page)
    api_key = key_match.group(1) if key_match else _FALLBACK_KEY
    client = dict(_CLIENTS.get(str(opts.get("client") or "android").lower(), _CLIENTS["android"]))
    header_name = client.pop("header_name")
    header_value = client.pop("header_value")
    context = {"client": client, "hl": opts.get("hl", "en"), "gl": opts.get("gl", "US")}
    headers = {
        "Content-Type": "application/json",
        header_name: header_value,
        "X-Youtube-Client-Version": client["clientVersion"],
        "Origin": "https://www.youtube.com",
        "Referer": url,
    }

    if playlist_match:
        list_id = playlist_match.group("list") or playlist_match.group("watchlist")
        if list_id.startswith("RD"):
            # Auto-generated mixes use /next, not /playlist.
            endpoint = "https://www.youtube.com/youtubei/v1/next?key=" + api_key
        else:
            endpoint = "https://www.youtube.com/youtubei/v1/playlist?key=" + api_key
        payload: dict[str, Any] = {"context": context, "playlistId": list_id}
        info_id = list_id
    else:
        assert channel_match is not None
        ucid = channel_match.group("ucid")
        if not ucid:
            found = _ID_RE.search(page)
            if not found:
                raise ExtractorError(f"Could not resolve channel id for {url}")
            ucid = found.group(1)
        endpoint = "https://www.youtube.com/youtubei/v1/browse?key=" + api_key
        payload = {"context": context, "browseId": ucid}
        info_id = ucid

    try:
        response = http.post_json(endpoint, payload, headers=headers)
    except Exception as exc:
        raise ExtractorError(f"Could not fetch playlist: {exc}") from exc

    title = None
    for renderer in ("playlistRenderer", "playlistHeaderRenderer"):
        for node in _walk_renderers(response, renderer):
            title = _title_of(node)
            if title:
                break
        if title:
            break

    seen: set[str] = set()
    entries: list[dict[str, str]] = []
    for video_id, entry_title in _walk(response):
        if video_id in seen:
            continue
        seen.add(video_id)
        entries.append(
            {
                "id": video_id,
                "title": entry_title or f"YouTube {video_id}",
                "url": f"https://www.youtube.com/watch?v={video_id}",
            }
        )
        if playlist_end is not None and len(entries) >= playlist_end:
            break
    if not entries:
        if info_id.startswith("RD"):
            raise ExtractorError(
                f"Could not resolve YouTube Mix {info_id}. "
                "Mix playlists are generated dynamically; pass a single video URL "
                "from the mix instead (e.g. ...watch?v=VIDEO_ID&list=RD...)."
            )
        raise ExtractorError("Playlist contains no videos")
    return PlaylistInfo(id=info_id, webpage_url=url, title=title, entries=entries)


def _walk_renderers(obj: Any, name: str) -> Iterator[dict[str, Any]]:
    if isinstance(obj, dict):
        node = obj.get(name)
        if isinstance(node, dict):
            yield node
        for value in obj.values():
            yield from _walk_renderers(value, name)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk_renderers(item, name)
