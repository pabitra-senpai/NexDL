# JSON bridge API

The bridge turns NexDL into a small local HTTP service. See
[Host apps](guides/host-apps.md) for Dart/Kotlin examples.

Start it with `nexdl --serve` or `from nexdl import serve; serve()`.

## Endpoints

### `GET /health`

```json
{"ok": true, "version": "0.3.0"}
```

### `POST /extract`

Request:

```json
{"url": "https://example.com/post", "opts": {"client": "android"}}
```

Response: the full `MediaInfo.to_dict()` payload, including `formats`,
`subtitles`, `chapters` and `embed_urls`.

### `POST /search`

Request:

```json
{"url": "ytsearch10:lofi", "opts": {}}
```

Response: `{"engine": "ytsearch", "query": "lofi", "entries": [...]}`.

### `POST /download`

Request:

```json
{
  "url": "https://example.com/post",
  "format": "best[height<=720]",
  "output": "downloads/%(title)s.%(ext)s",
  "opts": {"cookies_from_browser": "firefox"},
  "download_opts": {"subtitles": true, "sub_langs": ["en"]}
}
```

Response (202): `{"job_id": "<uuid>"}`. Allowed `download_opts` keys mirror
`Downloader.download()`: `overwrite`, `merge`, `subtitles`, `sub_langs`,
`sub_format`, `autonumber`, `write_info_json`, `write_thumbnail`,
`write_description`, `add_metadata`, `embed_thumbnail`, `convert_format`,
`extract_audio`, `audio_format`, `embed_subs`, `split_chapters`.

### `GET /status?id=<id>`

```json
{
  "id": "...", "url": "...",
  "state": "running",
  "downloaded": 1048576, "total": 4194304, "speed": 524288.0,
  "path": null, "error": null, "created": 1700000000.0
}
```

States: `queued`, `running`, `done`, `error`, `cancelled`.
`GET /status/<id>` is equivalent. `GET /jobs` lists all jobs.

### `POST /cancel`

Request: `{"job_id": "..."}` → Response: `{"ok": true}`.

## Authentication & CORS

Set `--token secret`; clients send `Authorization: Bearer secret`. Without a
token the server binds to localhost and accepts local callers. CORS headers are
always emitted and `OPTIONS` preflight returns 204.
