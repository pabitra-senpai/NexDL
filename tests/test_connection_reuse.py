"""Offline tests for per-thread HLS/DASH segment connection reuse."""

from __future__ import annotations

import http.cookiejar
import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from nexdl.downloader import Downloader
from nexdl.networking import HttpClient

_BODY = b"segment" * 128


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    ports: set[int] = set()

    def setup(self) -> None:
        super().setup()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.ports.add(self.client_address[1])

    def do_GET(self) -> None:  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Length", str(len(_BODY)))
        self.end_headers()
        self.wfile.write(_BODY)

    def log_message(self, *args: object) -> None:
        pass


class ConnectionReuseTests(unittest.TestCase):
    def test_reuses_one_connection_per_thread(self) -> None:
        _Handler.ports = set()
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_address[1]}/seg.ts"
        client = HttpClient()
        try:
            for _ in range(5):
                with client.open_reused(url) as response:
                    self.assertEqual(b"".join(response.iter_content()), _BODY)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        self.assertEqual(len(_Handler.ports), 1)

    def test_cookies_and_proxies_use_regular_open(self) -> None:
        client = HttpClient(cookiejar=http.cookiejar.CookieJar())
        with patch.object(client, "open") as regular:
            client.open_reused("https://example.com/seg.ts")
        regular.assert_called_once()

    def test_downloader_uses_reuse_only_for_plain_clients(self) -> None:
        self.assertTrue(Downloader(http=HttpClient()).reuse_connections)
        self.assertFalse(Downloader(http=HttpClient(proxies={"http": "p"})).reuse_connections)

        class _Custom(HttpClient):
            pass

        self.assertFalse(Downloader(http=_Custom()).reuse_connections)


if __name__ == "__main__":
    unittest.main()
