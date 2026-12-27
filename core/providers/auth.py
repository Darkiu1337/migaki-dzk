"""Isolated credential/session cookie store for optional authenticated providers.

Stores cookies strictly in `provider_auth.json` with mode 0600 (never in
games.json, config.json, logs, doctor output, or CLI argv).
"""
from __future__ import annotations

import os

from .. import paths, store

KNOWN_AUTH_PROVIDERS = ("f95zone",)


def _auth_path() -> str:
    return os.environ.get("MIGAKI_PROVIDER_AUTH_JSON") or paths.PROVIDER_AUTH_JSON


def _load_doc() -> dict:
    p = _auth_path()
    doc = store.load_json(p, {}, strict=False)
    return doc if isinstance(doc, dict) else {}


def _save_doc(doc: dict) -> None:
    p = _auth_path()
    store.save_json(p, doc, backup=False)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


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
    doc = _load_doc()
    doc[key] = {"cookie": clean}
    _save_doc(doc)
    return {"ok": True, "provider": key, "configured": True}


def clear_provider_cookie(provider: str) -> dict:
    key = str(provider or "").strip().lower()
    if key not in KNOWN_AUTH_PROVIDERS:
        raise ValueError(f"Provider '{provider}' does not use session cookies.")
    p = _auth_path()
    data, err, _bak = store.read_json_state(p, {})
    if err is not None:
        if os.path.exists(p):
            try:
                os.unlink(p)
            except OSError:
                pass
        return {"ok": True, "provider": key, "configured": False}
    doc = data if isinstance(data, dict) else {}
    if key in doc:
        doc.pop(key, None)
        if doc:
            _save_doc(doc)
        else:
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    _save_doc({})
    return {"ok": True, "provider": key, "configured": False}


def provider_auth_status() -> dict:
    doc = _load_doc()
    status = {}
    for key in KNOWN_AUTH_PROVIDERS:
        entry = doc.get(key)
        cookie = entry.get("cookie", "") if isinstance(entry, dict) else (entry if isinstance(entry, str) else "")
        status[key] = {"configured": bool(str(cookie or "").strip())}
    return {"providers": status}
