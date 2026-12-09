# Quick start

## CLI

```bash
# Metadata / formats
nexdl --info "https://www.youtube.com/watch?v=..."
nexdl --list-formats "https://www.tiktok.com/@user/video/..."
nexdl --dump-json "https://vimeo.com/123456789"

# Download the best playable (muxed) format
nexdl -f best -o "%(title)s-%(id)s.%(ext)s" "URL"

# Filters, separate streams, audio only
nexdl -f "best[height<=720]" "URL"
nexdl -f "bestvideo+bestaudio" "URL"
nexdl --extract-audio --audio-format mp3 "URL"

# Search, playlists and subtitles
nexdl --flat-playlist "ytsearch10:lofi hip hop"
nexdl --flat-playlist "https://www.youtube.com/playlist?list=..."
nexdl --write-subs --sub-langs en,bn "URL"

# Live recording and host-app bridge
nexdl --live-duration 60 "https://example.com/live/stream.m3u8"
nexdl --serve --port 8765
```

Run `nexdl --help` for the full flag list, or see the [CLI reference](../cli.md).

## Library

```python
from nexdl import Downloader, extract_info, search, extract_playlist

info = extract_info("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

# JSON-friendly dict for a Flutter/Kotlin/REST bridge
payload = info.to_dict()

# Progress callback: (downloaded, total, speed)
Downloader(max_workers=4).download(
    info,
    "video.%(ext)s",
    format_spec="best[height<=720]",
    progress=lambda done, total, speed: print(done, total, speed),
)

# Search URLs and playlists resolve to flat entries
for entry in search("ytsearch3:python").entries:
    print(entry["id"], entry["title"])
for entry in extract_playlist("https://www.youtube.com/@channel").entries:
    print(entry["title"])
```

## Universal media detection

A shared link from almost any site is handled by `GenericIE`, which scans
JSON-LD, meta tags, HTML media elements, inline JSON, JavaScript variables,
`data-*` attributes, iframe embeds and raw media URLs:

```python
from nexdl import extract_info

info = extract_info("https://some-random-site.com/post")
for fmt in info.formats:
    print(fmt.source, "=>", fmt.url)
print("embedded players:", info.embed_urls)
```

## Errors

All errors derive from `nexdl.NexDLError`:

```python
from nexdl import NexDLError, extract_info

try:
    info = extract_info(url)
except NexDLError as exc:
    print(f"nexdl: {exc}")
```
