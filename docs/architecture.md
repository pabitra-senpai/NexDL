# Architecture

```
URL -> get_extractor() -> InfoExtractor.extract() -> MediaInfo
                                                   |
                                     Downloader.select_formats()
                                                   |
                         HTTP / HLS segments / DASH segments / ffmpeg
```

## Layers

| Module | Responsibility |
|---|---|
| `networking.py` | `HttpClient` / `Response` / `StreamResponse` (urllib, gzip, retries, cookies, proxies) |
| `utils.py` | URL, MIME, duration, filename, MPD/HLS helpers |
| `models.py` | `Format`, `MediaInfo` dataclasses |
| `exceptions.py` | `NexDLError` hierarchy |
| `extractors/` | One extractor per site + universal `GenericIE` |
| `declarative.py` | JSON rules → extractor subclasses |
| `playlist.py`, `search.py` | Flat entry discovery |
| `cookies.py` | Browser cookie import, pure-Python AES-GCM |
| `downloader/` | `http.py` selectors/resumable HTTP, `hls.py`, `dash.py`, `postprocess.py`, live recording, ffmpeg |
| `cli.py` | Command line front end |
| `bridge.py` | JSON HTTP API for host apps |

## Design decisions

- **Stdlib only** — runs on Termux/Android and desktop Python alike.
- **No bundled tokens/keys** — PoToken/visitor data are caller-supplied.
- **Plain dataclasses** — trivially serialisable for platform channels.
- **Resumable downloads** — `.part` files plus HTTP Range.
- **HLS/DASH in Python** — ffmpeg only for remuxing/merging.
- **GenericIE last** — dedicated extractors always win; generic scans the page
  with JSON-LD, meta tags, HTML elements, inline JSON, JS variables, `data-*`
  attributes, iframe embeds and raw URL fallback.
- **Playable `best`** — pairs video+audio when no muxed format matches.
- **Failure containment** — broken plugins/rules are recorded, not fatal.
- **Live streams** — no `EXT-X-ENDLIST` / dynamic MPD triggers segment polling
  until `--live-duration` seconds are recorded.
