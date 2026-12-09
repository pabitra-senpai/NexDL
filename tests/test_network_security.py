"""Offline tests for SSRF and host-allowlist guards."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from nexdl.bridge import BridgeServer
from nexdl.cli import build_parser
from nexdl.exceptions import NetworkError
from nexdl.networking import HttpClient, is_private_target


class PrivateTargetTests(unittest.TestCase):
    def test_private_literals_detected(self) -> None:
        for url in (
            "http://127.0.0.1/", "http://10.1.2.3/", "http://192.168.0.1/",
            "http://169.254.169.254/latest/meta-data", "http://[::1]/",
        ):
            with self.subTest(url=url):
                self.assertTrue(is_private_target(url))

    def test_public_literal_allowed(self) -> None:
        self.assertFalse(is_private_target("https://93.184.216.34/"))

    def test_private_target_rejected_before_request(self) -> None:
        with patch("urllib.request.urlopen") as urlopen:
            with self.assertRaisesRegex(NetworkError, "Private or loopback"):
                HttpClient(block_private=True).get_text("http://127.0.0.1/secret")
        urlopen.assert_not_called()

    def test_initial_host_allowlist_enforced(self) -> None:
        with patch("urllib.request.urlopen") as urlopen:
            with self.assertRaisesRegex(NetworkError, "not allowed after request"):
                HttpClient(allowed_hosts=["good.example"]).get_text(
                    "https://evil.example/page"
                )
        urlopen.assert_not_called()


class BridgeFetchGuardTests(unittest.TestCase):
    def test_bridge_client_is_guarded(self) -> None:
        server = BridgeServer(allowed_hosts=["good.example"])
        http, rest = server._http_from_opts({"timeout": "5"})
        self.assertTrue(http.block_private)
        self.assertEqual(http.allowed_hosts, ["good.example"])
        self.assertEqual(rest, {})

    def test_remote_caller_cannot_widen_allowlist(self) -> None:
        server = BridgeServer(allowed_hosts=["good.example"])
        http, _ = server._http_from_opts({"allowed_hosts": "evil.example"})
        self.assertEqual(http.allowed_hosts, ["good.example"])

    def test_cli_allowed_hosts_flag(self) -> None:
        args = build_parser().parse_args(
            ["--serve", "--allowed-hosts", "example.com,cdn.example.com"]
        )
        self.assertEqual(args.allowed_hosts, "example.com,cdn.example.com")


if __name__ == "__main__":
    unittest.main()
