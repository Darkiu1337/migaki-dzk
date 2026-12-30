import json
import os
import shutil
import subprocess
import tempfile

from . import paths

ICON_CACHE = paths.ICON_CACHE
ICON_EXTS = (".png", ".ico", ".jpg", ".jpeg", ".webp")
COVER_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def _icon_cache_dir():
    env = os.environ.get("MIGAKI_ICON_CACHE")
    if env:
        return env
    return ICON_CACHE


def _sniff_raster_ext(path):
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError:
        return ""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    return ""


def _rpgmaker_web_root(game_dir):
    try:
        from . import detect
        wr = detect.find_rpgmaker_web_root(game_dir)
        if wr is not None:
            return wr[0]
    except Exception:
        pass
    return ""


def _manifest_icon(game_dir):
    web_root = _rpgmaker_web_root(game_dir)
    manifests = [os.path.join(game_dir, "package.json"),
                 os.path.join(game_dir, "www", "package.json")]
    if web_root:
        manifests.insert(0, os.path.join(web_root, "package.json"))
    seen = set()
    for mf in manifests:
        rp = os.path.realpath(mf)
        if rp in seen:
            continue
        seen.add(rp)
        try:
            with open(mf) as f:
                data = json.load(f)
            icon = data.get("window", {}).get("icon") or data.get("icon")
        except (OSError, ValueError):
            continue
        if not icon or not isinstance(icon, str):
            continue
        icon_cands = [os.path.join(game_dir, icon),
                      os.path.join(game_dir, "www", os.path.basename(icon))]
        if web_root:
            icon_cands.insert(0, os.path.join(web_root, icon))
            icon_cands.append(os.path.join(web_root, "icon", os.path.basename(icon)))
        for cand in icon_cands:
            if os.path.isfile(cand):
                return cand
    return None


def _exe_of(game_dir):
    try:
        for fn in sorted(os.listdir(game_dir)):
            if fn.lower().endswith(".exe"):
                return os.path.join(game_dir, fn)
    except OSError:
        pass
    return None


def cached_icon(gid):
    """Existing cached icon path, or None. Never extracts — safe to call on
    the GUI thread (extraction may run icoextract)."""
    from . import library
    if library.validate_id(gid) is not None:
        return None
    cache_dir = _icon_cache_dir()
    for ext in ICON_EXTS:
        hit = os.path.join(cache_dir, gid + ext)
        if os.path.isfile(hit):
            return hit
    return None


def promote_cover_as_icon(cover_path, gid):
    """Copy a local raster cover image into ICON_CACHE for *gid*, replacing any
    prior cached icon formats atomically."""
    from . import library
    err = library.validate_id(gid)
    if err is not None:
        raise ValueError(err)
    if not cover_path or not isinstance(cover_path, str):
        raise ValueError("Cover path is empty.")
    src = os.path.realpath(os.path.expanduser(cover_path))
    ext = os.path.splitext(src)[1].lower()
    if ext not in COVER_EXTS:
        raise ValueError(f"Unsupported cover format '{ext}' (expected PNG, JPG or WEBP).")
    if not os.path.isfile(src):
        raise ValueError("Cover image file does not exist.")
    sniffed = _sniff_raster_ext(src)
    if not sniffed:
        raise ValueError("Cover file is not a valid PNG, JPG or WEBP image.")
    cache_dir = _icon_cache_dir()
    os.makedirs(cache_dir, exist_ok=True)
    root = os.path.realpath(cache_dir)
    dst = os.path.realpath(os.path.join(root, gid + sniffed))
    if os.path.commonpath([root, dst]) != root:
        raise ValueError("Invalid icon destination path.")
    fd, tmp = tempfile.mkstemp(prefix=".icon.", suffix=sniffed, dir=root)
    os.close(fd)
    try:
        shutil.copyfile(src, tmp)
        os.chmod(tmp, 0o644)
        for old_ext in ICON_EXTS:
            old_path = os.path.realpath(os.path.join(root, gid + old_ext))
            if (
                old_ext != sniffed
                and os.path.commonpath([root, old_path]) == root
                and os.path.isfile(old_path)
            ):
                try:
                    os.unlink(old_path)
                except OSError:
                    pass
        os.replace(tmp, dst)
        return dst
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def find_local_icon_source(runner, path):
    """Return ``(kind, source_path)`` for a genuine local game icon, or None.

    Never inspects ICON_CACHE, so callers can distinguish real local icons from
    previously promoted provider covers.
    """
    if not path or not str(path).strip():
        return None
    if runner == "proton" and path.lower().endswith(".exe"):
        return ("exe", path) if os.path.isfile(path) else None
    if runner in ("rpgmaker", "native"):
        base = path if os.path.isdir(path) else os.path.dirname(path)
        if not base or not os.path.isdir(base):
            return None
        web_root = _rpgmaker_web_root(base)
        cands = [_manifest_icon(base)]
        if web_root:
            cands.append(os.path.join(web_root, "icon", "icon.png"))
        cands.extend([
            os.path.join(base, "icon", "icon.png"),
            os.path.join(base, "icon.png"),
            os.path.join(base, "icon.ico"),
            os.path.join(base, "game", "icon.png"),
        ])
        for cand in cands:
            if cand and os.path.isfile(cand):
                return ("img", cand)
        exe = _exe_of(base)
        if exe and os.path.isfile(exe):
            return ("exe", exe)
    return None


def resolve_local_icon(runner, path, gid):
    """Extract/copy ONLY a genuine local game icon into ICON_CACHE atomically,
    removing any prior cached icons of other extensions, or return None."""
    from . import library
    if library.validate_id(gid) is not None:
        return None
    src = find_local_icon_source(runner, path)
    if src is None:
        return None
    cache_dir = _icon_cache_dir()
    os.makedirs(cache_dir, exist_ok=True)
    root = os.path.realpath(cache_dir)
    kind, spath = src
    if kind == "img":
        ext = os.path.splitext(spath)[1].lower()
        if ext not in COVER_EXTS and ext != ".ico":
            return None
    else:
        if shutil.which("icoextract") is None:
            return None
        ext = ".ico"

    dst = os.path.realpath(os.path.join(root, gid + ext))
    if os.path.commonpath([root, dst]) != root:
        return None
    fd, tmp = tempfile.mkstemp(prefix=".icon.", suffix=ext, dir=root)
    os.close(fd)
    try:
        if kind == "img":
            shutil.copyfile(spath, tmp)
        else:
            subprocess.run(["icoextract", spath, tmp], timeout=30,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=True)
            if not os.path.isfile(tmp) or os.path.getsize(tmp) == 0:
                return None
        os.chmod(tmp, 0o644)
        for old_ext in ICON_EXTS:
            old_path = os.path.realpath(os.path.join(root, gid + old_ext))
            if (
                old_ext != ext
                and os.path.commonpath([root, old_path]) == root
                and os.path.isfile(old_path)
            ):
                try:
                    os.unlink(old_path)
                except OSError:
                    pass
        os.replace(tmp, dst)
        return dst
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def resolve_icon(runner, path, gid):
    """Usable image path for the game (cached), or None for fallback.
    Sources: exe-embedded icon (icoextract) for proton titles; manifest art,
    then sibling exe, for rpgmaker/native titles. Cached icons survive
    unplugged drives (see docs/limits.md). Blocking: call off the GUI
    thread when the icon may be uncached."""
    from . import library
    if library.validate_id(gid) is not None:
        return None
    cache_dir = _icon_cache_dir()
    os.makedirs(cache_dir, exist_ok=True)
    hit = cached_icon(gid)
    if hit:
        return hit
    return resolve_local_icon(runner, path, gid)
