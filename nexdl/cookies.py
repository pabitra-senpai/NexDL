"""Import cookies from local browser profiles using only the standard library.

Firefox cookies are read straight from ``cookies.sqlite``. Chrome/Chromium
cookies are read from their SQLite store and decrypted with a compact
pure-Python AES-128-GCM implementation (no ``cryptography`` dependency).

Supported browsers: firefox, chrome, chromium, brave, edge.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.cookiejar
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from collections.abc import Callable

# ---------------------------------------------------------------------------
# Minimal AES-128 + GCM (pure Python) for Chrome cookie decryption
# ---------------------------------------------------------------------------

def _make_sbox() -> bytes:
    """Generate the AES S-box (GF(2^8) inverse + affine transform)."""
    def gf_mul(a: int, b: int) -> int:
        result = 0
        for _ in range(8):
            if b & 1:
                result ^= a
            a = ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else (a << 1) & 0xFF
            b >>= 1
        return result

    table = bytearray(256)
    for x in range(256):
        inverse = 0
        if x:
            # x^254 via square-and-multiply in GF(2^8)
            inverse = 1
            base, exponent = x, 254
            while exponent:
                if exponent & 1:
                    inverse = gf_mul(inverse, base)
                base = gf_mul(base, base)
                exponent >>= 1
        value = inverse
        for shift in range(1, 5):
            value ^= ((inverse << shift) | (inverse >> (8 - shift))) & 0xFF
        table[x] = value ^ 0x63
    return bytes(table)


_SBOX = _make_sbox()
assert len(_SBOX) == 256 and _SBOX[0] == 0x63 and _SBOX[255] == 0x16
_INV_SBOX_BYTES = bytearray(256)
for _i, _v in enumerate(_SBOX):
    _INV_SBOX_BYTES[_v] = _i
_INV_SBOX: bytes = bytes(_INV_SBOX_BYTES)


def _gmul(a: int, b: int) -> int:
    """Multiply two GF(2^8) elements."""
    result = 0
    for _ in range(8):
        if b & 1:
            result ^= a
        a = ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else (a << 1) & 0xFF
        b >>= 1
    return result


def _xtime(value: int) -> int:
    return ((value << 1) ^ 0x1B) & 0xFF if value & 0x80 else (value << 1) & 0xFF


def _expand_key(key: bytes) -> list[bytes]:
    nk = len(key) // 4
    if nk not in (4, 6, 8):
        raise ValueError("AES key must be 16, 24 or 32 bytes")
    nr = nk + 6
    words = [list(key[4 * i : 4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        temp = list(words[i - 1])
        if i % nk == 0:
            temp = temp[1:] + temp[:1]
            temp = [_SBOX[b] for b in temp]
            temp[0] ^= rcon
            rcon = _xtime(rcon)
        elif nk > 6 and i % nk == 4:
            temp = [_SBOX[b] for b in temp]
        words.append([words[i - nk][j] ^ temp[j] for j in range(4)])
    return [
        bytes(byte for word in words[r * 4 : r * 4 + 4] for byte in word)
        for r in range(nr + 1)
    ]


class _AES:
    """Tiny AES block encryptor (enough for GCM key stream and GHASH)."""

    def __init__(self, key: bytes) -> None:
        self.round_keys = _expand_key(key)
        self.rounds = len(self.round_keys) - 1

    def decrypt_block(self, block: bytes) -> bytes:
        """Decrypt one AES block (inverse of :meth:`encrypt_block`)."""
        keys = self.round_keys
        rounds = self.rounds
        state = list(block)
        for i in range(16):
            state[i] ^= keys[rounds][i]
        for rnd in range(rounds - 1, 0, -1):
            # Inverse ShiftRows: row r shifted right by r.
            state = [state[4 * ((c - r) % 4) + r] for c in range(4) for r in range(4)]
            state = [_INV_SBOX[b] for b in state]
            for i in range(16):
                state[i] ^= keys[rnd][i]
            for c in range(4):
                i = 4 * c
                a0, a1, a2, a3 = state[i], state[i + 1], state[i + 2], state[i + 3]
                state[i] = _gmul(a0, 14) ^ _gmul(a1, 11) ^ _gmul(a2, 13) ^ _gmul(a3, 9)
                state[i + 1] = _gmul(a0, 9) ^ _gmul(a1, 14) ^ _gmul(a2, 11) ^ _gmul(a3, 13)
                state[i + 2] = _gmul(a0, 13) ^ _gmul(a1, 9) ^ _gmul(a2, 14) ^ _gmul(a3, 11)
                state[i + 3] = _gmul(a0, 11) ^ _gmul(a1, 13) ^ _gmul(a2, 9) ^ _gmul(a3, 14)
        state = [state[4 * ((c - r) % 4) + r] for c in range(4) for r in range(4)]
        state = [_INV_SBOX[b] for b in state]
        for i in range(16):
            state[i] ^= keys[0][i]
        return bytes(state)

    def encrypt_block(self, block: bytes) -> bytes:
        state = list(block)
        keys = self.round_keys
        for i in range(16):
            state[i] ^= keys[0][i]
        for rnd in range(1, self.rounds):
            state = [_SBOX[b] for b in state]
            # ShiftRows (state[r + 4*c])
            state = [state[r + 4 * ((c + r) % 4)] for c in range(4) for r in range(4)]
            for c in range(4):
                i = 4 * c
                a0, a1, a2, a3 = state[i], state[i + 1], state[i + 2], state[i + 3]
                state[i] = _xtime(a0) ^ (_xtime(a1) ^ a1) ^ a2 ^ a3
                state[i + 1] = a0 ^ _xtime(a1) ^ (_xtime(a2) ^ a2) ^ a3
                state[i + 2] = a0 ^ a1 ^ _xtime(a2) ^ (_xtime(a3) ^ a3)
                state[i + 3] = (_xtime(a0) ^ a0) ^ a1 ^ a2 ^ _xtime(a3)
            for i in range(16):
                state[i] ^= keys[rnd][i]
        state = [_SBOX[b] for b in state]
        state = [state[r + 4 * ((c + r) % 4)] for c in range(4) for r in range(4)]
        for i in range(16):
            state[i] ^= keys[self.rounds][i]
        return bytes(state)


def _gf_mult(x: int, y: int) -> int:
    """Multiply two 128-bit values in GF(2^128) (GCM's GHASH field)."""
    z = 0
    v = y
    for i in range(127, -1, -1):
        if (x >> i) & 1:
            z ^= v
        if v & 1:
            v = (v >> 1) ^ (0xE1 << 120)
        else:
            v >>= 1
    return z


def _pad16(data: bytes) -> bytes:
    remainder = len(data) % 16
    return data + b"\x00" * (16 - remainder) if remainder else data


def _ghash(h: int, data: bytes) -> int:
    y = 0
    for offset in range(0, len(data), 16):
        block = data[offset : offset + 16]
        y = _gf_mult(y ^ int.from_bytes(block, "big"), h)
    return y


def _gcm_decrypt(key: bytes, nonce: bytes, payload: bytes, aad: bytes = b"") -> bytes:
    """Decrypt AES-GCM where ``payload`` is ciphertext || 16-byte tag."""
    if len(payload) < 16:
        raise ValueError("GCM payload too short")
    aes = _AES(key)
    h = int.from_bytes(aes.encrypt_block(b"\x00" * 16), "big")
    if len(nonce) == 12:
        j0 = nonce + b"\x00\x00\x00\x01"
    else:
        j0 = _ghash(h, _pad16(nonce) + (len(nonce) * 8).to_bytes(8, "big")).to_bytes(16, "big")
    ciphertext, tag = payload[:-16], payload[-16:]
    counter = int.from_bytes(j0, "big") + 1
    plain = bytearray()
    for offset in range(0, len(ciphertext), 16):
        stream = aes.encrypt_block(counter.to_bytes(16, "big"))
        chunk = ciphertext[offset : offset + 16]
        plain.extend(bytes(a ^ b for a, b in zip(chunk, stream, strict=False)))
        counter += 1
    lengths = (len(aad) * 8).to_bytes(8, "big") + (len(ciphertext) * 8).to_bytes(8, "big")
    s = _ghash(h, _pad16(aad) + _pad16(ciphertext) + lengths)
    expected = (s ^ int.from_bytes(aes.encrypt_block(j0), "big")).to_bytes(16, "big")
    if not hmac.compare_digest(expected, tag):
        raise ValueError("GCM authentication failed")
    return bytes(plain)


def cbc_decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    """Decrypt AES-128-CBC (used by plain AES-128 HLS streams)."""
    if len(key) not in (16, 24, 32) or len(iv) != 16:
        raise ValueError("CBC needs a 16/24/32-byte key and 16-byte IV")
    if not data or len(data) % 16:
        raise ValueError("CBC ciphertext length must be a multiple of 16")
    cipher = _AES(key)
    previous = iv
    output = bytearray()
    for offset in range(0, len(data), 16):
        block = data[offset : offset + 16]
        plain = bytearray(a ^ b for a, b in zip(cipher.decrypt_block(block), previous, strict=False))
        # PKCS#7 padding on the final block.
        if offset + 16 == len(data):
            pad = plain[-1]
            if 1 <= pad <= 16 and plain[-pad:] == bytes([pad]) * pad:
                output.extend(plain[:-pad])
                break
        output.extend(plain)
        previous = block
    return bytes(output)


# ---------------------------------------------------------------------------
# Browser profile discovery
# ---------------------------------------------------------------------------

_CHROME_DIRS = {
    "chrome": {
        "linux": ["google-chrome", "google-chrome-beta"],
        "darwin": ["Google/Chrome"],
        "win32": [r"Google\Chrome\User Data"],
    },
    "chromium": {
        "linux": ["chromium", "chromium-browser"],
        "darwin": ["Chromium"],
        "win32": [r"Chromium\User Data"],
    },
    "brave": {
        "linux": ["BraveSoftware/Brave-Browser"],
        "darwin": ["BraveSoftware/Brave-Browser"],
        "win32": [r"BraveSoftware\Brave-Browser\User Data"],
    },
    "edge": {
        "linux": ["microsoft-edge"],
        "darwin": ["Microsoft Edge"],
        "win32": [r"Microsoft\Edge\User Data"],
    },
}


def _system() -> str:
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def _chrome_user_data(browser: str) -> Path | None:
    system = _system()
    entries = _CHROME_DIRS.get(browser, _CHROME_DIRS["chrome"]).get(system, [])
    home = Path.home()
    for entry in entries:
        if system == "win32":
            base = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        elif system == "darwin":
            base = home / "Library" / "Application Support"
        else:
            base = home / ".config"
        candidate = base / entry
        if candidate.is_dir():
            return candidate
    return None


def _firefox_profiles() -> Path | None:
    system = _system()
    if system == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Mozilla" / "Firefox" / "Profiles"
    elif system == "darwin":
        base = Path.home() / "Library" / "Application Support" / "Firefox" / "Profiles"
    else:
        base = Path.home() / ".mozilla" / "firefox"
    if not base.is_dir():
        return None
    return base


def _select_profile(base: Path, profile: str | None) -> Path | None:
    if profile:
        candidate = base / profile
        return candidate if candidate.is_dir() else None
    # Chrome-style profiles live one level below the user data dir.
    for name in ("Default", "Profile 1", "Profile 2", "Profile 3"):
        candidate = base / name
        if candidate.is_dir() and (candidate / "Cookies").exists():
            return candidate
    for child in sorted(base.iterdir()):
        if child.is_dir() and (child / "Cookies").exists():
            return child
    return base if (base / "Cookies").exists() else None


def _firefox_profile_dir(profile: str | None) -> Path | None:
    base = _firefox_profiles()
    if base is None:
        return None
    if profile:
        candidate = base / profile
        return candidate if candidate.is_dir() else None
    try:
        import configparser

        parser = configparser.ConfigParser()
        parser.read(base / "profiles.ini")
        for section in parser.sections():
            if not section.startswith("Profile"):
                continue
            path = parser.get(section, "Path", fallback="")
            is_relative = parser.get(section, "IsRelative", fallback="1") != "0"
            candidate = (base / path) if is_relative else Path(path)
            if (candidate / "cookies.sqlite").exists():
                return candidate
    except Exception:
        pass
    for child in sorted(base.iterdir()):
        if child.is_dir() and (child / "cookies.sqlite").exists():
            return child
    return None


# ---------------------------------------------------------------------------
# Chrome key derivation
# ---------------------------------------------------------------------------

_SALT = b"saltysalt"


def _chrome_key(browser: str, key_override: Any = None) -> bytes | None:
    if key_override:
        raw = key_override.encode() if isinstance(key_override, str) else bytes(key_override)
        if len(raw) >= 16:
            return raw[:16]
        return hashlib.pbkdf2_hmac("sha1", raw, _SALT, 1000, 16)
    system = _system()
    if system == "linux":
        return hashlib.pbkdf2_hmac("sha1", b"peanuts", _SALT, 1, 16)
    if system == "darwin":
        service = "Chrome Safe Storage"
        if browser == "chromium":
            service = "Chromium Safe Storage"
        try:
            result = subprocess.run(
                ["security", "find-generic-password", "-w", "-s", service],
                capture_output=True, text=True, timeout=5,
            )
            password = result.stdout.strip().encode()
            if password:
                return hashlib.pbkdf2_hmac("sha1", password, _SALT, 1000, 16)
        except (OSError, subprocess.SubprocessError):
            pass
        return None
    if system == "win32":
        if sys.platform != "win32":  # noqa: SIM102 - guard ctypes.windll for mypy
            return None
        try:
            import ctypes
            from ctypes import wintypes

            class DataBlob(ctypes.Structure):
                _fields_ = [
                    ("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_byte)),
                ]

            user_data = _chrome_user_data(browser)
            local_state = user_data / "Local State" if user_data else None
            if local_state is None or not local_state.exists():
                return None
            import json

            state = json.loads(local_state.read_text(encoding="utf-8"))
            encrypted = state.get("os_crypt", {}).get("encrypted_key")
            if not encrypted:
                return None
            blob = base64.b64decode(encrypted)
            if blob.startswith(b"DPAPI"):
                blob = blob[5:]
            crypt32 = ctypes.windll.crypt32
            crypt32.CryptUnprotectData.argtypes = [
                ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(DataBlob),
            ]
            crypt32.CryptUnprotectData.restype = ctypes.c_int
            in_blob = DataBlob(len(blob), ctypes.cast(ctypes.c_char_p(blob), ctypes.POINTER(ctypes.c_byte)))
            out_blob = DataBlob()
            if crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
                password = ctypes.string_at(out_blob.pbData, out_blob.cbData)
                return hashlib.pbkdf2_hmac("sha1", password, _SALT, 1000, 16)
        except Exception:
            pass
        return None
    return None


# ---------------------------------------------------------------------------
# Public loader
# ---------------------------------------------------------------------------

def _cookie(
    name: str,
    value: str,
    host: str,
    path: str,
    secure: bool,
    expiry: int | None,
) -> http.cookiejar.Cookie:
    return http.cookiejar.Cookie(
        version=0,
        name=name,
        value=value,
        port=None,
        port_specified=False,
        domain=host,
        domain_specified=host.startswith("."),
        domain_initial_dot=host.startswith("."),
        path=path or "/",
        path_specified=True,
        secure=bool(secure),
        expires=expiry,
        discard=expiry is None,
        comment=None,
        comment_url=None,
        rest={},
        rfc2109=False,
    )


def load_browser_cookies(
    browser: str,
    profile: str | None = None,
    key: Any = None,
    logger: Callable[[str], None] | None = None,
) -> http.cookiejar.MozillaCookieJar:
    """Load cookies from a local browser profile into a cookie jar.

    ``browser`` may be ``firefox``, ``chrome``, ``chromium``, ``brave`` or
    ``edge``. ``key`` optionally overrides the Chrome decryption key (raw
    16-byte key or a password string).
    """
    browser = browser.lower().strip()
    jar = http.cookiejar.MozillaCookieJar()

    def note(message: str) -> None:
        if logger is not None:
            try:
                logger(message)
            except Exception:
                pass

    if browser == "firefox":
        directory = _firefox_profile_dir(profile)
        if directory is None:
            raise FileNotFoundError("Firefox profile with cookies.sqlite not found")
        db_path = directory / "cookies.sqlite"
    elif browser in _CHROME_DIRS:
        user_data = _chrome_user_data(browser)
        if user_data is None:
            raise FileNotFoundError(f"{browser} user data directory not found")
        directory = _select_profile(user_data, profile)
        if directory is None:
            raise FileNotFoundError(f"{browser} profile with Cookies not found")
        db_path = directory / "Cookies"
    else:
        raise ValueError(
            f"Unsupported browser: {browser} (use firefox, chrome, chromium, brave, edge)"
        )

    # Copy the DB so a locked/running browser does not block the read.
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "cookies.sqlite"
        try:
            import shutil

            shutil.copy2(db_path, target)
        except OSError as exc:
            raise OSError(f"Cannot read cookie database {db_path}: {exc}") from exc
        connection = sqlite3.connect(target)
        try:
            if browser == "firefox":
                rows = connection.execute(
                    "SELECT host, name, value, path, isSecure, expiry FROM moz_cookies"
                ).fetchall()
                for host, name, value, path, secure, expiry in rows:
                    if name and value is not None:
                        jar.set_cookie(_cookie(name, str(value), host, path, bool(secure), expiry or None))
            else:
                key = _chrome_key(browser, key)
                rows = connection.execute(
                    "SELECT host_key, name, value, encrypted_value, path, is_secure, expires_utc "
                    "FROM cookies"
                ).fetchall()
                for host, name, value, encrypted, path, secure, expires_utc in rows:
                    if not name:
                        continue
                    plain: Any = value
                    if encrypted:
                        if not key:
                            note(f"{browser}: no decryption key available; skipping encrypted cookie {name}")
                            continue
                        try:
                            if encrypted[:3] in (b"v10", b"v20"):
                                plain = _gcm_decrypt(key, encrypted[3:15], encrypted[15:])
                            else:
                                plain = encrypted  # legacy DPAPI blob, best effort
                        except Exception as exc:
                            note(f"{browser}: could not decrypt cookie {name}: {exc}")
                            continue
                    if isinstance(plain, bytes):
                        try:
                            plain = plain.decode("utf-8")
                        except UnicodeDecodeError:
                            continue
                    expiry = None
                    if expires_utc:
                        expiry = int(expires_utc / 1_000_000 - 11644473600)
                    jar.set_cookie(_cookie(name, str(plain), host, path, bool(secure), expiry))
        finally:
            connection.close()
    return jar
