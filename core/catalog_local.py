"""Offline local metadata detection for Migaki catalog entries.

Inspects folder names, executables, Ren'Py `game/options.rpy`, RPG Maker
`data/System.json` / `www/data/System.json` / `package.json` / `Game.ini`,
Unity `*_Data/app.info` & bounded asset headers, Godot `project.godot`, PE
version resources, and root sidecar files without network access and with
strict bounded file reads.
"""
from __future__ import annotations

import json
import os
import re

_DLSITE_RE = re.compile(r"(?<![A-Za-z0-9])((?:RJ|VJ|BJ)\d{6,8})(?![A-Za-z0-9])", re.IGNORECASE)
_F95_URL_RE = re.compile(r"f95zone\.to/threads/(?:[^/?#\s\"'<>]*\.)?(\d+)", re.IGNORECASE)
_VNDB_URL_RE = re.compile(r"vndb\.org/(v\d+)\b", re.IGNORECASE)
_VERSION_RE = re.compile(
    r"(?:^|[\s._\-\[\(])(v(?:er\.?)?\s*\d+(?:\.\d+){1,3}[a-z]?|\d+(?:\.\d+){1,3}[a-z]?|final|gold)(?:$|[\s._\-\]\)])",
    re.IGNORECASE,
)
_RENPY_VERSION_RE = re.compile(r'config\.version\s*=\s*(?:"([^"\r\n]{1,64})"|\'([^\'\r\n]{1,64})\')')
_RENPY_NAME_RE = re.compile(r'config\.name\s*=\s*(?:_\(\s*)?(?:"([^"\r\n]{1,128})"|\'([^\'\r\n]{1,128})\')')
_GODOT_NAME_RE = re.compile(r'^\s*config/name\s*=\s*"([^"\r\n]{1,128})"', re.MULTILINE)
_GAME_INI_TITLE_RE = re.compile(r"^\s*Title\s*=\s*([^\r\n]{1,128})", re.MULTILINE | re.IGNORECASE)
_NOISE_TAGS_RE = re.compile(
    r"[\[\(](?:eng(?:lish)?(?:\s*patch[^\]\)]*)?|jp|jpn|raw|uncen(?:sored)?|decen(?:sored)?|"
    r"win(?:dows)?|linux|mac|pc|full|demo|wip|alpha(?:\s*test)?|beta|bug\s*fix|"
    r"rj\d+|vj\d+|bj\d+|v?\d+(?:\.\d+)+[a-z]?|final|mtl|ai\s*tl|"
    r"ren'?py|rpgm[vz]?|patreon\s*preview[^\]\)]*)[\]\)]?",
    re.IGNORECASE,
)
_GENERIC_EXE_STEMS = frozenset({
    "game", "nw", "unityplayer", "start", "launcher", "run", "play",
    "setup", "config", "settings", "uninstall", "unins000", "crashhandler",
    "python", "pythonw", "notification_helper",
})
_GENERIC_COMPANIES = frozenset({
    "defaultcompany", "company", "unity", "unity technologies", "unknown",
    "microsoft", "microsoft corporation", "valve", "nw.js", "nwjs",
    "electron", "python software foundation", "godot", "godot engine",
    "epic games", "enterbrain", "kadokawa", "gotcha gotcha games",
})
_GENERIC_PRODUCTS = frozenset({
    "game", "build", "new unity project", "project", "untitled", "default",
    "unityplayer", "unity", "nw.js", "nwjs", "electron", "ren'py", "renpy",
    "python", "rpg maker", "rpgmv", "rpgmz", "godot", "godot engine",
    "unreal", "unreal engine", "nw", "app", "application", "executable",
    "launcher", "start", "play", "demo", "test", "my game", "sample",
})
_CONNECTOR_WORDS = frozenset({"the", "of", "a", "an", "in", "to", "and", "for", "on", "with"})
_CODE_NOISE_WORDS = frozenset({
    "shader", "material", "texture", "collider", "transform", "renderer",
    "component", "monobehaviour", "serialize", "assembly", "namespace",
    "coroutine", "allocator", "profiler", "lightmap", "navmesh", "prefab",
    "raycast", "animator", "scriptable", "singleton", "filesystem",
    "httpclient", "websocket", "reflection", "marshaling", "bytecode",
    "nullptr", "typedef", "viewport", "framebuffer", "swapchain", "command",
    "descriptor", "pipeline", "mipmap", "anisotropic", "bilinear", "trilinear",
    "subsurface", "tessellation", "instancing", "quaternion", "frustum",
    "skeleton", "ragdoll", "emitter", "physics", "audio", "mixer", "canvas",
    "layout", "widget", "scroll", "cursor", "dialog", "window", "screen",
    "button", "slider", "toggle", "matrix", "vector", "buffer", "stream",
    "memory", "thread", "socket", "packet", "header", "footer", "parser",
    "loader", "logger", "helper", "config", "option", "setting", "default",
    "static", "public", "private", "internal", "abstract", "virtual",
    "override", "template", "operator", "boolean", "integer", "decimal",
    "string", "object", "module", "system", "manager", "service", "factory",
    "builder", "handler", "wrapper", "adapter", "context", "session",
    "request", "response", "storage", "runtime", "library", "package",
    "version", "release", "compile", "execute", "process", "monitor",
    "control", "display", "surface", "channel", "profile", "account",
    "network", "browser", "website", "address", "machine", "desktop",
    "android", "windows", "macos", "linux", "sprite", "atlas", "font",
    "color", "alpha", "scale", "rotate", "position", "parent", "child",
    "active", "enable", "disable", "create", "delete", "update", "render",
    "submit", "cancel", "select", "search", "filter", "sorted", "source",
    "target", "format", "length", "height", "offset", "margin", "border",
    "shadow", "radius", "smooth", "linear", "custom", "global", "shared",
    "common", "cached", "backup", "loaded", "saved", "assets", "scenes",
    "models", "mesh", "meshes", "lights", "camera", "rigging", "vertex",
    "pixels", "frames", "sample", "samples", "method", "fields", "events",
    "states", "status", "locked", "hidden", "normal", "medium", "higher",
    "lowest", "simple", "modern", "single", "double", "triple", "binary",
    "masked", "mapped", "packed", "linked", "loaded", "opened", "closed",
    "script", "scripts", "plugin", "plugins", "module", "modules", "bundle",
    "bundles", "folder", "folders", "parent", "button", "buttons", "slider",
    "sliders", "panel", "panels", "label", "labels", "menus", "header",
    "footer", "center", "middle", "bottom", "player", "camera", "canvas",
    "matrix", "struct", "class", "error", "warning", "debug", "trace",
    "mouse", "pointer", "click", "hover", "press", "input", "output",
    "sound", "music", "track", "level", "scene", "stage", "layer", "depth",
    "blend", "clear", "color", "light", "point", "space", "world", "local",
    "media", "video", "image", "frame", "table", "entry", "index", "count",
    "start", "begin", "reset", "pause", "close", "focus", "check", "valid",
    "empty", "total", "range", "limit", "speed", "timer", "delay", "delta",
    "value", "values", "score", "bound", "bounds", "ratio", "width", "angle",
    "curve", "graph", "shape", "solid", "fluid", "force", "mass", "rigid",
    "joint", "wheel", "motor", "drive", "slope", "plane", "sphere", "prism",
})
_CAMEL_BOUNDARY_1 = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL_BOUNDARY_2 = re.compile(r"([A-Z]+)([A-Z][a-z])")
_TRAILING_RELEASE_RE = re.compile(
    r"(?:[\s._\-]+(?:pc|win(?:dows)?|linux|mac|eng(?:lish)?(?:\s+patch)?|full|demo|raw|mtl|ai\s*tl|"
    r"uncen(?:sored)?|cracked|patch|bug\s*fix|wip|alpha(?:\s+test)?|beta|elite|public|patreon|"
    r"member\s+version|withdlcs|fapfapgames|apprentice\s+cut|thegame|tl\d+|"
    r"chapter\s*\d+|ver(?:sion)?|v|patreon\s*preview(?:\s+[a-z0-9]+)?))+$",
    re.IGNORECASE,
)
_TRAILING_NUM_BUILD_RE = re.compile(r"[\s._\-]+\d{1,5}$")
_INLINE_VER_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:(?:v|ver\.?|r)\s*\d+(?:\.\d+)*[a-z]?|\.\d+(?:\.\d+)*[a-z]?|\d+\.\d+(?:\.\d+)*[a-z]?)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_RENPY_LOG_SKIP_PREFIXES = (
    "Bootstrap", "Early init", "Loader init", "Loading ",
    "Set script", "Running init", "Traceback", "Full traceback", "While running",
)

_MAX_OPTIONS_BYTES = 256 * 1024
_MAX_LOG_BYTES = 1024
_MAX_SYSTEM_BYTES = 2 * 1024 * 1024
_MAX_APP_INFO_BYTES = 4 * 1024
_MAX_PKG_JSON_BYTES = 64 * 1024
_MAX_GAME_INI_BYTES = 32 * 1024
_MAX_GODOT_BYTES = 64 * 1024
_MAX_SIDECAR_BYTES = 32 * 1024
_MAX_PE_BYTES = 4 * 1024 * 1024
_MAX_ACRONYM_TOTAL_BYTES = 3 * 1024 * 1024


def _read_bounded_bytes(file_path: str, limit: int) -> bytes:
    try:
        with open(file_path, "rb") as f:
            return f.read(limit)
    except OSError:
        return b""


def _read_bounded_text(file_path: str, limit: int) -> str:
    raw = _read_bounded_bytes(file_path, limit)
    return raw.decode("utf-8", errors="ignore") if raw else ""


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
    s = re.sub(r"[_]+", " ", s)
    s = re.sub(r"(?<![0-9])\.(?![0-9])", " ", s)
    s = _INLINE_VER_RE.sub(" ", s)
    s = re.sub(r"\s*[-–—]+\s*(?=[-–—\s]|$)", " ", s)
    # Split CamelCase words only for tokens that contain mixed case (keeps ALL-CAPS acronyms intact).
    s = " ".join(_split_camel(tok) if (re.search(r"[a-z]", tok) and re.search(r"[A-Z]", tok)) else tok for tok in s.split())
    # Strip dangling release/edition/platform noise iteratively until stable.
    for _ in range(3):
        prev = s
        s = _TRAILING_RELEASE_RE.sub("", s).strip(" -_[]()")
        s = re.sub(r"\s*\(\s*$", "", s).strip(" -_[]()")
        if s == prev:
            break
    # Strip trailing standalone build number like "BackDoorConnection-7-pc" -> "Back Door Connection"
    if re.search(r"\s", s):
        cand = _TRAILING_NUM_BUILD_RE.sub("", s).strip(" -_[]()")
        if len(cand) >= 4:
            s = cand
    s = re.sub(r"\s*[-–—]\s*$", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" -_[]()")
    return s


def _is_generic_product(text: str) -> bool:
    s = str(text or "").strip().lower()
    if not s or len(s) < 2:
        return True
    if s in _GENERIC_PRODUCTS:
        return True
    if s.startswith(("unity", "nw.js", "nwjs", "electron", "new unity")):
        return True
    return False


def _is_generic_company(text: str) -> bool:
    s = str(text or "").strip().lower()
    if not s or len(s) < 2:
        return True
    if s in _GENERIC_COMPANIES:
        return True
    return s.startswith("defaultcompany") or s.startswith("unity tech")


def _is_short_acronym(text: str) -> bool:
    s = str(text or "").strip()
    return bool(re.fullmatch(r"[A-Za-z]{2,6}", s))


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


def _detect_renpy_log_title(base: str) -> str:
    if not base:
        return ""
    cand = os.path.join(base, "log.txt")
    if not os.path.isfile(cand):
        return ""
    text = _read_bounded_text(cand, _MAX_LOG_BYTES)
    lines = text.splitlines()
    if len(lines) < 5 or not lines[2].strip().startswith("Ren'Py "):
        return ""
    title = lines[4].strip()
    if not title or len(title) > 100:
        return ""
    if any(title.startswith(pfx) for pfx in _RENPY_LOG_SKIP_PREFIXES):
        return ""
    return title


def _rpgmaker_search_roots(base: str) -> list[str]:
    roots: list[str] = []
    seen: set[str] = set()
    if not base:
        return roots
    try:
        from . import detect as _detect
        wr = _detect.find_rpgmaker_web_root(base)
        if wr is not None:
            rp = os.path.realpath(wr[0])
            seen.add(rp)
            roots.append(wr[0])
    except Exception:
        pass
    for cand in (os.path.join(base, "www"), base):
        rp = os.path.realpath(cand)
        if rp not in seen:
            seen.add(rp)
            roots.append(cand)
    return roots


def _detect_rpgmaker(base: str) -> str:
    if not base:
        return ""
    for d in _rpgmaker_search_roots(base):
        cand = os.path.join(d, "data", "System.json")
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


def _detect_rpgmaker_extra(base: str) -> str:
    if not base:
        return ""
    # package.json fallback for MV/MZ
    pkg_cands: list[str] = [os.path.join(base, "package.json")]
    for d in _rpgmaker_search_roots(base):
        pkg_cands.append(os.path.join(d, "package.json"))
    seen_pkgs: set[str] = set()
    for cand in pkg_cands:
        rp = os.path.realpath(cand)
        if rp in seen_pkgs:
            continue
        seen_pkgs.add(rp)
        if os.path.isfile(cand):
            text = _read_bounded_text(cand, _MAX_PKG_JSON_BYTES)
            if text:
                try:
                    data = json.loads(text)
                except ValueError:
                    data = None
                if isinstance(data, dict):
                    win = data.get("window")
                    wtitle = str(win.get("title") or "").strip() if isinstance(win, dict) else ""
                    if wtitle and not _is_generic_product(wtitle):
                        return wtitle
                    pname = str(data.get("name") or "").strip()
                    if pname and not _is_generic_product(pname):
                        return pname
    # Game.ini fallback for XP/VX/VXAce
    for fn in ("Game.ini", "game.ini"):
        cand = os.path.join(base, fn)
        if os.path.isfile(cand):
            raw = _read_bounded_bytes(cand, _MAX_GAME_INI_BYTES)
            if raw:
                for enc in ("utf-8", "cp932", "latin-1"):
                    try:
                        txt = raw.decode(enc)
                        break
                    except UnicodeDecodeError:
                        txt = ""
                m = _GAME_INI_TITLE_RE.search(txt)
                if m:
                    title = m.group(1).strip()
                    if title and not _is_generic_product(title):
                        return title
    return ""


def _unity_data_dirs(base: str) -> list[str]:
    if not base or not os.path.isdir(base):
        return []
    out: list[str] = []
    try:
        for fn in sorted(os.listdir(base)):
            if fn.endswith("_Data"):
                full = os.path.join(base, fn)
                if os.path.isdir(full):
                    out.append(full)
    except OSError:
        pass
    return out


def _detect_unity(base: str) -> tuple[str, str]:
    """Return `(product, company)` from `*_Data/app.info`, filtering generic defaults."""
    for data_dir in _unity_data_dirs(base):
        app_info = os.path.join(data_dir, "app.info")
        if not os.path.isfile(app_info):
            continue
        text = _read_bounded_text(app_info, _MAX_APP_INFO_BYTES)
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if not lines:
            continue
        company = lines[0] if len(lines) >= 1 else ""
        product = lines[1] if len(lines) >= 2 else ""
        if _is_generic_company(company):
            company = ""
        if _is_generic_product(product):
            product = ""
        if product or company:
            return product, company
    return "", ""


def _detect_godot(base: str) -> str:
    if not base:
        return ""
    for rel in ("project.godot", "override.cfg"):
        cand = os.path.join(base, rel)
        if os.path.isfile(cand):
            text = _read_bounded_text(cand, _MAX_GODOT_BYTES)
            m = _GODOT_NAME_RE.search(text)
            if m:
                title = m.group(1).strip()
                if title and not _is_generic_product(title):
                    return title
    return ""


def _extract_utf16_ver_value(blob: bytes, key: str) -> str:
    needle = (key + "\x00").encode("utf-16-le")
    pos = 0
    while True:
        idx = blob.find(needle, pos)
        if idx == -1:
            return ""
        pos = idx + len(needle)
        # In PE VS_VERSIONINFO String entries, value is 4-byte aligned after key + NUL.
        val_start = pos
        if val_start % 2 != 0:
            continue
        # Skip up to 4 bytes of alignment padding NULs.
        pad = 0
        while pad < 6 and val_start + 2 <= len(blob) and blob[val_start:val_start + 2] == b"\x00\x00":
            val_start += 2
            pad += 2
        if val_start >= len(blob):
            continue
        # Read null-terminated UTF-16LE string (bounded to 128 chars).
        chars = []
        cur = val_start
        while cur + 2 <= len(blob) and len(chars) < 128:
            pair = blob[cur:cur + 2]
            if pair == b"\x00\x00":
                break
            chars.append(pair)
            cur += 2
        if not chars:
            continue
        try:
            val = b"".join(chars).decode("utf-16-le", errors="ignore").strip()
        except Exception:
            continue
        # Must contain mostly printable characters.
        if val and len(val) >= 2 and all(32 <= ord(c) < 127 or ord(c) >= 160 for c in val):
            return val
    return ""


def _detect_pe_version_info(exe_path: str) -> tuple[str, str]:
    """Extract `(title, company)` from bounded PE VS_VERSIONINFO strings."""
    if not exe_path or not exe_path.lower().endswith(".exe") or not os.path.isfile(exe_path):
        return "", ""
    blob = _read_bounded_bytes(exe_path, _MAX_PE_BYTES)
    if not blob or not blob.startswith(b"MZ"):
        return "", ""
    # Fast guard: skip executables without UTF-16LE StringFileInfo marker.
    if "StringFileInfo".encode("utf-16-le") not in blob:
        return "", ""
    company = _extract_utf16_ver_value(blob, "CompanyName")
    if _is_generic_company(company):
        company = ""
    product = _extract_utf16_ver_value(blob, "ProductName")
    if _is_generic_product(product):
        product = ""
    if not product:
        desc = _extract_utf16_ver_value(blob, "FileDescription")
        if desc and not _is_generic_product(desc):
            product = desc
    return product, company


def _detect_sidecar_clues(base: str) -> dict:
    out = {"f95_thread_id": "", "dlsite_code": "", "vndb_id": ""}
    if not base or not os.path.isdir(base):
        return out
    candidates: list[str] = []
    try:
        for fn in sorted(os.listdir(base)):
            low = fn.lower()
            full = os.path.join(base, fn)
            if not os.path.isfile(full):
                continue
            if (
                low.endswith(".url")
                or low.startswith("readme")
                or low in ("info.txt", "credits.txt", "links.txt", "source.txt")
            ):
                candidates.append(full)
                if len(candidates) >= 4:
                    break
    except OSError:
        return out

    for fp in candidates:
        text = _read_bounded_text(fp, _MAX_SIDECAR_BYTES)
        if not text:
            continue
        if not out["f95_thread_id"]:
            m = _F95_URL_RE.search(text)
            if m:
                out["f95_thread_id"] = m.group(1)
        if not out["dlsite_code"]:
            m = _DLSITE_RE.search(text)
            if m:
                out["dlsite_code"] = m.group(1).upper()
        if not out["vndb_id"]:
            m = _VNDB_URL_RE.search(text)
            if m:
                out["vndb_id"] = m.group(1).lower()
        if all(out.values()):
            break
    return out


def _build_acronym_regex(acronym: str) -> re.Pattern[str]:
    letters = [re.escape(ch) for ch in acronym.lower()]
    parts = [f"{ch}[a-z]{{1,17}}" for ch in letters]
    # Allow optional single connector stopword between words (e.g. "All Demons Go To Heaven" -> ADGTH).
    sep = r"[-_\s]+(?:(?:the|of|a|an|in|to|and|for|on|with)[-_\s]+)?"
    body = sep.join(parts)
    return re.compile(rf"(?<![A-Za-z])({body})(?![A-Za-z])", re.IGNORECASE)


def _acronym_files_to_scan(base: str) -> list[tuple[str, int]]:
    files: list[tuple[str, int]] = []
    if not base or not os.path.isdir(base):
        return files

    # 1. Small root .txt/.url/.html files
    try:
        for fn in sorted(os.listdir(base)):
            low = fn.lower()
            full = os.path.join(base, fn)
            if not os.path.isfile(full):
                continue
            if low.endswith((".txt", ".url", ".html", ".htm", ".md")) and low not in ("log.txt",):
                files.append((full, 64 * 1024))
                if len(files) >= 4:
                    break
    except OSError:
        pass

    # 2. Unity data headers (data.unity3d, globalgamemanagers, resources.assets)
    for data_dir in _unity_data_dirs(base):
        for name, limit in (
            ("data.unity3d", 2 * 1024 * 1024),
            ("globalgamemanagers", 512 * 1024),
            ("resources.assets", 512 * 1024),
        ):
            fp = os.path.join(data_dir, name)
            if os.path.isfile(fp):
                files.append((fp, limit))

    # 3. Ren'Py script headers
    for rel in (os.path.join("game", "options.rpy"), os.path.join("game", "script.rpy")):
        fp = os.path.join(base, rel)
        if os.path.isfile(fp):
            files.append((fp, 256 * 1024))

    # 4. Godot .pck header
    try:
        for fn in sorted(os.listdir(base)):
            if fn.lower().endswith(".pck"):
                fp = os.path.join(base, fn)
                if os.path.isfile(fp):
                    files.append((fp, 512 * 1024))
                    break
    except OSError:
        pass

    # 5. RPG Maker manifests
    manifest_cands: list[str] = [os.path.join(base, "package.json")]
    for d in _rpgmaker_search_roots(base):
        manifest_cands.append(os.path.join(d, "data", "System.json"))
    seen_mf: set[str] = set()
    for fp in manifest_cands:
        rp = os.path.realpath(fp)
        if rp in seen_mf:
            continue
        seen_mf.add(rp)
        if os.path.isfile(fp):
            files.append((fp, 128 * 1024))

    return files


def _normalize_acronym_candidate(raw: str) -> str:
    s = re.sub(r"[-_]+", " ", raw)
    s = re.sub(r"\s{2,}", " ", s).strip()
    if not s:
        return ""
    if s.islower() or s.isupper():
        words = s.lower().split()
        out_words = []
        for idx, w in enumerate(words):
            if idx > 0 and w in _CONNECTOR_WORDS:
                out_words.append(w)
            else:
                out_words.append(w.capitalize())
        return " ".join(out_words)
    return s


def _detect_acronym_title(base: str, acronym: str, exe_path: str = "") -> str:
    del exe_path
    acr = str(acronym or "").strip()
    if not _is_short_acronym(acr) or len(acr) < 3:
        return ""
    if not base or not os.path.isdir(base):
        return ""

    pat = _build_acronym_regex(acr)
    scores: dict[str, int] = {}
    displays: dict[str, str] = {}
    bytes_read = 0

    for fp, limit in _acronym_files_to_scan(base):
        remaining = _MAX_ACRONYM_TOTAL_BYTES - bytes_read
        if remaining <= 0:
            break
        blob = _read_bounded_bytes(fp, min(limit, remaining))
        if not blob:
            continue
        bytes_read += len(blob)
        text = blob.decode("latin-1")
        is_unity_data = fp.endswith(("data.unity3d", "globalgamemanagers", "resources.assets"))
        for m in pat.finditer(text):
            raw = m.group(1)
            norm_words = [w.lower() for w in re.split(r"[-_\s]+", raw) if w]
            if len(norm_words) < len(acr):
                continue
            # Reject if any non-connector word is common code/engine jargon.
            content_words = [w for w in norm_words if w not in _CONNECTOR_WORDS]
            if len(content_words) != len(acr):
                # Allow if exact first-letter match fails only due to connector ambiguity.
                if "".join(w[0] for w in content_words) != acr.lower():
                    continue
            if any(w in _CODE_NOISE_WORDS for w in content_words):
                continue
            # Reject suspiciously short fragments or repeated words.
            if any(len(w) < 3 for w in content_words):
                continue
            if len(set(content_words)) == 1:
                continue

            key = " ".join(norm_words)
            cand_score = 1
            # Prefer hyphenated asset slugs (e.g. "menu/spooky-milk-life-2") and space-separated title-cased text.
            if "-" in raw:
                cand_score += 4
            elif " " in raw and any(w[:1].isupper() for w in re.split(r"\s+", raw)):
                cand_score += 4
            elif " " in raw:
                cand_score += 2
            elif "_" in raw:
                cand_score += 1
            if is_unity_data and "-" in raw:
                cand_score += 3
            # Check URL/path context right before match (e.g. "menu/spooky-milk-life").
            before = text[max(0, m.start() - 1):m.start()]
            if before in ("/", '"', "'", ">"):
                cand_score += 2

            scores[key] = scores.get(key, 0) + cand_score
            if key not in displays or (raw[:1].isupper() and not displays[key][:1].isupper()):
                displays[key] = _normalize_acronym_candidate(raw)

    if not scores:
        return ""
    best_key, best_score = max(scores.items(), key=lambda kv: (kv[1], len(kv[0])))
    if best_score < 3:
        return ""
    return displays.get(best_key, "")


def _pick_acronym_seed(candidates: list[str]) -> str:
    for raw in candidates:
        s = _clean_title(str(raw or "").strip())
        if _is_short_acronym(s) and len(s) >= 3:
            return s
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

    sidecar = _detect_sidecar_clues(base)
    if not dlsite_code and sidecar["dlsite_code"]:
        dlsite_code = sidecar["dlsite_code"]

    detected_version = ""
    engine_title = ""
    detected_developer = ""
    acronym_title = ""
    unity_product = ""

    rp_title, rp_ver = _detect_renpy(base)
    if rp_title:
        engine_title = rp_title
    if rp_ver:
        detected_version = rp_ver

    if not engine_title:
        rm_title = _detect_rpgmaker(base)
        if rm_title:
            engine_title = rm_title

    if not engine_title:
        rm_extra = _detect_rpgmaker_extra(base)
        if rm_extra:
            engine_title = rm_extra

    if not engine_title:
        log_title = _detect_renpy_log_title(base)
        if log_title:
            engine_title = log_title

    unity_product, unity_company = _detect_unity(base)
    if unity_company and not detected_developer:
        detected_developer = unity_company
    if not engine_title and unity_product and not _is_short_acronym(unity_product):
        engine_title = unity_product

    if not engine_title:
        gd_title = _detect_godot(base)
        if gd_title:
            engine_title = gd_title

    # PE VERSIONINFO fallback (Windows .exe)
    if runner == "proton" and path and path.lower().endswith(".exe"):
        pe_title, pe_company = _detect_pe_version_info(path)
        if pe_company and not detected_developer:
            detected_developer = pe_company
        if not engine_title and pe_title and not _is_short_acronym(pe_title):
            engine_title = pe_title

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
    name_title = _clean_title(name) if name else ""

    # Expand short acronyms (e.g. "SML_0.0.5/SML.exe" -> "Spooky Milk Life") when no full engine title exists.
    if not engine_title or _is_short_acronym(engine_title):
        acr_seed = _pick_acronym_seed([
            unity_product,
            exe_title,
            folder_name,
            name_title,
        ])
        if acr_seed:
            expanded = _detect_acronym_title(base, acr_seed, path)
            if expanded:
                acronym_title = expanded
                engine_title = expanded

    if not engine_title and unity_product:
        engine_title = unity_product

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
        "name_title": name_title,
        "exe_title": exe_title,
        "dlsite_code": dlsite_code,
        "detected_version": detected_version,
        "engine_title": engine_title,
        "acronym_title": acronym_title,
        "detected_developer": detected_developer,
        "f95_thread_id": sidecar["f95_thread_id"],
        "vndb_id": sidecar["vndb_id"],
        "suggested_query": suggested_query,
        "runner": runner or "",
    }
