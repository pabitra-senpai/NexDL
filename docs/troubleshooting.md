# Troubleshooting / FAQ

## An extractor stopped working

Sites change their markup and APIs often. Try these steps in order:

1. Update NexDL (`pip install -U nexdl`) and retry.
2. Run with `--dump-json` to see whether metadata was extracted at all.
3. Use `--diagnostics` to print retry and extractor-loading messages.
4. For JS-rendered pages, install Playwright separately and use
   `--browser-detect`. NexDL itself remains dependency-free.
5. If the site has a declarative rule, refresh rules with `--update-rules`.
6. Open an issue with the URL, command, and redacted diagnostics output.

## Cloudflare / "blocked by bot protection"

NexDL cannot solve JavaScript challenges and will not attempt to bypass them.
The error tells you to pass your own cookies:

```sh
nexdl --cookies-from-browser firefox URL
nexdl --cookies cookies.txt URL
nexdl --cookie-string "name=value; other=..." URL
```

Only use cookies for content you are allowed to access.

## Cookies and login-required pages

Some sites only expose media to signed-in users. Use `--cookies` (Netscape
format), `--cookies-from-browser BROWSER` (firefox/chrome/chromium/brave/edge),
or `--cookie-string`. Browser import is local-only; no cookies are uploaded.
If a page still fails, check that the account can play the video in a browser.

## `ffmpeg: not found`

NexDL needs `ffmpeg` only to merge separate audio/video streams, remux, extract
audio or embed metadata/thumbnails. Progressive downloads work without it.
Install ffmpeg from your package manager (e.g. `pkg install ffmpeg` on Termux,
`apt install ffmpeg` on Debian/Ubuntu) or pass `--no-merge` to keep separate
streams.

## DRM / encrypted streams

DRM-protected content (Widevine, PlayReady, FairPlay, SAMPLE-AES) is reported
clearly and is **not** supported or bypassed. Plain AES-128 HLS is supported:
keys are fetched from the playlist URI and decrypted locally. See
[Legal & disclaimer](legal.md).

## Bridge refuses requests

As of 0.5 the bridge requires a Bearer token (printed at startup), restricts
CORS to `--cors-origin` values, blocks private/loopback fetch targets and
confines downloads to `--download-dir`. See the
[JSON bridge security section](bridge.md#security).

## Downloads are slow or flaky

Increase `--retries` (HTTP backoff) or `--fragment-retries` (HLS/DASH segments).
`--limit-rate` throttles transfers. `--jobs N` parallelizes batches and
segments; note that some sites rate-limit aggressive parallelism.
