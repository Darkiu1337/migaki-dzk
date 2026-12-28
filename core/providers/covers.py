"""Secure raster cover downloader for Migaki's catalog cache."""
from __future__ import annotations

import hashlib
import os
import tempfile
import threading

from .. import paths
from .base import ProviderError, safe_http_request

_URL_CACHE_LOCK = threading.Lock()
_URL_CACHE: dict[tuple[str, str], str] = {}

MAX_COVER_BYTES = 8 * 1024 * 1024
ALLOWED_MIMES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def _sniff_raster_ext(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return ""


def _covers_dir() -> str:
    return os.environ.get("MIGAKI_COVERS_DIR") or paths.COVERS_DIR


def download_cover(url: str, *, timeout: float = 12.0, covers_dir: str | None = None) -> str:
    """Download an HTTPS raster cover (JPEG/PNG/WEBP) into COVERS_DIR.

    Rejects non-HTTPS URLs, redirects to private/loopback IPs, SVG/HTML MIME
    types, invalid magic bytes, and payloads over MAX_COVER_BYTES.
    """
    target_dir = covers_dir or _covers_dir()
    cache_key = (os.path.realpath(target_dir), url)
    with _URL_CACHE_LOCK:
        cached_path = _URL_CACHE.get(cache_key)
    if cached_path and os.path.isfile(cached_path):
        return cached_path
    _status, headers, data, _final_url = safe_http_request(
        url,
        method="GET",
        headers={"Accept": "image/jpeg,image/png,image/webp"},
        timeout=timeout,
        max_bytes=MAX_COVER_BYTES,
        max_redirects=3,
        provider="covers",
    )
    raw_ct = (headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if raw_ct not in ALLOWED_MIMES:
        raise ProviderError(
            f"Unsupported cover content-type '{raw_ct or 'unknown'}' (expected JPEG, PNG or WEBP).",
            provider="covers",
        )
    sniffed = _sniff_raster_ext(data)
    if not sniffed:
        raise ProviderError("Downloaded cover is not a valid JPEG, PNG or WEBP image.", provider="covers")

    digest = hashlib.sha256(data).hexdigest()
    os.makedirs(target_dir, exist_ok=True)
    dst = os.path.realpath(os.path.join(target_dir, digest + sniffed))
    root = os.path.realpath(target_dir)
    if os.path.commonpath([root, dst]) != root:
        raise ProviderError("Invalid cover destination path.", provider="covers")
    if os.path.isfile(dst):
        with _URL_CACHE_LOCK:
            _URL_CACHE[cache_key] = dst
        return dst

    fd, tmp = tempfile.mkstemp(prefix=".cover.", suffix=sniffed, dir=target_dir)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, dst)
        with _URL_CACHE_LOCK:
            _URL_CACHE[cache_key] = dst
        return dst
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
