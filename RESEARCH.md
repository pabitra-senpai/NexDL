# Research notes — analysing the SnapTube 7.67.0 APK

These notes record **facts observed** in the attached `snaptube.zip` (an APK for
`com.snaptube.premium`) and the design conclusions drawn from them. They are the
reason NexDL has the modules it has. Nothing here is copied source code.

## Artefact

| Field | Value |
|---|---|
| Package | `com.snaptube.premium` |
| Version name | `7.67.0.76750110` |
| Version code | `76750110` |
| minSdk / targetSdk / compileSdk | 21 / 35 / 35 |
| DEX count | 6 (≈ 46 MB) |
| Files | 3529 |
| Signature alias | `DEAMON2` |
| Application | `com.snaptube.premium.app.PhoenixApplication` |
| Build_info in JS bundle | `1/28/2026, 6:22:20 PM` |

## Manifest feature flags

The binary manifest declares flags such as:

```
is_youtube_sabr_support, is_youtube_sabr_plugin_support,
is_ytb_living_support, is_ytb_live_support, is_ytb_post_support,
is_ytb_js_inject_fix_csp, is_meta_search_support,
is_mp4_mock_mp3_support, is_mp4_mock_m4a_support,
is_tt_mock_mp3_support, is_hls_query_bug_fixed, is_shorts_supported
```

Conclusion: the app has **three extraction paths** —
1. native YouTube adapter (InnerTube + SABR + PoToken),
2. server-side generic adapter (`api.thejeu.com/adapter/v1/*`),
3. in-page JavaScript injectors for individual sites.

NexDL implements (1) in a simplified, pluggable form and (3) as regex/JSON-LD
parsing; it deliberately does **not** call SnapTube's server-side adapter.

## Native libraries

`libvideo_v1.so`, `libmp3cvt.so`, `libmmkv.so`, `libimagehash.so`,
`libfastmd5_v1.so`, `libpglarmor.so`, Crashlytics libs, `libzstd-jni`.
Plus Java-side `com.wandoujia.download.rpc` and `com.wandoujia.m3u8download`
(HLS playlist/segment/remux model).

Conclusion: downloads are split into **HTTP progressive** and **HLS segment +
remux** paths. NexDL models this with `Format.protocol = https|hls|dash` and
delegates HLS/DASH to ffmpeg instead of reimplementing a segment muxer.

## Public endpoints discovered (factual)

- YouTube: `https://www.youtube.com/youtubei/v1/player`, `/browse`, `/next`,
  `/search`, `https://www.youtube.com/api/jnn/v1/GenerateIT`
- TikTok: `https://www.tiktok.com/api/item/detail/`, `https://t.tiktok.com/api/item/detail`,
  `https://www.tiktok.com/api/reflow/item/detail/`
- Instagram: `https://i.instagram.com/api/v1/feed/reels_media/`,
  `/users/web_profile_info/`, `/media/`, `https://www.instagram.com/api/graphql`
- Twitter: `https://api.twitter.com/2/timeline/conversation/%s.json...`,
  `https://api.twitter.com/1.1/guest/activate.json`
- Reddit: `https://www.reddit.com/%s/.json`
- Dailymotion: `https://www.dailymotion.com/player/metadata/video/`
- Vimeo: `https://player.vimeo.com/video/<id>` / config JSON
- Facebook: `https://www.facebook.com/api/graphql`, `m.facebook.com` DASH manifests
- Bluesky: `https://public.api.bsky.app/xrpc/app.bsky.feed.getPostThread`
- Generic adapter (not used by NexDL): `https://api.thejeu.com/adapter/v1/`,
  `https://api.thejeu.com/v1/video/bsd2`, `https://api.thejeu.com/v2/video/search`

## Host patterns observed

`youtube.com`, `youtu.be`, `facebook.com|fb.watch`, `(?:x.com|twitter.com)`,
`tiktok.com`, `instagram.com`, `reddit.com|redd.it`, `dailymotion.com`, `vimeo.com`,
`ok.ru`, `kwai.com|snackvideo.com`, `soundcloud.com`, `spotify.com`, `deezer.com`,
`tidal.com`, `shazam.com`, `animeflv.net`, `pornhub.com`, `xvideos.com`,
`xnxx.com`, `xhamster.com`, `redtube.com`, `mixdrop.ps`, `bsky.app`.

`assets/full_sites.json` is a legacy bookmark list of 48 sites (YouTube, Vimeo,
Instagram, Dailymotion, Facebook, Twitter, OK, AnimeFLV, …). The full list is in
`data/sites.json`.

## Assets examined

- `assets/youtube/getpo_precoded` (34 KB protobuf-like blob) — PoToken material;
  **not included** in NexDL.
- `assets/js/loader.js` (15 KB webpack bundle) — JS↔native bridge; site modules
  for vimeo.com, instagram.com, animeflv.net, kwai.com, pornhub.com, xvideos.com,
  xnxx.com, xhamster, palcomp3.com. Only the *idea* (scan DOM/JSON-LD for media
  URLs) informed `extractors/generic.py`.
- `assets/full_sites.json`, `languages.json`, `country_languages.json` — metadata.

## Permissions of note

`MANAGE_EXTERNAL_STORAGE`, `REQUEST_INSTALL_PACKAGES`, `SYSTEM_ALERT_WINDOW`,
`QUERY_ALL_PACKAGES`, `PACKAGE_USAGE_STATS`, `WRITE/READ_EXTERNAL_STORAGE`,
`FOREGROUND_SERVICE*`, `POST_NOTIFICATIONS`. Much of this belongs to the bundled
"cleaner/booster/vault" and ad SDKs, not to the downloader core — another reason
to keep NexDL small and capability-free.
