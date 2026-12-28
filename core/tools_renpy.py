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

from . import paths, store as _store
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

def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write(path: str | Path, data: bytes) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=target.name + ".", suffix=".migaki.tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _rel(path: str | Path, base: str | Path) -> str:
    try:
        return Path(path).relative_to(Path(base)).as_posix()
    except ValueError:
        return str(path)


def _game_key(game_dir: str | Path, game_id: str = "") -> str:
    if game_id:
        return slugify(str(game_id))
    return slugify(Path(game_dir).name)


def _backups_root(backup_dir: str | Path | None = None) -> Path:
    return Path(backup_dir) if backup_dir else Path(paths.BACKUPS_DIR)


def _backup_file(
    source: str | Path,
    root: Path,
    slug: str,
    filename: str | None = None,
) -> str:
    src = Path(source)
    if not src.is_file():
        return ""
    dest_dir = root / slug
    dest = dest_dir / ((filename or src.name) + ".bak")
    if dest.is_file():
        return str(dest)
    dest_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write(dest, src.read_bytes())
    return str(dest)


def _state_path(state_path: str | Path | None) -> Path:
    return Path(state_path) if state_path else Path(paths.TOOLS_STATE_JSON)


def _load_state(state_path: str | Path | None) -> dict:
    try:
        with open(_state_path(state_path), encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def _save_state(state_path: str | Path | None, data: dict) -> None:
    path = _state_path(state_path)
    _store.save_json(str(path), data, backup=True)


def _mutate_state(state_path: str | Path | None, mutator) -> dict:
    path = str(_state_path(state_path))

    def _apply(data):
        _store.require_object(data, path)
        mutator(data)

    return _store.mutate_json(path, _apply, {}, backup=True)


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

TEXTBOX_PLUGIN_SOURCE = r'''# Migaki — Ren'Py Live Textbox Editor
# Drop-in, non-intrusive textbox & typography customizer with live in-game preview.
# Press Shift+T or F8 anytime in-game to open or close the editor over the active scene.
# Installed and managed automatically by Migaki.

init 1100 python in anishade_tb:
    import os
    import sys
    import store

    try:
        import builtins as _bi
    except ImportError:
        import __builtin__ as _bi
    _RAW_LIST = _bi.list
    _RAW_DICT = _bi.dict

    def _rp_mod(name):
        return sys.modules.get(name)

    try:
        _STR_TYPES = (basestring,)
    except NameError:
        _STR_TYPES = (str,)

    SCREEN_NAME = "anishade_textbox_editor"
    LAUNCHER_SCREEN_NAME = "anishade_tb_launcher"

    DEFAULTS = {
        "enabled": True,
        "font": "",
        "size_offset": 0,
        "text_color": "",
        "text_alpha": 100,
        "bold": "default",
        "italic": "default",
        "line_spacing": -999,
        "kerning": -999.0,
        "text_align": "default",
        "outline_size": -1,
        "outline_color": "#000000",
        "outline_alpha": 95,
        "shadow_mode": "default",
        "shadow_x": 2,
        "shadow_y": 2,
        "shadow_color": "#000000",
        "shadow_alpha": 75,
        "shadow_soft": True,
        "box_mode": "default",
        "box_alpha": 100,
        "box_color": "#0d1018",
        "box_tint": False,
        "box_yoffset": 0,
        "text_xoffset": 0,
        "text_yoffset": 0,
        "namebox_mode": "follow",
        "namebox_alpha": 100,
        "name_follow_font": True,
        "name_follow_outline": True,
        "name_size_offset": 0,
        "hotkey": "shift_t_f8",
        "dock": "right",
        "show_corner_btn": False,
    }

    HOTKEY_CHOICES = [
        ("shift_t_f8", "Shift+T / F8", ["shift_K_t", "K_F8"]),
        ("f8", "F8", ["K_F8"]),
        ("f9", "F9", ["K_F9"]),
        ("alt_t", "Alt+T", ["alt_K_t"]),
        ("ctrl_t", "Ctrl+T", ["ctrl_K_t"]),
    ]

    TEXT_COLOR_PRESETS = [
        ("", "Default"),
        ("#ffffff", "White"),
        ("#fff6e5", "Cream"),
        ("#f2efe9", "Ivory"),
        ("#dce6f5", "Cool"),
        ("#ffe8b0", "Warm"),
        ("#e0f7ea", "Mint"),
        ("#ffdce8", "Rose"),
        ("#1c1f26", "Dark"),
    ]

    OUTLINE_COLOR_PRESETS = [
        ("#000000", "Black"),
        ("#141720", "Charcoal"),
        ("#0b1830", "Navy"),
        ("#29170d", "Sepia"),
        ("#2a0e24", "Plum"),
        ("#ffffff", "White"),
    ]

    BOX_COLOR_PRESETS = [
        ("#0d1018", "Obsidian"),
        ("#000000", "Black"),
        ("#131a2b", "Navy"),
        ("#1d1613", "Espresso"),
        ("#1b1224", "Plum"),
        ("#111f1b", "Pine"),
        ("#f2f4f8", "Light"),
    ]

    PRESETS = [
        (
            "default",
            "Game Default",
            "Restore every textbox and text property to the game's original look.",
            {},
        ),
        (
            "readable",
            "High Readability",
            "Crisp white text, 2px dark outline + soft shadow, 78% clean dark box.",
            {
                "text_color": "#ffffff",
                "text_alpha": 100,
                "outline_size": 2,
                "outline_color": "#000000",
                "outline_alpha": 95,
                "shadow_mode": "on",
                "shadow_x": 2,
                "shadow_y": 2,
                "shadow_color": "#000000",
                "shadow_alpha": 70,
                "shadow_soft": True,
                "box_mode": "solid",
                "box_color": "#0d1018",
                "box_alpha": 78,
                "namebox_mode": "follow",
            },
        ),
        (
            "floating",
            "Minimal / No Box",
            "0% box background with strong 3px outline + drop shadow to admire full CGs.",
            {
                "text_color": "#ffffff",
                "text_alpha": 100,
                "outline_size": 3,
                "outline_color": "#000000",
                "outline_alpha": 100,
                "shadow_mode": "on",
                "shadow_x": 2,
                "shadow_y": 3,
                "shadow_color": "#000000",
                "shadow_alpha": 85,
                "shadow_soft": True,
                "box_mode": "hidden",
                "box_alpha": 0,
                "namebox_mode": "hidden",
            },
        ),
        (
            "cinema",
            "Warm Cinema",
            "Soft cream text, subtle drop shadow, translucent 60% original box.",
            {
                "text_color": "#fff6e5",
                "text_alpha": 100,
                "outline_size": 1,
                "outline_color": "#141720",
                "outline_alpha": 85,
                "shadow_mode": "on",
                "shadow_x": 2,
                "shadow_y": 2,
                "shadow_color": "#000000",
                "shadow_alpha": 75,
                "shadow_soft": True,
                "box_mode": "default",
                "box_alpha": 60,
                "line_spacing": 4,
            },
        ),
        (
            "accessible",
            "Large & Clear",
            "+6px text size, bold, 2px outline, generous spacing, 88% dark box.",
            {
                "size_offset": 6,
                "bold": "on",
                "text_color": "#ffffff",
                "text_alpha": 100,
                "line_spacing": 6,
                "outline_size": 2,
                "outline_color": "#000000",
                "outline_alpha": 100,
                "shadow_mode": "on",
                "shadow_x": 2,
                "shadow_y": 2,
                "shadow_color": "#000000",
                "shadow_alpha": 75,
                "shadow_soft": False,
                "box_mode": "solid",
                "box_color": "#0d1018",
                "box_alpha": 88,
            },
        ),
    ]

    _SYSTEM_FONT_CANDIDATES = [
        ("segoeui.ttf", "Segoe UI"),
        ("segoeuib.ttf", "Segoe UI Bold"),
        ("arial.ttf", "Arial"),
        ("verdana.ttf", "Verdana"),
        ("tahoma.ttf", "Tahoma"),
        ("calibri.ttf", "Calibri"),
        ("trebuc.ttf", "Trebuchet MS"),
        ("georgia.ttf", "Georgia"),
        ("times.ttf", "Times New Roman"),
        ("consola.ttf", "Consolas"),
        ("cambria.ttc", "Cambria"),
        ("meiryo.ttc", "Meiryo"),
        ("YuGothM.ttc", "Yu Gothic Medium"),
        ("yugothm.ttc", "Yu Gothic Medium"),
        ("msgothic.ttc", "MS Gothic"),
        ("comic.ttf", "Comic Sans MS"),
    ]

    _EXISTING_PERSISTENT_HINTS = (
        "textbox_opacity",
        "textbox_alpha",
        "text_box_opacity",
        "dialogue_opacity",
        "dialog_opacity",
        "window_opacity",
        "window_alpha",
        "box_opacity",
        "box_alpha",
        "textbox_transparency",
        "font_size",
        "text_size",
        "dialogue_font",
        "custom_font",
        "text_outline",
        "font_outline",
        "text_shadow",
        "textbox_color",
    )

    _snapshots = {}
    _snapshots_ready = False
    _settings_rev = 0
    _available_fonts = [("", "Game Default", "default")]
    _ui_font = "DejaVuSans.ttf"
    _initialized = False
    _existing_game_keys = []
    _keymap_obj = None

    # Transient editor UI state (never serialized into save games)
    active_tab = "text"
    comparing_original = False
    minimized = False
    show_sample = False
    pending_open = False
    status_note = ""

    def _pkey(name):
        return "_anishade_tb_" + name

    def get_opt(name):
        val = getattr(store.persistent, _pkey(name), None)
        if val is None:
            return DEFAULTS[name]
        return val

    def set_opt(name, value, apply_now=True):
        setattr(store.persistent, _pkey(name), value)
        if name == "hotkey":
            _install_hotkey()
        if apply_now:
            apply_styles()
        renpy.restart_interaction()

    def _style_exists(name):
        try:
            if hasattr(store.style, "exists"):
                return bool(store.style.exists(name))
            rs = _rp_mod("renpy.style")
            if rs is not None and hasattr(rs, "styles"):
                return name in rs.styles
            return False
        except Exception:
            return False

    def has_style(name):
        return _style_exists(name)

    def _clamp(val, lo, hi):
        if val < lo:
            return lo
        if val > hi:
            return hi
        return val

    def _hex_rgb(col):
        if not col or not isinstance(col, _STR_TYPES):
            return "#ffffff"
        s = col.strip()
        if s.startswith("#"):
            s = s[1:]
        if len(s) == 3:
            s = s[0] * 2 + s[1] * 2 + s[2] * 2
        elif len(s) == 4:
            s = s[0] * 2 + s[1] * 2 + s[2] * 2
        elif len(s) >= 6:
            s = s[:6]
        else:
            return "#ffffff"
        return "#" + s.lower()

    def _rgba_hex(rgb_hex, alpha_pct):
        base = _hex_rgb(rgb_hex)
        a = int(round(_clamp(float(alpha_pct), 0.0, 100.0) * 255.0 / 100.0))
        return "%s%02x" % (base, a)

    def _color_to_rgb_hex(col):
        if col is None:
            return "#ffffff"
        try:
            color_cls = getattr(store, "Color", None)
            if color_cls is not None:
                c = color_cls(col)
                return _hex_rgb(c.hexcode)
        except Exception:
            pass
        if isinstance(col, _STR_TYPES):
            return _hex_rgb(col)
        if isinstance(col, (tuple, _RAW_LIST)) and len(col) >= 3:
            try:
                return "#%02x%02x%02x" % (int(col[0]), int(col[1]), int(col[2]))
            except Exception:
                return "#ffffff"
        return "#ffffff"

    def _snapshot_style(name):
        if not _style_exists(name):
            return None
        try:
            st = getattr(store.style, name)
        except Exception:
            return None
        props_copy = None
        try:
            raw_props = getattr(st, "properties", None)
            if isinstance(raw_props, (_RAW_LIST, tuple)):
                props_copy = [_RAW_DICT(d) for d in raw_props]
        except Exception:
            props_copy = None

        resolved = {}
        for attr in (
            "font",
            "size",
            "color",
            "bold",
            "italic",
            "line_spacing",
            "kerning",
            "text_align",
            "outlines",
            "drop_shadow",
            "drop_shadow_color",
            "background",
            "xoffset",
            "yoffset",
        ):
            try:
                resolved[attr] = getattr(st, attr)
            except Exception:
                resolved[attr] = None

        return {
            "name": name,
            "properties": props_copy,
            "resolved": resolved,
        }

    def _unbuild_style_safe(st):
        try:
            rs = _rp_mod("renpy.style")
            unbuild = getattr(rs, "unbuild_style", None)
            if callable(unbuild):
                unbuild(st)
        except Exception:
            pass

    def _restore_style_props(st, props_copy, resolved=None):
        restored = False
        if props_copy is not None:
            try:
                if hasattr(st, "clear") and hasattr(st, "add_properties"):
                    st.clear()
                    for d in props_copy:
                        st.add_properties(dict(d))
                    restored = True
                else:
                    st.properties[:] = [dict(d) for d in props_copy]
                    restored = True
            except Exception:
                restored = False
        if (not restored) and resolved:
            for attr, val in resolved.items():
                try:
                    setattr(st, attr, val)
                except Exception:
                    pass
        _unbuild_style_safe(st)
        return st

    def _restore_style(snap):
        if not snap:
            return None
        name = snap["name"]
        if not _style_exists(name):
            return None
        st = getattr(store.style, name)
        return _restore_style_props(st, snap["properties"], snap["resolved"])

    def _discover_fonts():
        fonts = [("", "Game Default", "default")]
        seen = set()

        def _add(path, label, group):
            low = path.lower()
            if low in seen:
                return
            seen.add(low)
            fonts.append((path, label, group))

        # 1. Fonts bundled inside the game (game/ and .rpa archives)
        try:
            all_files = sorted(renpy.list_files())
        except Exception:
            all_files = []
        for fn in all_files:
            low = fn.lower()
            if not (low.endswith(".ttf") or low.endswith(".otf") or low.endswith(".ttc")):
                continue
            if low.startswith("renpy/"):
                continue
            base = os.path.basename(fn)
            label = os.path.splitext(base)[0].replace("_", " ").replace("-", " ")
            _add(fn, label, "game")

        # 2. Ren'Py built-in fonts
        for builtin_fn, builtin_label in (
            ("DejaVuSans.ttf", "DejaVu Sans (Built-in)"),
            ("DejaVuSerif.ttf", "DejaVu Serif (Built-in)"),
            ("DejaVuSans-Bold.ttf", "DejaVu Sans Bold (Built-in)"),
            ("DejaVuSansMono.ttf", "DejaVu Sans Mono (Built-in)"),
            ("OpenDyslexic-Regular.otf", "OpenDyslexic (Built-in)"),
            ("OpenDyslexic3-Regular.ttf", "OpenDyslexic 3 (Built-in)"),
        ):
            try:
                if renpy.loadable(builtin_fn):
                    _add(builtin_fn, builtin_label, "builtin")
            except Exception:
                pass

        # 3. Verified OS system fonts (appended to the END of config.searchpath so
        #    game files are never shadowed).
        sys_dirs = []
        windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
        if windir:
            sys_dirs.append(os.path.join(windir, "Fonts"))
        sys_dirs.extend([
            "C:\\Windows\\Fonts",
            "/usr/share/fonts/truetype/dejavu",
            "/usr/share/fonts/truetype/liberation",
            "/System/Library/Fonts",
            "/Library/Fonts",
        ])
        valid_dir = None
        for d in sys_dirs:
            try:
                if d and os.path.isdir(d):
                    valid_dir = d
                    break
            except Exception:
                pass

        if valid_dir:
            try:
                if valid_dir not in store.config.searchpath:
                    store.config.searchpath.append(valid_dir)
                added_labels = set()
                for fname, label in _SYSTEM_FONT_CANDIDATES:
                    if label in added_labels:
                        continue
                    full = os.path.join(valid_dir, fname)
                    if not os.path.isfile(full):
                        continue
                    try:
                        loader = _rp_mod("renpy.loader")
                        fh = loader.load(fname) if loader is not None else renpy.file(fname)
                        fh.close()
                        _add(fname, label + " (System)", "system")
                        added_labels.add(label)
                    except Exception:
                        pass
            except Exception:
                pass

        return fonts

    def _detect_ui_font():
        for candidate in ("DejaVuSans.ttf", "DejaVuSerif.ttf"):
            try:
                if renpy.loadable(candidate):
                    return candidate
            except Exception:
                pass
        try:
            fallback = getattr(store.style.default, "font", None)
            if fallback:
                return fallback
        except Exception:
            pass
        return "DejaVuSans.ttf"

    def _detect_runtime_existing_settings():
        found = []
        try:
            for key in sorted(dir(store.persistent)):
                if key.startswith("_"):
                    continue
                low = key.lower()
                for hint in _EXISTING_PERSISTENT_HINTS:
                    if hint in low:
                        found.append(key)
                        break
        except Exception:
            pass
        return found[:5]

    def _build_outlines():
        outline_size = int(get_opt("outline_size"))
        shadow_mode = str(get_opt("shadow_mode"))
        if outline_size < 0 and shadow_mode == "default":
            return None

        out = []
        eff_outline = outline_size if outline_size >= 0 else 0

        if shadow_mode == "on":
            sx = int(get_opt("shadow_x"))
            sy = int(get_opt("shadow_y"))
            s_col = str(get_opt("shadow_color"))
            s_alpha = int(get_opt("shadow_alpha"))
            soft = bool(get_opt("shadow_soft"))
            if soft:
                soft_alpha = max(10, int(round(s_alpha * 0.45)))
                dx = sx + (1 if sx >= 0 else -1)
                dy = sy + (1 if sy >= 0 else -1)
                out.append((max(1, eff_outline + 1), _rgba_hex(s_col, soft_alpha), dx, dy))
            out.append((eff_outline, _rgba_hex(s_col, s_alpha), sx, sy))

        if eff_outline > 0:
            o_col = str(get_opt("outline_color"))
            o_alpha = int(get_opt("outline_alpha"))
            out.append((eff_outline, _rgba_hex(o_col, o_alpha), 0, 0))

        return out

    def _make_background(orig_bg, mode, alpha_pct, color_hex, use_tint):
        alpha_f = _clamp(float(alpha_pct), 0.0, 100.0) / 100.0

        if mode == "hidden":
            return None

        if mode == "solid":
            if alpha_pct <= 0:
                return None
            return store.Solid(_rgba_hex(color_hex, alpha_pct))

        # mode == "default": preserve the game's original textbox displayable
        if orig_bg is None:
            return None
        if alpha_pct >= 100 and not use_tint:
            return orig_bg
        if alpha_pct <= 0:
            return None

        try:
            easy = _rp_mod("renpy.easy")
            disp = easy.displayable(orig_bg) if easy is not None else renpy.displayable(orig_bg)
            kwargs = {"alpha": alpha_f}
            if use_tint:
                tint_cls = getattr(store, "TintMatrix", None)
                if tint_cls is not None:
                    kwargs["matrixcolor"] = tint_cls(_hex_rgb(color_hex))
            return store.Transform(disp, **kwargs)
        except Exception:
            return orig_bg

    def _apply_text_style(st, snap, is_speaker=False):
        if st is None or snap is None:
            return

        orig = snap["resolved"]

        # Font
        font_val = str(get_opt("font") or "")
        if font_val and ((not is_speaker) or bool(get_opt("name_follow_font"))):
            try:
                st.font = font_val
            except Exception:
                pass

        # Size offset
        delta = int(get_opt("name_size_offset")) if is_speaker else int(get_opt("size_offset"))
        if delta != 0:
            base_size = orig.get("size")
            if isinstance(base_size, (int, float)) and base_size > 0:
                new_size = int(_clamp(base_size + delta, 10, 96))
                try:
                    st.size = new_size
                except Exception:
                    pass

        # Dialogue-only typography properties
        if not is_speaker:
            text_color = str(get_opt("text_color") or "")
            text_alpha = int(get_opt("text_alpha"))
            if text_color:
                try:
                    st.color = _rgba_hex(text_color, text_alpha)
                except Exception:
                    pass
            elif text_alpha < 100:
                try:
                    base_rgb = _color_to_rgb_hex(orig.get("color"))
                    st.color = _rgba_hex(base_rgb, text_alpha)
                except Exception:
                    pass

            bold_mode = str(get_opt("bold"))
            if bold_mode == "on":
                st.bold = True
            elif bold_mode == "off":
                st.bold = False

            italic_mode = str(get_opt("italic"))
            if italic_mode == "on":
                st.italic = True
            elif italic_mode == "off":
                st.italic = False

            ls = int(get_opt("line_spacing"))
            if ls != -999:
                st.line_spacing = ls

            kern = float(get_opt("kerning"))
            if kern > -900.0:
                st.kerning = round(kern, 2)

            align = str(get_opt("text_align"))
            if align == "left":
                st.text_align = 0.0
            elif align == "center":
                st.text_align = 0.5
            elif align == "right":
                st.text_align = 1.0

            tx = int(get_opt("text_xoffset"))
            ty = int(get_opt("text_yoffset"))
            if tx != 0:
                base_x = orig.get("xoffset") or 0
                st.xoffset = int(base_x) + tx
            if ty != 0:
                base_y = orig.get("yoffset") or 0
                st.yoffset = int(base_y) + ty

        # Outlines & Drop Shadow
        if (not is_speaker) or bool(get_opt("name_follow_outline")):
            outlines = _build_outlines()
            if outlines is not None:
                try:
                    st.drop_shadow = None
                except Exception:
                    pass
                try:
                    st.outlines = outlines
                except Exception:
                    pass

    def _apply_window_style(st, snap, is_namebox=False):
        if st is None or snap is None:
            return
        orig = snap["resolved"]
        orig_bg = orig.get("background")

        box_mode = str(get_opt("box_mode"))
        box_alpha = int(get_opt("box_alpha"))
        box_color = str(get_opt("box_color"))
        box_tint = bool(get_opt("box_tint"))

        if is_namebox:
            nb_mode = str(get_opt("namebox_mode"))
            if nb_mode == "hidden":
                st.background = None
            elif nb_mode == "custom":
                nb_alpha = int(get_opt("namebox_alpha"))
                st.background = _make_background(orig_bg, box_mode, nb_alpha, box_color, box_tint)
            elif nb_mode == "follow":
                st.background = _make_background(orig_bg, box_mode, box_alpha, box_color, box_tint)
            return

        st.background = _make_background(orig_bg, box_mode, box_alpha, box_color, box_tint)

        by = int(get_opt("box_yoffset"))
        if by != 0:
            base_y = orig.get("yoffset") or 0
            st.yoffset = int(base_y) + by

    def _is_any_override_active():
        for k, default_val in DEFAULTS.items():
            if k in ("enabled", "hotkey", "dock", "show_corner_btn"):
                continue
            cur = get_opt(k)
            if cur != default_val:
                return True
        return False

    def _overrides_enabled():
        return bool(get_opt("enabled")) and (not comparing_original) and _is_any_override_active()

    def _snapshot_widget_style(w):
        st = getattr(w, "style", None)
        if st is None:
            return None, None
        if not hasattr(w, "_anishade_tb_orig_props"):
            try:
                raw_props = getattr(st, "properties", None)
                orig_props = [_RAW_DICT(d) for d in raw_props] if isinstance(raw_props, (_RAW_LIST, tuple)) else None
            except Exception:
                orig_props = None
            resolved = {}
            for attr in ("background", "font", "size", "color", "xoffset", "yoffset"):
                try:
                    resolved[attr] = getattr(st, attr)
                except Exception:
                    resolved[attr] = None
            try:
                w._anishade_tb_orig_props = orig_props
                w._anishade_tb_orig_resolved = resolved
            except Exception:
                return orig_props, resolved
        return w._anishade_tb_orig_props, w._anishade_tb_orig_resolved

    def _patch_live_screen(scr):
        """Patch live say/nvl screen widgets so inline screen properties (such as
        ``window: background 'gui/textbox.png'`` or ``text what outlines [...]``)
        respond live alongside global styles.
        """
        if not _initialized or scr is None:
            return
        sname = getattr(scr, "screen_name", None)
        if not sname:
            return
        first = sname[0] if isinstance(sname, (tuple, _RAW_LIST)) else str(sname)
        if first not in ("say", "nvl", "multiple_say"):
            return
        widgets = getattr(scr, "widgets", None)
        if not isinstance(widgets, _RAW_DICT) or not widgets:
            return

        active = _overrides_enabled()
        cur_rev = _settings_rev

        for wid, is_window, is_sub in (
            ("window", True, False),
            ("namebox", True, True),
            ("what", False, False),
            ("who", False, True),
        ):
            w = widgets.get(wid)
            if w is None or not hasattr(w, "style"):
                continue
            was_active = getattr(w, "_anishade_tb_applied_active", False)
            if not active and not was_active:
                continue
            if active and was_active and getattr(w, "_anishade_tb_applied_rev", -1) == cur_rev:
                continue
            orig_props, orig_resolved = _snapshot_widget_style(w)
            # Only restore if we previously snapshotted / patched this widget
            if orig_props is not None:
                _restore_style_props(w.style, orig_props, orig_resolved)
            if active and orig_resolved is not None:
                snap = {"resolved": orig_resolved}
                if is_window:
                    _apply_window_style(w.style, snap, is_namebox=is_sub)
                else:
                    _apply_text_style(w.style, snap, is_speaker=is_sub)
                _unbuild_style_safe(w.style)
            try:
                w._anishade_tb_applied_active = active
                w._anishade_tb_applied_rev = cur_rev
            except Exception:
                pass
            if not is_window:
                try:
                    if hasattr(w, "kill_layout"):
                        w.kill_layout()
                    w.dirty = True
                except Exception:
                    pass
            try:
                rr = _rp_mod("renpy.display.render")
                if rr is not None:
                    rr.redraw(w, 0)
            except Exception:
                pass

    def _install_screen_hook():
        try:
            sc_mod = _rp_mod("renpy.display.screen")
            cls = getattr(sc_mod, "ScreenDisplayable", None)
            if cls is None or getattr(cls, "_anishade_tb_hooked", False):
                return
            orig_update = cls.update

            def _wrapped_update(self, *args, **kwargs):
                rv = orig_update(self, *args, **kwargs)
                try:
                    _patch_live_screen(self)
                except Exception:
                    pass
                return rv

            cls.update = _wrapped_update
            cls._anishade_tb_hooked = True
        except Exception:
            pass

    _TRACKED_STYLES = (
        "window",
        "say_window",
        "nvl_window",
        "namebox",
        "say_dialogue",
        "say_thought",
        "nvl_dialogue",
        "nvl_thought",
        "say_label",
        "namebox_label",
        "nvl_label",
    )

    def _styles_ready():
        try:
            g = _rp_mod("renpy.game")
            if g is not None and hasattr(g, "after_init") and (not g.after_init):
                return False
        except Exception:
            pass
        # Also verify that Ren'Py's translation/style blocks have populated core styles
        # (in Ren'Py 7/8, `style window:` in screens.rpy executes during init_translation(),
        # AFTER all `init` blocks finish).
        try:
            if _style_exists("window"):
                win_props = getattr(store.style.window, "properties", None)
                if isinstance(win_props, (_RAW_LIST, tuple)) and len(win_props) > 0:
                    return True
            if _style_exists("say_dialogue"):
                dlg_props = getattr(store.style.say_dialogue, "properties", None)
                if isinstance(dlg_props, (_RAW_LIST, tuple)) and len(dlg_props) > 0:
                    return True
        except Exception:
            pass
        return False

    def _ensure_snapshots(force=False):
        global _snapshots_ready
        if _snapshots_ready and (not force):
            return True
        if not _styles_ready():
            return False
        _snapshots.clear()
        try:
            store.style.rebuild()
        except Exception:
            pass
        for style_name in _TRACKED_STYLES:
            snap = _snapshot_style(style_name)
            if snap is not None:
                _snapshots[style_name] = snap
        _snapshots_ready = bool(_snapshots)
        return _snapshots_ready

    def _on_language_changed():
        global _snapshots_ready
        _snapshots.clear()
        _snapshots_ready = False
        apply_styles()

    def apply_styles():
        global _settings_rev
        if not _initialized:
            return
        _settings_rev += 1

        # Lazily capture original styles AFTER Ren'Py's init_translation() has
        # populated screens.rpy style blocks (window yalign/ysize, say_dialogue xpos/ypos).
        if _ensure_snapshots():
            # Step 1: Losslessly restore all snapshotted styles to the game's original definitions.
            restored = {}
            for name, snap in _snapshots.items():
                restored[name] = _restore_style(snap)

            # Step 2: Apply user overrides only when enabled and not comparing original.
            if _overrides_enabled():
                for name in ("say_dialogue", "say_thought", "nvl_dialogue", "nvl_thought"):
                    if name in restored:
                        _apply_text_style(restored[name], _snapshots[name], is_speaker=False)

                for name in ("say_label", "namebox_label", "nvl_label"):
                    if name in restored:
                        _apply_text_style(restored[name], _snapshots[name], is_speaker=True)

                # Apply textbox background/offset to say_window (if defined) and window (and nvl_window).
                win_targets = []
                if "say_window" in restored:
                    win_targets.append("say_window")
                if "window" in restored:
                    win_targets.append("window")
                if "nvl_window" in restored:
                    win_targets.append("nvl_window")
                for name in win_targets:
                    _apply_window_style(restored[name], _snapshots[name], is_namebox=False)

                if "namebox" in restored:
                    _apply_window_style(restored["namebox"], _snapshots["namebox"], is_namebox=True)

            try:
                store.style.rebuild()
            except Exception:
                pass

        # Step 3: Also patch any currently active say/nvl screen widgets immediately
        # so inline screen overrides (like background "gui/textbox.png") update live!
        rr = _rp_mod("renpy.display.render")
        for scr_name in ("say", "nvl"):
            try:
                scr = renpy.get_screen(scr_name)
                if scr is not None:
                    _patch_live_screen(scr)
                    if rr is not None:
                        rr.redraw(scr, 0)
            except Exception:
                pass

    def apply_preset(preset_key):
        for key, label, _desc, values in PRESETS:
            if key == preset_key:
                for k, default_val in DEFAULTS.items():
                    if k in ("hotkey", "dock", "show_corner_btn"):
                        continue
                    setattr(store.persistent, _pkey(k), default_val)
                for k, v in values.items():
                    setattr(store.persistent, _pkey(k), v)
                setattr(store.persistent, _pkey("enabled"), True)
                global comparing_original, status_note
                comparing_original = False
                status_note = "Preset applied: " + label
                apply_styles()
                renpy.restart_interaction()
                return

    def reset_all():
        apply_preset("default")

    def toggle_compare():
        global comparing_original
        comparing_original = not comparing_original
        apply_styles()
        renpy.restart_interaction()

    def toggle_minimized():
        global minimized
        minimized = not minimized
        renpy.restart_interaction()

    def toggle_sample():
        global show_sample
        show_sample = not show_sample
        renpy.restart_interaction()

    def toggle_dock():
        cur = str(get_opt("dock"))
        set_opt("dock", "left" if cur == "right" else "right", apply_now=False)

    def set_tab(tab_name):
        global active_tab
        active_tab = tab_name
        renpy.restart_interaction()

    def step_opt(name, delta, lo, hi, as_float=False):
        cur = get_opt(name)
        if name == "line_spacing" and cur == -999:
            cur = 0
        elif name == "kerning" and cur <= -900.0:
            cur = 0.0
        elif name == "outline_size" and cur < 0:
            cur = 0
        if as_float:
            new_val = round(_clamp(float(cur) + float(delta), float(lo), float(hi)), 2)
        else:
            new_val = int(_clamp(int(cur) + int(delta), int(lo), int(hi)))
        set_opt(name, new_val)

    def current_hotkey_label():
        hk = str(get_opt("hotkey"))
        for key, label, _keys in HOTKEY_CHOICES:
            if key == hk:
                return label
        return "Shift+T / F8"

    def current_font_label():
        cur = str(get_opt("font") or "")
        for path, label, _grp in _available_fonts:
            if path == cur:
                return label
        return cur or "Game Default"

    def supports_tint():
        return getattr(store, "TintMatrix", None) is not None

    def get_fonts():
        return _available_fonts

    def get_ui_font():
        return _ui_font

    def get_existing_game_keys():
        return _existing_game_keys

    def _install_hotkey():
        global _keymap_obj
        hk = str(get_opt("hotkey"))
        keys = ["shift_K_t", "K_F8"]
        for key, _label, binding in HOTKEY_CHOICES:
            if key == hk:
                keys = list(binding)
                break
        store.config.keymap["anishade_textbox_toggle"] = keys

        # Ren'Py's built-in profile_once binds K_F8 by default and swallows it before
        # user keymaps run. Unbind K_F8 from profile_once when our hotkey uses F8.
        if "K_F8" in keys:
            try:
                prof = store.config.keymap.get("profile_once")
                if prof and "K_F8" in prof:
                    prof.remove("K_F8")
            except Exception:
                pass

        # Insert our underlay Keymap at index 0 so it runs BEFORE Ren'Py's _default_keymap.
        try:
            if _keymap_obj is None:
                _keymap_obj = renpy.Keymap(anishade_textbox_toggle=toggle_editor)
            if _keymap_obj in store.config.underlay:
                store.config.underlay.remove(_keymap_obj)
            store.config.underlay.insert(0, _keymap_obj)
        except Exception:
            pass

        try:
            renpy.clear_keymap_cache()
        except Exception:
            pass

    def in_menu_screen():
        try:
            for name in ("preferences", "navigation", "main_menu"):
                if renpy.get_screen(name) is not None:
                    return True
        except Exception:
            pass
        return False

    def is_in_game_menu():
        try:
            if getattr(store, "main_menu", False):
                return False
            ctx = renpy.context()
            return bool(getattr(ctx, "_menu", False))
        except Exception:
            return False

    def request_open_after_menu():
        global pending_open
        pending_open = True

    def consume_pending_open():
        global pending_open
        if pending_open and (not is_in_game_menu()):
            pending_open = False
            open_editor()

    def open_editor():
        global comparing_original, minimized, show_sample, status_note, pending_open
        comparing_original = False
        minimized = False
        pending_open = False
        status_note = ""
        # If the game isn't currently displaying a dialogue box, auto-show a live
        # sample textbox using the game's real styles over the current scene!
        try:
            show_sample = renpy.get_screen("say") is None
        except Exception:
            show_sample = True
        apply_styles()
        renpy.show_screen(SCREEN_NAME)
        renpy.restart_interaction()

    def close_editor():
        global comparing_original
        if comparing_original:
            comparing_original = False
            apply_styles()
        if renpy.get_screen(SCREEN_NAME):
            renpy.hide_screen(SCREEN_NAME)
        renpy.restart_interaction()

    def toggle_editor():
        if renpy.get_screen(SCREEN_NAME):
            close_editor()
        elif is_in_game_menu():
            request_open_after_menu()
            try:
                renpy.run(store.Return())
            except Exception:
                open_editor()
        else:
            open_editor()

    def ui_scale():
        try:
            w = float(store.config.screen_width)
            h = float(store.config.screen_height)
            s = min(w / 1920.0, h / 1080.0)
            return _clamp(s, 0.52, 1.85)
        except Exception:
            return 0.75

    def sc(px):
        return max(1, int(round(float(px) * ui_scale())))

    def col_w(total_w, cols, gap):
        return max(16, int((int(total_w) - int(gap) * (int(cols) - 1)) // int(cols)))

    class _AniShadeBarValue(store.BarValue):
        def __init__(self, opt_name, min_val, max_val, step=1, as_float=False, sentinel=None):
            self.opt_name = opt_name
            self.min_val = min_val
            self.max_val = max_val
            self.step = step
            self.as_float = as_float
            self.sentinel = sentinel

        def _changed(self, raw_value):
            if self.as_float:
                val = round(float(self.min_val) + float(raw_value), 2)
            else:
                val = int(round(float(self.min_val) + float(raw_value)))
            val = _clamp(val, self.min_val, self.max_val)
            set_opt(self.opt_name, val, apply_now=True)

        def get_adjustment(self):
            cur = get_opt(self.opt_name)
            if self.sentinel is not None and cur == self.sentinel:
                cur = 0.0 if self.as_float else 0
            cur = _clamp(cur, self.min_val, self.max_val)
            span = float(self.max_val - self.min_val) if self.as_float else int(self.max_val - self.min_val)
            pos = float(cur - self.min_val) if self.as_float else int(cur - self.min_val)
            return store.ui.adjustment(
                range=span,
                value=pos,
                changed=self._changed,
                step=self.step,
            )

        def get_style(self):
            return ("anishade_tb_bar", "vbar")

    def bar_value(opt_name, min_val, max_val, step=1, as_float=False, sentinel=None):
        return _AniShadeBarValue(opt_name, min_val, max_val, step=step, as_float=as_float, sentinel=sentinel)

    def init_plugin():
        global _initialized, _available_fonts, _ui_font, _existing_game_keys
        if _initialized:
            return
        _ui_font = _detect_ui_font()
        _available_fonts = _discover_fonts()
        _existing_game_keys = _detect_runtime_existing_settings()

        # NOTE: Do NOT snapshot or modify named styles (window, say_dialogue, etc.)
        # during init! In Ren'Py 7/8, `style window:` blocks in screens.rpy execute
        # later inside init_translation(). Snapshotting happens lazily after init.
        _initialized = True
        _install_screen_hook()
        _install_hotkey()

        # Register the lightweight launcher screen so the hotkey works everywhere
        # and a clean "Textbox Editor" button appears inside Preferences / Pause Menu
        # without adding any clutter during gameplay.
        try:
            if hasattr(store.config, "always_shown_screens"):
                if LAUNCHER_SCREEN_NAME not in store.config.always_shown_screens:
                    store.config.always_shown_screens.append(LAUNCHER_SCREEN_NAME)
            elif hasattr(store.config, "overlay_screens"):
                if LAUNCHER_SCREEN_NAME not in store.config.overlay_screens:
                    store.config.overlay_screens.append(LAUNCHER_SCREEN_NAME)
        except Exception:
            pass

        # Ensure styles stay synced after loading saves, starting a game, or changing language.
        try:
            if apply_styles not in store.config.after_load_callbacks:
                store.config.after_load_callbacks.append(apply_styles)
        except Exception:
            pass
        try:
            if apply_styles not in store.config.start_callbacks:
                store.config.start_callbacks.append(apply_styles)
        except Exception:
            pass
        try:
            cbs = getattr(store.config, "change_language_callbacks", None)
            if cbs is not None and _on_language_changed not in cbs:
                cbs.append(_on_language_changed)
        except Exception:
            pass

    init_plugin()


# Isolated editor styles inheriting from `empty` so game themes never break the UI
# and textbox edits never distort the editor itself.
init 1101:
    style anishade_tb_panel is empty:
        background Solid("#0f131ee6")

    style anishade_tb_header is empty:
        background Solid("#171d2df2")

    style anishade_tb_card is empty:
        background Solid("#161c2bcc")

    style anishade_tb_text is empty:
        font anishade_tb.get_ui_font()
        color "#e6ecf7"
        size anishade_tb.sc(19)

    style anishade_tb_muted is empty:
        font anishade_tb.get_ui_font()
        color "#9aa6c2"
        size anishade_tb.sc(16)

    style anishade_tb_btn is empty:
        background Solid("#1f273b")
        hover_background Solid("#2e3a59")
        selected_background Solid("#4263eb")
        insensitive_background Solid("#151a26")
        xpadding anishade_tb.sc(12)
        ypadding anishade_tb.sc(6)

    style anishade_tb_btn_text is empty:
        font anishade_tb.get_ui_font()
        color "#dce3f2"
        hover_color "#ffffff"
        selected_color "#ffffff"
        insensitive_color "#68738c"
        size anishade_tb.sc(16)
        xalign 0.5
        yalign 0.5

    style anishade_tb_tab is empty:
        background Solid("#171d2d")
        hover_background Solid("#26304a")
        selected_background Solid("#4263eb")
        xpadding anishade_tb.sc(10)
        ypadding anishade_tb.sc(8)

    style anishade_tb_tab_text is empty:
        font anishade_tb.get_ui_font()
        color "#a9b5d1"
        hover_color "#ffffff"
        selected_color "#ffffff"
        size anishade_tb.sc(16)
        xalign 0.5
        yalign 0.5

    style anishade_tb_bar is empty:
        left_bar Solid("#5c7cfa")
        right_bar Solid("#252d40")
        thumb None
        ysize anishade_tb.sc(14)


screen anishade_textbox_editor():
    modal True
    zorder 950

    key "K_ESCAPE" action Function(anishade_tb.close_editor)
    key "game_menu" action Function(anishade_tb.close_editor)
    key "anishade_textbox_toggle" action Function(anishade_tb.close_editor)

    $ _sc = anishade_tb.sc
    $ _cw = anishade_tb.col_w
    $ _dock = anishade_tb.get_opt("dock")
    $ _panel_xalign = 0.985 if _dock == "right" else 0.015
    $ _panel_w = min(max(_sc(540), int(config.screen_width * 0.30)), int(config.screen_width * 0.88))
    $ _pad_x = _sc(14)
    $ _inner_w = _panel_w - _pad_x * 2
    $ _vp_h = min(max(_sc(340), int(config.screen_height * 0.48)), int(config.screen_height * 0.56))
    $ _content_w = _panel_w - _sc(36)
    $ _card_pad = _sc(10)
    $ _card_w = _content_w - _card_pad * 2
    $ _sm_btn = _sc(34)
    $ _rst_btn = _sc(48)
    $ _gap = _sc(6)
    $ _bar_w_4 = max(_sc(80), _card_w - (_sm_btn * 2) - _rst_btn - (_gap * 3))
    $ _bar_w_3 = max(_sc(80), _card_w - (_sm_btn * 2) - (_gap * 2))
    $ _tab = anishade_tb.active_tab
    $ _enabled = bool(anishade_tb.get_opt("enabled"))
    $ _comparing = bool(anishade_tb.comparing_original)
    $ _existing = anishade_tb.get_existing_game_keys()

    # Live sample textbox at the bottom when the game has no active say screen
    # (or when the user toggles Sample on) — uses the exact active game styles!
    if anishade_tb.show_sample:
        $ _win_style = "say_window" if anishade_tb.has_style("say_window") else "window"
        $ _lbl_style = "say_label" if anishade_tb.has_style("say_label") else "default"
        $ _dlg_style = "say_dialogue" if anishade_tb.has_style("say_dialogue") else "default"
        window:
            style _win_style
            if anishade_tb.has_style("namebox"):
                window:
                    style "namebox"
                    text "Preview Speaker" style _lbl_style
            text "This is a live preview over the current scene. Adjust font, shadow, outline, and box opacity to see instant results." style _dlg_style

    if anishade_tb.minimized:
        frame:
            style "anishade_tb_header"
            xalign _panel_xalign
            yalign 0.025
            xpadding _sc(12)
            ypadding _sc(8)
            hbox:
                spacing _sc(8)
                text "Textbox Editor" style "anishade_tb_text" size _sc(16) yalign 0.5
                textbutton ("Original" if _comparing else "Compare"):
                    style "anishade_tb_btn"
                    text_style "anishade_tb_btn_text"
                    selected _comparing
                    action Function(anishade_tb.toggle_compare)
                textbutton "Expand":
                    style "anishade_tb_btn"
                    text_style "anishade_tb_btn_text"
                    action Function(anishade_tb.toggle_minimized)
                textbutton "X":
                    style "anishade_tb_btn"
                    text_style "anishade_tb_btn_text"
                    action Function(anishade_tb.close_editor)
    else:
        frame:
            style "anishade_tb_panel"
            xalign _panel_xalign
            yalign 0.025
            xsize _panel_w
            padding (0, 0)

            vbox:
                xsize _panel_w
                spacing 0

                # Top bar: title + live inspection toolbar on its own clean row
                frame:
                    style "anishade_tb_header"
                    xsize _panel_w
                    xpadding _pad_x
                    ypadding _sc(10)
                    vbox:
                        xsize _inner_w
                        spacing _sc(8)
                        fixed:
                            xsize _inner_w
                            ysize _sc(24)
                            text "Migaki Textbox Editor" style "anishade_tb_text" size _sc(18) xalign 0.0 yalign 0.5
                            text anishade_tb.current_hotkey_label() style "anishade_tb_muted" size _sc(13) xalign 1.0 yalign 0.5
                        $ _tb_w = _cw(_inner_w, 5, _sc(5))
                        hbox:
                            xsize _inner_w
                            spacing _sc(5)
                            textbutton ("Dock L" if _dock == "right" else "Dock R"):
                                style "anishade_tb_btn"
                                text_style "anishade_tb_btn_text"
                                xsize _tb_w
                                ysize _sc(30)
                                action Function(anishade_tb.toggle_dock)
                            textbutton "Peek":
                                style "anishade_tb_btn"
                                text_style "anishade_tb_btn_text"
                                xsize _tb_w
                                ysize _sc(30)
                                action Function(anishade_tb.toggle_minimized)
                            textbutton "Sample":
                                style "anishade_tb_btn"
                                text_style "anishade_tb_btn_text"
                                xsize _tb_w
                                ysize _sc(30)
                                selected anishade_tb.show_sample
                                action Function(anishade_tb.toggle_sample)
                            textbutton ("Orig" if _comparing else "Compare"):
                                style "anishade_tb_btn"
                                text_style "anishade_tb_btn_text"
                                xsize _tb_w
                                ysize _sc(30)
                                selected _comparing
                                action Function(anishade_tb.toggle_compare)
                            textbutton "Close":
                                style "anishade_tb_btn"
                                text_style "anishade_tb_btn_text"
                                xsize _tb_w
                                ysize _sc(30)
                                action Function(anishade_tb.close_editor)

                # Optional notice if the game itself appears to store built-in textbox settings
                if _existing:
                    frame:
                        style "anishade_tb_card"
                        xsize _panel_w
                        xpadding _pad_x
                        ypadding _sc(6)
                        text ("Note: game persistent keys detected (" + ", ".join(_existing) + ").") style "anishade_tb_muted" color "#ffd166" size _sc(13)

                # Tab bar (4 equal columns)
                frame:
                    style "anishade_tb_header"
                    xsize _panel_w
                    xpadding _pad_x
                    ypadding _sc(6)
                    $ _tab_w = _cw(_inner_w, 4, _sc(4))
                    hbox:
                        xsize _inner_w
                        spacing _sc(4)
                        for _tk, _tl in (("text", "Text"), ("shadow", "Shadow"), ("box", "Box"), ("presets", "Presets")):
                            textbutton _tl:
                                style "anishade_tb_tab"
                                text_style "anishade_tb_tab_text"
                                xsize _tab_w
                                ysize _sc(34)
                                selected (_tab == _tk)
                                action Function(anishade_tb.set_tab, _tk)

                # Scrollable tab body
                viewport:
                    id "anishade_tb_vp"
                    xsize _panel_w
                    ysize _vp_h
                    scrollbars "vertical"
                    mousewheel True
                    draggable True
                    vscrollbar_base_bar Solid("#161b28")
                    vscrollbar_thumb Solid("#4b597a")
                    vscrollbar_hover_thumb Solid("#6c8cff")
                    vscrollbar_xsize _sc(8)

                    vbox:
                        xpos _pad_x
                        xsize _content_w
                        spacing _sc(10)

                        null height _sc(4)

                        # ====================================================
                        # TAB 1: TEXT & FONT
                        # ====================================================
                        if _tab == "text":
                            # Font picker
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Font Family" style "anishade_tb_text" size _sc(15) xalign 0.0 yalign 0.5
                                        text anishade_tb.current_font_label() style "anishade_tb_muted" size _sc(13) xalign 1.0 yalign 0.5
                                    $ _cur_font = anishade_tb.get_opt("font")
                                    viewport:
                                        xsize _card_w
                                        ysize _sc(132)
                                        scrollbars "vertical"
                                        mousewheel True
                                        draggable True
                                        vscrollbar_base_bar Solid("#161b28")
                                        vscrollbar_thumb Solid("#4b597a")
                                        vscrollbar_hover_thumb Solid("#6c8cff")
                                        vscrollbar_xsize _sc(8)
                                        vbox:
                                            xsize (_card_w - _sc(14))
                                            spacing _sc(4)
                                            for _fpath, _flabel, _fgrp in anishade_tb.get_fonts():
                                                textbutton _flabel:
                                                    style "anishade_tb_btn"
                                                    text_style "anishade_tb_btn_text"
                                                    xsize (_card_w - _sc(14))
                                                    ysize _sc(30)
                                                    text_xalign 0.0
                                                    selected (_cur_font == _fpath)
                                                    action Function(anishade_tb.set_opt, "font", _fpath)

                            # Font size offset
                            $ _sz = int(anishade_tb.get_opt("size_offset"))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Font Size Offset" style "anishade_tb_text" size _sc(15) xalign 0.0 yalign 0.5
                                        text ("Default" if _sz == 0 else ("%+d px" % _sz)) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "size_offset", -1, -12, 24)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("size_offset", -12, 24, 1)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "size_offset", 1, -12, 24)
                                        textbutton "0":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "size_offset", 0)

                            # Text color & opacity
                            $ _tcol = anishade_tb.get_opt("text_color")
                            $ _talpha = int(anishade_tb.get_opt("text_alpha"))
                            $ _sw_w = _cw(_card_w, 3, _sc(5))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Text Color" style "anishade_tb_text" size _sc(15) xalign 0.0 yalign 0.5
                                        text (_tcol if _tcol else "Game Default") style "anishade_tb_muted" size _sc(13) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        box_wrap True
                                        spacing _sc(5)
                                        box_wrap_spacing _sc(5)
                                        for _hex, _cname in anishade_tb.TEXT_COLOR_PRESETS:
                                            textbutton _cname:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sw_w
                                                ysize _sc(28)
                                                selected (_tcol == _hex)
                                                action Function(anishade_tb.set_opt, "text_color", _hex)

                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Text Opacity" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("%d%%" % _talpha) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "text_alpha", -5, 30, 100)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("text_alpha", 30, 100, 1)
                                            xsize _bar_w_3
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "text_alpha", 5, 30, 100)

                            # Bold / Italic / Alignment
                            $ _bold = anishade_tb.get_opt("bold")
                            $ _italic = anishade_tb.get_opt("italic")
                            $ _align = anishade_tb.get_opt("text_align")
                            $ _lbl_w = _sc(64)
                            $ _seg3_w = _cw(_card_w - _lbl_w - _sc(6), 3, _sc(4))
                            $ _seg4_w = _cw(_card_w - _lbl_w - _sc(6), 4, _sc(4))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    hbox:
                                        xsize _card_w
                                        spacing _sc(4)
                                        text "Bold" style "anishade_tb_muted" size _sc(14) xsize _lbl_w yalign 0.5
                                        for _mk, _ml in (("default", "Default"), ("on", "On"), ("off", "Off")):
                                            textbutton _ml:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _seg3_w
                                                ysize _sc(28)
                                                selected (_bold == _mk)
                                                action Function(anishade_tb.set_opt, "bold", _mk)
                                    hbox:
                                        xsize _card_w
                                        spacing _sc(4)
                                        text "Italic" style "anishade_tb_muted" size _sc(14) xsize _lbl_w yalign 0.5
                                        for _mk, _ml in (("default", "Default"), ("on", "On"), ("off", "Off")):
                                            textbutton _ml:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _seg3_w
                                                ysize _sc(28)
                                                selected (_italic == _mk)
                                                action Function(anishade_tb.set_opt, "italic", _mk)
                                    hbox:
                                        xsize _card_w
                                        spacing _sc(4)
                                        text "Align" style "anishade_tb_muted" size _sc(14) xsize _lbl_w yalign 0.5
                                        for _ak, _al in (("default", "Def"), ("left", "Left"), ("center", "Mid"), ("right", "Right")):
                                            textbutton _al:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _seg4_w
                                                ysize _sc(28)
                                                selected (_align == _ak)
                                                action Function(anishade_tb.set_opt, "text_align", _ak)

                            # Line spacing & Kerning
                            $ _ls = int(anishade_tb.get_opt("line_spacing"))
                            $ _kern = float(anishade_tb.get_opt("kerning"))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Line Spacing" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("Default" if _ls == -999 else ("%+d px" % _ls)) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "line_spacing", -1, -6, 24)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("line_spacing", -6, 24, 1, False, -999)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "line_spacing", 1, -6, 24)
                                        textbutton "Def":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "line_spacing", -999)

                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Letter Spacing" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("Default" if _kern <= -900.0 else ("%+.1f px" % _kern)) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "kerning", -0.5, -2.0, 6.0, True)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("kerning", -2.0, 6.0, 0.5, True, -999.0)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "kerning", 0.5, -2.0, 6.0, True)
                                        textbutton "Def":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "kerning", -999.0)

                        # ====================================================
                        # TAB 2: OUTLINE & DROP SHADOW
                        # ====================================================
                        elif _tab == "shadow":
                            $ _osize = int(anishade_tb.get_opt("outline_size"))
                            $ _ocol = anishade_tb.get_opt("outline_color")
                            $ _oalpha = int(anishade_tb.get_opt("outline_alpha"))
                            $ _sw_w = _cw(_card_w, 3, _sc(5))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Text Outline" style "anishade_tb_text" size _sc(15) xalign 0.0 yalign 0.5
                                        text ("Game Default" if _osize < 0 else ("Off" if _osize == 0 else ("%d px" % _osize))) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "outline_size", -1, 0, 8)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("outline_size", 0, 8, 1, False, -1)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "outline_size", 1, 0, 8)
                                        textbutton "Def":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "outline_size", -1)

                                    hbox:
                                        xsize _card_w
                                        box_wrap True
                                        spacing _sc(5)
                                        box_wrap_spacing _sc(5)
                                        for _hex, _cname in anishade_tb.OUTLINE_COLOR_PRESETS:
                                            textbutton _cname:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sw_w
                                                ysize _sc(28)
                                                selected (_ocol == _hex)
                                                action Function(anishade_tb.set_opt, "outline_color", _hex)

                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Outline Opacity" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("%d%%" % _oalpha) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "outline_alpha", -5, 10, 100)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("outline_alpha", 10, 100, 1)
                                            xsize _bar_w_3
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "outline_alpha", 5, 10, 100)

                            # Drop shadow controls
                            $ _smode = anishade_tb.get_opt("shadow_mode")
                            $ _sx = int(anishade_tb.get_opt("shadow_x"))
                            $ _sy = int(anishade_tb.get_opt("shadow_y"))
                            $ _scol = anishade_tb.get_opt("shadow_color")
                            $ _salpha = int(anishade_tb.get_opt("shadow_alpha"))
                            $ _ssoft = bool(anishade_tb.get_opt("shadow_soft"))
                            $ _m3_w = _cw(_card_w, 3, _sc(5))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    text "Drop Shadow" style "anishade_tb_text" size _sc(15)
                                    hbox:
                                        xsize _card_w
                                        spacing _sc(5)
                                        for _mk, _ml in (("default", "Default"), ("off", "Off"), ("on", "On")):
                                            textbutton _ml:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _m3_w
                                                ysize _sc(28)
                                                selected (_smode == _mk)
                                                action Function(anishade_tb.set_opt, "shadow_mode", _mk)

                                    if _smode == "on":
                                        fixed:
                                            xsize _card_w
                                            ysize _sc(22)
                                            text "Shadow Offset X" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                            text ("%+d px" % _sx) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                        hbox:
                                            xsize _card_w
                                            spacing _gap
                                            textbutton "-":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "shadow_x", -1, -8, 10)
                                            bar:
                                                style "anishade_tb_bar"
                                                value anishade_tb.bar_value("shadow_x", -8, 10, 1)
                                                xsize _bar_w_3
                                                ysize _sc(16)
                                                yalign 0.5
                                            textbutton "+":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "shadow_x", 1, -8, 10)

                                        fixed:
                                            xsize _card_w
                                            ysize _sc(22)
                                            text "Shadow Offset Y" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                            text ("%+d px" % _sy) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                        hbox:
                                            xsize _card_w
                                            spacing _gap
                                            textbutton "-":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "shadow_y", -1, -8, 10)
                                            bar:
                                                style "anishade_tb_bar"
                                                value anishade_tb.bar_value("shadow_y", -8, 10, 1)
                                                xsize _bar_w_3
                                                ysize _sc(16)
                                                yalign 0.5
                                            textbutton "+":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "shadow_y", 1, -8, 10)

                                        fixed:
                                            xsize _card_w
                                            ysize _sc(22)
                                            text "Shadow Opacity" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                            text ("%d%%" % _salpha) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                        hbox:
                                            xsize _card_w
                                            spacing _gap
                                            textbutton "-":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "shadow_alpha", -5, 10, 100)
                                            bar:
                                                style "anishade_tb_bar"
                                                value anishade_tb.bar_value("shadow_alpha", 10, 100, 1)
                                                xsize _bar_w_3
                                                ysize _sc(16)
                                                yalign 0.5
                                            textbutton "+":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "shadow_alpha", 5, 10, 100)

                                        hbox:
                                            xsize _card_w
                                            box_wrap True
                                            spacing _sc(5)
                                            box_wrap_spacing _sc(5)
                                            for _hex, _cname in anishade_tb.OUTLINE_COLOR_PRESETS:
                                                textbutton _cname:
                                                    style "anishade_tb_btn"
                                                    text_style "anishade_tb_btn_text"
                                                    xsize _sw_w
                                                    ysize _sc(28)
                                                    selected (_scol == _hex)
                                                    action Function(anishade_tb.set_opt, "shadow_color", _hex)

                                        textbutton ("Soft Shadow: ON" if _ssoft else "Soft Shadow: OFF"):
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _card_w
                                            ysize _sc(30)
                                            selected _ssoft
                                            action Function(anishade_tb.set_opt, "shadow_soft", not _ssoft)

                        # ====================================================
                        # TAB 3: TEXTBOX & NAMEBOX
                        # ====================================================
                        elif _tab == "box":
                            $ _bmode = anishade_tb.get_opt("box_mode")
                            $ _balpha = int(anishade_tb.get_opt("box_alpha"))
                            $ _bcol = anishade_tb.get_opt("box_color")
                            $ _btint = bool(anishade_tb.get_opt("box_tint"))
                            $ _m3_w = _cw(_card_w, 3, _sc(5))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    text "Textbox Background" style "anishade_tb_text" size _sc(15)
                                    hbox:
                                        xsize _card_w
                                        spacing _sc(5)
                                        for _mk, _ml in (("default", "Game Art"), ("solid", "Clean Solid"), ("hidden", "No Box")):
                                            textbutton _ml:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _m3_w
                                                ysize _sc(28)
                                                selected (_bmode == _mk)
                                                action Function(anishade_tb.set_opt, "box_mode", _mk)

                                    if _bmode != "hidden":
                                        fixed:
                                            xsize _card_w
                                            ysize _sc(22)
                                            text "Box Opacity" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                            text ("%d%%" % _balpha) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                        hbox:
                                            xsize _card_w
                                            spacing _gap
                                            textbutton "-":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "box_alpha", -5, 0, 100)
                                            bar:
                                                style "anishade_tb_bar"
                                                value anishade_tb.bar_value("box_alpha", 0, 100, 1)
                                                xsize _bar_w_3
                                                ysize _sc(16)
                                                yalign 0.5
                                            textbutton "+":
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _sm_btn
                                                ysize _sc(28)
                                                action Function(anishade_tb.step_opt, "box_alpha", 5, 0, 100)

                                        if _bmode == "default" and anishade_tb.supports_tint():
                                            textbutton ("Tint Original Box: ON" if _btint else "Tint Original Box: OFF"):
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _card_w
                                                ysize _sc(30)
                                                selected _btint
                                                action Function(anishade_tb.set_opt, "box_tint", not _btint)

                                        if _bmode == "solid" or (_bmode == "default" and _btint and anishade_tb.supports_tint()):
                                            hbox:
                                                xsize _card_w
                                                box_wrap True
                                                spacing _sc(5)
                                                box_wrap_spacing _sc(5)
                                                for _hex, _cname in anishade_tb.BOX_COLOR_PRESETS:
                                                    textbutton _cname:
                                                        style "anishade_tb_btn"
                                                        text_style "anishade_tb_btn_text"
                                                        xsize _m3_w
                                                        ysize _sc(28)
                                                        selected (_bcol == _hex)
                                                        action Function(anishade_tb.set_opt, "box_color", _hex)

                            # Position offsets
                            $ _by = int(anishade_tb.get_opt("box_yoffset"))
                            $ _tx = int(anishade_tb.get_opt("text_xoffset"))
                            $ _ty = int(anishade_tb.get_opt("text_yoffset"))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    text "Position & Inset" style "anishade_tb_text" size _sc(15)
                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Box Vertical Shift" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("%+d px" % _by) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "box_yoffset", -10, -200, 120)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("box_yoffset", -200, 120, 2)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "box_yoffset", 10, -200, 120)
                                        textbutton "0":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "box_yoffset", 0)

                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Text Vertical Shift" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("%+d px" % _ty) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "text_yoffset", -2, -60, 60)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("text_yoffset", -60, 60, 1)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "text_yoffset", 2, -60, 60)
                                        textbutton "0":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "text_yoffset", 0)

                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Text Horizontal Shift" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("%+d px" % _tx) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "text_xoffset", -4, -120, 120)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("text_xoffset", -120, 120, 2)
                                            xsize _bar_w_4
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "text_xoffset", 4, -120, 120)
                                        textbutton "0":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _rst_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.set_opt, "text_xoffset", 0)

                            # Namebox / Speaker settings
                            $ _nbmode = anishade_tb.get_opt("namebox_mode")
                            $ _nbalpha = int(anishade_tb.get_opt("namebox_alpha"))
                            $ _nfont = bool(anishade_tb.get_opt("name_follow_font"))
                            $ _nout = bool(anishade_tb.get_opt("name_follow_outline"))
                            $ _nsz = int(anishade_tb.get_opt("name_size_offset"))
                            $ _m2_w = _cw(_card_w, 2, _sc(6))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    text "Speaker Name & Namebox" style "anishade_tb_text" size _sc(15)
                                    hbox:
                                        xsize _card_w
                                        spacing _sc(5)
                                        for _mk, _ml in (("follow", "Follow Box"), ("custom", "Custom"), ("hidden", "No Box")):
                                            textbutton _ml:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _m3_w
                                                ysize _sc(28)
                                                selected (_nbmode == _mk)
                                                action Function(anishade_tb.set_opt, "namebox_mode", _mk)

                                    if _nbmode == "custom":
                                        fixed:
                                            xsize _card_w
                                            ysize _sc(22)
                                            text "Namebox Opacity" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                            text ("%d%%" % _nbalpha) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("namebox_alpha", 0, 100, 1)
                                            xsize _card_w
                                            ysize _sc(16)

                                    fixed:
                                        xsize _card_w
                                        ysize _sc(22)
                                        text "Speaker Size Offset" style "anishade_tb_muted" size _sc(14) xalign 0.0 yalign 0.5
                                        text ("Default" if _nsz == 0 else ("%+d px" % _nsz)) style "anishade_tb_muted" size _sc(14) xalign 1.0 yalign 0.5
                                    hbox:
                                        xsize _card_w
                                        spacing _gap
                                        textbutton "-":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "name_size_offset", -1, -8, 16)
                                        bar:
                                            style "anishade_tb_bar"
                                            value anishade_tb.bar_value("name_size_offset", -8, 16, 1)
                                            xsize _bar_w_3
                                            ysize _sc(16)
                                            yalign 0.5
                                        textbutton "+":
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _sm_btn
                                            ysize _sc(28)
                                            action Function(anishade_tb.step_opt, "name_size_offset", 1, -8, 16)

                                    hbox:
                                        xsize _card_w
                                        spacing _sc(6)
                                        textbutton ("Sync Font: ON" if _nfont else "Sync Font: OFF"):
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _m2_w
                                            ysize _sc(28)
                                            selected _nfont
                                            action Function(anishade_tb.set_opt, "name_follow_font", not _nfont)
                                        textbutton ("Sync Outline: ON" if _nout else "Sync Outline: OFF"):
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _m2_w
                                            ysize _sc(28)
                                            selected _nout
                                            action Function(anishade_tb.set_opt, "name_follow_outline", not _nout)

                        # ====================================================
                        # TAB 4: PRESETS & HOTKEY
                        # ====================================================
                        else:
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    text "Quick Presets" style "anishade_tb_text" size _sc(15)
                                    for _pkey, _plabel, _pdesc, _pvals in anishade_tb.PRESETS:
                                        textbutton _plabel:
                                            style "anishade_tb_btn"
                                            text_style "anishade_tb_btn_text"
                                            xsize _card_w
                                            ysize _sc(30)
                                            text_xalign 0.0
                                            action Function(anishade_tb.apply_preset, _pkey)
                                        text _pdesc style "anishade_tb_muted" size _sc(13) xsize _card_w

                            $ _hk_w = _cw(_card_w, 3, _sc(5))
                            frame:
                                style "anishade_tb_card"
                                xsize _content_w
                                padding (_card_pad, _sc(8))
                                vbox:
                                    xsize _card_w
                                    spacing _sc(6)
                                    text "Editor Hotkey" style "anishade_tb_text" size _sc(15)
                                    $ _cur_hk = anishade_tb.get_opt("hotkey")
                                    hbox:
                                        xsize _card_w
                                        box_wrap True
                                        spacing _sc(5)
                                        box_wrap_spacing _sc(5)
                                        for _hk_key, _hk_label, _hk_bind in anishade_tb.HOTKEY_CHOICES:
                                            textbutton _hk_label:
                                                style "anishade_tb_btn"
                                                text_style "anishade_tb_btn_text"
                                                xsize _hk_w
                                                ysize _sc(28)
                                                selected (_cur_hk == _hk_key)
                                                action Function(anishade_tb.set_opt, "hotkey", _hk_key, False)
                                    $ _corner_btn = bool(anishade_tb.get_opt("show_corner_btn"))
                                    textbutton ("Gameplay Corner Button: ON" if _corner_btn else "Gameplay Corner Button: OFF"):
                                        style "anishade_tb_btn"
                                        text_style "anishade_tb_btn_text"
                                        xsize _card_w
                                        ysize _sc(30)
                                        selected _corner_btn
                                        action Function(anishade_tb.set_opt, "show_corner_btn", not _corner_btn, False)

                        null height _sc(6)

                # Bottom bar: master enable toggle, reset, close
                frame:
                    style "anishade_tb_header"
                    xsize _panel_w
                    xpadding _pad_x
                    ypadding _sc(9)
                    $ _ft_w = _cw(_inner_w, 3, _sc(6))
                    hbox:
                        xsize _inner_w
                        spacing _sc(6)
                        textbutton ("Overrides: ON" if _enabled else "Overrides: OFF"):
                            style "anishade_tb_btn"
                            text_style "anishade_tb_btn_text"
                            xsize _ft_w
                            ysize _sc(32)
                            selected _enabled
                            action Function(anishade_tb.set_opt, "enabled", not _enabled)
                        textbutton "Reset All":
                            style "anishade_tb_btn"
                            text_style "anishade_tb_btn_text"
                            xsize _ft_w
                            ysize _sc(32)
                            action Function(anishade_tb.reset_all)
                        textbutton "Done":
                            style "anishade_tb_btn"
                            text_style "anishade_tb_btn_text"
                            xsize _ft_w
                            ysize _sc(32)
                            action Function(anishade_tb.close_editor)


# Lightweight always-shown launcher:
# - Keeps the hotkey active across gameplay, Preferences, Pause Menu, and Main Menu.
# - Shows a sleek "Textbox Editor" button ONLY inside Preferences / Game Menu / Main Menu
#   (completely invisible during gameplay unless the user opts in to the corner button).
# - When clicked from in-game Preferences/Pause Menu, closes the menu so the floating
#   editor opens directly over the live game CG and dialogue textbox!
screen anishade_tb_launcher():
    zorder 900

    key "anishade_textbox_toggle" action Function(anishade_tb.toggle_editor)

    if anishade_tb.pending_open and not anishade_tb.is_in_game_menu():
        timer 0.01 action Function(anishade_tb.consume_pending_open)

    if not renpy.get_screen("anishade_textbox_editor"):
        $ _sc = anishade_tb.sc
        if anishade_tb.in_menu_screen():
            frame:
                style "anishade_tb_header"
                xalign 0.985
                yalign 0.025
                padding (_sc(4), _sc(4))
                if anishade_tb.is_in_game_menu():
                    textbutton ("Textbox Editor (" + anishade_tb.current_hotkey_label() + ")"):
                        style "anishade_tb_btn"
                        text_style "anishade_tb_btn_text"
                        action [Function(anishade_tb.request_open_after_menu), Return()]
                else:
                    textbutton ("Textbox Editor (" + anishade_tb.current_hotkey_label() + ")"):
                        style "anishade_tb_btn"
                        text_style "anishade_tb_btn_text"
                        action Function(anishade_tb.open_editor)
        elif anishade_tb.get_opt("show_corner_btn"):
            textbutton "Aa":
                style "anishade_tb_btn"
                text_style "anishade_tb_btn_text"
                xalign 0.99
                yalign 0.015
                action Function(anishade_tb.open_editor)
'''
