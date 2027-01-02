"""Shared state, backup, hashing, and asset-loading helpers for `core/tools_*.py`."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

from . import fs_safe, paths, store as _store
from .library import slugify

ASSETS_DIR = Path(__file__).resolve().parent / "assets"

sha256_bytes = fs_safe.sha256_bytes
sha256_file = fs_safe.sha256_file
atomic_write = fs_safe.atomic_write_bytes


@lru_cache(maxsize=32)
def load_asset(filename: str) -> str:
    """Read an embedded tool script/plugin template from `core/assets/` once."""
    return (ASSETS_DIR / filename).read_text(encoding="utf-8")


def rel_path(path: str | Path, base: str | Path) -> str:
    try:
        return Path(path).relative_to(Path(base)).as_posix()
    except ValueError:
        return str(path)


def game_key(game_dir: str | Path, game_id: str = "") -> str:
    if game_id:
        return slugify(str(game_id))
    return slugify(Path(game_dir).name)


def backups_root(backup_dir: str | Path | None = None) -> Path:
    return Path(backup_dir) if backup_dir else Path(paths.BACKUPS_DIR)


def backup_file(
    source: str | Path,
    root: Path,
    slug: str,
    filename: str | None = None,
) -> str:
    """Copy *source* to `<root>/<slug>/<filename>.bak` once, returning its path."""
    src = Path(source)
    if not src.is_file():
        return ""
    dest_dir = root / slug
    dest = dest_dir / ((filename or src.name) + ".bak")
    if dest.is_file():
        return str(dest)
    dest_dir.mkdir(parents=True, exist_ok=True)
    atomic_write(dest, src.read_bytes())
    return str(dest)


def state_path(override: str | Path | None) -> Path:
    return Path(override) if override else Path(paths.TOOLS_STATE_JSON)


def load_state(override: str | Path | None) -> dict:
    try:
        with open(state_path(override), encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def save_state(override: str | Path | None, data: dict) -> None:
    _store.save_json(str(state_path(override)), data, backup=True)


def mutate_state(override: str | Path | None, mutator) -> dict:
    path = str(state_path(override))

    def _apply(data):
        _store.require_object(data, path)
        mutator(data)

    return _store.mutate_json(path, _apply, {}, backup=True)
