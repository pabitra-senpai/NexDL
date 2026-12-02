"""Command line interface: ``nexdl [options] URL``."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .downloader import Downloader, select_formats
from .exceptions import NexDLError
from .extractors import extract_info
from .models import MediaInfo
from .networking import HttpClient
from .utils import format_bytes
from .version import __version__

PRINT_FIELDS = ("title", "id", "ext", "extractor", "url")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nexdl",
        description="Extract metadata and download media from supported sites.",
    )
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
        help="parallel HLS/DASH segment downloads (default: 1)",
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
        "--timeout", type=float, default=20.0, help="network timeout in seconds"
    )
    parser.add_argument(
        "--no-verify", action="store_true", help="disable TLS verification"
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true", help="suppress progress output"
    )
    parser.add_argument("--version", action="version", version=f"nexdl {__version__}")
    return parser


def _field_value(info: MediaInfo, field: str, format_spec: str) -> str:
    if field == "ext":
        return select_formats(info, format_spec)[0].ext
    if field == "url":
        return info.webpage_url or (info.formats[0].url if info.formats else "")
    return str(getattr(info, field, "") or "")


def _process(
    url: str,
    args: argparse.Namespace,
    http: HttpClient,
    opts: dict[str, Any],
    *,
    label: bool = False,
) -> int:
    info = extract_info(url, http=http, **opts)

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

    def progress(downloaded: int, total: int | None, speed: float) -> None:
        if args.quiet:
            return
        percent = f"{downloaded / total * 100:5.1f}%" if total else "  --  "
        print(
            f"\r{percent} {format_bytes(downloaded)}/{format_bytes(total)} "
            f"@ {format_bytes(int(speed))}/s",
            end="",
            flush=True,
        )

    downloader = Downloader(http=http, max_workers=args.jobs)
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
    )
    if not args.quiet:
        print(f"\nSaved to: {path}")
        if args.write_subs and info.subtitles:
            print(f"Subtitles: {', '.join(sorted(info.subtitles))}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    http = HttpClient(timeout=args.timeout, verify=not args.no_verify)
    opts: dict[str, Any] = {"client": args.client}
    if args.po_token:
        opts["po_token"] = args.po_token
    if args.visitor_data:
        opts["visitor_data"] = args.visitor_data

    if not args.url and not args.batch_file:
        print("nexdl: error: a URL or --batch-file is required", file=sys.stderr)
        return 2

    try:
        if args.batch_file:
            with open(args.batch_file, encoding="utf-8") as handle:
                urls = [
                    line.strip()
                    for line in handle
                    if line.strip() and not line.strip().startswith("#")
                ]
            status = 0
            for url in urls:
                result = _process(url, args, http, opts, label=True)
                if result and not status:
                    status = result
            return status
        return _process(args.url, args, http, opts)
    except NexDLError as exc:
        print(f"nexdl: error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"nexdl: error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nnexdl: interrupted", file=sys.stderr)
        return 130
