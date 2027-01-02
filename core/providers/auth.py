"""Isolated credential/session cookie store for optional authenticated providers.

Stores cookies strictly in `provider_auth.json` with mode 0600 (never in
games.json, config.json, logs, doctor output, or CLI argv).
"""
from __future__ import annotations

import os
import threading

from .. import paths, store

KNOWN_AUTH_PROVIDERS = ("f95zone",)
_DOC_CACHE_LOCK = threading.Lock()
_DOC_CACHE: dict[str, tuple[int, int, dict]] = {}


def _auth_path() -> str:
    return os.environ.get("MIGAKI_PROVIDER_AUTH_JSON") or paths.PROVIDER_AUTH_JSON


def _load_doc() -> dict:
    p = _auth_path()
    try:
        st = os.stat(p)
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        with _DOC_CACHE_LOCK:
            _DOC_CACHE.pop(p, None)
        return {}
    with _DOC_CACHE_LOCK:
        hit = _DOC_CACHE.get(p)
        if hit is not None and hit[0] == sig[0] and hit[1] == sig[1]:
            return hit[2]
    doc = store.load_json(p, {}, strict=False)
    clean = doc if isinstance(doc, dict) else {}
    with _DOC_CACHE_LOCK:
        _DOC_CACHE[p] = (sig[0], sig[1], clean)
    return clean


def _sanitize_cookie(raw: str) -> str:
    s = str(raw or "").strip()
    if "\r" in s or "\n" in s or "\x00" in s:
        raise ValueError("Cookie header must be a single line without control characters.")
    if len(s) > 16384:
        raise ValueError("Cookie header is too long.")
    if s.lower().startswith("cookie:"):
        s = s[7:].strip()
    return s


def get_provider_cookie(provider: str) -> str:
    key = str(provider or "").strip().lower()
    if key not in KNOWN_AUTH_PROVIDERS:
        return ""
    doc = _load_doc()
    entry = doc.get(key)
    if isinstance(entry, dict):
        return str(entry.get("cookie") or "").strip()
    if isinstance(entry, str):
        return entry.strip()
    return ""


def set_provider_cookie(provider: str, cookie: str) -> dict:
    key = str(provider or "").strip().lower()
    if key not in KNOWN_AUTH_PROVIDERS:
        raise ValueError(f"Provider '{provider}' does not use session cookies.")
    clean = _sanitize_cookie(cookie)
    if not clean:
        return clear_provider_cookie(key)
    p = _auth_path()

    def _apply(doc):
        if not isinstance(doc, dict):
            doc = {}
        doc[key] = {"cookie": clean}

    store.mutate_json(p, _apply, {}, backup=False)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    with _DOC_CACHE_LOCK:
        _DOC_CACHE.pop(p, None)
    return {"ok": True, "provider": key, "configured": True}


def clear_provider_cookie(provider: str) -> dict:
    key = str(provider or "").strip().lower()
    if key not in KNOWN_AUTH_PROVIDERS:
        raise ValueError(f"Provider '{provider}' does not use session cookies.")
    p = _auth_path()
    with _DOC_CACHE_LOCK:
        _DOC_CACHE.pop(p, None)
    with store.file_lock(p):
        data, err, _bak = store.read_json_state(p, {})
        if err is not None:
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass
            return {"ok": True, "provider": key, "configured": False}
        doc = dict(data) if isinstance(data, dict) else {}
        if key in doc:
            doc.pop(key, None)
            if doc:
                store._write_json_locked(p, doc, backup=False)
                try:
                    os.chmod(p, 0o600)
                except OSError:
                    pass
            elif os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    store._write_json_locked(p, {}, backup=False)
    return {"ok": True, "provider": key, "configured": False}


def provider_auth_status() -> dict:
    doc = _load_doc()
    status = {}
    for key in KNOWN_AUTH_PROVIDERS:
        entry = doc.get(key)
        cookie = entry.get("cookie", "") if isinstance(entry, dict) else (entry if isinstance(entry, str) else "")
        status[key] = {"configured": bool(str(cookie or "").strip())}
    return {"providers": status}
