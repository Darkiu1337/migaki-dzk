"""Per-game FreeDesktop `.desktop` shortcut creation, status, and safe removal (E5)."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from . import library, paths

MARKER_PREFIX = "X-Migaki-GameId="


def _default_apps_dir() -> Path:
    xdg_data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return Path(xdg_data) / "applications"


def desktop_path_for(gid: str, *, apps_dir: str | Path | None = None) -> Path:
    base = Path(apps_dir) if apps_dir is not None else _default_apps_dir()
    return base / f"migaki-game-{library.sanitize_id(gid, 'game')}.desktop"


def _escape_desktop_value(value: str) -> str:
    s = str(value or "").replace("\r", " ").replace("\n", " ")
    s = "".join(ch for ch in s if ord(ch) >= 32 and ord(ch) != 127)
    s = s.replace("\\", "\\\\")
    return s.strip()


def _quote_exec_arg(arg: str) -> str:
    # FreeDesktop Desktop Entry Spec: string unescaping (`\\` -> `\`) happens BEFORE Exec= parsing.
    s = str(arg or "").replace("\r", "").replace("\n", "").replace("%", "%%")
    needs_quote = any(c in s for c in ' \t"\'\\><~|&;$*?#()`')
    if not needs_quote:
        return s
    quoted = s.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    # Second layer: Desktop Entry string escaping for backslashes inside the value.
    escaped = quoted.replace("\\", "\\\\")
    return f'"{escaped}"'


def _is_managed_by(path: Path, gid: str) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    want = f"{MARKER_PREFIX}{gid}"
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip() == want:
                return True
    except OSError:
        return False
    return False


def _refresh_desktop_db(apps_dir: Path) -> None:
    tool = shutil.which("update-desktop-database")
    if not tool:
        return
    try:
        subprocess.run([tool, str(apps_dir)], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


def desktop_entry_status(gid: str, *, apps_dir: str | Path | None = None) -> dict:
    p = desktop_path_for(gid, apps_dir=apps_dir)
    exists = p.is_file() and not p.is_symlink()
    managed = _is_managed_by(p, gid) if exists else False
    return {"ok": True, "gid": gid, "exists": exists, "managed": managed, "path": str(p)}


def create_desktop_entry(
    gid: str,
    game: dict,
    *,
    apps_dir: str | Path | None = None,
    icon_path: str | None = None,
) -> dict:
    id_err = library.validate_id(gid)
    if id_err:
        return {"ok": False, "error": id_err}
    if not isinstance(game, dict):
        return {"ok": False, "error": f"Unknown game id '{gid}'."}
    if library.is_archived(game):
        return {"ok": False, "error": "Cannot create a desktop shortcut for an archived game."}

    base = Path(apps_dir) if apps_dir is not None else _default_apps_dir()
    base.mkdir(parents=True, exist_ok=True)
    dest = desktop_path_for(gid, apps_dir=base)
    if dest.exists() and not _is_managed_by(dest, gid):
        return {"ok": False, "error": "Existing .desktop file is not managed by Migaki."}

    name = _escape_desktop_value(str(game.get("name") or gid)) or gid
    launcher = os.path.join(paths.SCRIPTS_DIR, "migaki")
    exec_line = f"{_quote_exec_arg(launcher)} launch {_quote_exec_arg(gid)}"

    resolved_icon = "migaki"
    if icon_path and os.path.isfile(icon_path):
        resolved_icon = _escape_desktop_value(os.path.abspath(icon_path))
    else:
        for ext in ("png", "jpg", "jpeg", "webp", "ico"):
            cand = os.path.join(paths.ICON_CACHE, f"{library.sanitize_id(gid, 'game')}.{ext}")
            if os.path.isfile(cand):
                resolved_icon = _escape_desktop_value(cand)
                break

    content = "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        f"Name={name}",
        f"Exec={exec_line}",
        f"Icon={resolved_icon}",
        "Terminal=false",
        "Categories=Game;",
        f"{MARKER_PREFIX}{gid}",
        "",
    ])
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(base))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, dest)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    if apps_dir is None:
        _refresh_desktop_db(base)
    return {"ok": True, "gid": gid, "path": str(dest), "exists": True, "managed": True}


def remove_desktop_entry(gid: str, *, apps_dir: str | Path | None = None) -> dict:
    base = Path(apps_dir) if apps_dir is not None else _default_apps_dir()
    dest = desktop_path_for(gid, apps_dir=base)
    if not dest.exists():
        return {"ok": True, "gid": gid, "removed": False, "path": str(dest)}
    if not _is_managed_by(dest, gid):
        return {"ok": False, "error": "Existing .desktop file is not managed by Migaki."}
    try:
        dest.unlink()
    except OSError as exc:
        return {"ok": False, "error": f"Could not remove desktop shortcut: {exc}"}
    if apps_dir is None:
        _refresh_desktop_db(base)
    return {"ok": True, "gid": gid, "removed": True, "path": str(dest)}
