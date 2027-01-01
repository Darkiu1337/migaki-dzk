"""Game library entry validation, normalization and ID sanitization."""
from __future__ import annotations

import math
import os
import re
import shlex

from . import detect, paths

RUNNERS = ("proton", "rpgmaker", "native")
BOOL_FIELDS = {
    "hud", "upscale", "shaders", "wayland", "wow64",
    "hud_fps", "hud_frametime", "hud_graph", "hud_gpu", "hud_cpu",
    "hud_ram", "hud_vram", "hud_temp", "hud_power",
}
DEV_STATUSES = ("unknown", "ongoing", "completed", "on_hold", "abandoned")
USER_STATUSES = (
    "none", "backlog", "playing", "waiting_update",
    "on_hold", "completed", "dropped",
)
CATALOG_PROVIDERS = ("vndb", "dlsite", "f95zone", "ryuugames", "kimochi", "manual")
CATALOG_BOOL_FIELDS = {"archived", "favorite"}
CATALOG_SOURCE_FIELDS = {
    "provider", "id", "url", "title", "version", "dev_status", "synced_at", "extra",
}
CATALOG_STRING_FIELDS = {
    "installed_version", "latest_version", "ignored_version", "last_checked_at",
    "developer", "release_date", "updated_date", "synopsis",
    "cover", "preferred_title", "original_name", "icon_source", "added_at",
}
CATALOG_FIELDS = {
    "archived", "dev_status", "user_status", "installed_version",
    "latest_version", "ignored_version", "last_checked_at", "rating", "favorite",
    "tags", "notes", "developer", "release_date", "updated_date",
    "synopsis", "cover", "preferred_title", "original_name", "icon_source",
    "added_at", "sources",
}
ICON_SOURCES = ("", "local", "provider")
ALLOWED_FIELDS = {
    "name", "path", "runner", "variant", "gpu", "fps", "fps_method", "present_mode", "hud",
    "prefix_mode", "lang", "upscale", "shaders", "wayland", "wow64",
    "renpy_renderer", "gl_mode", "gamescope_args", "upscale_render",
    "proton", "launch_env", "launch_args", "save_path", "dxvk_af",
    "hud_position", "hud_font_size", "hud_bg_alpha", "hud_extra",
    "hud_fps", "hud_frametime", "hud_graph", "hud_gpu", "hud_cpu",
    "hud_ram", "hud_vram", "hud_temp", "hud_power",
    "catalog",
}
VARIANTS = {entry["id"] for entry in paths.VARIANT_CATALOG}
FPS_RE = re.compile(r"(?:off|vsync|[1-9][0-9]{0,3})")
RENDER_RE = re.compile(r"[0-9]+x[0-9]+")
PATHSAFE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
ENV_KEY_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
DLSITE_IGNORE_PREFIX = "dlsite-date:"


def _has_control(value):
    return any(ord(c) < 32 or ord(c) == 127 for c in str(value))


def _has_control_except_newlines(value):
    return any((ord(c) < 32 and c not in ("\n", "\r")) or ord(c) == 127 for c in str(value))


def parse_launch_env(raw):
    """Parse multiline ``KEY=VALUE`` text into a dict, raising ValueError on invalid entries."""
    if raw is None or raw == "":
        return {}
    if not isinstance(raw, str):
        raise ValueError("launch_env must be a string.")
    if _has_control_except_newlines(raw):
        raise ValueError("launch_env must not contain control characters.")
    out = {}
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if "=" not in s:
            raise ValueError(f"Invalid KEY=VALUE pair: {s}")
        key, val = s.split("=", 1)
        key = key.strip()
        if not ENV_KEY_RE.fullmatch(key):
            raise ValueError(f"Invalid environment variable name: {key}")
        out[key] = val
    return out


def parse_launch_args(raw):
    """Tokenize ``launch_args`` with ``shlex.split``, raising ValueError on invalid quoting."""
    if raw is None or raw == "":
        return []
    if not isinstance(raw, str):
        raise ValueError("launch_args must be a string.")
    if _has_control(raw):
        raise ValueError("launch_args must not contain control characters.")
    s = raw.strip()
    if not s:
        return []
    try:
        return shlex.split(s)
    except ValueError:
        raise ValueError("Unclosed quote in launch arguments.") from None


def slugify(name):
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or "game"


def sanitize_id(gameid, default="game"):
    """Return an ID safe to embed in a filename (log/cache)."""
    raw = str(gameid or "").strip()
    if raw and PATHSAFE_RE.fullmatch(raw) and ".." not in raw:
        return raw
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip(".-")
    cleaned = cleaned.replace("..", ".")
    if not cleaned or cleaned in (".", ".."):
        cleaned = default
    return cleaned


def validate_id(gameid):
    """None when *gameid* is a safe non-empty identifier, else a reason."""
    if not isinstance(gameid, str) or not gameid:
        return "Game ID must not be empty."
    if not PATHSAFE_RE.fullmatch(gameid) or ".." in gameid or _has_control(gameid):
        return (
            "Game ID may contain only letters, digits, '.', '_' and '-' "
            "(no '/', spaces, quotes or '..')."
        )
    return None


def _is_boolish(value):
    if isinstance(value, bool):
        return True
    if isinstance(value, int):
        return value in (0, 1)
    return str(value) in ("0", "1", "true", "false", "True", "False")


def _boolish_string(value):
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return "1" if value == 1 else "0"
    return "1" if str(value) in ("1", "true", "True") else "0"


def default_catalog():
    return {
        "archived": "0",
        "dev_status": "unknown",
        "user_status": "none",
        "installed_version": "",
        "latest_version": "",
        "ignored_version": "",
        "last_checked_at": "",
        "rating": 0,
        "favorite": "0",
        "tags": [],
        "notes": "",
        "developer": "",
        "release_date": "",
        "updated_date": "",
        "synopsis": "",
        "cover": "",
        "preferred_title": "",
        "original_name": "",
        "icon_source": "",
        "added_at": "",
        "sources": [],
    }


def is_archived(data):
    if not isinstance(data, dict):
        return False
    cat = data.get("catalog")
    if not isinstance(cat, dict):
        return False
    return _boolish_string(cat.get("archived", "0")) == "1"


def has_catalog_data(data):
    """True when an entry carries any non-default catalog info worth protecting."""
    if not isinstance(data, dict):
        return False
    cat = data.get("catalog")
    if not isinstance(cat, dict):
        return False
    if _boolish_string(cat.get("archived", "0")) == "1":
        return True
    if _boolish_string(cat.get("favorite", "0")) == "1":
        return True
    if cat.get("user_status", "none") not in ("", "none", None):
        return True
    if cat.get("dev_status", "unknown") not in ("", "unknown", None):
        return True
    try:
        if int(cat.get("rating", 0) or 0) > 0:
            return True
    except (TypeError, ValueError):
        pass
    for key in (
        "installed_version", "latest_version", "notes", "developer",
        "release_date", "updated_date", "synopsis", "cover", "preferred_title",
    ):
        if str(cat.get(key) or "").strip():
            return True
    if isinstance(cat.get("tags"), list) and any(str(t).strip() for t in cat["tags"]):
        return True
    if isinstance(cat.get("sources"), list) and len(cat["sources"]) > 0:
        return True
    return False


_VER_PREFIX_RE = re.compile(r"^(?:v|ver\.?|version|build|ep\.?|episode)\s*", re.IGNORECASE)
_CH_NUM_RE = re.compile(r"\b(?:chapter|ch\.?)[\s._-]*(\d+)\b", re.IGNORECASE)
_CH_VER_PREFIX_RE = re.compile(r"^(?:chapter|ch\.?)[\s._-]*(?=\d+\.\d+)", re.IGNORECASE)
_EMBEDDED_VER_RE = re.compile(r"(?:^|[\s._\-])v\s*(\d+(?:\.\d+)*)(?=$|[\s._\-])", re.IGNORECASE)
_NON_UPDATE_STAGE_RE = re.compile(
    r"^(?:alpha|beta|public|patreon|final|full|completed?|release|super\s+gamer|"
    r"uncensored|extended|remake|edition|demo)(?:\s+(?:alpha|beta|public|patreon|"
    r"final|full|completed?|release|super\s+gamer|uncensored|extended|remake|edition|demo))*$",
    re.IGNORECASE,
)
_SEASONAL_SPECIAL_RE = re.compile(
    r"\b(?:christmas|xmas|halloween|valentine'?s?|easter|april\s*fool'?s?|special|"
    r"bonus|teaser|trailer|demo|ost|soundtrack|side\s+story|extra|prologue)\b",
    re.IGNORECASE,
)


def normalize_version(version):
    raw = str(version or "").strip()
    if not raw:
        return ""
    cleaned = _CH_VER_PREFIX_RE.sub("", raw).strip()
    cleaned = _VER_PREFIX_RE.sub("", cleaned).strip()
    cleaned = _CH_NUM_RE.sub(r"ch.\1", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.lower()


def _parse_version_tuple(version):
    norm = normalize_version(version)
    m = re.match(r"^(\d+(?:\.\d+)*)", norm)
    if not m:
        return None
    parts = [int(p) for p in m.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    tail = norm[m.end():].strip(" -_.")
    return tuple(parts), tail


def versions_differ(installed, latest, ignored=""):
    """True when *latest* is non-empty, not ignored, and newer/different from *installed*."""
    lat_raw = str(latest or "").strip()
    lat = normalize_version(lat_raw)
    if not lat:
        return False
    ign_raw = str(ignored or "").strip()
    if ign_raw and (ign_raw.lower() == lat_raw.lower() or normalize_version(ign_raw) == lat):
        return False
    ins_raw = str(installed or "").strip()
    ins = normalize_version(ins_raw)
    if not ins:
        return False
    if ins == lat:
        return False

    pt_i = _parse_version_tuple(ins)
    pt_l = _parse_version_tuple(lat)

    # Pure numeric installed (e.g. "1.0") vs chapter+embedded version (e.g. "Ch. 8 v1.0 Super Gamer")
    if pt_i and not pt_l:
        me = _EMBEDDED_VER_RE.search(lat_raw)
        if me:
            pt_l = _parse_version_tuple(me.group(1))
            if pt_l and pt_l[0] == pt_i[0] and not pt_i[1]:
                return False

    if pt_i and pt_l:
        if pt_l[0] > pt_i[0]:
            return True
        if pt_l[0] < pt_i[0]:
            return False
        # Same numeric core: ignore purely cosmetic stage/edition tails on latest.
        if pt_l[1] == pt_i[1]:
            return False
        if not pt_i[1] and pt_l[1] and _NON_UPDATE_STAGE_RE.fullmatch(pt_l[1]):
            return False
        return True

    # Installed has digits (version/chapter) while latest is a non-numeric seasonal/special label.
    if re.search(r"\d", ins) and not re.search(r"\d", lat) and _SEASONAL_SPECIAL_RE.search(lat):
        return False

    return True


def dlsite_pending_update_date(cat):
    """Return latest unignored DLsite ISO update date (`YYYY-MM-DD`) newer than baseline, else ''."""
    if not isinstance(cat, dict):
        return ""
    ign_raw = str(cat.get("ignored_version") or "").strip().lower()
    base_cat_date = str(cat.get("updated_date") or "").strip()[:10]
    if not ISO_DATE_RE.fullmatch(base_cat_date):
        base_cat_date = ""
    best = ""
    for src in (cat.get("sources") or []):
        if not isinstance(src, dict) or str(src.get("provider") or "").lower() != "dlsite":
            continue
        extra = src.get("extra") if isinstance(src.get("extra"), dict) else {}
        cand = str(extra.get("latest_update_date") or "").strip()[:10]
        if not ISO_DATE_RE.fullmatch(cand):
            continue
        if ign_raw == f"{DLSITE_IGNORE_PREFIX}{cand.lower()}":
            continue
        if str(extra.get("ignored_update_date") or "").strip()[:10] == cand:
            continue
        seen = str(extra.get("last_seen_update_date") or "").strip()[:10]
        if not ISO_DATE_RE.fullmatch(seen):
            seen = base_cat_date
        elif base_cat_date and base_cat_date > seen:
            seen = base_cat_date
        if seen and cand > seen and cand > best:
            best = cand
    return best


def has_catalog_update(cat):
    """True when semantic version differs or a DLsite source has a newer ISO update date."""
    if not isinstance(cat, dict):
        return False
    if versions_differ(
        cat.get("installed_version", ""),
        cat.get("latest_version", ""),
        cat.get("ignored_version", ""),
    ):
        return True
    return bool(dlsite_pending_update_date(cat))


def _normalize_tags(value):
    if not isinstance(value, list):
        return []
    seen = set()
    out = []
    for item in value:
        tag = str(item or "").strip()
        if not tag or _has_control(tag):
            continue
        low = tag.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(tag[:64])
    return out


def _normalize_source(src):
    if not isinstance(src, dict):
        return {}
    extra = src.get("extra")
    if not isinstance(extra, dict):
        extra = {}
    return {
        "provider": str(src.get("provider") or "manual").strip().lower(),
        "id": str(src.get("id") or "").strip(),
        "url": str(src.get("url") or "").strip(),
        "title": str(src.get("title") or "").strip(),
        "version": str(src.get("version") or "").strip(),
        "dev_status": str(src.get("dev_status") or "unknown").strip().lower() or "unknown",
        "synced_at": str(src.get("synced_at") or "").strip(),
        "extra": extra,
    }


def normalize_catalog(value):
    if not isinstance(value, dict):
        return default_catalog()
    out = {}
    for k, v in value.items():
        if k in CATALOG_BOOL_FIELDS:
            out[k] = _boolish_string(v)
        elif k == "rating":
            try:
                out[k] = max(0, min(5, int(v)))
            except (TypeError, ValueError):
                out[k] = 0
        elif k == "tags":
            out[k] = _normalize_tags(v)
        elif k == "sources":
            out[k] = [_normalize_source(s) for s in (v if isinstance(v, list) else []) if isinstance(s, dict)]
        elif k == "notes" or k == "synopsis":
            out[k] = str(v if v is not None else "")
        elif k in CATALOG_STRING_FIELDS:
            out[k] = str(v if v is not None else "").strip()
        else:
            out[k] = v
    return out


def normalize_field(field, value):
    """Normalize validated fields to the canonical string form consumers read."""
    if field in BOOL_FIELDS:
        return _boolish_string(value)
    if field == "catalog" and isinstance(value, dict):
        return normalize_catalog(value)
    return value


def validate_catalog_source(src):
    if not isinstance(src, dict):
        return "Each catalog source must be an object."
    for k in src:
        if k not in CATALOG_SOURCE_FIELDS:
            return f"Unknown catalog source field '{k}'."
    provider = str(src.get("provider") or "").strip().lower()
    if provider not in CATALOG_PROVIDERS:
        return f"Unknown catalog provider '{provider}'."
    for k in ("id", "url", "title", "version", "synced_at"):
        v = src.get(k)
        if v is not None and not isinstance(v, str):
            return f"catalog.sources.{k} must be a string."
        if isinstance(v, str) and _has_control(v):
            return f"catalog.sources.{k} must not contain control characters."
    ds = src.get("dev_status")
    if ds is not None and str(ds) not in DEV_STATUSES:
        return f"catalog.sources.dev_status must be one of {', '.join(DEV_STATUSES)}."
    url = str(src.get("url") or "").strip()
    if url and not re.match(r"^https?://", url, re.IGNORECASE):
        return "catalog.sources.url must start with http:// or https://."
    extra = src.get("extra")
    if extra is not None and not isinstance(extra, dict):
        return "catalog.sources.extra must be an object."
    return None


def validate_catalog_field(field, value):
    if field not in CATALOG_FIELDS:
        return f"Unknown catalog field '{field}'."
    if field in CATALOG_BOOL_FIELDS:
        if not _is_boolish(value):
            return f"catalog.{field} must be 0 or 1."
    elif field == "dev_status":
        if str(value) not in DEV_STATUSES:
            return f"catalog.dev_status must be one of {', '.join(DEV_STATUSES)}."
    elif field == "user_status":
        if str(value) not in USER_STATUSES:
            return f"catalog.user_status must be one of {', '.join(USER_STATUSES)}."
    elif field == "rating":
        if isinstance(value, bool):
            return "catalog.rating must be an integer between 0 and 5."
        try:
            n = int(value)
        except (TypeError, ValueError):
            return "catalog.rating must be an integer between 0 and 5."
        if str(value).strip() != str(n) and not isinstance(value, int):
            return "catalog.rating must be an integer between 0 and 5."
        if n < 0 or n > 5:
            return "catalog.rating must be between 0 and 5."
    elif field == "tags":
        if not isinstance(value, list):
            return "catalog.tags must be a list of strings."
        for t in value:
            if not isinstance(t, str) or _has_control(t):
                return "catalog.tags entries must be single-line strings."
            if len(t.strip()) > 64:
                return "catalog.tags entries are limited to 64 characters."
    elif field in ("notes", "synopsis"):
        if value is not None and not isinstance(value, str):
            return f"catalog.{field} must be a string."
        if isinstance(value, str) and len(value) > 50000:
            return f"catalog.{field} is too long."
    elif field == "icon_source":
        if str(value or "") not in ICON_SOURCES:
            return "catalog.icon_source must be '', 'local' or 'provider'."
    elif field in CATALOG_STRING_FIELDS:
        if value is not None and not isinstance(value, str):
            return f"catalog.{field} must be a string."
        if isinstance(value, str) and _has_control(value):
            return f"catalog.{field} must not contain control characters."
    elif field == "sources":
        if not isinstance(value, list):
            return "catalog.sources must be a list of objects."
        for src in value:
            reason = validate_catalog_source(src)
            if reason:
                return reason
    return None


def validate_catalog(value):
    if not isinstance(value, dict):
        return "catalog must be an object."
    for k, v in value.items():
        reason = validate_catalog_field(k, v)
        if reason:
            return reason
    return None


def validate_field(field, value):
    """None when *field*/*value* is a known valid pair, else a reason string."""
    if field == "catalog":
        return validate_catalog(value)
    if field not in ALLOWED_FIELDS:
        return f"Unknown game field '{field}'."
    if field == "runner":
        if value not in RUNNERS:
            return f"Unknown runner '{value}' (expected proton, rpgmaker or native)."
    elif field == "variant":
        if str(value) not in VARIANTS:
            return f"Unknown filter variant '{value}'."
    elif field == "fps":
        if not FPS_RE.fullmatch(str(value)):
            return "FPS must be 'off', 'vsync' or a positive number."
    elif field == "fps_method":
        if str(value or "") not in ("", "auto", "dxvk", "late", "early"):
            return "fps_method must be auto, dxvk, late or early."
    elif field == "present_mode":
        if str(value or "") not in ("", "auto", "fifo", "mailbox", "fifo_relaxed", "immediate"):
            return "present_mode must be auto, fifo, mailbox, fifo_relaxed or immediate."
    elif field == "prefix_mode":
        if value not in ("shared", "game"):
            return "prefix_mode must be 'shared' or 'game'."
    elif field == "gl_mode":
        if value not in ("zink", "auto"):
            return "gl_mode must be 'zink' or 'auto'."
    elif field == "renpy_renderer":
        if value not in ("auto", "gl2", "angle2", "angle", "null"):
            return "renpy_renderer must be auto, gl2, angle2, angle or null."
    elif field == "dxvk_af":
        if str(value or "") not in ("", "off", "4", "8", "16"):
            return "dxvk_af must be off, 4, 8 or 16."
    elif field == "upscale_render":
        if value and not RENDER_RE.fullmatch(str(value)):
            return "The render resolution must be WIDTHxHEIGHT, e.g. 960x720."
    elif field in BOOL_FIELDS:
        if not _is_boolish(value):
            return f"{field} must be 0 or 1."
    elif field == "lang":
        if not isinstance(value, str) or (value and not re.fullmatch(r"[A-Za-z0-9_.@+-]+", value)):
            return "lang must be a locale name like ja_JP.UTF-8 or empty."
    elif field == "name":
        if not isinstance(value, str) or not value.strip() or _has_control(value):
            return "Give the game a name."
    elif field == "path":
        if not isinstance(value, str) or "\n" in value or "\r" in value:
            return "Path must be a single-line string."
    elif field == "hud_position":
        if value not in ("top-left", "top-right", "bottom-left", "bottom-right"):
            return "hud_position must be top-left, top-right, bottom-left or bottom-right."
    elif field == "hud_font_size":
        try:
            n = int(str(value))
        except ValueError:
            return "hud_font_size must be a number."
        if n < 8 or n > 48:
            return "hud_font_size must be between 8 and 48."
    elif field == "hud_bg_alpha":
        try:
            a = float(str(value))
        except ValueError:
            return "hud_bg_alpha must be a number between 0 and 1."
        if not math.isfinite(a) or a < 0.0 or a > 1.0:
            return "hud_bg_alpha must be between 0 and 1."
    elif field == "proton":
        if value is not None and not isinstance(value, str):
            return "proton must be a string."
        if isinstance(value, str) and (_has_control(value) or len(value) > 512):
            return "proton must be a single-line build name or path."
    elif field == "launch_env":
        try:
            parse_launch_env(value)
        except ValueError as exc:
            return str(exc)
    elif field == "launch_args":
        try:
            parse_launch_args(value)
        except ValueError as exc:
            return str(exc)
    elif field == "save_path":
        if value is not None and not isinstance(value, str):
            return "save_path must be a string."
        if isinstance(value, str) and _has_control(value):
            return "save_path must be a single-line path."
    elif field in ("gpu", "gamescope_args", "hud_extra"):
        if value is not None and not isinstance(value, str):
            return f"{field} must be a string."
        if isinstance(value, str) and field != "hud_extra" and _has_control(value):
            return f"{field} must not contain control characters."
    return None


def normalize_path(path):
    return os.path.realpath(os.path.abspath(os.path.expanduser(str(path or ""))))


def validate_entry(data, games=None, gid=None):
    """None when valid, else a user-facing reason string."""
    for field, value in data.items():
        if field == "translate":
            # Gracefully ignore legacy translation config in older games.json files.
            continue
        reason = validate_field(field, value)
        if reason:
            return reason
    archived = is_archived(data)
    raw_path = str(data.get("path") or "")
    if _has_control(raw_path):
        return "Path must not contain control characters."
    if not archived:
        if not raw_path.strip() or not os.path.exists(raw_path):
            return "That path does not exist."
    elif raw_path.strip() and not os.path.exists(raw_path):
        # Archived entries may retain their old path or leave it empty.
        pass
    if games is not None and raw_path.strip():
        want = normalize_path(raw_path)
        for other_gid, other in (games or {}).items():
            if other_gid == gid or not isinstance(other, dict):
                continue
            other_path = str(other.get("path") or "").strip()
            if other_path and normalize_path(other_path) == want:
                return "Duplicate path already in library."
    render = data.get("upscale_render")
    if render and not RENDER_RE.fullmatch(str(render)):
        return "The render resolution must be WIDTHxHEIGHT, e.g. 960x720."
    if raw_path.strip() and os.path.exists(raw_path):
        if data.get("runner") == "proton" and os.path.isdir(raw_path):
            return "The proton runner needs a .exe file, not a folder."
        if data.get("runner") == "rpgmaker" and not os.path.isdir(raw_path):
            return (
                "The rpgmaker runner needs the game folder, not a file.\n"
                "Use Detect (or pick the folder containing www/ or js/)."
            )
        if (
            data.get("runner") == "native"
            and os.path.isfile(raw_path)
            and detect.is_windows_pe(raw_path)
        ):
            return (
                "That's a Windows .exe — the native runner only runs Linux binaries.\n"
                "Pick the game's .sh launcher, or use the proton runner."
            )
    return None


def normalize_edit(data, prev):
    data["runner"] = data.get("runner") or prev.get("runner", "proton")
    for keep_key in ("wow64", "wayland", "upscale", "shaders", "renpy_renderer",
                     "gl_mode", "proton", "launch_env", "launch_args", "save_path",
                     "dxvk_af", "fps_method", "present_mode", "catalog"):
        if keep_key not in data and keep_key in prev:
            data[keep_key] = prev[keep_key]
    return data
