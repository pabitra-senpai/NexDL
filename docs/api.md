# Package API

Everything documented here is exported from `nexdl`.

## Metadata extraction

::: nexdl.extract_info

`extract_info(url, http=None, **opts)` routes the URL to the first suitable
extractor and returns a `MediaInfo`. Useful options: `client`, `api_key`,
`po_token`, `visitor_data`, `format_decipher`, `allowed_hosts`, `timeout`,
`extractor_retries`, `cookies_from_browser`, `browser_profile`.

::: nexdl.get_extractor

::: nexdl.list_extractors

## Data models

### MediaInfo

| Field | Type | Meaning |
|---|---|---|
| `id` | `str` | Video id |
| `title` | `str` | Title |
| `webpage_url` | `str` | Source page |
| `formats` | `list[Format]` | Download candidates |
| `thumbnail`, `description`, `duration`, `uploader`, `timestamp` | — | Metadata |
| `is_live`, `availability` | `bool`, `str` | Stream state |
| `subtitles` | `dict[str, list[dict]]` | Caption tracks per language |
| `chapters` | `list[dict]` | Parsed `00:00 Title` chapters |
| `embed_urls` | `list[str]` | Embedded player URLs found by `GenericIE` |
| `playlist_id`, `autonumber` | — | Playlist context |

Methods: `to_dict()`, `from_dict()`, `get_format(id)`, `sorted_formats()`.

### Format

| Field | Type | Meaning |
|---|---|---|
| `url` | `str` | Direct media / manifest URL |
| `format_id`, `ext`, `protocol` | `str` | `https` / `hls` / `dash` |
| `width`, `height`, `fps`, `tbr`, `filesize` | — | Stream properties |
| `vcodec`, `acodec` | `str` | Codecs (`none` when absent) |
| `http_headers`, `source`, `segment_urls`, `init_url`, `sha256` | — | Transfer details |

Properties: `has_video`, `has_audio`, `is_audio_only`, `is_video_only`,
`is_progressive`, `quality`. Methods: `from_dict()`, `label()`.

## Downloading

::: nexdl.Downloader

```python
Downloader(
    http=None, ffmpeg="ffmpeg", chunk_size=64*1024, max_workers=1,
    cancel_check=None, segment_retries=2, decrypt_segment=None,
    limit_rate=None, live_duration=None, live_poll=1.0,
)
```

::: nexdl.select_formats

Selectors: `best`, `worst`, `audio`, `video`, `bestvideo+bestaudio`,
`best[height<=720][ext=mp4]`, `id=140`, `22+140`, and `/` fallbacks.
Filters support `height`, `width`, `tbr`, `fps`, `acodec`, `vcodec`, `ext`,
`protocol`, `id`, `format_id` and `source` with `<= >= == != < >`.

`Downloader.download()` takes `output`, `format_spec`, `overwrite`, `progress`,
`merge`, `subtitles`, `sub_langs`, `sub_format`, `autonumber`, `write_info_json`,
`write_thumbnail`, `write_description`, `add_metadata`, `embed_thumbnail`,
`convert_format`, `extract_audio`, `audio_format`, `embed_subs`, `split_chapters`.

## Search & playlists

::: nexdl.search

::: nexdl.is_search_url

::: nexdl.parse_search

::: nexdl.SearchInfo

::: nexdl.extract_playlist

::: nexdl.is_playlist_url

::: nexdl.PlaylistInfo

## HTTP & cookies

::: nexdl.HttpClient

::: nexdl.load_browser_cookies

## Bridge

::: nexdl.BridgeServer

::: nexdl.serve

::: nexdl.Job

## Errors

`NexDLError` → `ExtractorError` (`UnsupportedURL`, `FormatError`),
`NetworkError`, `DownloadError` (`MergeError`).
