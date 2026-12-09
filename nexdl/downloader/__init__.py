"""Public downloader API (imports stay compatible with 0.4.0)."""

from ..networking import HttpClient  # noqa: F401 - patch target for tests
from .http import Downloader, select_formats  # noqa: F401 - re-exported API
from .types import DecryptCallback, ProgressCallback  # noqa: F401 - re-exported

# shutil/subprocess re-exports keep tests that patch nexdl.downloader.* working.
import shutil  # noqa: E402,F401
import subprocess  # noqa: E402,F401

__all__ = ["Downloader", "select_formats", "ProgressCallback", "DecryptCallback"]
