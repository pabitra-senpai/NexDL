"""Search URL transforms: ``ytsearch:query`` -> ranked video URLs.

A search URL is resolved into flat entries (``id``, ``title``, ``url``) that
callers feed into :func:`extract_info` — the same shape as playlist entries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from collections.abc import Iterator

from .exceptions import ExtractorError
from .extractors.youtube import _CLIENTS, _FALLBACK_KEY
from .networking import HttpClient
from .playlist import _title_of
from .utils import str_or_none

# ytsearch:query  /  ytsearch10:query (limit)  /  ytmixed: / ytchannel:
_SEARCH_RE = re.compile(
    r"(?ix)^(?:(?P<engine>ytsearch|ytmixed|ytchannel)(?P<count>\d*)):(?P<query>.+)$"
)

_DEFAULT_LIMIT = 5
_MAX_LIMIT = 50


@dataclass
class SearchInfo:
    engine: str
    query: str
    entries: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "query": self.query,
            "entries": [dict(entry) for entry in self.entries],
        }


def is_search_url(url: str) -> bool:
    return bool(_SEARCH_RE.match(url or ""))


def parse_search(url: str) -> tuple[str, int, str]:
    """Return ``(engine, limit, query)`` from a search URL."""
    match = _SEARCH_RE.match(url or "")
    if not match:
        raise ExtractorError(f"Not a search URL: {url}")
    engine = match.group("engine").lower()
    count = match.group("count")
    limit = int(count) if count else _DEFAULT_LIMIT
    limit = max(1, min(limit, _MAX_LIMIT))
    query = str_or_none(match.group("query")) or ""
    if not query:
        raise ExtractorError("Search query is empty")
    return engine, limit, query


def _walk_videos(obj: Any) -> Iterator[tuple[str, str | None, str | None]]:
    """Yield ``(video_id, title, channel)`` from YouTube search renderers."""
    if isinstance(obj, dict):
        node = obj.get("videoRenderer") or obj.get("gridVideoRenderer")
        if isinstance(node, dict):
            video_id = str_or_none(node.get("videoId"))
            if video_id:
                owner = node.get("ownerText") or node.get("longBylineText") or {}
                runs = owner.get("runs") if isinstance(owner, dict) else None
                channel = None
                if runs:
                    channel = "".join(
                        str(run.get("text") or "") for run in runs if isinstance(run, dict)
                    ) or None
                yield video_id, _title_of(node), channel
        for value in obj.values():
            yield from _walk_videos(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk_videos(item)


def search(
    url: str,
    http: HttpClient | None = None,
    **opts: Any,
) -> SearchInfo:
    """Resolve a ``ytsearch*:`` URL into flat video entries."""
    engine, limit, query = parse_search(url)
    http = http or HttpClient()
    api_key = str_or_none(opts.get("api_key")) or _FALLBACK_KEY
    client = dict(_CLIENTS.get(str(opts.get("client") or "android").lower(), _CLIENTS["android"]))
    header_name = client.pop("header_name")
    header_value = client.pop("header_value")
    context = {"client": client, "hl": opts.get("hl", "en"), "gl": opts.get("gl", "US")}
    headers = {
        "Content-Type": "application/json",
        header_name: header_value,
        "X-Youtube-Client-Version": client["clientVersion"],
        "Origin": "https://www.youtube.com",
    }
    endpoint = "https://www.youtube.com/youtubei/v1/search?key=" + api_key
    payload: dict[str, Any] = {"context": context, "query": query}
    if engine == "ytchannel":
        payload["type"] = "channel"
    elif engine == "ytmixed":
        payload["type"] = "all"
    else:
        payload["type"] = "video"

    try:
        response = http.post_json(endpoint, payload, headers=headers)
    except Exception as exc:
        raise ExtractorError(f"Search request failed: {exc}") from exc

    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for video_id, title, channel in _walk_videos(response):
        if video_id in seen:
            continue
        seen.add(video_id)
        entry = {
            "id": video_id,
            "title": title or f"YouTube {video_id}",
            "url": f"https://www.youtube.com/watch?v={video_id}",
        }
        if channel:
            entry["uploader"] = channel
        entries.append(entry)
        if len(entries) >= limit:
            break
    if not entries:
        raise ExtractorError(f"No results for search: {query}")
    return SearchInfo(engine=engine, query=query, entries=entries)
