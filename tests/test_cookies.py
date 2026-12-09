"""Offline tests for browser cookie import and the pure-Python AES-GCM."""

from __future__ import annotations

import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexdl.cookies import (
    _AES,
    _gcm_decrypt,
    _chrome_key,
    _cookie,
    load_browser_cookies,
)


class CryptoTests(unittest.TestCase):
    def test_aes_128_block(self) -> None:
        cipher = _AES(bytes(range(16)))
        plain = bytes.fromhex("00112233445566778899aabbccddeeff")
        self.assertEqual(
            cipher.encrypt_block(plain).hex(),
            "69c4e0d86a7b0430d8cdb78070b4c55a",
        )

    def test_gcm_nist_case_2(self) -> None:
        payload = bytes.fromhex(
            "0388dace60b6a392f328c2b971b2fe78ab6e47d42cec13bdf53a67b21257bddf"
        )
        self.assertEqual(_gcm_decrypt(bytes(16), bytes(12), payload), bytes(16))

    def test_gcm_nist_case_3_with_aad(self) -> None:
        key = bytes.fromhex("feffe9928665731c6d6a8f9467308308")
        nonce = bytes.fromhex("cafebabefacedbaddecaf888")
        aad = bytes.fromhex("feedfacedeadbeeffeedfacedeadbeefabaddad2")
        payload = bytes.fromhex(
            "42831ec2217774244b7221b784d0d49ce3aa212f2c02a4e035c17e2329aca12e"
            "21d514b25466931c7d8f6a5aac84aa051ba30b396a0aac973d58e091"
            "5bc94fbc3221a5db94fae95ae7121a47"
        )
        expected = bytes.fromhex(
            "d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a"
            "721c3c0c95956809532fcf0e2449a6b525b16aedf5aa0de657ba637b39"
        )
        self.assertEqual(_gcm_decrypt(key, nonce, payload, aad), expected)

    def test_gcm_rejects_bad_tag(self) -> None:
        payload = bytearray(
            bytes.fromhex(
                "0388dace60b6a392f328c2b971b2fe78ab6e47d42cec13bdf53a67b21257bddf"
            )
        )
        payload[-1] ^= 0xFF
        with self.assertRaises(ValueError):
            _gcm_decrypt(bytes(16), bytes(12), bytes(payload))

    def test_chrome_key_linux(self) -> None:
        with patch("nexdl.cookies._system", return_value="linux"):
            key = _chrome_key("chrome")
        self.assertEqual(len(key), 16)
        self.assertEqual(
            key,
            hashlib.pbkdf2_hmac("sha1", b"peanuts", b"saltysalt", 1, 16),
        )


class CookieJarTests(unittest.TestCase):
    def test_firefox_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "cookies.sqlite"
            connection = sqlite3.connect(db)
            connection.execute(
                "CREATE TABLE moz_cookies (host, name, value, path, isSecure, expiry)"
            )
            connection.execute(
                "INSERT INTO moz_cookies VALUES (?,?,?,?,?,?)",
                (".example.com", "sid", "abc123", "/", 1, 2000000000),
            )
            connection.commit()
            connection.close()
            with patch("nexdl.cookies._firefox_profile_dir", return_value=Path(tmp)):
                jar = load_browser_cookies("firefox")
            cookies = list(jar)
            self.assertEqual(len(cookies), 1)
            self.assertEqual(cookies[0].name, "sid")
            self.assertEqual(cookies[0].value, "abc123")
            self.assertEqual(cookies[0].expires, 2000000000)

    def test_chrome_import_unencrypted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "Default"
            profile.mkdir()
            db = profile / "Cookies"
            connection = sqlite3.connect(db)
            connection.execute(
                "CREATE TABLE cookies (host_key, name, value, encrypted_value, "
                "path, is_secure, expires_utc)"
            )
            expires = int((2000000000 + 11644473600) * 1_000_000)
            connection.execute(
                "INSERT INTO cookies VALUES (?,?,?,?,?,?,?)",
                ("example.com", "token", "plain", b"", "/", 0, expires),
            )
            connection.commit()
            connection.close()
            with patch("nexdl.cookies._chrome_user_data", return_value=Path(tmp)):
                jar = load_browser_cookies("chrome")
            cookies = list(jar)
            self.assertEqual(len(cookies), 1)
            self.assertEqual(cookies[0].value, "plain")
            self.assertEqual(cookies[0].expires, 2000000000)

    def test_unsupported_browser(self) -> None:
        with self.assertRaises(ValueError):
            load_browser_cookies("safari")

    def test_cookie_helper(self) -> None:
        cookie = _cookie("k", "v", ".x.com", "/", True, 123)
        self.assertEqual(cookie.name, "k")
        self.assertTrue(cookie.secure)
        self.assertEqual(cookie.expires, 123)


if __name__ == "__main__":
    unittest.main()
