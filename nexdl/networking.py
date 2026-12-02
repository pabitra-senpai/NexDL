"""Stdlib-only HTTP client used by every extractor and by the downloader."""

from __future__ import annotations

import gzip
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

from .exceptions import NetworkError

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}


@dataclass
class Response:
    url: str
    status: int
    headers: dict[str, str]
    content: bytes

    def text(self, encoding: str | None = None) -> str:
        if encoding is None:
            ctype = self.headers.get("Content-Type", "")
            match = __import__("re").search(r"charset\s*=\s*([-\w]+)", ctype, __import__("re").I)
            encoding = match.group(1) if match else "utf-8"
        try:
            return self.content.decode(encoding, errors="replace")
        except LookupError:
            return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.text("utf-8"))


class StreamResponse:
    """Lightweight wrapper around an open urllib response for incremental reads."""

    def __init__(self, response: Any) -> None:
        self._response = response
        self.status: int = getattr(response, "status", 0)
        self.url: str = getattr(response, "geturl", lambda: "")()
        self.headers: dict[str, str] = {k.lower(): v for k, v in response.headers.items()}

    def __enter__(self) -> "StreamResponse":
        return self

    def __exit__(self, *args: Any) -> None:
        self._response.close()

    def iter_content(self, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
        while True:
            chunk = self._response.read(chunk_size)
            if not chunk:
                break
            yield chunk


@dataclass
class HttpClient:
    """Small urllib wrapper with retries, gzip handling, JSON helpers and streaming."""

    headers: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HEADERS))
    timeout: float = 20.0
    retries: int = 2
    verify: bool = True
    logger: Callable[[str], None] | None = None
    _ssl_context: Any = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._ssl_context is None:
            self._ssl_context = ssl.create_default_context()
            if not self.verify:
                self._ssl_context.check_hostname = False
                self._ssl_context.verify_mode = ssl.CERT_NONE

    def _log(self, message: str) -> None:
        if self.logger is not None:
            try:
                self.logger(message)
            except Exception:
                pass

    def _retry_delay(self, error: Exception | None, attempt: int) -> float:
        """Honour Retry-After on 429/5xx, otherwise use a linear backoff."""
        delay = 0.4 * (attempt + 1)
        if isinstance(error, urllib.error.HTTPError):
            value = error.headers.get("Retry-After") if error.headers else None
            if value:
                try:
                    delay = max(0.0, min(float(value), 30.0))
                except (TypeError, ValueError):
                    pass
        return delay

    def _urlopen(
        self,
        req: urllib.request.Request,
        timeout: float | None = None,
    ) -> Any:
        """urlopen with the same retry policy for requests and streams."""
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                return urllib.request.urlopen(
                    req, timeout=timeout or self.timeout, context=self._ssl_context
                )
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code < 500 and exc.code != 429:
                    break
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = exc
            if attempt < self.retries:
                delay = self._retry_delay(last_error, attempt)
                self._log(f"retry {req.get_method()} {req.full_url} in {delay:.1f}s: {last_error}")
                time.sleep(delay)
        method = req.get_method()
        raise NetworkError(
            f"{method} {req.full_url} failed: {last_error}"
        ) from last_error

    def request(
        self,
        url: str,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
        json_body: Any = None,
        timeout: float | None = None,
    ) -> Response:
        final_headers = dict(self.headers)
        if headers:
            final_headers.update(headers)
        body = data
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            final_headers.setdefault("Content-Type", "application/json")

        req = urllib.request.Request(url, data=body, headers=final_headers, method=method.upper())
        with self._urlopen(req, timeout=timeout) as res:
            raw = res.read()
            if res.headers.get("Content-Encoding", "").lower() == "gzip":
                try:
                    raw = gzip.decompress(raw)
                except OSError:
                    pass
            return Response(
                url=res.geturl(),
                status=res.status,
                headers={k.lower(): v for k, v in res.headers.items()},
                content=raw,
            )

    def get(self, url: str, **kwargs: Any) -> Response:
        return self.request(url, "GET", **kwargs)

    def post(self, url: str, **kwargs: Any) -> Response:
        return self.request(url, "POST", **kwargs)

    def head(self, url: str, **kwargs: Any) -> Response:
        return self.request(url, "HEAD", **kwargs)

    def get_text(self, url: str, **kwargs: Any) -> str:
        return self.get(url, **kwargs).text()

    def get_json(self, url: str, **kwargs: Any) -> Any:
        return self.get(url, **kwargs).json()

    def post_json(self, url: str, payload: Any, **kwargs: Any) -> Any:
        return self.post(url, json_body=payload, **kwargs).json()

    def open(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        method: str = "GET",
        start: int = 0,
    ) -> StreamResponse:
        """Open a response without reading the body into memory.

        ``start`` > 0 sends a Range header so a download can resume from a
        ``.part`` file.
        """
        final_headers = dict(self.headers)
        if headers:
            final_headers.update(headers)
        if start:
            final_headers["Range"] = f"bytes={start}-"
        req = urllib.request.Request(url, headers=final_headers, method=method.upper())
        return StreamResponse(self._urlopen(req))

    def supports_range(self, url: str, headers: dict[str, str] | None = None) -> bool:
        try:
            response = self.get(url, headers={"Range": "bytes=0-0", **(headers or {})})
            return response.status == 206
        except NetworkError:
            return False

    def stream(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        start: int = 0,
        chunk_size: int = 64 * 1024,
    ) -> Iterator[bytes]:
        """Yield response chunks. ``start`` > 0 sends a Range request."""
        final_headers = dict(self.headers)
        if headers:
            final_headers.update(headers)
        if start:
            final_headers["Range"] = f"bytes={start}-"
        req = urllib.request.Request(url, headers=final_headers, method="GET")
        with self._urlopen(req) as res:
            while True:
                chunk = res.read(chunk_size)
                if not chunk:
                    break
                yield chunk
