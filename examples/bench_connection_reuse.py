"""Local benchmark for HLS/DASH segment connection reuse (stdlib only).

Usage: python3 examples/bench_connection_reuse.py
"""

from __future__ import annotations

import socket
import statistics
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from nexdl.networking import HttpClient

_BODY = b"segment-bytes" * 512


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self) -> None:
        super().setup()
        # Production servers usually disable Nagle; otherwise delayed ACKs
        # dominate the measurement rather than connection setup cost.
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def do_GET(self) -> None:  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Length", str(len(_BODY)))
        self.send_header("Content-Type", "application/octet-stream")
        self.end_headers()
        self.wfile.write(_BODY)

    def log_message(self, *args: object) -> None:
        pass


def _bench(client: HttpClient, url: str, count: int, reuse: bool) -> float:
    opener = client.open_reused if reuse else client.open
    start = time.perf_counter()
    for _ in range(count):
        with opener(url) as response:
            if sum(len(chunk) for chunk in response.iter_content()) != len(_BODY):
                raise RuntimeError("short segment read")
    return time.perf_counter() - start


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}/seg.ts"
    client = HttpClient()
    try:
        _bench(client, url, 20, True)  # warm-up
        plain, pooled = [], []
        for _ in range(5):
            plain.append(_bench(client, url, 100, False))
            pooled.append(_bench(client, url, 100, True))
        print(f"new connection each fetch: {statistics.median(plain):.4f}s / 100")
        print(f"reused connections:       {statistics.median(pooled):.4f}s / 100")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
