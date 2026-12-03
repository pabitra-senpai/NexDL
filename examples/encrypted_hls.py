"""Encrypted HLS: the host app supplies key/decryption, NexDL bundles none."""

from __future__ import annotations

from nexdl import Downloader, extract_info


def decrypt(data: bytes, key_attrs: dict[str, str]) -> bytes:
    """Replace this with your app's AES-128 CBC implementation.

    ``key_attrs`` contains the parsed #EXT-X-KEY attributes (METHOD, URI, IV).
    """
    raise NotImplementedError("supply your own AES-128 CBC decryptor")


info = extract_info("https://example.com/encrypted-master.m3u8")
Downloader(decrypt_segment=decrypt).download(info)
