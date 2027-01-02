"""Ren'Py tooling for Migaki.

Linux-native port of AniShade's Universal Ren'Py Mod (URM) installer and Live
Textbox Editor plugin.  Everything here is pure Python: there are no Win32
calls and no ``i18n`` lookups.  Network access is limited to the official URM
download endpoints and is only reached when explicitly allowed.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import pickle
import re
import shutil
import struct
import tempfile
import urllib.error
import urllib.request
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import paths, store as _store, tools_common as _tc
from .library import slugify

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MOD_ID = 1000
MOD_PAGE_URL = "https://0x52.dev/mods/Universal-Ren-Py-Mod-1000"
API_BASE = "https://api.0x52.dev"
MOD_INFO_URL = f"{API_BASE}/mods/{MOD_ID}"
MOD_VERSIONS_URL = f"{API_BASE}/mods/{MOD_ID}/versions"
URM_FILENAME = "0x52_URM.rpa"
URM_MIN_BYTES = 16
USER_AGENT = f"Migaki (+{MOD_PAGE_URL})"

TEXTBOX_PLUGIN_NAME = "zz_migaki_textbox"
TEXTBOX_PLUGIN_FILENAME = f"{TEXTBOX_PLUGIN_NAME}.rpy"
TEXTBOX_COMPILED_FILENAME = f"{TEXTBOX_PLUGIN_NAME}.rpyc"
LEGACY_TEXTBOX_PLUGIN_NAME = "zz_anishade_textbox"
LEGACY_TEXTBOX_PLUGIN_FILENAME = f"{LEGACY_TEXTBOX_PLUGIN_NAME}.rpy"
LEGACY_TEXTBOX_COMPILED_FILENAME = f"{LEGACY_TEXTBOX_PLUGIN_NAME}.rpyc"
TEXTBOX_PLUGIN_NAMES = (TEXTBOX_PLUGIN_NAME, LEGACY_TEXTBOX_PLUGIN_NAME)
DEFAULT_HOTKEY_LABEL = "Shift+T / F8"

# Backwards-compatible names used by the original AniShade textbox module.
PLUGIN_NAME = TEXTBOX_PLUGIN_NAME
PLUGIN_FILENAME = TEXTBOX_PLUGIN_FILENAME
COMPILED_FILENAME = TEXTBOX_COMPILED_FILENAME
SUPPORTED_ENGINES = ("renpy",)

Progress = Callable[[int, int], None]
Status = Callable[[str], None]


class RenpyModError(Exception):
    """Raised when URM acquisition, caching or installation fails."""


@dataclass
class UrmRelease:
    version: str
    version_id: int
    url: str
    filename: str = "0x52_URM.zip"
    size: int = 0
    channel: str = "stable"


@dataclass
class CachedUrm:
    version: str
    folder: Path
    rpa_path: Path
    from_cache: bool = True
    meta: dict | None = None


@dataclass
class UrmInstallResult:
    installed: bool = False
    version: str = ""
    rpa_path: str = ""
    rpa_sha256: str = ""
    backup_path: str = ""
    warning: str = ""

    def to_manifest(self) -> dict:
        return {
            "version": self.version,
            "rpa_path": self.rpa_path,
            "rpa_sha256": self.rpa_sha256,
            "backup_path": self.backup_path,
        }


@dataclass
class TextboxInstallResult:
    installed: bool = False
    rpy_path: str = ""
    rpy_sha256: str = ""
    backup_path: str = ""
    warning: str = ""

    def to_manifest(self) -> dict:
        return {
            "rpy_path": self.rpy_path,
            "rpy_sha256": self.rpy_sha256,
            "backup_path": self.backup_path,
        }


@dataclass
class ExistingTextboxSettings:
    detected: bool = False
    categories: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)

    def category_labels(self) -> list[str]:
        return [_CATEGORY_LABELS.get(cat, cat) for cat in self.categories]

    def summary(self) -> str:
        return ", ".join(self.category_labels())


# ---------------------------------------------------------------------------
# Small filesystem helpers
# ---------------------------------------------------------------------------

_sha256_bytes = _tc.sha256_bytes
_sha256_file = _tc.sha256_file
_atomic_write = _tc.atomic_write
_rel = _tc.rel_path
_game_key = _tc.game_key
_backups_root = _tc.backups_root
_backup_file = _tc.backup_file
_state_path = _tc.state_path
_load_state = _tc.load_state
_save_state = _tc.save_state
_mutate_state = _tc.mutate_state


def _state_game(state: dict, slug: str) -> dict:
    namespace = state.get("renpy")
    if not isinstance(namespace, dict):
        namespace = state["renpy"] = {}
    game = namespace.get(slug)
    if not isinstance(game, dict):
        game = namespace[slug] = {}
    return game


def is_supported_engine(engine_key: str) -> bool:
    return engine_key in SUPPORTED_ENGINES


# ---------------------------------------------------------------------------
# URM network / cache helpers
# ---------------------------------------------------------------------------

def _cache_root(cache_dir: str | Path | None = None) -> Path:
    return Path(cache_dir) if cache_dir else Path(paths.URM_CACHE_DIR)


def _download_root(
    download_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
) -> Path:
    if download_dir:
        return Path(download_dir)
    if cache_dir:
        return Path(cache_dir).parent / "downloads"
    return Path(paths.DOWNLOAD_CACHE_DIR)


def _normalize_version(version: str) -> str:
    return (version or "").strip().lstrip("vV")


def _version_key(version: str) -> tuple[int, ...]:
    parts: list[int] = []
    for piece in _normalize_version(version).split("."):
        digits = re.sub(r"\D", "", piece)
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def _request(url: str, timeout: int = 30):
    from .providers import base as _pbase
    _pbase.validate_https_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(request, timeout=timeout)


def _download_url(version_id: int) -> str:
    return f"{API_BASE}/modversions/{version_id}/download"


def _pick_release_from_entries(
    entries: list[dict],
    preferred_version: str | None = None,
) -> UrmRelease | None:
    published = [
        item
        for item in entries
        if isinstance(item, dict)
        and item.get("id") is not None
        and item.get("versionName")
        and item.get("isPublished", True)
    ]
    if not published:
        return None

    if preferred_version:
        wanted = _normalize_version(preferred_version)
        for item in published:
            if _normalize_version(str(item.get("versionName") or "")) == wanted:
                return _entry_to_release(item)

    stables = [
        item for item in published
        if str(item.get("channel") or "stable").lower() == "stable"
    ]
    pool = stables or published
    pool.sort(
        key=lambda item: (
            _version_key(str(item.get("versionName") or "")),
            int(item.get("id") or 0),
        )
    )
    return _entry_to_release(pool[-1])


def _entry_to_release(entry: dict) -> UrmRelease:
    version_id = int(entry["id"])
    version_name = _normalize_version(str(entry.get("versionName") or ""))
    file_info = entry.get("file") if isinstance(entry.get("file"), dict) else {}
    return UrmRelease(
        version=version_name,
        version_id=version_id,
        url=_download_url(version_id),
        filename=str(file_info.get("filename") or "0x52_URM.zip"),
        size=int(file_info.get("size") or 0),
        channel=str(entry.get("channel") or "stable"),
    )


def fetch_latest_release(
    preferred_version: str | None = None,
    timeout: int = 30,
) -> UrmRelease:
    """Resolve the latest stable Universal Ren'Py Mod release from api.0x52.dev."""
    if not preferred_version:
        try:
            with _request(MOD_INFO_URL, timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8", "ignore"))
            latest_stable = data.get("latestStable") if isinstance(data, dict) else None
            if isinstance(latest_stable, list):
                picked = _pick_release_from_entries(latest_stable)
                if picked is not None:
                    return picked
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            pass

    try:
        with _request(MOD_VERSIONS_URL, timeout=timeout) as response:
            entries = json.loads(response.read().decode("utf-8", "ignore"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise RenpyModError(f"Could not reach the URMod server: {exc}") from exc

    if not isinstance(entries, list):
        raise RenpyModError("The URMod server returned an unexpected response.")

    picked = _pick_release_from_entries(entries, preferred_version=preferred_version)
    if picked is None:
        raise RenpyModError("No published Universal Ren'Py Mod release was found.")
    return picked


def extract_rpa(archive_path: str | Path) -> bytes:
    """Extract ``0x52_URM.rpa`` from a downloaded ZIP and verify its RPA header."""
    path = Path(archive_path)
    try:
        with zipfile.ZipFile(path, "r") as archive:
            members = [info for info in archive.infolist() if not info.is_dir()]
            chosen = None
            for info in members:
                if Path(info.filename).name.lower() == URM_FILENAME.lower():
                    chosen = info
                    break
            if chosen is None:
                for info in members:
                    if info.filename.lower().endswith(".rpa"):
                        chosen = info
                        break
            if chosen is None:
                raise RenpyModError(f"{URM_FILENAME} was not found in the downloaded archive.")
            if chosen.file_size > 64 * 1024 * 1024:
                raise RenpyModError(f"{URM_FILENAME} exceeds maximum allowed archive size.")
            data = archive.read(chosen)
    except (zipfile.BadZipFile, OSError, KeyError) as exc:
        raise RenpyModError(f"The downloaded URM archive is invalid: {exc}") from exc

    if len(data) < URM_MIN_BYTES or not data.startswith(b"RPA-"):
        raise RenpyModError(f"{URM_FILENAME} does not look like a valid Ren'Py archive.")
    return data


def download_archive(
    release: UrmRelease,
    progress: Progress | None = None,
    status: Status | None = None,
    download_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
) -> Path:
    target_dir = _download_root(download_dir, cache_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_ver = re.sub(r"[^0-9A-Za-z._-]+", "_", release.version) or str(release.version_id)
    target = target_dir / f"0x52_URM_{safe_ver}.zip"
    if target.is_file() and target.stat().st_size > 0:
        try:
            extract_rpa(target)
            if status:
                status(f"Using cached URM archive {release.version}.")
            return target
        except RenpyModError:
            target.unlink(missing_ok=True)

    temporary = target.with_suffix(target.suffix + ".part")
    if status:
        status(f"Downloading Universal Ren'Py Mod {release.version}...")
    try:
        with _request(release.url, timeout=60) as response, open(temporary, "wb") as handle:
            total = int(response.headers.get("Content-Length") or release.size or 0)
            downloaded = 0
            while True:
                chunk = response.read(128 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                downloaded += len(chunk)
                if progress:
                    progress(downloaded, total)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        temporary.unlink(missing_ok=True)
        raise RenpyModError(f"Could not download Universal Ren'Py Mod: {exc}") from exc

    try:
        extract_rpa(temporary)
    except RenpyModError:
        temporary.unlink(missing_ok=True)
        raise

    temporary.replace(target)
    if status:
        status(f"Downloaded Universal Ren'Py Mod {release.version}.")
    return target


def _meta_path(folder: Path) -> Path:
    return folder / "meta.json"


def _load_meta(folder: Path) -> dict:
    try:
        return json.loads(_meta_path(folder).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def list_cached(cache_dir: str | Path | None = None) -> list[CachedUrm]:
    root = _cache_root(cache_dir)
    releases: list[CachedUrm] = []
    if not root.is_dir():
        return releases
    for folder in root.iterdir():
        if not folder.is_dir() or folder.name.endswith(".tmp"):
            continue
        rpa = folder / URM_FILENAME
        if rpa.is_file():
            releases.append(
                CachedUrm(
                    version=folder.name,
                    folder=folder,
                    rpa_path=rpa,
                    meta=_load_meta(folder),
                )
            )
    releases.sort(key=lambda item: _version_key(item.version), reverse=True)
    return releases


def newest_cached(cache_dir: str | Path | None = None) -> CachedUrm | None:
    cached = list_cached(cache_dir)
    return cached[0] if cached else None


def cache_from_archive(
    archive_path: str | Path,
    release: UrmRelease,
    cache_dir: str | Path | None = None,
) -> CachedUrm:
    payload = extract_rpa(archive_path)
    root = _cache_root(cache_dir)
    root.mkdir(parents=True, exist_ok=True)
    folder = root / release.version
    temporary = folder.with_name(folder.name + ".tmp")
    if temporary.exists():
        shutil.rmtree(temporary, ignore_errors=True)
    temporary.mkdir(parents=True, exist_ok=True)
    try:
        (temporary / URM_FILENAME).write_bytes(payload)
        meta = {
            "version": release.version,
            "version_id": release.version_id,
            "source": release.url or MOD_PAGE_URL,
            "page": MOD_PAGE_URL,
            "sha256": _sha256_bytes(payload),
            "archive_sha256": _sha256_file(archive_path) if Path(archive_path).is_file() else "",
        }
        _meta_path(temporary).write_text(json.dumps(meta, indent=2), encoding="utf-8")
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    temporary.replace(folder)
    return CachedUrm(
        version=release.version,
        folder=folder,
        rpa_path=folder / URM_FILENAME,
        from_cache=False,
        meta=meta,
    )


def ensure_release(
    preferred_version: str | None = None,
    progress: Progress | None = None,
    status: Status | None = None,
    allow_network: bool = True,
    cache_dir: str | Path | None = None,
    download_dir: str | Path | None = None,
) -> CachedUrm:
    """Return a cached URM build, downloading it only when network access is allowed."""
    cached = list_cached(cache_dir)
    if preferred_version:
        wanted = _normalize_version(preferred_version)
        for item in cached:
            if _normalize_version(item.version) == wanted:
                if status:
                    status(f"Using cached Universal Ren'Py Mod {item.version}.")
                return item
    elif cached:
        if status:
            status(f"Using cached Universal Ren'Py Mod {cached[0].version}.")
        return cached[0]

    if not allow_network:
        if cached:
            return cached[0]
        raise RenpyModError(
            "Universal Ren'Py Mod is not cached and network access is disabled."
        )

    if status:
        status("Checking for the latest Universal Ren'Py Mod release...")
    try:
        release = fetch_latest_release(preferred_version=preferred_version)
    except RenpyModError:
        if cached:
            if status:
                status("Offline: falling back to the cached Universal Ren'Py Mod.")
            return cached[0]
        raise

    archive = download_archive(
        release,
        progress=progress,
        status=status,
        download_dir=download_dir,
        cache_dir=cache_dir,
    )
    if status:
        status(f"Extracting {URM_FILENAME}...")
    return cache_from_archive(archive, release, cache_dir=cache_dir)


def prune_cache(keep: int = 1, cache_dir: str | Path | None = None) -> list[str]:
    """Delete old cached URM builds, returning the removed version labels."""
    cached = list_cached(cache_dir)
    removed: list[str] = []
    for item in cached[keep:]:
        shutil.rmtree(item.folder, ignore_errors=True)
        removed.append(item.version)
    return removed


def verified_rpa(cached: CachedUrm) -> Path:
    rpa = cached.rpa_path
    if not rpa.is_file():
        raise RenpyModError(f"{URM_FILENAME} is missing from the cache.")
    meta = cached.meta or {}
    expected = meta.get("sha256")
    if expected and _sha256_file(rpa) != expected:
        raise RenpyModError(f"Cached {URM_FILENAME} is corrupted.")
    return rpa


# ---------------------------------------------------------------------------
# Game directory discovery
# ---------------------------------------------------------------------------

def find_game_dir(path: str | Path) -> Path | None:
    """Locate a Ren'Py ``game/`` directory from a root, launcher or lib path.

    Accepts the game root (containing ``game/``), the ``game/`` directory
    itself, a ``.sh``/``.exe`` launcher, or a path inside ``lib/<platform>/``.
    """
    target = Path(path)
    if target.is_file():
        target = target.parent
    if target.name == "game" and target.is_dir():
        return target

    current = target
    for _depth in range(7):
        if current.is_dir() and (current / "game").is_dir():
            return current / "game"
        parent = current.parent
        if parent == current:
            break
        current = parent
    return None


def is_urm_active(game_path: str | Path) -> bool:
    """True when ``0x52_URM.rpa`` is present in the game's ``game/`` folder."""
    renpy_game = find_game_dir(game_path)
    if renpy_game is None:
        return False
    return (renpy_game / URM_FILENAME).is_file()


# ---------------------------------------------------------------------------
# URM install / uninstall / inspect
# ---------------------------------------------------------------------------

def _default_write(path: Path, data: bytes) -> None:
    _atomic_write(path, data)


def install_urm(
    game_dir: str | Path,
    rpa_source: str | Path,
    version: str = "",
    write_fn=None,
    backup_fn=None,
    existing_meta: dict | None = None,
) -> UrmInstallResult:
    """Copy ``0x52_URM.rpa`` into the Ren'Py game's ``game/`` directory."""
    root = Path(game_dir)
    renpy_game = find_game_dir(root)
    if renpy_game is None:
        return UrmInstallResult(
            installed=False,
            warning="This folder does not look like a Ren'Py game (game/ not found).",
        )

    writer = write_fn or _default_write
    target = renpy_game / URM_FILENAME
    payload = Path(rpa_source).read_bytes()
    payload_sha = _sha256_bytes(payload)

    backup_path = str((existing_meta or {}).get("backup_path") or "")
    expected_prev = str((existing_meta or {}).get("rpa_sha256") or "")
    if target.is_file():
        current_sha = _sha256_file(target)
        if current_sha != payload_sha and current_sha != expected_prev and backup_fn:
            saved = backup_fn(target, URM_FILENAME)
            if saved:
                backup_path = saved

    writer(target, payload)
    return UrmInstallResult(
        installed=True,
        version=version,
        rpa_path=_rel(target, root),
        rpa_sha256=payload_sha,
        backup_path=backup_path,
    )


def uninstall_urm(
    game_dir: str | Path,
    meta: dict | None,
    backup_fn=None,
    log: Status | None = None,
) -> list[str]:
    """Remove ``0x52_URM.rpa`` from the Ren'Py game's ``game/`` directory."""
    root = Path(game_dir)
    removed: list[str] = []
    meta = meta or {}
    rel_path = str(meta.get("rpa_path") or "")
    target = (root / rel_path) if rel_path else None
    if target is None or not target.is_file():
        renpy_game = find_game_dir(root)
        if renpy_game is not None:
            candidate = renpy_game / URM_FILENAME
            if candidate.is_file():
                target = candidate
                rel_path = _rel(candidate, root)
    if target is None or not target.is_file():
        return removed

    expected = str(meta.get("rpa_sha256") or "")
    if expected and _sha256_file(target) != expected and backup_fn:
        saved = backup_fn(target, URM_FILENAME)
        if saved and log:
            log(f"Modified {URM_FILENAME} was backed up to {saved}.")

    try:
        target.unlink()
        removed.append(rel_path or URM_FILENAME)
    except OSError as exc:
        if log:
            log(f"Could not remove {URM_FILENAME}: {exc}")
    return removed


def inspect_urm(game_dir: str | Path, meta: dict | None) -> tuple[bool, list[str]]:
    """Verify that the installed Universal Ren'Py Mod archive is present."""
    if not meta:
        return True, []
    root = Path(game_dir)
    rel_path = str(meta.get("rpa_path") or "")
    target = (root / rel_path) if rel_path else None
    if target is None:
        renpy_game = find_game_dir(root)
        target = (renpy_game / URM_FILENAME) if renpy_game is not None else None
    if target is None or not target.is_file():
        return False, [f"{URM_FILENAME} is missing."]
    return True, []


# ---------------------------------------------------------------------------
# Static pre-install detection of existing textbox/font settings
# ---------------------------------------------------------------------------

_MAX_SCAN_FILES = 60
_MAX_FILE_BYTES = 1_500_000
_MAX_DECOMPRESSED_BYTES = 4_000_000

_CATEGORY_ORDER = (
    "box_opacity",
    "font",
    "font_size",
    "text_outline",
    "text_color",
)

_CATEGORY_LABELS = {
    "box_opacity": "textbox opacity",
    "font": "font family",
    "font_size": "font size",
    "text_outline": "text outline/shadow",
    "text_color": "text color",
}

_PRIORITY_NAME_RE = re.compile(
    r"(?:^|/)(?:screens|preferences|prefs|settings|options|config|accessibility|textbox|dialogue|dialog|font|ui|gui)[^/]*\.rpyc?$",
    re.I,
)

_EXTERNAL_MOD_FILE_RE = re.compile(
    r"(?:textbox|dialog(?:ue)?box|font).*(?:mod|edit|custom|config|changer|patch|plugin)",
    re.I,
)

_PERSISTENT_VAR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "box_opacity",
        re.compile(
            r"""(?:persistent\s*\.\s*|(?:FieldValue|SetField|ToggleField|BarValue)\s*\(\s*persistent\s*,\s*['"])"""
            r"""(textbox_opacity|textbox_alpha|text_box_opacity|text_box_alpha|dialogue_opacity|dialog_opacity|"""
            r"""dialogue_alpha|dialog_alpha|window_opacity|window_alpha|box_opacity|box_alpha|"""
            r"""say_window_opacity|say_window_alpha|textbox_transparency|dialogue_transparency|"""
            r"""ui_opacity|textbox_bg_alpha|textbox_bg_opacity)\b""",
            re.I,
        ),
    ),
    (
        "font",
        re.compile(
            r"""(?:persistent\s*\.\s*|(?:FieldValue|SetField|ToggleField)\s*\(\s*persistent\s*,\s*['"])"""
            r"""(dialogue_font|dialog_font|text_font|custom_font|font_name|font_family|"""
            r"""font_choice|say_font|textbox_font|dyslexic_font|open_dyslexic|font_override)\b""",
            re.I,
        ),
    ),
    (
        "font_size",
        re.compile(
            r"""(?:persistent\s*\.\s*|(?:FieldValue|SetField|ToggleField)\s*\(\s*persistent\s*,\s*['"])"""
            r"""(font_size|text_size|dialogue_size|dialog_size|dialogue_text_size|"""
            r"""text_scale|font_scale|dialogue_line_spacing|text_line_spacing)\b""",
            re.I,
        ),
    ),
    (
        "text_outline",
        re.compile(
            r"""(?:persistent\s*\.\s*|(?:FieldValue|SetField|ToggleField)\s*\(\s*persistent\s*,\s*['"])"""
            r"""(text_outline|font_outline|dialogue_outline|text_shadow|font_shadow|"""
            r"""dialogue_shadow|outline_size|outline_thickness|outline_enabled|shadow_enabled)\b""",
            re.I,
        ),
    ),
    (
        "text_color",
        re.compile(
            r"""(?:persistent\s*\.\s*|(?:FieldValue|SetField|ToggleField)\s*\(\s*persistent\s*,\s*['"])"""
            r"""(text_color|dialogue_color|dialog_color|textbox_color|textbox_tint|"""
            r"""textbox_theme|textbox_style|window_color|window_tint)\b""",
            re.I,
        ),
    ),
)

_PREFERENCE_CALL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("font", re.compile(r"""Preference\s*\(\s*['"]font\s+transform['"]""", re.I)),
    ("font_size", re.compile(r"""Preference\s*\(\s*['"]font\s+(?:size|line\s+spacing)['"]""", re.I)),
)

_UI_LABEL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "box_opacity",
        re.compile(
            r"""['"](?:Textbox|Text\s+Box|Dialogue|Dialog|Window|Box)\s+(?:Opacity|Alpha|Transparency)['"]""",
            re.I,
        ),
    ),
    (
        "font",
        re.compile(
            r"""['"](?:Dialogue|Dialog|Text|Custom)\s+Font|Font\s+(?:Family|Choice|Override)['"]""",
            re.I,
        ),
    ),
    (
        "font_size",
        re.compile(
            r"""['"](?:Font|Text|Dialogue|Dialog)\s+(?:Size|Scale)['"]""",
            re.I,
        ),
    ),
    (
        "text_outline",
        re.compile(
            r"""['"](?:Text|Font|Dialogue)\s+(?:Outline|Shadow)|Drop\s+Shadow['"]""",
            re.I,
        ),
    ),
    (
        "text_color",
        re.compile(
            r"""['"](?:Text|Dialogue|Textbox|Text\s+Box)\s+(?:Color|Colour|Tint|Theme)['"]""",
            re.I,
        ),
    ),
)

_RPYC_TOKEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "box_opacity",
        re.compile(
            r"""\b(textbox_opacity|textbox_alpha|text_box_opacity|text_box_alpha|dialogue_opacity|"""
            r"""dialog_opacity|window_opacity|window_alpha|box_opacity|box_alpha|"""
            r"""say_window_opacity|say_window_alpha|textbox_transparency|ui_opacity|"""
            r"""Textbox Opacity|Text Box Opacity|Dialogue Opacity|Window Opacity|Box Opacity)\b""",
            re.I,
        ),
    ),
    (
        "font",
        re.compile(
            r"""\b(font transform|dialogue_font|dialog_font|text_font|custom_font|font_family|"""
            r"""textbox_font|dyslexic_font|Dialogue Font|Text Font|Custom Font|Font Family)\b""",
            re.I,
        ),
    ),
    (
        "font_size",
        re.compile(
            r"""\b(font size|font line spacing|font_size|text_size|dialogue_size|"""
            r"""dialogue_text_size|text_scale|font_scale|Font Size|Text Size|Dialogue Size)\b""",
            re.I,
        ),
    ),
    (
        "text_outline",
        re.compile(
            r"""\b(text_outline|font_outline|dialogue_outline|text_shadow|font_shadow|"""
            r"""outline_size|outline_thickness|Text Outline|Font Outline|Text Shadow|Font Shadow)\b""",
            re.I,
        ),
    ),
    (
        "text_color",
        re.compile(
            r"""\b(text_color|dialogue_color|textbox_color|textbox_tint|textbox_theme|"""
            r"""textbox_style|Text Color|Dialogue Color|Textbox Color|Textbox Theme)\b""",
            re.I,
        ),
    ),
)


def _safe_latin1_encode(text: str, encoding: str = "latin1") -> bytes:
    if not isinstance(text, str) or encoding.lower().replace("-", "") not in ("latin1", "iso88591"):
        raise pickle.UnpicklingError("Unsupported codec in RPA index")
    return text.encode("latin1")


class _SafeDataUnpickler(pickle.Unpickler):
    """Strictly data-only unpickler for reading RPA archive indexes safely."""

    def find_class(self, module: str, name: str):
        if (module, name) == ("_codecs", "encode"):
            return _safe_latin1_encode
        if name == "bytes" and module in ("__builtin__", "builtins"):
            return bytes
        raise pickle.UnpicklingError(f"Blocked global {module}.{name}")


def _safe_unpickle_rpa_index(raw: bytes) -> dict:
    try:
        data = _SafeDataUnpickler(io.BytesIO(raw), encoding="latin1").load()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


_COMMENT_LINE_RE = re.compile(r"(?m)^[ \t]*#[^\n]*")
_UI_ANCHORS: dict[str, tuple[str, ...]] = {
    "box_opacity": ("opacity", "alpha", "transparency"),
    "font": ("font",),
    "font_size": ("font size", "text size", "dialogue size", "dialog size",
                  "font scale", "text scale", "dialogue scale", "dialog scale"),
    "text_outline": ("outline", "shadow"),
    "text_color": ("text color", "dialogue color", "textbox color", "text box color",
                   "text colour", "dialogue colour", "textbox colour", "text box colour",
                   "text tint", "dialogue tint", "textbox tint", "text box tint",
                   "text theme", "dialogue theme", "textbox theme", "text box theme"),
}


def _strip_rpy_comments(text: str) -> str:
    return _COMMENT_LINE_RE.sub("", text)


def _is_comment_line(text: str, pos: int) -> bool:
    line_start = text.rfind("\n", 0, pos) + 1
    i = line_start
    while i < pos and text[i] in (" ", "\t"):
        i += 1
    return i < pos and text[i] == "#"


def _search_uncommented(pattern: re.Pattern[str], text: str, low: str, anchors: tuple[str, ...],
                        before: int = 36, after: int = 96) -> re.Match[str] | None:
    """Search ``pattern`` only in small windows around literal ``anchors``, skipping `#` comment lines."""
    n = len(text)
    for kw in anchors:
        pos = 0
        klen = len(kw)
        while True:
            idx = low.find(kw, pos)
            if idx == -1:
                break
            start = idx - before if idx > before else 0
            end = idx + klen + after
            if end > n:
                end = n
            m = pattern.search(text, start, end)
            if m and not _is_comment_line(text, m.start()):
                return m
            pos = idx + klen
    return None


def _decompress_rpyc_blob(raw: bytes) -> str:
    """Safely extract decompressed ASCII/UTF-8 tokens from a Ren'Py ``.rpyc`` file."""
    chunks: list[bytes] = []
    if raw.startswith(b"RENPY RPC2"):
        pos = 10
        limit = len(raw)
        while pos + 12 <= limit:
            slot, start, length = struct.unpack_from("<III", raw, pos)
            pos += 12
            if slot == 0:
                break
            if length <= 0 or start < 0 or start + length > limit:
                continue
            if slot in (1, 2):
                try:
                    dobj = zlib.decompressobj()
                    out = dobj.decompress(raw[start : start + length], _MAX_DECOMPRESSED_BYTES)
                    if out:
                        chunks.append(out)
                except zlib.error:
                    continue
    else:
        try:
            dobj = zlib.decompressobj()
            out = dobj.decompress(raw, _MAX_DECOMPRESSED_BYTES)
            if out:
                chunks.append(out)
        except zlib.error:
            return ""
    if not chunks:
        return ""
    combined = b"\n".join(chunks)
    return re.sub(rb"[^\x20-\x7e]+", b" ", combined).decode("ascii", errors="ignore")


def _scan_rpy_text(
    text: str,
    source_label: str,
    categories: set[str],
    evidence: list[str],
) -> None:
    if not text or len(categories) >= len(_CATEGORY_ORDER):
        return
    low = text.lower()

    if "persistent" in low:
        for cat, pattern in _PERSISTENT_VAR_PATTERNS:
            if cat in categories:
                continue
            match = _search_uncommented(pattern, text, low, ("persistent",), before=36, after=128)
            if match:
                categories.add(cat)
                snippet = match.group(1) if match.lastindex else match.group(0)
                entry = f"{source_label}: {snippet.strip()}"
                if entry not in evidence and len(evidence) < 8:
                    evidence.append(entry)

    if "preference" in low and len(categories) < len(_CATEGORY_ORDER):
        for cat, pattern in _PREFERENCE_CALL_PATTERNS:
            if cat in categories:
                continue
            match = _search_uncommented(pattern, text, low, ("preference",), before=8, after=96)
            if match:
                categories.add(cat)
                snippet = match.group(1) if match.lastindex else match.group(0)
                entry = f"{source_label}: {snippet.strip()}"
                if entry not in evidence and len(evidence) < 8:
                    evidence.append(entry)

    if ("'" in text or '"' in text) and len(categories) < len(_CATEGORY_ORDER):
        for cat, pattern in _UI_LABEL_PATTERNS:
            if cat in categories:
                continue
            anchors = _UI_ANCHORS.get(cat, ())
            match = _search_uncommented(pattern, text, low, anchors, before=28, after=36)
            if match:
                categories.add(cat)
                snippet = match.group(1) if match.lastindex else match.group(0)
                entry = f"{source_label}: {snippet.strip()}"
                if entry not in evidence and len(evidence) < 8:
                    evidence.append(entry)


def _scan_rpyc_text(
    text: str,
    source_label: str,
    categories: set[str],
    evidence: list[str],
) -> None:
    if not text:
        return
    has_settings_context = (
        "persistent" in text
        or "Preference" in text
        or "FieldValue" in text
        or "SetField" in text
        or "BarValue" in text
    )
    if not has_settings_context:
        return
    for cat, pattern in _RPYC_TOKEN_PATTERNS:
        if cat in categories:
            continue
        match = pattern.search(text)
        if match:
            token = match.group(1)
            if token.lower() in ("font size", "font transform", "font line spacing"):
                if "Preference" not in text:
                    continue
            categories.add(cat)
            entry = f"{source_label}: {token.strip()}"
            if entry not in evidence and len(evidence) < 8:
                evidence.append(entry)


def _scan_rpa_archive(
    rpa_path: Path,
    categories: set[str],
    evidence: list[str],
) -> None:
    """Safely inspect preference/screen scripts inside a Ren'Py RPA-2.0 / RPA-3.0 archive."""
    try:
        with open(rpa_path, "rb") as handle:
            header_line = handle.readline(128)
            if not header_line.startswith((b"RPA-3.0 ", b"RPA-2.0 ")):
                return
            parts = header_line.strip().split()
            if len(parts) < 2:
                return
            is_v3 = parts[0] == b"RPA-3.0"
            offset = int(parts[1], 16)
            key = int(parts[2], 16) if (is_v3 and len(parts) >= 3) else 0
            handle.seek(offset)
            compressed_index = handle.read(8 * 1024 * 1024)
            if not compressed_index:
                return
            dobj = zlib.decompressobj()
            raw_index = dobj.decompress(compressed_index, 16 * 1024 * 1024)
            index = _safe_unpickle_rpa_index(raw_index)
            if not index:
                return

            checked = 0
            for raw_name, entries in index.items():
                if checked >= 12 or len(categories) >= len(_CATEGORY_ORDER):
                    break
                name = raw_name.decode("utf-8", "ignore") if isinstance(raw_name, bytes) else str(raw_name)
                norm = name.replace("\\", "/")
                norm_low = norm.lower()
                if not norm_low.endswith((".rpy", ".rpyc")):
                    continue
                if any(norm_low.startswith(plugin) for plugin in TEXTBOX_PLUGIN_NAMES):
                    continue
                if not _PRIORITY_NAME_RE.search(norm):
                    continue
                if not isinstance(entries, (list, tuple)) or not entries:
                    continue
                first = entries[0]
                if not isinstance(first, (list, tuple)) or len(first) < 2:
                    continue
                entry_offset = int(first[0]) ^ key
                entry_len = int(first[1]) ^ key
                prefix = first[2] if len(first) >= 3 and isinstance(first[2], bytes) else b""
                if entry_len <= 0 or entry_len > _MAX_FILE_BYTES:
                    continue
                handle.seek(entry_offset)
                blob = prefix + handle.read(entry_len)
                checked += 1
                label = f"{rpa_path.name}/{norm}"
                if norm.lower().endswith(".rpy"):
                    _scan_rpy_text(blob.decode("utf-8", "ignore"), label, categories, evidence)
                elif norm.lower().endswith(".rpyc"):
                    _scan_rpyc_text(_decompress_rpyc_blob(blob), label, categories, evidence)
    except (OSError, ValueError, zlib.error):
        return


def detect_existing_textbox_settings(game_path: str | Path) -> ExistingTextboxSettings:
    """Scan a Ren'Py game's ``game/`` folder for built-in textbox/font settings."""
    renpy_game = find_game_dir(game_path)
    if renpy_game is None or not renpy_game.is_dir():
        return ExistingTextboxSettings()

    categories: set[str] = set()
    evidence: list[str] = []

    ignored_names = {
        TEXTBOX_PLUGIN_FILENAME.lower(),
        TEXTBOX_COMPILED_FILENAME.lower(),
        LEGACY_TEXTBOX_PLUGIN_FILENAME.lower(),
        LEGACY_TEXTBOX_COMPILED_FILENAME.lower(),
        URM_FILENAME.lower(),
    }

    rpy_candidates: list[Path] = []
    rpyc_candidates: list[Path] = []
    rpa_files: list[Path] = []

    def _collect(folder: Path, depth: int = 0) -> None:
        if depth > 2:
            return
        try:
            entries = sorted(folder.iterdir(), key=lambda entry: entry.name.lower())
        except OSError:
            return
        for entry in entries:
            low = entry.name.lower()
            if entry.is_dir():
                if low in ("cache", "saves", "images", "audio", "music", "sfx", "video", "fonts", "tl"):
                    continue
                _collect(entry, depth + 1)
                continue
            if low in ignored_names:
                continue
            if low.endswith(".rpy"):
                rpy_candidates.append(entry)
                if _EXTERNAL_MOD_FILE_RE.search(low):
                    categories.add("box_opacity")
                    rel = entry.relative_to(renpy_game).as_posix()
                    if len(evidence) < 8:
                        evidence.append(f"{rel} (mod script)")
            elif low.endswith(".rpyc"):
                rpyc_candidates.append(entry)
            elif low.endswith(".rpa") and depth == 0:
                rpa_files.append(entry)
                if _EXTERNAL_MOD_FILE_RE.search(low):
                    categories.add("box_opacity")
                    if len(evidence) < 8:
                        evidence.append(f"{entry.name} (mod archive)")

    _collect(renpy_game)

    def _sort_key(path: Path) -> tuple[int, str]:
        rel = path.relative_to(renpy_game).as_posix()
        priority = 0 if _PRIORITY_NAME_RE.search(rel) else 1
        return (priority, rel.lower())

    rpy_candidates.sort(key=_sort_key)
    rpyc_candidates.sort(key=_sort_key)

    scanned_stems: set[str] = set()
    scanned_count = 0

    for rpy_file in rpy_candidates:
        if scanned_count >= _MAX_SCAN_FILES or len(categories) >= len(_CATEGORY_ORDER):
            break
        rel = rpy_file.relative_to(renpy_game).as_posix()
        if not _PRIORITY_NAME_RE.search(rel) and "/" in rel:
            continue
        try:
            if rpy_file.stat().st_size > _MAX_FILE_BYTES:
                continue
            text = rpy_file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        scanned_stems.add(rel[:-4].lower())
        scanned_count += 1
        _scan_rpy_text(text, rel, categories, evidence)

    for rpyc_file in rpyc_candidates:
        if scanned_count >= _MAX_SCAN_FILES or len(categories) >= len(_CATEGORY_ORDER):
            break
        rel = rpyc_file.relative_to(renpy_game).as_posix()
        if rel[:-5].lower() in scanned_stems:
            continue
        if not _PRIORITY_NAME_RE.search(rel):
            continue
        try:
            if rpyc_file.stat().st_size > _MAX_FILE_BYTES:
                continue
            raw = rpyc_file.read_bytes()
        except OSError:
            continue
        scanned_count += 1
        _scan_rpyc_text(_decompress_rpyc_blob(raw), rel, categories, evidence)

    has_unpacked_screens = any(
        stem.endswith("screens") for stem in scanned_stems
    ) or any(path.name.lower() == "screens.rpyc" for path in rpyc_candidates)
    if not has_unpacked_screens and rpa_files:
        _media_prefixes = ("images", "image", "audio", "music", "sfx", "video", "videos", "movies", "fonts", "font")
        rpa_files.sort(key=lambda p: (
            1 if p.name.lower().startswith(_media_prefixes) else 0,
            0 if "script" in p.name.lower() or "archive" in p.name.lower() else 1,
            p.name.lower(),
        ))
        for rpa_file in rpa_files[:6]:
            if len(categories) >= len(_CATEGORY_ORDER):
                break
            _scan_rpa_archive(rpa_file, categories, evidence)

    ordered = [cat for cat in _CATEGORY_ORDER if cat in categories]
    return ExistingTextboxSettings(
        detected=bool(ordered),
        categories=ordered,
        evidence=evidence,
    )


# ---------------------------------------------------------------------------
# Textbox plugin install / uninstall / inspect
# ---------------------------------------------------------------------------

def is_textbox_active(game_path: str | Path) -> bool:
    """True when a Migaki or AniShade textbox editor script/bytecode is installed."""
    renpy_game = find_game_dir(game_path)
    if renpy_game is None:
        return False
    for name in (
        TEXTBOX_PLUGIN_FILENAME,
        TEXTBOX_COMPILED_FILENAME,
        LEGACY_TEXTBOX_PLUGIN_FILENAME,
        LEGACY_TEXTBOX_COMPILED_FILENAME,
    ):
        if (renpy_game / name).is_file():
            return True
    return False


def _remove_plugin_artifacts(
    folder: Path,
    base: Path,
    backups: Path,
    slug: str,
    backup_fn,
) -> list[str]:
    removed: list[str] = []
    names = (
        TEXTBOX_PLUGIN_FILENAME,
        TEXTBOX_COMPILED_FILENAME,
        f"{TEXTBOX_PLUGIN_NAME}.rpyb",
        LEGACY_TEXTBOX_PLUGIN_FILENAME,
        LEGACY_TEXTBOX_COMPILED_FILENAME,
        f"{LEGACY_TEXTBOX_PLUGIN_NAME}.rpyb",
    )
    for name in names:
        candidate = folder / name
        if not candidate.is_file():
            continue
        if name.endswith(".rpy") and backup_fn:
            try:
                backup_fn(candidate, name)
            except OSError:
                pass
        try:
            candidate.unlink()
            removed.append(_rel(candidate, base))
        except OSError:
            pass
    return removed


def install_textbox_plugin(
    game_dir: str | Path,
    write_fn=None,
    backup_fn=None,
    existing_meta: dict | None = None,
) -> TextboxInstallResult:
    """Write ``zz_migaki_textbox.rpy`` into the Ren'Py game's ``game/`` directory."""
    root = Path(game_dir)
    renpy_game = find_game_dir(root)
    if renpy_game is None:
        return TextboxInstallResult(
            installed=False,
            warning="This folder does not look like a Ren'Py game (game/ not found).",
        )

    writer = write_fn or _default_write
    target = renpy_game / TEXTBOX_PLUGIN_FILENAME
    payload = TEXTBOX_PLUGIN_SOURCE.encode("utf-8")
    payload_sha = _sha256_bytes(payload)

    backup_path = str((existing_meta or {}).get("backup_path") or "")
    expected_prev = str((existing_meta or {}).get("rpy_sha256") or "")
    if target.is_file():
        current_sha = _sha256_file(target)
        if current_sha != payload_sha and current_sha != expected_prev and backup_fn:
            saved = backup_fn(target, TEXTBOX_PLUGIN_FILENAME)
            if saved:
                backup_path = saved

    writer(target, payload)

    # Remove a previously installed AniShade editor (script + compiled artifacts).
    for name in (
        LEGACY_TEXTBOX_PLUGIN_FILENAME,
        LEGACY_TEXTBOX_COMPILED_FILENAME,
        f"{LEGACY_TEXTBOX_PLUGIN_NAME}.rpyb",
    ):
        candidate = renpy_game / name
        if candidate.is_file():
            if name.endswith(".rpy") and backup_fn:
                try:
                    backup_fn(candidate, name)
                except OSError:
                    pass
            try:
                candidate.unlink()
            except OSError:
                pass

    stale_rpyc = renpy_game / TEXTBOX_COMPILED_FILENAME
    if stale_rpyc.is_file():
        try:
            stale_rpyc.unlink()
        except OSError:
            pass

    return TextboxInstallResult(
        installed=True,
        rpy_path=_rel(target, root),
        rpy_sha256=payload_sha,
        backup_path=backup_path,
    )


def uninstall_textbox_plugin(
    game_dir: str | Path,
    meta: dict | None,
    backup_fn=None,
    log: Status | None = None,
) -> list[str]:
    """Remove Migaki and AniShade textbox editor scripts and their compiled artifacts."""
    root = Path(game_dir)
    meta = meta or {}
    renpy_game = find_game_dir(root)
    if renpy_game is None:
        return []

    rel_path = str(meta.get("rpy_path") or "")
    target = (root / rel_path) if rel_path else None
    if target is not None and target.is_file():
        expected = str(meta.get("rpy_sha256") or "")
        if expected and _sha256_file(target) != expected and backup_fn:
            saved = backup_fn(target, target.name)
            if saved and log:
                log(f"Modified {target.name} was backed up to {saved}.")
        try:
            target.unlink()
        except OSError as exc:
            if log:
                log(f"Could not remove {target.name}: {exc}")

    backups = _backups_root(None)
    slug = _game_key(renpy_game)
    return _remove_plugin_artifacts(renpy_game, root, backups, slug, backup_fn)


def inspect_textbox_plugin(game_dir: str | Path, meta: dict | None) -> tuple[bool, list[str]]:
    """Verify that a textbox editor script is still present in ``game/``."""
    if not meta:
        return True, []
    root = Path(game_dir)
    rel_path = str(meta.get("rpy_path") or "")
    target = (root / rel_path) if rel_path else None
    if target is None:
        renpy_game = find_game_dir(root)
        target = (renpy_game / TEXTBOX_PLUGIN_FILENAME) if renpy_game is not None else None
    if target is None or not target.is_file():
        return False, [f"{TEXTBOX_PLUGIN_FILENAME} is missing."]
    return True, []


# ---------------------------------------------------------------------------
# High-level API
# ---------------------------------------------------------------------------

def _make_backup_fn(backup_dir: str | Path | None, slug: str):
    backups = _backups_root(backup_dir)

    def _backup(target, name):
        return _backup_file(target, backups, slug, name)

    return _backup


def status(
    game_path: str | Path,
    game_id: str = "",
    state_path: str | Path | None = None,
    cache_dir: str | Path | None = None,
) -> dict:
    """Return a JSON-serialisable snapshot of Ren'Py tool state for a game."""
    renpy_game = find_game_dir(game_path)
    cached = newest_cached(cache_dir)
    cached_version = cached.version if cached else ""

    if renpy_game is None:
        return {
            "supported": False,
            "game_dir": "",
            "urm": {"active": False, "cached_version": cached_version},
            "textbox": {
                "active": False,
                "existing_settings": {
                    "detected": False,
                    "categories": [],
                    "evidence": [],
                },
            },
        }

    settings = detect_existing_textbox_settings(renpy_game)
    return {
        "supported": True,
        "game_dir": str(renpy_game),
        "urm": {
            "active": (renpy_game / URM_FILENAME).is_file(),
            "cached_version": cached_version,
        },
        "textbox": {
            "active": is_textbox_active(renpy_game),
            "existing_settings": {
                "detected": settings.detected,
                "categories": list(settings.categories),
                "evidence": list(settings.evidence),
            },
        },
    }


def toggle_urm(
    game_path: str | Path,
    enabled: bool,
    game_id: str = "",
    state_path: str | Path | None = None,
    cache_dir: str | Path | None = None,
    backup_dir: str | Path | None = None,
    allow_network: bool = True,
) -> dict:
    """Install or remove the Universal Ren'Py Mod for a game."""
    renpy_game = find_game_dir(game_path)
    if renpy_game is None:
        return {
            "ok": False,
            "active": False,
            "message": "This folder does not look like a Ren'Py game (game/ not found).",
            "version": "",
        }

    root = renpy_game.parent
    _store.ensure_object_state(str(_state_path(state_path)))
    state = _load_state(state_path)
    slug = _game_key(root, game_id)
    game_state = _state_game(state, slug)
    game_state["game_dir"] = str(root)
    manifest = game_state.get("urm") if isinstance(game_state.get("urm"), dict) else {}
    backup_fn = _make_backup_fn(backup_dir, slug)

    if enabled:
        try:
            cached = ensure_release(
                allow_network=allow_network,
                cache_dir=cache_dir,
            )
        except RenpyModError as exc:
            return {
                "ok": False,
                "active": (renpy_game / URM_FILENAME).is_file(),
                "message": str(exc),
                "version": "",
            }
        result = install_urm(
            root,
            cached.rpa_path,
            version=cached.version,
            backup_fn=backup_fn,
            existing_meta=manifest,
        )
        if result.installed:
            manifest_new = result.to_manifest()

            def _apply_install(st: dict) -> None:
                gs = _state_game(st, slug)
                gs["game_dir"] = str(root)
                gs["urm"] = manifest_new

            _mutate_state(state_path, _apply_install)
            message = f"Universal Ren'Py Mod {cached.version} installed."
            version = cached.version
        else:
            message = result.warning or "Universal Ren'Py Mod could not be installed."
            version = cached.version
    else:
        was_active = (renpy_game / URM_FILENAME).is_file()
        uninstall_urm(root, manifest, backup_fn=backup_fn)

        def _apply_remove(st: dict) -> None:
            gs = _state_game(st, slug)
            gs["game_dir"] = str(root)
            gs.pop("urm", None)

        _mutate_state(state_path, _apply_remove)
        message = (
            "Universal Ren'Py Mod removed."
            if was_active
            else "Universal Ren'Py Mod is already disabled."
        )
        version = str(manifest.get("version") or "")

    active = (renpy_game / URM_FILENAME).is_file()
    return {
        "ok": True,
        "active": active,
        "message": message,
        "version": version,
    }


def toggle_textbox(
    game_path: str | Path,
    enabled: bool,
    game_id: str = "",
    state_path: str | Path | None = None,
    backup_dir: str | Path | None = None,
) -> dict:
    """Install or remove the Migaki Live Textbox Editor for a game."""
    renpy_game = find_game_dir(game_path)
    if renpy_game is None:
        return {
            "ok": False,
            "active": False,
            "message": "This folder does not look like a Ren'Py game (game/ not found).",
        }

    root = renpy_game.parent
    _store.ensure_object_state(str(_state_path(state_path)))
    state = _load_state(state_path)
    slug = _game_key(root, game_id)
    game_state = _state_game(state, slug)
    game_state["game_dir"] = str(root)
    manifest = (
        game_state.get("textbox") if isinstance(game_state.get("textbox"), dict) else {}
    )
    backup_fn = _make_backup_fn(backup_dir, slug)

    if enabled:
        result = install_textbox_plugin(
            root,
            backup_fn=backup_fn,
            existing_meta=manifest,
        )
        if result.installed:
            manifest_new = result.to_manifest()

            def _apply_install_tb(st: dict) -> None:
                gs = _state_game(st, slug)
                gs["game_dir"] = str(root)
                gs["textbox"] = manifest_new

            _mutate_state(state_path, _apply_install_tb)
            message = "Live Textbox Editor installed."
        else:
            message = result.warning or "The Live Textbox Editor could not be installed."
    else:
        was_active = is_textbox_active(renpy_game)
        uninstall_textbox_plugin(root, manifest, backup_fn=backup_fn)

        def _apply_remove_tb(st: dict) -> None:
            gs = _state_game(st, slug)
            gs["game_dir"] = str(root)
            gs.pop("textbox", None)

        _mutate_state(state_path, _apply_remove_tb)
        message = (
            "Live Textbox Editor removed."
            if was_active
            else "The Live Textbox Editor is already disabled."
        )

    return {
        "ok": True,
        "active": is_textbox_active(renpy_game),
        "message": message,
    }


# ---------------------------------------------------------------------------
# Embedded Ren'Py Plugin Source (Python 2.7 + Python 3 compatible)
# ---------------------------------------------------------------------------

TEXTBOX_PLUGIN_SOURCE = _tc.load_asset("renpy_textbox_plugin.rpy")
