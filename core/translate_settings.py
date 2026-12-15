"""Safe read/write API for translate/config.json, per-game glossaries and
translation session status (shared by the Qt GUI and CLI)."""
from __future__ import annotations

import hashlib
import json
import os
import sys

from . import paths, process, store


def _translate_imports():
    if paths.TRANSLATE_DIR not in sys.path:
        sys.path.insert(0, paths.TRANSLATE_DIR)
    import cfg as _cfg  # noqa: WPS433
    import names as _names  # noqa: WPS433
    return _cfg, _names


def config_path() -> str:
    override = os.environ.get("MIGAKI_TRANSLATE_CONFIG")
    if override:
        return override
    return os.path.join(paths.TRANSLATE_DIR, "config.json")


def _validate_config_value(key: str, value):
    _cfg, _names = _translate_imports()
    if key not in _cfg.DEFAULTS:
        return f"Unknown translation setting '{key}'.", None
    default = _cfg.DEFAULTS[key]
    if key in ("srclang", "tgtlang"):
        import re as _re
        sval = str(value).strip()
        if not sval or len(sval) > 32 or not _re.match(r"^[A-Za-z]{2,3}(?:-[A-Za-z]{2,4})?$", sval):
            return f"{key} must be a language code like ja, en or pt-BR.", None
        return None, sval
    if key == "context_lines":
        try:
            ival = int(str(value).strip())
        except ValueError:
            return "context_lines must be an integer between 0 and 50.", None
        if ival < 0 or 50 < ival:
            return "context_lines must be between 0 and 50.", None
        return None, ival
    if key == "browser_hidden":
        if isinstance(value, bool):
            return None, value
        sval = str(value).strip().lower()
        if sval in ("1", "true", "yes", "on"):
            return None, True
        if sval in ("0", "false", "no", "off"):
            return None, False
        return "browser_hidden must be 0 or 1.", None
    if key == "debugport":
        try:
            ival = int(str(value).strip())
        except ValueError:
            return "debugport must be a port number between 1024 and 65535.", None
        if ival < 1024 or 65535 < ival:
            return "debugport must be between 1024 and 65535.", None
        return None, ival
    if key == "cdp_timeout":
        try:
            ival = int(str(value).strip())
        except ValueError:
            return "cdp_timeout must be between 1 and 300 seconds.", None
        if ival < 1 or 300 < ival:
            return "cdp_timeout must be between 1 and 300 seconds.", None
        return None, ival
    if key in ("deepl_url", "hook_url", "brave_bin", "brave_profile", "hook_filter"):
        sval = str(value or "").strip()
        if "\n" in sval or "\r" in sval:
            return f"{key} must be a single line.", None
        if key == "deepl_url" and sval and not sval.startswith(("http://", "https://")):
            return "deepl_url must start with http:// or https://.", None
        return None, sval
    return None, value


def get_config() -> dict:
    _cfg, _names = _translate_imports()
    raw = {}
    path = config_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            raw = data
    except (OSError, ValueError):
        pass
    merged = dict(_cfg.DEFAULTS)
    merged.update(raw)
    merged["_path"] = path
    merged["_overrides"] = sorted(raw.keys())
    try:
        merged["effective_brave_bin"] = _cfg._resolve_browser(merged.get("brave_bin")) or ""
    except Exception:
        merged["effective_brave_bin"] = merged.get("brave_bin", "")
    return merged


def set_config(key: str, value) -> dict:
    err, coerced = _validate_config_value(key, value)
    if err:
        raise ValueError(err)
    path = config_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except OSError:
        pass

    def _set(data):
        if not isinstance(data, dict):
            raise store.StoreError(
                f"{path}: top-level JSON value must be an object")
        data[key] = coerced

    store.mutate_json(path, _set, {}, backup=True)
    return get_config()


def _glossary_revision(path: str) -> str:
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return ""


def get_glossary(gid: str) -> dict:
    _cfg, names = _translate_imports()
    path = names.glossary_path(gid)
    entries = []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        raw = data.get("entries") if isinstance(data, dict) else {}
        if isinstance(raw, dict):
            for ja, val in sorted(raw.items()):
                if isinstance(val, dict):
                    entries.append({
                        "ja": str(ja),
                        "en": str(val.get("en", "")),
                        "source": str(val.get("source", "")),
                    })
    except (OSError, ValueError):
        pass
    return {"path": path, "entries": entries, "revision": _glossary_revision(path)}


def save_glossary(gid: str, entries, expected_revision=None,
                  check_session: bool = False) -> dict:
    _cfg, names = _translate_imports()
    if check_session:
        st = status(gid)
        if st.get("bridge_up") or st.get("textbox_running"):
            raise ValueError("Close the active translation session before editing the glossary.")
    if not isinstance(entries, list):
        raise ValueError("entries must be a list")
    clean = {}
    for item in entries:
        if not isinstance(item, dict):
            item = {"ja": item[0], "en": item[1]} if isinstance(item, (list, tuple)) and len(item) >= 2 else None
        if not isinstance(item, dict):
            raise ValueError("each glossary entry must have ja and en")
        ja = str(item.get("ja", "")).strip()
        en = str(item.get("en", "")).strip()
        if not ja:
            continue
        if len(ja) > 200 or len(en) > 200:
            raise ValueError("glossary entries are limited to 200 characters")
        rec = {"en": en}
        if item.get("source"):
            rec["source"] = str(item.get("source"))
        clean[ja] = rec
    path = names.glossary_path(gid)
    if expected_revision is not None and expected_revision != _glossary_revision(path):
        raise ValueError("glossary changed on disk; reopen the glossary")
    try:
        store.save_json(path, {"entries": clean}, backup=True)
    except (OSError, store.StoreError) as exc:
        raise ValueError(f"could not save glossary: {exc}") from exc
    return {"ok": True, "path": path, "count": len(clean),
            "revision": _glossary_revision(path)}


def status(gid: str) -> dict:
    game = store.load_games().get(gid) or {}
    tr = game.get("translate") or {}
    thread = str(tr.get("thread") or "").strip()
    hook = str(tr.get("hook_code") or "").strip()
    return {
        "gid": gid,
        "bridge_up": process.translate_bridge_ok(),
        "textbox_running": bool(process.textbox_pids()),
        "hook_saved": bool(hook or thread),
        "hook_code_saved": bool(hook),
        "thread": thread,
        "enabled": tr.get("enabled") == "1",
    }
