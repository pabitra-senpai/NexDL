"""Minimal library usage."""

from nexdl import Downloader, extract_info

URL = "https://www.dailymotion.com/video/x8abcde"

info = extract_info(URL)
print(info.title)
for fmt in info.formats:
    print(fmt.label())

Downloader().download(info, "media/%(title)s-%(id)s.%(ext)s", format_spec="best[height<=720]")
