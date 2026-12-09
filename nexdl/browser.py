"""Optional browser-rendered media detection (Playwright, opt-in).

NexDL stays dependency-free by default. Install Playwright separately to use
``--browser-detect`` for JS-heavy pages:  pip install playwright && playwright install chromium
"""

from __future__ import annotations

import urllib.parse
from typing import Any

from .exceptions import NexDLError
from .models import Format
from .utils import determine_ext, url_or_none

_MEDIA_EXTS = (
    "mp4", "m4v", "webm", "mkv", "mov", "m3u8", "mpd", "mp3", "m4a", "aac",
)


def detect_media(
    url: str,
    headers: dict[str, str] | None = None,
    wait_ms: int = 5000,
) -> list[Format]:
    """Render ``url`` in headless Chromium and collect media network requests."""
    try:
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found, unused-ignore]
    except ImportError as exc:
        raise NexDLError(
            "--browser-detect needs Playwright. Install it with: "
            "pip install playwright && playwright install chromium"
        ) from exc

    seen: list[str] = []

    def on_request(request: Any) -> None:
        target = request.url or ""
        if re_search_media(target):
            if target not in seen:
                seen.append(target)

    def re_search_media(target: str) -> bool:
        path = urllib.parse.urlsplit(target).path.lower()
        if any(path.endswith("." + ext) for ext in _MEDIA_EXTS):
            return True
        return any(
            marker in path for marker in ("/videoplayback", "/hls/", "/dash/", "/manifest")
        )

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context(
                extra_http_headers=headers or {},
                user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
            )
            page = context.new_page()
            page.on("request", on_request)
            response = page.goto(url, wait_until="domcontentloaded", timeout=wait_ms)
            page.wait_for_timeout(min(wait_ms, 8000))
            final_url = response.url if response else url
            browser.close()
    except NexDLError:
        raise
    except Exception as exc:
        raise NexDLError(f"Browser detection failed: {exc}") from exc

    formats: list[Format] = []
    for target in seen:
        media_url = url_or_none(urllib.parse.urljoin(final_url, target))
        if not media_url:
            continue
        ext = determine_ext(media_url)
        protocol = "hls" if ext == "m3u8" else "dash" if ext == "mpd" else "https"
        formats.append(
            Format(
                url=media_url,
                format_id=f"browser{len(formats)}",
                ext=ext,
                protocol=protocol,
                http_headers={"Referer": final_url},
                source="generic:browser",
            )
        )
    return formats
