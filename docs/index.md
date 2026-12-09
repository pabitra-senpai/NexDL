# NexDL

**Clean-room, dependency-free Python library for extracting media metadata and
downloading videos — built like yt-dlp, with one extractor per site.**

NexDL gives you:

- 12 dedicated site extractors plus a universal generic fallback.
- A dataclass API (`MediaInfo`, `Format`) that serialises straight to JSON.
- yt-dlp-like format selectors, resumable downloads, HLS/DASH in pure Python.
- A JSON HTTP bridge for Flutter, Kotlin and other host apps.
- Browser cookie import, search URLs, playlists, live-stream recording and
  optional ffmpeg post-processing.
- Zero third-party runtime dependencies — runs on desktop Python and Termux.

!!! warning "License"
    NexDL is **GPL-3.0-or-later**. Embedding it in a proprietary app carries
    copyleft obligations — review `LICENSE` before shipping.

## Install

```bash
pip install nexdl
# or from source
pip install git+https://github.com/pabitra-senpai/NexDL.git
```

## 30-second example

```python
from nexdl import Downloader, extract_info

info = extract_info("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
print(info.title, [(f.format_id, f.height) for f in info.formats])
Downloader().download(info, "clip.%(ext)s", format_spec="best[height<=720]")
```

```bash
nexdl --dump-json "https://vimeo.com/123456789"
nexdl -f best -o "downloads/%(title)s.%(ext)s" "URL"
```

See the [quick start](guides/quickstart.md) for more, or jump to the
[API reference](api.md).
