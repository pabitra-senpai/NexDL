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

## Security

The bridge is a local HTTP API with network privileges, so it is secured by
default. These options are breaking changes for callers used to the 0.4.0
behavior.

### Authentication

- If `--token` is omitted, a random token is generated with
  `secrets.token_urlsafe(32)` and printed on startup. Send it as
  `Authorization: Bearer <token>` on every request. Tokens are compared with
  `hmac.compare_digest`.
- `--token secret` supplies your own token. `--no-auth` explicitly restores
  anonymous access (a warning is printed).
- Binding to a non-loopback host prints a warning and refuses to start unless a
  token is configured; `--no-auth` is rejected there.

### CORS and host checks

- CORS is opt-in and repeatable: `--cors-origin https://app.example`. The
  wildcard origin was removed; an allowed `Origin` is echoed back and an
  `OPTIONS` preflight returns 204. Disallowed origins get no CORS headers and
  requests with an unexpected `Origin` or `Host` header are rejected (403),
  which protects against DNS rebinding.

### Download directory

`--download-dir DIR` (default: current directory) confines `/download`: an
absolute `output` or one that resolves outside `DIR` is rejected with HTTP 400.
Relative templates are stored below `DIR`. The CLI (without `--serve`) is
trusted and is not affected.

### Fetch restrictions

Bridge requests block loopback, private, link-local and other special IP
targets (including after DNS resolution) to prevent SSRF against local
services. `--allowed-hosts example.com,cdn.example.com` additionally restricts
which hosts `/extract`, `/search` and `/download` may fetch; subdomains are
included. A caller cannot widen this list through request `opts`.
