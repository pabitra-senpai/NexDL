"""JSON-over-HTTP bridge for Flutter/Kotlin/host apps.

Exposes NexDL as a small local HTTP API using only the standard library, so a
mobile/desktop app can extract metadata, start downloads, poll progress and
cancel jobs without embedding Python.

Endpoints:

    GET  /health            -> {"ok": true, "version": "..."}
    GET  /version           -> {"version": "..."}
    GET  /jobs              -> {"jobs": [job, ...]}
    GET  /status?id=<id>    -> job dict (also /status/<id>)
    POST /extract           -> {"url": "...", "opts": {...}} -> MediaInfo dict
    POST /search            -> {"url": "ytsearch:...", "opts": {...}} -> SearchInfo dict
    POST /download          -> {"url": "...", ...} -> {"job_id": "..."}
    POST /cancel            -> {"job_id": "..."} -> {"ok": true}

By default the server binds to 127.0.0.1 only. Set ``token`` to require
``Authorization: Bearer <token>`` on every request.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import sys
import threading
import time
import urllib.parse
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .downloader import Downloader
from .exceptions import NexDLError
from .extractors import extract_info
from .networking import HttpClient
from .version import __version__

# Downloader kwargs that callers may pass through /download.
_DOWNLOAD_OPTS = {
    "overwrite", "merge", "subtitles", "sub_langs", "sub_format", "autonumber",
    "write_info_json", "write_thumbnail", "write_description", "add_metadata",
    "embed_thumbnail", "convert_format", "extract_audio", "audio_format",
    "embed_subs", "split_chapters",
}

_MAX_BODY = 1024 * 1024  # 1 MiB request cap


@dataclass
class Job:
    """State of one background download job."""

    id: str
    url: str
    state: str = "queued"  # queued | running | done | error | cancelled
    downloaded: int = 0
    total: int | None = None
    speed: float = 0.0
    path: str | None = None
    error: str | None = None
    created: float = field(default_factory=time.time)
    cancel: threading.Event = field(default_factory=threading.Event)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "url": self.url,
            "state": self.state,
            "downloaded": self.downloaded,
            "total": self.total,
            "speed": round(self.speed, 2),
            "path": self.path,
            "error": self.error,
            "created": self.created,
        }


class BridgeServer:
    """Thread-safe JSON API server wrapping :func:`extract_info` / `Downloader`."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8765,
        token: str | None = None,
        verbose: bool = False,
        download_dir: str | None = None,
        cors_origins: list[str] | None = None,
        allowed_hosts: list[str] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.token = token
        self.verbose = verbose
        self.cors_origins = [
            origin.rstrip("/") for origin in (cors_origins or []) if origin
        ]
        self.allowed_hosts = list(allowed_hosts or [])
        # Remote callers may only write below this directory.
        self.download_dir = os.path.realpath(download_dir or os.getcwd())
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        # Injectable for tests / host apps.
        self.extract = extract_info
        self.downloader_factory = Downloader

    def _http_from_opts(self, opts: dict[str, Any]) -> tuple[HttpClient, dict[str, Any]]:
        """Build a guarded HttpClient, consuming bridge-only cookie opts."""
        remaining = dict(opts)
        browser = remaining.pop("cookies_from_browser", None)
        profile = remaining.pop("browser_profile", None)
        timeout = remaining.pop("timeout", None)
        hosts = remaining.pop("allowed_hosts", None)
        # A server-level allowlist cannot be widened by a remote caller.
        if self.allowed_hosts:
            allowed: list[str] | None = self.allowed_hosts
        elif isinstance(hosts, str):
            allowed = hosts.split(",")
        else:
            allowed = hosts
        jar = None
        if browser:
            from .cookies import load_browser_cookies

            jar = load_browser_cookies(str(browser), profile=profile)
        return HttpClient(
            cookiejar=jar,
            timeout=float(timeout) if timeout else 20.0,
            allowed_hosts=allowed,
            block_private=True,
        ), remaining

    def _output_path(self, template: Any) -> str | None:
        """Validate a bridge output template and anchor it to ``download_dir``.

        Returns the path to pass to the downloader, or ``None`` when the
        template is absolute or escapes the configured download directory.
        """
        if not isinstance(template, str) or not template:
            return None
        if os.path.isabs(template):
            return None
        if ".." in template.replace("\\", "/").split("/"):
            return None
        candidate = os.path.realpath(os.path.join(self.download_dir, template))
        try:
            inside = os.path.commonpath([self.download_dir, candidate]) == self.download_dir
        except ValueError:  # different drives (Windows)
            inside = False
        return candidate if inside else None

    # ---- lifecycle ------------------------------------------------------
    def start(self) -> BridgeServer:
        if not is_loopback_host(self.host) and not self.token:
            raise ValueError(
                "Refusing to bind the bridge to a non-loopback host without a token; "
                "pass token=... or use --no-auth explicitly"
            )
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _allowed_origin(self) -> str | None:
                origin = self.headers.get("Origin")
                if origin and origin.rstrip("/") in outer.cors_origins:
                    return origin.rstrip("/")
                return None

            def _cors(self) -> None:
                origin = self._allowed_origin()
                if not origin:
                    return  # Never emit a wildcard CORS header.
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
                self.send_header("Vary", "Origin")

            def _expected_hosts(self) -> set[str]:
                names = {outer.host, "localhost", "127.0.0.1", "::1"}
                hosts = {name for name in names}
                for name in names:
                    hosts.add(f"{name}:{outer.port}")
                hosts.add(f"[{outer.host}]:{outer.port}")
                hosts.add(f"[::1]:{outer.port}")
                return {host.lower() for host in hosts}

            def _check_headers(self) -> bool:
                """Reject unexpected Host/Origin headers (DNS rebinding guard)."""
                host = (self.headers.get("Host") or "").lower()
                if host and host not in self._expected_hosts():
                    self._send_json(403, {"error": "unexpected Host header"})
                    return False
                origin = self.headers.get("Origin")
                if origin and origin.rstrip("/") not in outer.cors_origins:
                    self._send_json(403, {"error": "origin not allowed"})
                    return False
                return True

            def _send_json(self, status: int, payload: Any) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self._cors()
                self.end_headers()
                self.wfile.write(body)

            def _authorized(self) -> bool:
                if not outer.token:
                    return True
                header = self.headers.get("Authorization") or ""
                provided = header[7:] if header.startswith("Bearer ") else ""
                if hmac.compare_digest(provided, outer.token):
                    return True
                self._send_json(401, {"error": "unauthorized"})
                return False

            def _read_json(self) -> dict[str, Any]:
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError as exc:
                    raise ValueError("invalid Content-Length") from exc
                if length <= 0 or length > _MAX_BODY:
                    raise ValueError("invalid or too-large request body")
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("request body must be a JSON object")
                return data

            def do_OPTIONS(self) -> None:  # noqa: N802
                if not self._check_headers():
                    return
                self.send_response(204)
                self._cors()
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                if not self._check_headers() or not self._authorized():
                    return
                parts = urllib.parse.urlsplit(self.path)
                path = parts.path.rstrip("/") or "/"
                query = urllib.parse.parse_qs(parts.query)

                if path in ("/health", "/version"):
                    self._send_json(200, {"ok": True, "version": __version__})
                elif path == "/jobs":
                    with outer.lock:
                        jobs = [job.to_dict() for job in outer.jobs.values()]
                    self._send_json(200, {"jobs": jobs})
                elif path == "/status" or path.startswith("/status/"):
                    job_id = query.get("id", [None])[0]
                    if not job_id and path.startswith("/status/"):
                        job_id = path[len("/status/"):]
                    with outer.lock:
                        job = outer.jobs.get(job_id or "")
                    if job is None:
                        self._send_json(404, {"error": "unknown job id"})
                    else:
                        self._send_json(200, job.to_dict())
                else:
                    self._send_json(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                if not self._check_headers() or not self._authorized():
                    return
                path = urllib.parse.urlsplit(self.path).path.rstrip("/") or "/"
                try:
                    body = self._read_json()
                except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                    self._send_json(400, {"error": f"bad request: {exc}"})
                    return

                if path == "/extract":
                    self._handle_extract(body)
                elif path == "/search":
                    self._handle_search(body)
                elif path == "/download":
                    self._handle_download(body)
                elif path == "/cancel":
                    self._handle_cancel(body)
                else:
                    self._send_json(404, {"error": "not found"})

            def _handle_extract(self, body: dict[str, Any]) -> None:
                url = body.get("url")
                if not isinstance(url, str) or not url:
                    self._send_json(400, {"error": "url is required"})
                    return
                opts = body.get("opts") or {}
                if not isinstance(opts, dict):
                    self._send_json(400, {"error": "opts must be an object"})
                    return
                try:
                    http, opts = outer._http_from_opts(opts)
                    info = outer.extract(url, http=http, **opts)
                    self._send_json(200, info.to_dict())
                except NexDLError as exc:
                    self._send_json(400, {"error": str(exc), "type": type(exc).__name__})
                except Exception as exc:  # pragma: no cover - defensive
                    self._send_json(500, {"error": str(exc)})

            def _handle_search(self, body: dict[str, Any]) -> None:
                url = body.get("url")
                if not isinstance(url, str) or not url:
                    self._send_json(400, {"error": "url is required"})
                    return
                opts = body.get("opts") or {}
                if not isinstance(opts, dict):
                    self._send_json(400, {"error": "opts must be an object"})
                    return
                try:
                    from .search import search

                    http, opts = outer._http_from_opts(opts)
                    result = search(url, http=http, **opts)
                    self._send_json(200, result.to_dict())
                except NexDLError as exc:
                    self._send_json(400, {"error": str(exc), "type": type(exc).__name__})
                except Exception as exc:  # pragma: no cover - defensive
                    self._send_json(500, {"error": str(exc)})

            def _handle_download(self, body: dict[str, Any]) -> None:
                url = body.get("url")
                if not isinstance(url, str) or not url:
                    self._send_json(400, {"error": "url is required"})
                    return
                opts = body.get("opts") or {}
                download_opts = {
                    key: value for key, value in (body.get("download_opts") or {}).items()
                    if key in _DOWNLOAD_OPTS
                }
                if not isinstance(opts, dict) or not isinstance(download_opts, dict):
                    self._send_json(400, {"error": "opts/download_opts must be objects"})
                    return
                output = outer._output_path(
                    body.get("output", "%(title)s-%(id)s.%(ext)s")
                )
                if output is None:
                    self._send_json(
                        400,
                        {"error": "output must be a relative path inside download_dir"},
                    )
                    return
                job = Job(id=uuid.uuid4().hex, url=url)
                with outer.lock:
                    outer.jobs[job.id] = job
                threading.Thread(
                    target=outer._run_job,
                    args=(job, url, body.get("format", "best"), output,
                          opts, download_opts),
                    daemon=True,
                ).start()
                self._send_json(202, {"job_id": job.id})

            def _handle_cancel(self, body: dict[str, Any]) -> None:
                job_id = body.get("job_id")
                with outer.lock:
                    job = outer.jobs.get(job_id or "")
                if job is None:
                    self._send_json(404, {"error": "unknown job id"})
                    return
                job.cancel.set()
                if job.state in {"queued", "running"}:
                    job.state = "cancelled"
                self._send_json(200, {"ok": True})

            def log_message(self, fmt: str, *args: Any) -> None:
                if outer.verbose:
                    super().log_message(fmt, *args)

        self.httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        self.port = self.httpd.server_address[1]  # useful when port=0
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
        if self.thread is not None:
            self.thread.join(timeout=5)
            self.thread = None

    # ---- worker ---------------------------------------------------------
    def _run_job(
        self,
        job: Job,
        url: str,
        format_spec: str,
        output: str,
        opts: dict[str, Any],
        download_opts: dict[str, Any],
    ) -> None:
        try:
            with self.lock:
                job.state = "running"
            http, opts = self._http_from_opts(opts)
            info = self.extract(url, http=http, **opts)

            def progress(downloaded: int, total: int | None, speed: float) -> None:
                with self.lock:
                    job.downloaded = downloaded
                    if total is not None:
                        job.total = total
                    job.speed = speed

            downloader = self.downloader_factory(
                http=http, cancel_check=lambda: job.cancel.is_set()
            )
            path = downloader.download(
                info,
                output=output,
                format_spec=format_spec,
                progress=progress,
                **download_opts,
            )
            with self.lock:
                job.path = path
                job.downloaded = job.total or job.downloaded
                job.state = "cancelled" if job.cancel.is_set() else "done"
        except Exception as exc:
            with self.lock:
                job.error = str(exc)
                job.state = "cancelled" if job.cancel.is_set() else "error"


def is_loopback_host(host: str) -> bool:
    """True for bind addresses that are restricted to the local machine."""
    return host.strip("[]").lower() in {"127.0.0.1", "::1", "localhost"}


def resolve_token(token: str | None, no_auth: bool = False) -> str | None:
    """Return the bridge token, generating one unless auth is disabled."""
    if no_auth:
        print(
            "WARNING: NexDL bridge authentication is disabled (--no-auth); "
            "any client that can reach the port may use the API.",
            file=sys.stderr,
        )
        return None
    if token:
        return token
    token = secrets.token_urlsafe(32)
    print(f"NexDL bridge token: {token}", flush=True)
    return token


def serve(
    host: str = "127.0.0.1",
    port: int = 8765,
    token: str | None = None,
    verbose: bool = False,
    download_dir: str | None = None,
    no_auth: bool = False,
    cors_origins: list[str] | None = None,
    allowed_hosts: list[str] | None = None,
) -> int:
    """Run the bridge in the foreground until interrupted."""
    if not is_loopback_host(host):
        print(
            f"WARNING: NexDL bridge binding to {host} makes the API reachable "
            "from other machines; use a token and a trusted network.",
            file=sys.stderr,
        )
        if no_auth:
            print(
                "ERROR: refusing to bind a non-loopback host without a token; "
                "remove --no-auth or set --token.",
                file=sys.stderr,
            )
            return 2
    token = resolve_token(token, no_auth)
    server = BridgeServer(
        host=host, port=port, token=token, verbose=verbose,
        download_dir=download_dir, cors_origins=cors_origins,
        allowed_hosts=allowed_hosts,
    ).start()
    print(f"NexDL bridge listening on http://{host}:{server.port}")
    if token:
        print("Authorization: Bearer <token> required")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\nNexDL bridge stopped")
    finally:
        server.stop()
    return 0
