"""Game library entry validation, normalization and ID sanitization."""
from __future__ import annotations

import math
import os
import re

from . import detect, paths

RUNNERS = ("proton", "rpgmaker", "native")
BOOL_FIELDS = {
    "hud", "upscale", "shaders", "wayland", "wow64",
    "hud_fps", "hud_frametime", "hud_graph", "hud_gpu", "hud_cpu",
    "hud_ram", "hud_vram", "hud_temp", "hud_power",
}
TRANSLATE_BOOL_FIELDS = {"enabled", "show_browser", "show_hooker"}
TRANSLATE_FIELDS = {
    "enabled", "hook_code", "hook_mode", "thread", "all_hooks",
    "show_browser", "show_hooker", "hook_url", "hook_filter",
}
ALLOWED_FIELDS = {
    "name", "path", "runner", "variant", "gpu", "fps", "hud",
    "prefix_mode", "lang", "upscale", "shaders", "wayland", "wow64",
    "renpy_renderer", "gl_mode", "gamescope_args", "upscale_render",
    "hud_position", "hud_font_size", "hud_bg_alpha", "hud_extra",
    "hud_fps", "hud_frametime", "hud_graph", "hud_gpu", "hud_cpu",
    "hud_ram", "hud_vram", "hud_temp", "hud_power", "translate",
}
VARIANTS = {entry["id"] for entry in paths.VARIANT_CATALOG}
FPS_RE = re.compile(r"(?:off|vsync|[1-9][0-9]{0,3})")
RENDER_RE = re.compile(r"[0-9]+x[0-9]+")
PATHSAFE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def _has_control(value):
    return any(ord(c) < 32 or ord(c) == 127 for c in str(value))


def slugify(name):
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or "game"


def sanitize_id(gameid, default="game"):
    """Return an ID safe to embed in a filename (glossary/log/VBS)."""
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


def normalize_field(field, value):
    """Normalize validated fields to the canonical string form consumers read."""
    if field in BOOL_FIELDS or field in TRANSLATE_BOOL_FIELDS:
        return _boolish_string(value)
    if field == "translate" and isinstance(value, dict):
        return {
            k: (_boolish_string(v) if k in TRANSLATE_BOOL_FIELDS else v)
            for k, v in value.items()
        }
    return value


def validate_field(field, value):
    """None when *field*/*value* is a known valid pair, else a reason string."""
    if field == "translate":
        if not isinstance(value, dict):
            return "translate must be an object."
        for k, v in value.items():
            reason = validate_translate_field(k, v)
            if reason:
                return reason
        return None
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
    elif field == "prefix_mode":
        if value not in ("shared", "game"):
            return "prefix_mode must be 'shared' or 'game'."
    elif field == "gl_mode":
        if value not in ("zink", "auto"):
            return "gl_mode must be 'zink' or 'auto'."
    elif field == "renpy_renderer":
        if value not in ("auto", "gl2", "angle2", "angle", "null"):
            return "renpy_renderer must be auto, gl2, angle2, angle or null."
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
        if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
            return "Path must be a non-empty single-line string."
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
    elif field in ("gpu", "hook_code", "thread", "gamescope_args", "hud_extra"):
        if value is not None and not isinstance(value, str):
            return f"{field} must be a string."
        if isinstance(value, str) and field != "hud_extra" and _has_control(value):
            return f"{field} must not contain control characters."
    return None


def validate_translate_field(field, value):
    if field not in TRANSLATE_FIELDS:
        return f"Unknown translate field '{field}'."
    if field in TRANSLATE_BOOL_FIELDS:
        if not _is_boolish(value):
            return f"translate.{field} must be 0 or 1."
    elif field == "all_hooks":
        if not isinstance(value, list) or any(not isinstance(x, str) for x in value):
            return "translate.all_hooks must be a list of strings."
    elif field in ("thread", "hook_code", "hook_url", "hook_filter"):
        # "*" is the documented sentinel for "follow selection".
        if value is not None and not isinstance(value, str):
            return f"translate.{field} must be a string."
        if isinstance(value, str) and _has_control(value):
            return f"translate.{field} must not contain control characters."
    elif field == "hook_mode":
        if value not in ("unknown", "engine", "manual"):
            return "translate.hook_mode must be unknown, engine or manual."
    return None


def normalize_path(path):
    return os.path.realpath(os.path.abspath(os.path.expanduser(str(path or ""))))


def validate_entry(data, games=None, gid=None):
    """None when valid, else a user-facing reason string."""
    for field, value in data.items():
        reason = validate_field(field, value)
        if reason:
            return reason
    if not data.get("path") or _has_control(data["path"]) or not os.path.exists(data["path"]):
        return "That path does not exist."
    if games is not None:
        want = normalize_path(data["path"])
        for other_gid, other in (games or {}).items():
            if other_gid == gid or not isinstance(other, dict):
                continue
            if normalize_path(other.get("path", "")) == want:
                return "Duplicate path already in library."
    render = data.get("upscale_render")
    if render and not RENDER_RE.fullmatch(str(render)):
        return "The render resolution must be WIDTHxHEIGHT, e.g. 960x720."
    if data.get("runner") == "proton" and os.path.isdir(data["path"]):
        return "The proton runner needs a .exe file, not a folder."
    if data.get("runner") == "rpgmaker" and not os.path.isdir(data["path"]):
        return (
            "The rpgmaker runner needs the game folder, not a file.\n"
            "Use Detect (or pick the folder containing www/ or js/)."
        )
    if (
        data.get("runner") == "native"
        and os.path.isfile(data["path"])
        and detect.is_windows_pe(data["path"])
    ):
        return (
            "That's a Windows .exe — the native runner only runs Linux binaries.\n"
            "Pick the game's .sh launcher, or use the proton runner."
        )
    return None


def normalize_edit(data, prev):
    data["runner"] = data.get("runner") or prev.get("runner", "proton")
    if "wow64" not in data and "wow64" in prev:
        data["wow64"] = prev["wow64"]
    if "wayland" not in data and "wayland" in prev:
        data["wayland"] = prev["wayland"]
    if "upscale" not in data and "upscale" in prev:
        data["upscale"] = prev["upscale"]
    if "shaders" not in data and "shaders" in prev:
        data["shaders"] = prev["shaders"]
    if "renpy_renderer" not in data and "renpy_renderer" in prev:
        data["renpy_renderer"] = prev["renpy_renderer"]
    if "gl_mode" not in data and "gl_mode" in prev:
        data["gl_mode"] = prev["gl_mode"]
    tr_prev = prev.get("translate", {})
    tr = data.setdefault("translate", {})
    tr["hook_mode"] = tr.get("hook_mode") or tr_prev.get("hook_mode", "unknown")
    tr["thread"] = tr.get("thread") if "thread" in tr else tr_prev.get("thread", "")
    tr["hook_code"] = tr.get("hook_code") or tr_prev.get("hook_code", "")
    if not tr.get("all_hooks") and tr_prev.get("all_hooks"):
        tr["all_hooks"] = tr_prev["all_hooks"]
    tr["show_browser"] = tr.get("show_browser") or tr_prev.get("show_browser", "0")
    tr["show_hooker"] = tr.get("show_hooker") or tr_prev.get("show_hooker", "0")
    return data
