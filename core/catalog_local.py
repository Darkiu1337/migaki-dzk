"""Offline local metadata detection for Migaki catalog entries.

Inspects folder names, executables, Ren'Py `game/options.rpy` and RPG Maker
`data/System.json` / `www/data/System.json` without network access and with
strict bounded file reads.
"""
from __future__ import annotations

import json
import os
import re

_DLSITE_RE = re.compile(r"(?<![A-Za-z0-9])((?:RJ|VJ|BJ)\d{6,8})(?![A-Za-z0-9])", re.IGNORECASE)
_VERSION_RE = re.compile(
    r"(?:^|[\s._\-\[\(])(v(?:er\.?)?\s*\d+(?:\.\d+){1,3}[a-z]?|\d+(?:\.\d+){1,3}[a-z]?|final|gold)(?:$|[\s._\-\]\)])",
    re.IGNORECASE,
)
_RENPY_VERSION_RE = re.compile(r'config\.version\s*=\s*(?:"([^"\r\n]{1,64})"|\'([^\'\r\n]{1,64})\')')
_RENPY_NAME_RE = re.compile(r'config\.name\s*=\s*(?:_\(\s*)?(?:"([^"\r\n]{1,128})"|\'([^\'\r\n]{1,128})\')')
_NOISE_TAGS_RE = re.compile(
    r"[\[\(](?:eng|english|jp|jpn|raw|uncen(?:sored)?|decen(?:sored)?|win|linux|mac|pc|"
    r"full|demo|rj\d+|vj\d+|bj\d+|v?\d+(?:\.\d+)+[a-z]?|final|mtl|ren'?py|rpgm[vz]?)[\]\)]",
    re.IGNORECASE,
)

_MAX_OPTIONS_BYTES = 256 * 1024
_MAX_SYSTEM_BYTES = 2 * 1024 * 1024


def _read_bounded_text(file_path: str, limit: int) -> str:
    try:
        with open(file_path, "rb") as f:
            raw = f.read(limit)
        return raw.decode("utf-8", errors="ignore")
    except OSError:
        return ""


def _clean_title(raw: str) -> str:
    if not raw:
        return ""
    s = raw
    s = _DLSITE_RE.sub(" ", s)
    s = _NOISE_TAGS_RE.sub(" ", s)
    s = re.sub(r"\b(?:v|ver\.?)\s*\d+(?:\.\d+){1,3}[a-z]?\b", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"[._]+", " ", s)
    s = re.sub(r"\s*[-–—]\s*$", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" -_[]()")
    return s


def _base_dir(path: str) -> str:
    if not path:
        return ""
    if os.path.isdir(path):
        return path
    return os.path.dirname(path)


def _detect_renpy(base: str) -> tuple[str, str]:
    if not base:
        return "", ""
    for rel in (os.path.join("game", "options.rpy"), "options.rpy"):
        cand = os.path.join(base, rel)
        if os.path.isfile(cand):
            text = _read_bounded_text(cand, _MAX_OPTIONS_BYTES)
            mv = _RENPY_VERSION_RE.search(text)
            mn = _RENPY_NAME_RE.search(text)
            title = (mn.group(1) or mn.group(2)).strip() if mn else ""
            ver = (mv.group(1) or mv.group(2)).strip() if mv else ""
            return title, ver
    return "", ""


def _detect_rpgmaker(base: str) -> str:
    if not base:
        return ""
    for rel in (os.path.join("www", "data", "System.json"), os.path.join("data", "System.json")):
        cand = os.path.join(base, rel)
        if os.path.isfile(cand):
            text = _read_bounded_text(cand, _MAX_SYSTEM_BYTES)
            if not text:
                continue
            try:
                data = json.loads(text)
            except ValueError:
                continue
            if isinstance(data, dict):
                title = str(data.get("gameTitle") or "").strip()
                if title:
                    return title
    return ""


def detect_local_metadata(path: str = "", runner: str = "", name: str = "") -> dict:
    """Return offline detected hints for a game entry."""
    base = _base_dir(path) if path else ""
    folder_name = os.path.basename(base.rstrip(os.sep)) if base else ""
    haystacks = [name or "", folder_name, os.path.basename(path) if path else "", path or ""]

    dlsite_code = ""
    for h in haystacks:
        m = _DLSITE_RE.search(h)
        if m:
            dlsite_code = m.group(1).upper()
            break

    detected_version = ""
    engine_title = ""

    rp_title, rp_ver = _detect_renpy(base)
    if rp_title:
        engine_title = rp_title
    if rp_ver:
        detected_version = rp_ver

    if not engine_title:
        rm_title = _detect_rpgmaker(base)
        if rm_title:
            engine_title = rm_title

    if not detected_version:
        for h in (folder_name, os.path.basename(path) if path else "", name or ""):
            m = _VERSION_RE.search(h)
            if m:
                tok = m.group(1).strip()
                if tok.lower() in ("final", "gold"):
                    detected_version = tok.capitalize()
                else:
                    detected_version = re.sub(r"^ver\.?\s*", "v", tok, flags=re.IGNORECASE)
                break

    raw_title = engine_title or name or folder_name
    clean_title = _clean_title(raw_title) or (name or folder_name).strip()
    suggested_query = dlsite_code or clean_title

    return {
        "clean_title": clean_title,
        "dlsite_code": dlsite_code,
        "detected_version": detected_version,
        "engine_title": engine_title,
        "suggested_query": suggested_query,
        "runner": runner or "",
    }
