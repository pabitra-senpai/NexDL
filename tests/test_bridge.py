"""Offline tests for the JSON-over-HTTP bridge."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from typing import Any
from unittest.mock import patch

from nexdl.bridge import BridgeServer, is_loopback_host, resolve_token, serve
from nexdl.cli import build_parser
from nexdl.models import Format, MediaInfo


def _request(
    port: int,
    path: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class _FakeDownloader:
    def __init__(self, **kwargs: Any) -> None:
        self.cancel_check = kwargs.get("cancel_check")

    def download(self, info: MediaInfo, **kwargs: Any) -> str:
        progress = kwargs.get("progress")
        if progress:
            progress(5, 10, 2.0)
        return "/tmp/fake.mp4"


class BridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.server = BridgeServer(host="127.0.0.1", port=0).start()

    def tearDown(self) -> None:
        self.server.stop()

    def test_health_and_version(self) -> None:
        status, data = _request(self.server.port, "/health")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("version", data)

    def test_extract_returns_info_dict(self) -> None:
        info = MediaInfo(
            id="x", title="Title", webpage_url="https://example.com/x",
            formats=[Format("https://example.com/v.mp4", "0")],
        )
        with patch.object(self.server, "extract", return_value=info) as mocked:
            status, data = _request(
                self.server.port, "/extract", "POST", {"url": "https://example.com/x"}
            )
        self.assertEqual(status, 200)
        self.assertEqual(data["title"], "Title")
        self.assertEqual(data["formats"][0]["format_id"], "0")
        mocked.assert_called_once()

    def test_extract_requires_url(self) -> None:
        status, data = _request(self.server.port, "/extract", "POST", {})
        self.assertEqual(status, 400)
        self.assertIn("url", data["error"])

    def test_download_status_and_cancel(self) -> None:
        info = MediaInfo(
            id="d", title="D", webpage_url="https://example.com/d",
            formats=[Format("https://example.com/v.mp4", "0")],
        )
        with patch.object(self.server, "extract", return_value=info), patch.object(
            self.server, "downloader_factory", _FakeDownloader
        ):
            status, data = _request(
                self.server.port, "/download", "POST",
                {"url": "https://example.com/d", "format": "best"},
            )
            self.assertEqual(status, 202)
            job_id = data["job_id"]
            # Poll briefly for the background worker.
            for _ in range(100):
                _, status_data = _request(self.server.port, f"/status?id={job_id}")
                if status_data["state"] in {"done", "error", "cancelled"}:
                    break
                time.sleep(0.01)
        self.assertEqual(status_data["state"], "done")
        self.assertEqual(status_data["path"], "/tmp/fake.mp4")

        _, jobs = _request(self.server.port, "/jobs")
        self.assertEqual(len(jobs["jobs"]), 1)

        status, _ = _request(
            self.server.port, "/cancel", "POST", {"job_id": job_id}
        )
        self.assertEqual(status, 200)

    def test_auth_required(self) -> None:
        server = BridgeServer(host="127.0.0.1", port=0, token="secret").start()
        try:
            status, _ = _request(server.port, "/health")
            self.assertEqual(status, 401)
            status, _ = _request(
                server.port, "/health", headers={"Authorization": "Bearer wrong"}
            )
            self.assertEqual(status, 401)
            status, data = _request(
                server.port, "/health", headers={"Authorization": "Bearer secret"}
            )
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
        finally:
            server.stop()

    def test_cors_preflight_has_no_wildcard(self) -> None:
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.server.port}/extract", method="OPTIONS"
        )
        with urllib.request.urlopen(req, timeout=5) as res:
            self.assertEqual(res.status, 204)
            self.assertNotIn("Access-Control-Allow-Origin", res.headers)

    def test_cors_allowlist_and_host_guard(self) -> None:
        server = BridgeServer(
            host="127.0.0.1", port=0, cors_origins=["https://app.example"]
        ).start()
        try:
            def preflight(origin: str) -> urllib.error.HTTPError | Any:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{server.port}/extract",
                    method="OPTIONS", headers={"Origin": origin},
                )
                try:
                    return urllib.request.urlopen(req, timeout=5)
                except urllib.error.HTTPError as exc:
                    return exc

            allowed = preflight("https://app.example")
            self.assertEqual(allowed.status, 204)
            self.assertEqual(
                allowed.headers["Access-Control-Allow-Origin"], "https://app.example"
            )
            allowed.close()
            denied = preflight("https://evil.example")
            self.assertEqual(denied.code, 403)
            self.assertNotIn("Access-Control-Allow-Origin", denied.headers)

            req = urllib.request.Request(
                f"http://127.0.0.1:{server.port}/health",
                headers={"Host": "evil.example"},
            )
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(caught.exception.code, 403)
        finally:
            server.stop()


class BridgeTokenTests(unittest.TestCase):
    def test_generated_token_is_printed(self) -> None:
        with patch("nexdl.bridge.secrets.token_urlsafe", return_value="generated") as gen, \
                patch("builtins.print") as printer:
            token = resolve_token(None)
        self.assertEqual(token, "generated")
        gen.assert_called_once_with(32)
        self.assertIn("generated", " ".join(str(c) for c in printer.call_args_list))

    def test_explicit_token_and_no_auth(self) -> None:
        with patch("builtins.print") as printer:
            self.assertEqual(resolve_token("mine"), "mine")
            self.assertIsNone(resolve_token("mine", no_auth=True))
        self.assertTrue(any("WARNING" in str(c) for c in printer.call_args_list))

    def test_cli_flags(self) -> None:
        args = build_parser().parse_args(["--serve", "--no-auth", "--token", "t"])
        self.assertTrue(args.no_auth)

    def test_non_loopback_requires_token(self) -> None:
        self.assertTrue(is_loopback_host("localhost"))
        self.assertFalse(is_loopback_host("0.0.0.0"))
        with self.assertRaises(ValueError):
            BridgeServer(host="0.0.0.0", port=0).start()
        with patch("builtins.print") as printer:
            self.assertEqual(serve(host="0.0.0.0", port=0, no_auth=True), 2)
        self.assertTrue(any("WARNING" in str(c) for c in printer.call_args_list))


class _RecordingDownloader:
    def __init__(self, calls: list[str], **kwargs: Any) -> None:
        self.calls = calls

    def download(self, info: MediaInfo, **kwargs: Any) -> str:
        self.calls.append(kwargs["output"])
        return kwargs["output"]


class BridgeDownloadPathTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.server = BridgeServer(
            host="127.0.0.1", port=0, download_dir=self.tmp.name
        ).start()
        self.addCleanup(self.server.stop)

    def _post(self, output: str | None) -> tuple[int, dict[str, Any]]:
        body: dict[str, Any] = {"url": "https://example.com/d"}
        if output is not None:
            body["output"] = output
        return _request(self.server.port, "/download", "POST", body)

    def test_absolute_and_parent_paths_rejected(self) -> None:
        for output in (
            "/tmp/x/%(title)s.%(ext)s",
            "../x/%(title)s.%(ext)s",
            "sub/../../x.%(ext)s",
        ):
            with self.subTest(output=output):
                status, data = self._post(output)
                self.assertEqual(status, 400)
                self.assertIn("download_dir", data["error"])

    def test_relative_template_stays_in_download_dir(self) -> None:
        calls: list[str] = []
        self.server.downloader_factory = lambda **kw: _RecordingDownloader(calls, **kw)
        info = MediaInfo(
            id="d", title="D", webpage_url="https://example.com/d",
            formats=[Format("https://example.com/v.mp4", "0")],
        )
        with patch.object(self.server, "extract", return_value=info):
            status, _ = self._post("videos/%(title)s.%(id)s.%(ext)s")
            self.assertEqual(status, 202)
            for _ in range(100):
                if calls:
                    break
                time.sleep(0.01)
        self.assertEqual(len(calls), 1)
        self.assertTrue(os.path.realpath(calls[0]).startswith(
            os.path.realpath(self.tmp.name) + os.sep
        ))


if __name__ == "__main__":
    unittest.main()
