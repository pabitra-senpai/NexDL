"""Shared fake HTTP client for offline unit tests."""

from __future__ import annotations

from typing import Any
from collections.abc import Callable

from nexdl.networking import HttpClient


class FakeHttpClient(HttpClient):
    def __init__(
        self,
        text: str = "",
        json_data: Any = None,
        post_data: Any = None,
        handler: Callable[[str], Any] | None = None,
    ) -> None:
        super().__init__()
        self.text = text
        self.json_data = json_data
        self.post_data = post_data
        self.handler = handler
        self.calls: list[tuple[str, str, Any]] = []

    def get_text(self, url: str, **kwargs: Any) -> str:
        self.calls.append(("GET", url, kwargs))
        if self.handler:
            value = self.handler(url)
            if isinstance(value, str):
                return value
        return self.text

    def get_json(self, url: str, **kwargs: Any) -> Any:
        self.calls.append(("GET", url, kwargs))
        if self.handler:
            value = self.handler(url)
            if value is not None:
                return value
        return self.json_data

    def post_json(self, url: str, payload: Any, **kwargs: Any) -> Any:
        self.calls.append(("POST", url, payload))
        return self.post_data
