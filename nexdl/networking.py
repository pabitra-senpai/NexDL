"""Stdlib-only HTTP client used by every extractor and by the downloader."""

from __future__ import annotations

import http.client
import http.cookiejar
import ipaddress
import json
import random
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field
from typing import Any
from collections.abc import Callable, Iterator

from .exceptions import NetworkError

# Address ranges that must not be reachable through a network-facing API.
_PRIVATE_NETWORKS = tuple(
    ipaddress.ip_network(value)
    for value in (
        "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
        "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24", "192.168.0.0/16",
        "198.18.0.0/15", "::/128", "::1/128", "fc00::/7", "fe80::/10",
    )
)


def is_private_target(url: str) -> bool:
    """True when a URL points at a loopback/private/link-local IP address."""
    host = urllib.parse.urlsplit(url).hostname
    if not host:
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False  # DNS errors are reported by the request itself.
    for info in infos:
        try:
            address = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if address.version == 6 and address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        if any(address in network for network in _PRIVATE_NETWORKS):
            return True
    return False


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
            match = re.search(r"charset\s*=\s*([-\w]+)", ctype, re.I)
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

    def __enter__(self) -> StreamResponse:
        return self

    def __exit__(self, *args: Any) -> None:
        self._response.close()

    def iter_content(self, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
        while True:
            chunk = self._response.read(chunk_size)
            if not chunk:
                break
            yield chunk


class _ReusableStream:
    """Stream from a pooled connection; release it once the body is consumed."""

    def __init__(
        self,
        response: http.client.HTTPResponse,
        conn: http.client.HTTPConnection,
        cache: dict[tuple[Any, ...], http.client.HTTPConnection],
        key: tuple[Any, ...],
        url: str,
    ) -> None:
        self._response = response
        self._conn = conn
        self._cache = cache
        self._key = key
        self.status: int = response.status
        self.url = url
        self.headers: dict[str, str] = {k.lower(): v for k, v in response.getheaders()}
        self._released = False

    def __enter__(self) -> _ReusableStream:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def close(self) -> None:
        if not self._released:
            self._released = True
            self._conn.close()

    def _release(self) -> None:
        if not self._released:
            self._released = True
            self._cache[self._key] = self._conn

    def iter_content(self, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
        try:
            while True:
                chunk = self._response.read(chunk_size)
                if not chunk:
                    break
                yield chunk
        finally:
            self._release()


class _ThreadLocal(threading.local):
    cache: dict[tuple[Any, ...], http.client.HTTPConnection]


_thread_connections = _ThreadLocal()


@dataclass
class HttpClient:
    """Small urllib wrapper with retries, gzip handling, JSON helpers and streaming."""

    headers: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HEADERS))
    timeout: float = 20.0
    retries: int = 2
    verify: bool = True
    logger: Callable[[str], None] | None = None
    diagnostics: list[str] | None = None
    sleep_requests: float = 0.0
    cookiejar: http.cookiejar.CookieJar | None = None
    proxies: dict[str, str] | None = None
    allowed_hosts: list[str] | None = None
    block_private: bool = False
    max_bytes: int | None = 32 * 1024 * 1024
    _ssl_context: Any = field(default=None, repr=False, compare=False)
    _opener: Any = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.diagnostics is None:
            self.diagnostics = []
        if self._ssl_context is None:
            self._ssl_context = ssl.create_default_context()
            if not self.verify:
                self._ssl_context.check_hostname = False
                self._ssl_context.verify_mode = ssl.CERT_NONE
        # Keep the plain urlopen path as the default; an opener is built only
        # when the caller supplies cookies or explicit proxies.
        if self._opener is None and (self.cookiejar is not None or self.proxies is not None):
            handlers: list[Any] = []
            if self.cookiejar is not None:
                handlers.append(urllib.request.HTTPCookieProcessor(self.cookiejar))
            if self.proxies is not None:
                handlers.append(urllib.request.ProxyHandler(self.proxies))
            handlers.append(urllib.request.HTTPSHandler(context=self._ssl_context))
            self._opener = urllib.request.build_opener(*handlers)

    @staticmethod
    def _bounded_decompress(
        raw: bytes, wbits: int, max_bytes: int | None
    ) -> bytes | None:
        """Decompress with an output cap; ``None`` means invalid input."""
        decompressor = zlib.decompressobj(wbits)
        limit = max_bytes + 1 if max_bytes is not None else 0
        try:
            data = decompressor.decompress(raw, limit)
        except zlib.error:
            return None
        if max_bytes is not None and (len(data) > max_bytes or decompressor.unconsumed_tail):
            raise NetworkError(f"Decompressed response exceeds {max_bytes} bytes")
        data += decompressor.flush()
        if max_bytes is not None and len(data) > max_bytes:
            raise NetworkError(f"Decompressed response exceeds {max_bytes} bytes")
        return data

    @staticmethod
    def _decode_body(raw: bytes, encoding: str, max_bytes: int | None = None) -> bytes:
        """Decompress gzip or deflate bodies (plain urlopen does not)."""
        encoding = encoding.lower().strip()
        if encoding == "gzip":
            decoded = HttpClient._bounded_decompress(
                raw, 16 + zlib.MAX_WBITS, max_bytes
            )
            return decoded if decoded is not None else raw
        if encoding == "deflate":
            for wbits in (-zlib.MAX_WBITS, zlib.MAX_WBITS):
                decoded = HttpClient._bounded_decompress(raw, wbits, max_bytes)
                if decoded is not None:
                    return decoded
            return raw
        return raw

    @staticmethod
    def _read_limited(response: Any, max_bytes: int | None) -> bytes:
        """Read a body without allowing an unbounded allocation."""
        if max_bytes is None:
            whole: bytes = response.read()
            return whole
        chunks: list[bytes] = []
        total = 0
        while True:
            limit = min(64 * 1024, max_bytes - total + 1)
            try:
                chunk = response.read(limit)
                sized = True
            except TypeError:  # simple fake responses with read() only
                chunk = response.read()
                sized = False
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise NetworkError(f"Response exceeds {max_bytes} bytes")
            chunks.append(chunk)
            # A test double that ignores ``size`` returns the whole body at once.
            if not sized or len(chunk) > limit:
                break
        return b"".join(chunks)

    def _check_allowed(self, url: str, *, initial: bool = False) -> None:
        """Enforce the host allowlist and block private targets (SSRF guard)."""
        if self.block_private and is_private_target(url):
            raise NetworkError(f"Private or loopback target blocked: {url}")
        if not self.allowed_hosts:
            return
        hostname = (urllib.parse.urlsplit(url).hostname or "").lower()
        allowed = [str(host).strip().lower().lstrip(".") for host in self.allowed_hosts]
        if not any(hostname == host or hostname.endswith("." + host) for host in allowed):
            phase = "request" if initial else "redirect"
            raise NetworkError(f"Host not allowed after {phase}: {hostname or url}")

    def _log(self, message: str) -> None:
        if self.diagnostics is not None and len(self.diagnostics) < 200:
            self.diagnostics.append(message)
        if self.logger is not None:
            try:
                self.logger(message)
            except Exception:
                pass

    def _retry_delay(self, error: Exception | None, attempt: int) -> float:
        """Honour Retry-After; otherwise exponential backoff with 25% jitter."""
        if isinstance(error, urllib.error.HTTPError):
            value = error.headers.get("Retry-After") if error.headers else None
            if value:
                try:
                    return max(0.0, min(float(value), 30.0))
                except (TypeError, ValueError):
                    pass
        base = min(30.0, 0.5 * float(2 ** min(attempt, 10)))
        return min(30.0, base + random.uniform(0.0, base * 0.25))

    def _urlopen(
        self,
        req: urllib.request.Request,
        timeout: float | None = None,
    ) -> Any:
        """urlopen with the same retry policy for requests and streams."""
        self._check_allowed(req.full_url, initial=True)
        last_error: Exception | None = None
        effective_timeout = timeout or self.timeout
        for attempt in range(self.retries + 1):
            if self.sleep_requests > 0:
                time.sleep(self.sleep_requests)
            try:
                if self._opener is not None:
                    return self._opener.open(req, timeout=effective_timeout)
                return urllib.request.urlopen(
                    req, timeout=effective_timeout, context=self._ssl_context
                )
            except urllib.error.HTTPError as exc:
                headers: Any = exc.headers or {}
                server = str(headers.get("Server", "")).lower()
                if (
                    exc.code in (403, 503)
                    and ("cloudflare" in server or headers.get("cf-mitigated"))
                ):
                    raise NetworkError(
                        f"{req.get_method()} {req.full_url} blocked by bot protection "
                        "(Cloudflare challenge). NexDL cannot solve JS challenges; "
                        "pass cookies via --cookies/--cookies-from-browser/"
                        "--cookie-string or use an allowed host."
                    ) from exc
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
            self._check_allowed(res.geturl())
            raw = self._read_limited(res, self.max_bytes)
            raw = self._decode_body(
                raw, res.headers.get("Content-Encoding", ""), self.max_bytes
            )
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
        timeout: float | None = None,
    ) -> StreamResponse:
        """Open a response without reading the body into memory.

        ``start`` > 0 sends a Range header so a download can resume from a
        ``.part`` file. ``timeout`` overrides the client default per call.
        """
        final_headers = dict(self.headers)
        if headers:
            final_headers.update(headers)
        if start:
            final_headers["Range"] = f"bytes={start}-"
        req = urllib.request.Request(url, headers=final_headers, method=method.upper())
        result = StreamResponse(self._urlopen(req, timeout))
        self._check_allowed(result.url)
        return result

    def open_reused(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        start: int = 0,
        timeout: float | None = None,
    ) -> Any:
        """Open a stream, reusing one connection per host in this thread.

        Falls back to :meth:`open` whenever proxy/cookie handling, redirects
        or a non-HTTP(S) scheme make raw connections unsuitable.
        """
        parts = urllib.parse.urlsplit(url)
        if (
            self.proxies is not None or self.cookiejar is not None
            or parts.scheme not in {"http", "https"}
            or not parts.hostname
        ):
            return self.open(url, headers=headers, start=start, timeout=timeout)
        self._check_allowed(url, initial=True)
        cache = getattr(_thread_connections, "cache", None)
        if cache is None:
            cache = {}
            _thread_connections.cache = cache
        effective_timeout = timeout or self.timeout
        host, port = parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)
        key = (parts.scheme, host, port, self.verify)
        final_headers = dict(self.headers)
        if headers:
            final_headers.update(headers)
        if start:
            final_headers["Range"] = f"bytes={start}-"
        path = urllib.parse.urlunsplit(("", "", parts.path or "/", parts.query, ""))

        def new_connection() -> http.client.HTTPConnection:
            if parts.scheme == "https":
                return http.client.HTTPSConnection(
                    host, port, context=self._ssl_context, timeout=effective_timeout
                )
            return http.client.HTTPConnection(host, port, timeout=effective_timeout)

        conn = cache.get(key)
        for attempt in range(2):
            if conn is None:
                conn = new_connection()
            try:
                conn.request("GET", path, headers=final_headers)
                response = conn.getresponse()
                break
            except (OSError, http.client.HTTPException) as exc:
                conn.close()
                cache.pop(key, None)
                conn = None
                if attempt:
                    raise NetworkError(f"{url} failed: {exc}") from exc
        assert conn is not None
        if 300 <= response.status < 400:
            conn.close()
            cache.pop(key, None)
            return self.open(url, headers=headers, start=start, timeout=timeout)
        assert conn is not None
        return _ReusableStream(response, conn, cache, key, url)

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
        timeout: float | None = None,
    ) -> Iterator[bytes]:
        """Yield response chunks. ``start`` > 0 sends a Range request."""
        final_headers = dict(self.headers)
        if headers:
            final_headers.update(headers)
        if start:
            final_headers["Range"] = f"bytes={start}-"
        req = urllib.request.Request(url, headers=final_headers, method="GET")
        with self._urlopen(req, timeout) as res:
            self._check_allowed(res.geturl())
            while True:
                chunk = res.read(chunk_size)
                if not chunk:
                    break
                yield chunk
