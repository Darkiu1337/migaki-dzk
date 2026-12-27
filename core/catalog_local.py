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
    r"[\[\(](?:eng|english|jp|jpn|raw|uncen(?:sored)?|decen(?:sored)?|win(?:dows)?|linux|mac|pc|"
    r"full|demo|bug\s*fix|rj\d+|vj\d+|bj\d+|v?\d+(?:\.\d+)+[a-z]?|final|mtl|ai\s*tl|"
    r"ren'?py|rpgm[vz]?|patreon\s*preview[^\]\)]*)[\]\)]",
    re.IGNORECASE,
)
_GENERIC_EXE_STEMS = frozenset({
    "game", "nw", "unityplayer", "start", "launcher", "run", "play",
    "setup", "config", "settings", "uninstall", "unins000", "crashhandler",
    "python", "pythonw", "notification_helper",
})
_CAMEL_BOUNDARY_1 = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL_BOUNDARY_2 = re.compile(r"([A-Z]+)([A-Z][a-z])")
_TRAILING_RELEASE_RE = re.compile(
    r"(?:[\s._\-]+(?:pc|win(?:dows)?|linux|mac|eng(?:lish)?|full|demo|raw|mtl|ai\s*tl|"
    r"uncen(?:sored)?|cracked|patch|bug\s*fix|patreon\s*preview(?:\s+[a-z0-9]+)?))+$",
    re.IGNORECASE,
)
_TRAILING_NUM_BUILD_RE = re.compile(r"[\s._\-]+\d{1,3}$")
_INLINE_VER_RE = re.compile(r"\b(?:v|ver\.?)\s*\d+(?:\.\d+)*(?:[a-z])?\b|\b\d+\.\d+(?:\.\d+)*[a-z]?\b", re.IGNORECASE)

_MAX_OPTIONS_BYTES = 256 * 1024
_MAX_SYSTEM_BYTES = 2 * 1024 * 1024


def _read_bounded_text(file_path: str, limit: int) -> str:
    try:
        with open(file_path, "rb") as f:
            raw = f.read(limit)
        return raw.decode("utf-8", errors="ignore")
    except OSError:
        return ""


def _split_camel(text: str) -> str:
    s = _CAMEL_BOUNDARY_2.sub(r"\1 \2", text)
    s = _CAMEL_BOUNDARY_1.sub(r"\1 \2", s)
    return s


def _clean_title(raw: str) -> str:
    if not raw:
        return ""
    s = raw
    s = _DLSITE_RE.sub(" ", s)
    s = _NOISE_TAGS_RE.sub(" ", s)
    s = re.sub(r"\b(?:eng\s+)?cracked\s+patch.*$", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\bai\s*tl\b", " ", s, flags=re.IGNORECASE)
    s = _INLINE_VER_RE.sub(" ", s)
    s = re.sub(r"[._]+", " ", s)
    # Split CamelCase words only for tokens that contain mixed case (keeps ALL-CAPS acronyms intact).
    s = " ".join(_split_camel(tok) if (re.search(r"[a-z]", tok) and re.search(r"[A-Z]", tok)) else tok for tok in s.split())
    s = _TRAILING_RELEASE_RE.sub("", s).strip(" -_[]()")
    # Strip trailing standalone build number like "BackDoorConnection-7-pc" -> "Back Door Connection"
    if re.search(r"\s", s):
        cand = _TRAILING_NUM_BUILD_RE.sub("", s).strip(" -_[]()")
        if len(cand) >= 4:
            s = cand
    s = re.sub(r"\s*[-–—]\s*$", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" -_[]()")
    return s


def _exe_title(path: str, runner: str) -> str:
    if runner != "proton" or not path or not path.lower().endswith(".exe"):
        return ""
    stem = os.path.splitext(os.path.basename(path))[0].strip()
    if not stem or stem.lower() in _GENERIC_EXE_STEMS or stem.lower().startswith("unins"):
        return ""
    cleaned = _clean_title(stem)
    return cleaned if len(cleaned) >= 3 else ""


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

    exe_title = _exe_title(path, runner)
    raw_title = engine_title or name or folder_name
    clean_title = _clean_title(raw_title) or (name or folder_name).strip()
    # Prefer informative exe basename when folder name is a short acronym (e.g. ADGTH -> All Demons Go To Heaven)
    if (
        exe_title
        and not engine_title
        and (len(clean_title) <= 6 or (clean_title.isupper() and " " not in clean_title and len(exe_title) > len(clean_title)))
    ):
        suggested_title = exe_title
    else:
        suggested_title = clean_title
    suggested_query = dlsite_code or suggested_title

    return {
        "clean_title": clean_title,
        "exe_title": exe_title,
        "dlsite_code": dlsite_code,
        "detected_version": detected_version,
        "engine_title": engine_title,
        "suggested_query": suggested_query,
        "runner": runner or "",
    }
