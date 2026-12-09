"""Shared callback type aliases for the downloader package."""

from __future__ import annotations

from collections.abc import Callable

ProgressCallback = Callable[[int, int | None, float], None]
DecryptCallback = Callable[[bytes, dict[str, str]], bytes]
