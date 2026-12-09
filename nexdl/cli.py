"""Command line interface: ``nexdl [options] URL``."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http import cookiejar as _cookiejar
from collections.abc import Iterator

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]
from typing import Any

from .downloader import Downloader, select_formats
from .exceptions import NexDLError
from .extractors import EXTRACTOR_LOAD_ERRORS, extract_info, list_extractors
from .models import MediaInfo
from .networking import HttpClient
from .playlist import extract_playlist, is_playlist_url
from .utils import format_bytes, parse_bytes
from .version import __version__

PRINT_FIELDS = (
    "title",
    "id",
    "ext",
    "extractor",
    "url",
    "duration",
    "uploader",
    "thumbnail",
    "timestamp",
    "webpage_url",
)



def _add_download_options(parser: argparse.ArgumentParser) -> None:
    """Register the download option group."""
    parser.add_argument("url", nargs="?", help="page/video URL")
    parser.add_argument(
        "-f", "-F", "--format", dest="format", default="best",
        help="format selector (default: best)",
    )
    parser.add_argument(
        "-o", "--output", default="%(title)s-%(id)s.%(ext)s", help="output template"
    )
    parser.add_argument(
        "--list-formats", action="store_true", help="list formats and exit"
    )
    parser.add_argument(
        "--dump-json", action="store_true", help="print metadata as JSON and exit"
    )
    parser.add_argument(
        "--info", action="store_true", help="print a short summary and exit"
    )
    parser.add_argument(
        "--print", dest="print_field", choices=PRINT_FIELDS, default=None,
        help="print a single metadata field and exit",
    )
    parser.add_argument(
        "-a", "--batch-file", default=None,
        help="file with one URL per line (# comments allowed)",
    )
    parser.add_argument(
        "--jobs", type=int, default=1,
        help="parallel URLs and HLS/DASH segments (default: 1)",
    )
    parser.add_argument(
        "--no-merge", action="store_true", help="do not merge separate audio/video"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="overwrite existing files"
    )
    parser.add_argument(
        "--client", default="android", help="YouTube client: android/ios/web/tv"
    )
    parser.add_argument(
        "--po-token", default=None, help="optional PoToken supplied by the caller"
    )
    parser.add_argument(
        "--visitor-data", default=None, help="optional YouTube visitor data"
    )
    parser.add_argument(
        "--write-info-json", action="store_true", help="save metadata as .info.json"
    )
    parser.add_argument(
        "--write-thumbnail", action="store_true", help="save the thumbnail"
    )
    parser.add_argument(
        "--write-description", action="store_true", help="save the description as text"
    )
    parser.add_argument(
        "--add-metadata", action="store_true", help="write title/artist and chapters with ffmpeg"
    )
    parser.add_argument(
        "--embed-thumbnail", action="store_true", help="attach the thumbnail with ffmpeg"
    )
    parser.add_argument(
        "--convert-format", default=None, help="remux the result to another extension"
    )
    parser.add_argument(
        "--write-subs", action="store_true", help="download available subtitles"
    )
    parser.add_argument(
        "--sub-langs", default=None,
        help="comma-separated subtitle languages (default: all)",
    )
    parser.add_argument(
        "--sub-format", default="vtt", help="subtitle format (default: vtt)"
    )
    parser.add_argument(
        "--list-extractors", action="store_true", help="print registered extractors and exit"
    )
    parser.add_argument(
        "--limit-rate", default=None,
        help="max download speed (e.g. 50K, 1M, 2G)",
    )
    parser.add_argument(
        "--match-title", default=None,
        help="only download if title matches this regex",
    )
    parser.add_argument(
        "--reject-title", default=None,
        help="skip download if title matches this regex",
    )
    parser.add_argument(
        "--extract-audio", action="store_true", help="extract audio only with ffmpeg"
    )
    parser.add_argument(
        "--audio-format", default="mp3", help="audio format for --extract-audio (default: mp3)"
    )
    parser.add_argument(
        "--embed-subs", action="store_true", help="embed subtitles into the video with ffmpeg"
    )
    parser.add_argument(
        "--split-chapters", action="store_true", help="split video into separate files by chapters"
    )


def _add_playlist_options(parser: argparse.ArgumentParser) -> None:
    """Register the playlist option group."""
    parser.add_argument(
        "--flat-playlist", action="store_true", help="list playlist entries without downloading"
    )
    parser.add_argument(
        "--playlist-end", type=int, default=None, help="download at most N playlist entries"
    )
    parser.add_argument(
        "--download-archive", default=None, help="skip already downloaded ids from this file"
    )
    parser.add_argument(
        "--no-playlist", action="store_true", help="ignore a playlist id in the URL"
    )
    parser.add_argument(
        "--playlist-start", type=int, default=1, help="first playlist entry (default: 1)"
    )
    parser.add_argument(
        "--playlist-items",
        default=None,
        help="playlist items to download (e.g. 1,3,5-7)",
    )
    parser.add_argument(
        "--playlist-reverse", action="store_true", help="reverse playlist order"
    )


def _add_network_options(parser: argparse.ArgumentParser) -> None:
    """Register the network option group."""
    parser.add_argument(
        "--proxy", default=None, help="proxy URL for HTTP and HTTPS requests"
    )
    parser.add_argument(
        "--cookies", default=None, help="Netscape-format cookie file"
    )
    parser.add_argument(
        "--cookies-from-browser", default=None, metavar="BROWSER",
        help="import cookies from firefox/chrome/chromium/brave/edge",
    )
    parser.add_argument(
        "--browser-profile", default=None,
        help="browser profile for --cookies-from-browser",
    )
    parser.add_argument(
        "--add-headers", action="append", dest="add_headers", default=None,
        metavar="KEY:VALUE", help="extra HTTP header (repeatable)",
    )
    parser.add_argument(
        "--sleep-requests", type=float, default=0.0,
        help="seconds to wait before each HTTP request (default: 0)",
    )
    parser.add_argument(
        "--fragment-retries", type=int, default=2,
        help="number of retries for HLS/DASH segments (default: 2)",
    )
    parser.add_argument(
        "--live-duration", type=float, default=None,
        help="record this many seconds from a live HLS/DASH stream",
    )
    parser.add_argument(
        "--live-poll", type=float, default=1.0,
        help="seconds between live playlist polls (default: 1.0)",
    )
    parser.add_argument(
        "--api-key", default=None, help="override the YouTube InnerTube API key"
    )
    parser.add_argument(
        "--user-agent", default=None, help="override the HTTP User-Agent header"
    )
    parser.add_argument(
        "--referer", default=None, help="override the HTTP Referer header"
    )
    parser.add_argument(
        "--allow-hosts", default=None,
        help="comma-separated host allowlist (subdomains included)",
    )
    parser.add_argument(
        "--timeout", type=float, default=20.0, help="network timeout in seconds"
    )
    parser.add_argument(
        "--retries", type=int, default=2,
        help="HTTP retries with exponential backoff (default: 2)",
    )
    parser.add_argument(
        "--no-verify", action="store_true", help="disable TLS verification"
    )


def _add_bridge_options(parser: argparse.ArgumentParser) -> None:
    """Register the bridge option group."""
    parser.add_argument(
        "--serve", action="store_true",
        help="run a local JSON HTTP bridge for host apps",
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="bridge bind host (default: 127.0.0.1)"
    )
    parser.add_argument(
        "--port", type=int, default=8765, help="bridge bind port (default: 8765)"
    )
    parser.add_argument(
        "--token", default=None, help="optional Bearer token for the bridge"
    )
    parser.add_argument(
        "--download-dir", default=None,
        help="directory the bridge may write downloads to (default: cwd)",
    )
    parser.add_argument(
        "--no-auth", action="store_true",
        help="disable bridge authentication (not recommended)",
    )
    parser.add_argument(
        "--cors-origin", action="append", dest="cors_origins", default=None,
        metavar="ORIGIN", help="allowed browser Origin for the bridge (repeatable)",
    )
    parser.add_argument(
        "--allowed-hosts", default=None,
        help="comma-separated hosts the bridge may fetch (default: all public hosts)",
    )


def _add_diagnostics_options(parser: argparse.ArgumentParser) -> None:
    """Register the diagnostics option group."""
    parser.add_argument(
        "-q", "--quiet", action="store_true", help="suppress progress output"
    )
    parser.add_argument(
        "--diagnostics", action="store_true",
        help="print retry/plugin diagnostics to stderr at the end",
    )
    parser.add_argument("--version", action="version", version=f"nexdl {__version__}")
    parser.add_argument(
        "--config", default=None,
        help="path to config file (default: ~/.config/nexdl/config.ini)",
    )
    parser.add_argument(
        "--detect", action="store_true",
        help="list all detected media/embed URLs without downloading",
    )
    parser.add_argument(
        "--validate", action="store_true",
        help="verify candidate URLs with HEAD before downloading",
    )
    parser.add_argument(
        "--no-follow-embeds", action="store_true",
        help="do not automatically re-extract known embedded players",
    )
    parser.add_argument(
        "--cookie-string", default=None,
        help="Netscape-style cookie string pasted from browser DevTools",
    )
    parser.add_argument(
        "--browser-detect", action="store_true",
        help="use headless Chromium (Playwright) to detect JS-loaded media",
    )
    parser.add_argument(
        "--update-rules", action="store_true",
        help="download community declarative rules and exit",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nexdl",
        description="Extract metadata and download media from supported sites.",
    )
    _add_download_options(parser)
    _add_playlist_options(parser)
    _add_network_options(parser)
    _add_bridge_options(parser)
    _add_diagnostics_options(parser)
    return parser


def _field_value(info: MediaInfo, field: str, format_spec: str) -> str:
    if field == "ext":
        return select_formats(info, format_spec)[0].ext
    if field == "url":
        return info.webpage_url or (info.formats[0].url if info.formats else "")
    return str(getattr(info, field, "") or "")


class _Archive:
    """Thread-safe set of already downloaded ids backed by a text file."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.ids: set[str] = set()
        self.lock = threading.Lock()

    @contextmanager
    def _locked(self) -> Iterator[None]:
        """Thread lock plus a cross-process file lock where available."""
        with self.lock:
            if fcntl is None:
                yield
                return
            with open(self.path + ".lock", "a+") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle, fcntl.LOCK_UN)

    def load(self) -> None:
        with self._locked():
            if os.path.exists(self.path):
                with open(self.path, encoding="utf-8") as handle:
                    self.ids = {line.strip() for line in handle if line.strip()}

    def has(self, video_id: str) -> bool:
        return video_id in self.ids

    def add(self, video_id: str) -> None:
        with self._locked():
            if video_id in self.ids:
                return
            self.ids.add(video_id)
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(video_id + "\n")


def _process(
    url: str,
    args: argparse.Namespace,
    http: HttpClient,
    opts: dict[str, Any],
    *,
    label: bool = False,
    archive: _Archive | None = None,
    playlist_id: str | None = None,
    autonumber: int | None = None,
) -> int:
    if args.browser_detect:
        from .exceptions import ExtractorError
        from .models import MediaInfo

        try:
            info = extract_info(url, http=http, **opts)
        except ExtractorError:
            info = MediaInfo(
                id=url.rstrip("/").rsplit("/", 1)[-1] or "page",
                title="Browser-detected media",
                webpage_url=url,
            )
    else:
        info = extract_info(url, http=http, **opts)
    if playlist_id:
        info.playlist_id = playlist_id

    if args.browser_detect:
        from .browser import detect_media

        for fmt in detect_media(url, headers=dict(http.headers)):
            if fmt.url not in {f.url for f in info.formats}:
                info.formats.append(fmt)

    if args.match_title:
        if not re.search(args.match_title, info.title or "", re.I):
            return 0
    if args.reject_title:
        if re.search(args.reject_title, info.title or "", re.I):
            return 0

    if args.detect:
        print(f"# {info.extractor or 'media'} | {info.title}")
        for fmt in info.formats:
            source = fmt.source or "-"
            extra = f" {fmt.height}p" if fmt.height else ""
            print(f"{source}\t{fmt.ext}{extra}\t{fmt.url}")
        for lang, tracks in (info.subtitles or {}).items():
            for track in tracks:
                print(f"subtitle:{lang}\t{track.get('ext', 'vtt')}\t{track.get('url')}")
        for embed in (info.embed_urls or []):
            print(f"embed\thtml\t{embed}")
        return 0

    if args.print_field:
        value = _field_value(info, args.print_field, args.format)
        print(f"{url}: {value}" if label else value)
        return 0
    if args.dump_json:
        print(json.dumps(info.to_dict(), indent=2, ensure_ascii=False))
        return 0
    if args.list_formats:
        print(f"{info.id} | {info.title}")
        print(f"{'ID':<10} {'EXT':<6} {'RES':<12} {'BITRATE':<9} {'CODECS':<24} NOTE")
        for fmt in info.formats:
            print(fmt.label())
        return 0
    if args.info:
        print(f"title      : {info.title}")
        print(f"id         : {info.id}")
        print(f"extractor  : {info.extractor}")
        print(f"duration   : {info.duration}s")
        print(f"uploader   : {info.uploader or '-'}")
        print(f"formats    : {len(info.formats)}")
        print(f"url        : {info.webpage_url}")
        return 0

    quiet_progress = args.quiet or bool(args.batch_file and args.jobs > 1)

    def progress(downloaded: int, total: int | None, speed: float) -> None:
        if quiet_progress:
            return
        percent = f"{downloaded / total * 100:5.1f}%" if total else "  --  "
        eta = ""
        if total and speed > 0:
            seconds = (total - downloaded) / speed
            eta = f" ETA {int(seconds // 60)}:{int(seconds % 60):02d}"
        print(
            f"\r{percent} {format_bytes(downloaded)}/{format_bytes(total)} "
            f"@ {format_bytes(int(speed))}/s{eta}",
            end="",
            flush=True,
        )

    limit_rate = parse_bytes(args.limit_rate) if args.limit_rate else None
    downloader = Downloader(
        http=http,
        max_workers=args.jobs,
        limit_rate=limit_rate,
        segment_retries=args.fragment_retries,
        live_duration=args.live_duration,
        live_poll=args.live_poll,
    )
    path = downloader.download(
        info,
        output=args.output,
        format_spec=args.format,
        overwrite=args.overwrite,
        progress=progress,
        merge=not args.no_merge,
        subtitles=args.write_subs,
        sub_langs=args.sub_langs.split(",") if args.sub_langs else None,
        sub_format=args.sub_format,
        autonumber=autonumber,
        write_info_json=args.write_info_json,
        write_thumbnail=args.write_thumbnail,
        write_description=args.write_description,
        add_metadata=args.add_metadata,
        embed_thumbnail=args.embed_thumbnail,
        convert_format=args.convert_format,
        extract_audio=args.extract_audio,
        audio_format=args.audio_format,
        embed_subs=args.embed_subs,
        split_chapters=args.split_chapters,
    )
    if archive is not None:
        archive.add(info.id)
    if not args.quiet:
        print(f"\nSaved to: {path}")
        if args.write_subs:
            if downloader.last_subtitles:
                names = ", ".join(os.path.basename(item) for item in downloader.last_subtitles)
                print(f"Subtitles: {names}")
            elif info.subtitles:
                print("Subtitles: none saved")
        if downloader.last_sidecars:
            names = ", ".join(os.path.basename(item) for item in downloader.last_sidecars)
            print(f"Sidecars: {names}")
    return 0


def _parse_playlist_items(items: str | None) -> set[int] | None:
    """Parse a ``1,3,5-7`` style string into a set of 1-based indices."""
    if not items:
        return None
    wanted: set[int] = set()
    for part in items.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_s, end_s = part.split("-", 1)
            try:
                start = int(start_s)
                end = int(end_s)
            except ValueError:
                continue
            if start <= 0 or end <= 0 or end < start:
                continue
            wanted.update(range(start, end + 1))
        else:
            try:
                num = int(part)
            except ValueError:
                continue
            if num > 0:
                wanted.add(num)
    return wanted


_CONFIG_DEFAULTS = {
    "format": "best",
    "output": "%(title)s-%(id)s.%(ext)s",
    "client": "android",
    "limit-rate": None,
    "sleep-requests": "0.0",
    "timeout": "20.0",
    "retries": "2",
    "no-verify": "false",
    "quiet": "false",
    "no-merge": "false",
    "overwrite": "false",
    "write-subs": "false",
    "embed-subs": "false",
    "extract-audio": "false",
    "audio-format": "mp3",
    "split-chapters": "false",
    "match-title": None,
    "reject-title": None,
    "playlist-items": None,
    "fragment-retries": "2",
    "sub-langs": None,
    "sub-format": "vtt",
    "proxy": None,
    "cookies": None,
    "user-agent": None,
    "referer": None,
    "allow-hosts": None,
    "api-key": None,
    "po-token": None,
    "visitor-data": None,
}


def _load_config(path: str | None) -> dict[str, str]:
    """Load key=value options from an INI-style config file."""
    import configparser

    if not path:
        path = os.path.expanduser("~/.config/nexdl/config.ini")
    if not os.path.exists(path):
        return {}
    parser = configparser.ConfigParser()
    parser.read(path)
    config: dict[str, str] = {}
    for section in parser.sections():
        for key, value in parser.items(section):
            config[key] = value
    return config


def _run_url(
    url: str,
    args: argparse.Namespace,
    http: HttpClient,
    opts: dict[str, Any],
    archive: _Archive | None,
    *,
    label: bool = False,
) -> int:
    from .search import is_search_url, parse_search, search

    if is_search_url(url):
        engine, _, _ = parse_search(url)
        search_result = search(url, http=http, **opts)
        if args.flat_playlist:
            if args.dump_json:
                print(json.dumps(search_result.to_dict(), indent=2, ensure_ascii=False))
            else:
                for entry in search_result.entries:
                    print(f"{entry['id']}\t{entry['title']}\t{entry['url']}")
            return 0
        status = 0
        for number, entry in enumerate(search_result.entries, 1):
            if archive is not None and archive.has(entry["id"]):
                continue
            outcome = _process(
                entry["url"], args, http, opts, label=True, archive=archive,
                playlist_id=f"search:{engine}", autonumber=number,
            )
            if outcome and not status:
                status = outcome
        return status

    if not is_playlist_url(url) or args.no_playlist:
        return _process(url, args, http, opts, label=label, archive=archive)

    playlist = extract_playlist(
        url, http=http, playlist_end=args.playlist_end, **opts
    )
    entries = playlist.entries[max(0, args.playlist_start - 1) :]
    if args.playlist_reverse:
        entries = list(reversed(entries))

    wanted = _parse_playlist_items(args.playlist_items)
    if wanted is not None:
        entries = [
            entry for index, entry in enumerate(entries, 1) if index in wanted
        ]
    if args.flat_playlist:
        if args.dump_json:
            payload = playlist.to_dict()
            payload["entries"] = entries
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            for entry in entries:
                print(f"{entry['id']}\t{entry['title']}\t{entry['url']}")
        return 0

    status = 0
    for number, entry in enumerate(entries, 1):
        if archive is not None and archive.has(entry["id"]):
            continue
        outcome = _process(
            entry["url"],
            args,
            http,
            opts,
            label=True,
            archive=archive,
            playlist_id=playlist.id,
            autonumber=number,
        )
        if outcome and not status:
            status = outcome
    return status


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.serve:
        from .bridge import serve
        return serve(
            host=args.host, port=args.port, token=args.token,
            download_dir=args.download_dir,
            no_auth=args.no_auth,
            cors_origins=args.cors_origins,
            allowed_hosts=args.allowed_hosts.split(",") if args.allowed_hosts else None,
        )
    if args.update_rules:
        from .rules_update import DEFAULT_RULES_URL, update_rules

        try:
            files = update_rules(
                args.rules_url or DEFAULT_RULES_URL,
                logger=lambda msg: print(f"nexdl: {msg}", file=sys.stderr),
            )
        except NexDLError as exc:
            print(f"nexdl: error: {exc}", file=sys.stderr)
            return 1
        print(f"Installed {len(files)} rule(s)")
        for path in files:
            print(f"  {path}")
        return 0
    # Apply config file values only for options not explicitly set on CLI.
    config = _load_config(args.config)
    if config:
        defaults = build_parser().parse_args([])
        for key, value in config.items():
            if value is None or value == "":
                continue
            attr = key.replace("-", "_")
            current = getattr(args, attr, None)
            default = getattr(defaults, attr, None)
            # Only override when the CLI value equals the argparse default.
            if current == default:
                if isinstance(default, bool):
                    setattr(args, attr, value.lower() in {"true", "1", "yes", "on"})
                elif isinstance(default, int):
                    try:
                        setattr(args, attr, int(value))
                    except ValueError:
                        pass
                elif isinstance(default, float):
                    try:
                        setattr(args, attr, float(value))
                    except ValueError:
                        pass
                else:
                    setattr(args, attr, value)
    if args.list_extractors:
        print(", ".join(list_extractors()))
        return 0
    if not args.url and not args.batch_file:
        print("nexdl: error: a URL or --batch-file is required", file=sys.stderr)
        return 2

    try:
        proxies = {"http": args.proxy, "https": args.proxy} if args.proxy else None

        def build_http() -> HttpClient:
            # Each worker gets its own client and cookie jar, so parallel
            # batches never share a mutable urllib cookie processor.
            jar: _cookiejar.CookieJar | None = None
            cookie_notes: list[str] = []
            if args.cookies:
                jar = _cookiejar.MozillaCookieJar(args.cookies)
                jar.load(ignore_discard=True, ignore_expires=True)
            if args.cookies_from_browser:
                from .cookies import load_browser_cookies

                browser_jar = load_browser_cookies(
                    args.cookies_from_browser,
                    profile=args.browser_profile,
                    logger=cookie_notes.append,
                )
                if jar is None:
                    jar = browser_jar
                else:
                    for cookie in browser_jar:
                        jar.set_cookie(cookie)
            client = HttpClient(
                timeout=args.timeout,
                retries=args.retries,
                verify=not args.no_verify,
                sleep_requests=args.sleep_requests,
                cookiejar=jar,
                proxies=proxies,
                allowed_hosts=args.allow_hosts.split(",") if args.allow_hosts else None,
            )
            if args.user_agent:
                client.headers["User-Agent"] = args.user_agent
            if args.referer:
                client.headers["Referer"] = args.referer
            if args.add_headers:
                for item in args.add_headers:
                    key, separator, value = item.partition(":")
                    if separator:
                        client.headers[key.strip()] = value.strip()
            if args.cookie_string:
                for pair in args.cookie_string.split(";"):
                    name, separator, value = pair.strip().partition("=")
                    if not separator or not name:
                        continue
                    cookie = _cookiejar.Cookie(
                        version=0, name=name, value=value, port=None,
                        port_specified=False, domain="", domain_specified=False,
                        domain_initial_dot=False, path="/", path_specified=True,
                        secure=False, expires=None, discard=True, comment=None,
                        comment_url=None, rest={}, rfc2109=False,
                    )
                    if jar is None:
                        jar = _cookiejar.CookieJar()
                    jar.set_cookie(cookie)
                # Rebuild the opener now that cookies exist.
                if jar is not None:
                    handlers: list[Any] = [urllib.request.HTTPCookieProcessor(jar)]
                    if proxies:
                        handlers.append(urllib.request.ProxyHandler(proxies))
                    handlers.append(
                        urllib.request.HTTPSHandler(context=client._ssl_context)
                    )
                    client._opener = urllib.request.build_opener(*handlers)
            if cookie_notes and client.diagnostics is not None:
                client.diagnostics.extend(cookie_notes)
            return client

        http = build_http()

        def finish(status: int) -> int:
            if args.diagnostics:
                lines = list(EXTRACTOR_LOAD_ERRORS) + list(http.diagnostics or [])
                for line in lines:
                    print(f"nexdl-diagnostics: {line}", file=sys.stderr)
            return status

        opts: dict[str, Any] = {"client": args.client}
        if args.po_token:
            opts["po_token"] = args.po_token
        if args.visitor_data:
            opts["visitor_data"] = args.visitor_data
        if args.api_key:
            opts["api_key"] = args.api_key
        if args.allow_hosts:
            opts["allowed_hosts"] = args.allow_hosts.split(",")
        if args.validate:
            opts["validate_urls"] = True
        if args.no_follow_embeds:
            opts["follow_embeds"] = False

        archive = _Archive(args.download_archive) if args.download_archive else None
        if archive is not None:
            archive.load()

        if args.batch_file:
            with open(args.batch_file, encoding="utf-8") as handle:
                urls = [
                    line.strip()
                    for line in handle
                    if line.strip() and not line.strip().startswith("#")
                ]
        else:
            urls = [args.url]

        if args.batch_file and args.jobs > 1:
            with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                results = list(
                    pool.map(
                        lambda item: _run_url(
                            item, args, build_http(), opts, archive, label=True
                        ),
                        urls,
                    )
                )
            return finish(next((result for result in results if result), 0))

        status = 0
        for item in urls:
            result = _run_url(item, args, http, opts, archive, label=bool(args.batch_file))
            if result and not status:
                status = result
        return finish(status)
    except NexDLError as exc:
        print(f"nexdl: error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"nexdl: error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nnexdl: interrupted", file=sys.stderr)
        return 130
