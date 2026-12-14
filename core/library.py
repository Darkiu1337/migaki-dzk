"""Game library entry validation and normalization."""
from __future__ import annotations

import os
import re

from . import detect


def slugify(name):
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or "game"


def validate_entry(data):
    """None when valid, else a user-facing reason string."""
    if not data.get("path") or not os.path.exists(data["path"]):
        return "That path does not exist."
    render = data.get("upscale_render")
    if render and not re.fullmatch(r"[0-9]+x[0-9]+", str(render)):
        return "The render resolution must be WIDTHxHEIGHT, e.g. 960x720."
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
