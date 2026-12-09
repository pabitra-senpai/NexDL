"""Subtitles, sidecars, ffmpeg post-processing and stream merging."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from typing import TYPE_CHECKING

from ..exceptions import DownloadError, MergeError, NetworkError
from ..models import Format, MediaInfo
from ..utils import determine_ext, format_template, sanitize_filename
from .types import ProgressCallback

if TYPE_CHECKING:
    from ..networking import HttpClient


class PostprocessMixin:
    if TYPE_CHECKING:
        # Provided by Downloader (type-checking only).
        http: HttpClient
        ffmpeg: str | None

        def _store(
            self,
            fmt: Format,
            path: str,
            overwrite: bool,
            progress: ProgressCallback | None,
        ) -> str: ...

    def _save_subtitles(
        self,
        info: MediaInfo,
        path: str,
        languages: list[str] | None = None,
        sub_format: str = "vtt",
    ) -> list[str]:
        """Write available subtitle tracks next to the downloaded media."""
        base = path.rpartition(".")[0] or path
        written: list[str] = []
        used: dict[str, int] = {}
        for lang, entries in info.subtitles.items():
            if (
                languages is not None
                and "all" not in languages
                and not any(
                    lang == wanted or lang.startswith(wanted + "-")
                    for wanted in languages
                )
            ):
                continue
            lang_key = sanitize_filename(lang, 40) or "subs"
            matching = [e for e in entries if e.get("ext") == sub_format] or list(entries)
            for entry in matching:
                url = str(entry.get("url") or "") if entry else ""
                if not url:
                    continue
                used[lang_key] = used.get(lang_key, 0) + 1
                suffix = "" if used[lang_key] == 1 else f".{used[lang_key]}"
                target = f"{base}.{lang_key}{suffix}.{sub_format}"
                try:
                    text = self.http.get_text(
                        url, headers={"Accept": "text/vtt,text/plain,*/*"}
                    )
                except (NetworkError, OSError, ValueError) as exc:
                    self.http._log(f"subtitle fetch failed: {exc}")
                    continue
                with open(target, "w", encoding="utf-8") as handle:
                    handle.write(text)
                written.append(target)
        return written

    def _write_sidecars(
        self,
        info: MediaInfo,
        path: str,
        info_json: bool,
        thumbnail: bool,
        description: bool,
    ) -> list[str]:
        """Write metadata sidecars next to the media file."""
        base = path.rpartition(".")[0] or path
        written: list[str] = []
        if info_json:
            target = base + ".info.json"
            with open(target, "w", encoding="utf-8") as handle:
                json.dump(info.to_dict(), handle, indent=2, ensure_ascii=False)
            written.append(target)
        if description and info.description:
            target = base + ".description"
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(info.description)
            written.append(target)
        if thumbnail and info.thumbnail:
            try:
                data = self.http.get(info.thumbnail).content
            except (NetworkError, OSError, ValueError) as exc:
                self.http._log(f"thumbnail fetch failed: {exc}")
                data = b""
            if data:
                target = base + "." + determine_ext(info.thumbnail)
                with open(target, "wb") as handle:
                    handle.write(data)
                written.append(target)
        return written

    def _ffmpeg(self, command: list[str], target: str) -> None:
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0 or not os.path.exists(target):
            raise MergeError(f"ffmpeg failed: {result.stderr.strip()}")

    @staticmethod
    def _temp_path(path: str, suffix: str) -> str:
        base, dot, ext = path.rpartition(".")
        return f"{base}.{suffix}.{ext}" if dot else f"{path}.{suffix}"

    def _postprocess(
        self,
        info: MediaInfo,
        path: str,
        add_metadata: bool,
        embed_thumbnail: bool,
        convert_format: str | None,
    ) -> str:
        """Optional ffmpeg passes: metadata/chapters, thumbnail and convert."""
        if not self.ffmpeg or not shutil.which(self.ffmpeg):
            raise MergeError("ffmpeg is required for post-processing")
        current = path

        if add_metadata:
            target = self._temp_path(current, "meta")
            meta_path = target + ".ffmeta"
            def clean(value: object) -> str:
                return str(value or "").replace("\n", " ").replace("\\", "\\\\")

            lines = [
                ";FFMETADATA1",
                f"title={clean(info.title)}",
                f"artist={clean(info.uploader)}",
            ]
            if info.timestamp:
                lines.append(f"date={info.timestamp}")
            for chapter in info.chapters:
                start = int(chapter.get("start_time") or 0)
                end = int(chapter.get("end_time") or start + 1)
                lines.extend(
                    [
                        "[CHAPTER]",
                        "TIMEBASE=1/1",
                        f"START={start}",
                        f"END={max(end, start + 1)}",
                        f"title={clean(chapter.get('title'))}",
                    ]
                )
            with open(meta_path, "w", encoding="utf-8") as handle:
                handle.write("\n".join(lines) + "\n")
            try:
                self._ffmpeg(
                    [
                        self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-i", current, "-i", meta_path,
                        "-map_metadata", "0", "-map_chapters", "1",
                        "-c", "copy", target,
                    ],
                    target,
                )
                os.replace(target, current)
            finally:
                if os.path.exists(meta_path):
                    os.remove(meta_path)
                if os.path.exists(target):
                    os.remove(target)

        if embed_thumbnail and info.thumbnail:
            target = self._temp_path(current, "thumb")
            thumb_path = target + "." + determine_ext(info.thumbnail)
            try:
                data = self.http.get(info.thumbnail).content
            except (NetworkError, OSError, ValueError) as exc:
                self.http._log(f"thumbnail fetch failed: {exc}")
                data = b""
            if not data:
                raise MergeError("Could not fetch thumbnail for embedding")
            with open(thumb_path, "wb") as thumb_handle:
                thumb_handle.write(data)
            try:
                self._ffmpeg(
                    [
                        self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-i", current, "-i", thumb_path,
                        "-map", "0", "-map", "1", "-c", "copy",
                        "-disposition:v:1", "attached_pic", target,
                    ],
                    target,
                )
                os.replace(target, current)
            finally:
                if os.path.exists(thumb_path):
                    os.remove(thumb_path)
                if os.path.exists(target):
                    os.remove(target)

        if convert_format:
            base, _, _ = current.rpartition(".")
            target = (base or current) + "." + convert_format.lstrip(".")
            if target == current:
                return current
            command = [
                self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-i", current, "-c", "copy", target,
            ]
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode != 0 or not os.path.exists(target):
                command = [
                    self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-i", current, target,
                ]
                self._ffmpeg(command, target)
            if current != target and os.path.exists(current):
                os.remove(current)
            current = target
        return current

    def _extract_audio(self, path: str, audio_format: str) -> str:
        """Extract the audio stream from ``path`` using ffmpeg."""
        if not self.ffmpeg or not shutil.which(self.ffmpeg):
            raise MergeError("ffmpeg is required for --extract-audio")
        base, _, _ = path.rpartition(".")
        target = (base or path) + "." + audio_format.lstrip(".")
        if target == path:
            return path
        command = [
            self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-i", path, "-vn", "-acodec", "copy", target,
        ]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0 or not os.path.exists(target):
            # Fallback: re-encode if stream copy is not supported
            command = [
                self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-i", path, "-vn", target,
            ]
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode != 0 or not os.path.exists(target):
                raise MergeError(f"ffmpeg audio extraction failed: {result.stderr.strip()}")
        if os.path.exists(path) and path != target:
            os.remove(path)
        return target

    def _embed_subtitles(self, info: MediaInfo, path: str) -> str:
        """Embed available subtitle tracks into the video with ffmpeg."""
        if not self.ffmpeg or not shutil.which(self.ffmpeg):
            raise MergeError("ffmpeg is required for --embed-subs")
        if not info.subtitles:
            return path

        base, _, _ = path.rpartition(".")
        target = (base or path) + ".embedded.mp4"
        command = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", path]
        sub_files: list[str] = []
        try:
            stream_index = 0
            for lang in sorted(info.subtitles):
                for entry in info.subtitles[lang]:
                    sub_url = str(entry.get("url") or "")
                    if not sub_url:
                        continue
                    try:
                        text = self.http.get_text(
                            sub_url, headers={"Accept": "text/vtt,text/plain,*/*"}
                        )
                    except (NetworkError, OSError, ValueError) as exc:
                        self.http._log(f"subtitle fetch failed: {exc}")
                        continue
                    sub_fd, sub_path = tempfile.mkstemp(suffix=".vtt")
                    with os.fdopen(sub_fd, "w", encoding="utf-8") as handle:
                        handle.write(text)
                    sub_files.append(sub_path)
                    command.extend(["-i", sub_path])
                    command.extend(["-c:s", "mov_text"])
                    stream_index += 1
            if stream_index == 0:
                return path
            command.extend(["-c", "copy", "-map", "0"])
            for i in range(stream_index):
                command.extend(["-map", f"{i + 1}"])
            command.append(target)
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode != 0 or not os.path.exists(target):
                raise MergeError(f"ffmpeg subtitle embedding failed: {result.stderr.strip()}")
            if os.path.exists(path) and path != target:
                os.remove(path)
            return target
        finally:
            for sub_path in sub_files:
                try:
                    os.remove(sub_path)
                except OSError:
                    pass

    def _split_chapters(self, info: MediaInfo, path: str) -> str:
        """Split the downloaded video into separate files by chapter."""
        if not self.ffmpeg or not shutil.which(self.ffmpeg):
            raise MergeError("ffmpeg is required for --split-chapters")
        if not info.chapters:
            return path

        base, _, _ = path.rpartition(".")
        directory = os.path.dirname(path) or "."
        results: list[str] = []
        try:
            for index, chapter in enumerate(info.chapters, 1):
                start = int(chapter.get("start_time") or 0)
                end = chapter.get("end_time")
                title = str(chapter.get("title") or f"chapter-{index}")
                safe_title = sanitize_filename(title, 80) or f"chapter-{index}"
                target = os.path.join(directory, f"{base}.{safe_title}.mp4")
                command = [
                    self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-i", path, "-ss", str(start),
                ]
                if end is not None:
                    command.extend(["-to", str(int(end))])
                command.extend(["-c", "copy", target])
                result = subprocess.run(command, capture_output=True, text=True)
                if result.returncode != 0 or not os.path.exists(target):
                    raise MergeError(f"ffmpeg chapter split failed: {result.stderr.strip()}")
                results.append(target)
            if results and os.path.exists(path):
                os.remove(path)
            return results[0] if results else path
        finally:
            pass

    # ---- internals -----------------------------------------------------

    def _merge_download(
        self,
        info: MediaInfo,
        formats: list[Format],
        output: str,
        overwrite: bool,
        progress: ProgressCallback | None,
        autonumber: int | None = None,
    ) -> str:
        if not self.ffmpeg or not shutil.which(self.ffmpeg):
            raise MergeError(
                "ffmpeg is required to merge separate video/audio formats. "
                "Install it (e.g. 'pkg install ffmpeg' on Termux, "
                "'apt install ffmpeg' on Debian/Ubuntu, 'brew install ffmpeg' on macOS) "
                "or use --no-merge to keep streams separate."
            )
        video, audio = formats
        if video.is_audio_only:
            video, audio = audio, video
        directory = os.path.dirname(
            format_template(output, info, video.ext, autonumber=autonumber)
        ) or "."
        os.makedirs(directory, exist_ok=True)
        temp_files: list[str] = []
        try:
            vpath = os.path.join(directory, f".nexdl-{info.id}-video.{video.ext}")
            apath = os.path.join(directory, f".nexdl-{info.id}-audio.{audio.ext}")
            temp_files.extend([vpath, apath])
            self._store(video, vpath, True, progress)
            self._store(audio, apath, True, progress)
            final = format_template(
                output,
                info,
                video.ext if not audio.is_audio_only else "mp4",
                autonumber=autonumber,
            )
            if os.path.exists(final) and not overwrite:
                raise DownloadError(f"Output already exists: {final}")
            command = [
                self.ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                vpath,
                "-i",
                apath,
                "-c",
                "copy",
                "-movflags",
                "+faststart",
            ]
            if self._aac_filter(audio.acodec):
                command.extend(["-bsf:a", "aac_adtstoasc"])
            command.append(final)
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode != 0:
                raise MergeError(f"ffmpeg failed: {result.stderr.strip()}")
            return final
        finally:
            for path in temp_files:
                try:
                    os.remove(path)
                except OSError:
                    pass

    @staticmethod
    def _aac_filter(codec: str | None) -> bool:
        """Apply aac_adtstoasc only when the audio codec is AAC (or unknown)."""
        if not codec or codec.lower() == "none":
            return True
        lowered = codec.lower()
        return "aac" in lowered or "mp4a" in lowered
