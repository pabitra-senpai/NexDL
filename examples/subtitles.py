"""Download a video together with its subtitle tracks."""

from nexdl import Downloader, extract_info

info = extract_info("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
print("subtitles:", sorted(info.subtitles))

Downloader().download(
    info,
    "media/%(title)s.%(ext)s",
    subtitles=True,
    sub_langs=["en", "bn"],
    sub_format="vtt",
)
