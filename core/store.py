"""Safe, cross-process JSON state helpers for Migaki's config and library files.

All writes take an exclusive advisory lock (a per-path thread lock plus flock on
``<path>.lock``), write to a unique temporary file in the same directory, fsync
it and replace the destination atomically.  Backups rotate so a corrupted file
never destroys the last known-good copy.  Callers that read-modify-write must
use :func:`mutate_json` (or :func:`mutate_games`) so concurrent writers updating
different keys do not clobber each other.
"""
from __future__ import annotations

import contextlib
import copy
import fcntl
import json
import os
import tempfile
import threading
import time

from . import paths

_BACKUP_SLOTS = 5  # .bak plus .bak.1 ... .bak.4
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


class StoreError(RuntimeError):
    """Raised when a state file exists but cannot be parsed safely."""


def require_object(data, path: str):
    """Raise StoreError unless *data* is a top-level JSON object."""
    if not isinstance(data, dict):
        raise StoreError(f"{path}: top-level JSON value must be an object")
    return data


def ensure_object_state(path: str) -> None:
    """Preflight a state file before side effects: valid JSON object or absent."""
    raw, err, _ = _read_raw(path)
    if err is not None:
        raise StoreError(f"{err} — restore {path}.bak or fix the file before continuing")
    if raw is not None:
        require_object(json.loads(raw.decode("utf-8")), path)


def _path_lock(path: str) -> threading.RLock:
    key = os.path.abspath(path)
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = _LOCKS[key] = threading.RLock()
        return lock


@contextlib.contextmanager
def file_lock(path: str, timeout: float = 10.0):
    """Exclusive cross-process + cross-thread lock for *path*."""
    parent = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(parent, exist_ok=True)
    lock_path = path + ".lock"
    with _path_lock(path):
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        deadline = time.monotonic() + timeout
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise StoreError(f"timed out waiting for state lock: {path}")
                    time.sleep(0.02)
            try:
                yield
            finally:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
        finally:
            os.close(fd)


def _read_parsed(path: str) -> tuple[bytes | None, object, str | None, bool]:
    """Return ``(raw_bytes, parsed_obj, parse_error, backup_valid)`` for *path*."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return None, None, None, False
    except OSError as exc:
        return None, None, f"cannot read {path}: {exc}", False
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        bak = path + ".bak"
        backup_valid = False
        if os.path.isfile(bak):
            try:
                with open(bak, "rb") as f:
                    json.loads(f.read().decode("utf-8"))
                backup_valid = True
            except (OSError, UnicodeDecodeError, ValueError):
                backup_valid = False
        return raw, None, f"invalid JSON in {path}: {exc}", backup_valid
    return raw, parsed, None, False


def _read_raw(path: str) -> tuple[bytes | None, str | None, bool]:
    """Return ``(raw_bytes, parse_error, backup_valid)`` for *path*."""
    raw, _parsed, err, backup_valid = _read_parsed(path)
    return raw, err, backup_valid


def read_json_state(path: str, default=None):
    """Inspect *path* without modifying it.

    Returns ``(data, error, backup_available)``; *data* is *default* when the
    file is missing or invalid, so callers can distinguish "absent" from
    "corrupt" and offer explicit recovery instead of silently resetting.
    """
    raw, parsed, err, backup_valid = _read_parsed(path)
    if raw is None or err is not None:
        return copy.deepcopy(default), err, backup_valid
    return parsed, None, backup_valid


def load_backup(path: str, default=None):
    """Load the newest valid ``<path>.bak`` copy, or *default*."""
    bak = path + ".bak"
    try:
        with open(bak, "rb") as f:
            return json.loads(f.read().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return copy.deepcopy(default)


def load_json(path: str, default=None, *, strict: bool = False, recover: bool = False):
    """Load JSON, returning *default* when the file is missing.

    With ``strict=True`` a corrupt existing file raises :class:`StoreError`
    instead of silently returning *default*.  With ``recover=True`` a valid
    ``.bak`` is returned when the main file is corrupt.
    """
    raw, parsed, err, backup_valid = _read_parsed(path)
    if raw is None:
        return copy.deepcopy(default)
    if err is not None:
        if recover and backup_valid:
            return load_backup(path, default)
        if strict:
            raise StoreError(err)
        return copy.deepcopy(default)
    return parsed


def _rotate_backup(path: str, raw: bytes, *, validated: bool = False) -> None:
    """Save validated existing bytes into ``.bak`` and rotate older copies."""
    if not raw:
        return
    if not validated:
        try:
            json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return  # never replace a good backup with a corrupt current file
    bak = path + ".bak"
    try:
        for i in range(_BACKUP_SLOTS - 1, 0, -1):
            src = f"{bak}.{i - 1}" if i > 1 else bak
            dst = f"{bak}.{i}"
            if os.path.isfile(src):
                os.replace(src, dst)
            elif os.path.isfile(dst):
                os.remove(dst)
        # Prefer zero-copy hardlink of the already-fsynced inode; _write_json_locked
        # atomically replaces `path` with a new inode via os.replace().
        linked = False
        if os.path.isfile(path) and not os.path.islink(path):
            parent = os.path.dirname(os.path.abspath(path)) or "."
            tmp_bak = os.path.join(parent, f".{os.path.basename(bak)}.{os.getpid()}.tmp")
            try:
                if os.path.exists(tmp_bak):
                    os.unlink(tmp_bak)
                os.link(path, tmp_bak)
                os.replace(tmp_bak, bak)
                linked = True
            except OSError:
                try:
                    os.unlink(tmp_bak)
                except OSError:
                    pass
        if not linked:
            with open(bak, "wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
    except OSError:
        pass


def _write_json_locked(path: str, data, *, backup: bool = True,
                       existing_raw: bytes | None = None,
                       existing_validated: bool = False,
                       payload: bytes | None = None) -> None:
    parent = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(parent, exist_ok=True)
    if backup:
        if existing_raw is None and os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    existing_raw = f.read()
            except OSError:
                existing_raw = None
        if existing_raw is not None:
            _rotate_backup(path, existing_raw, validated=existing_validated)
    if payload is None:
        payload = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=f".{os.path.basename(path)}.",
                               suffix=".tmp", dir=parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        try:
            dfd = os.open(parent, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_json(path: str, data, *, backup: bool = True) -> None:
    with file_lock(path):
        existing_raw = None
        if backup and os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    existing_raw = f.read()
            except OSError:
                existing_raw = None
        _write_json_locked(path, data, backup=backup, existing_raw=existing_raw)


def mutate_json(path: str, mutator, default=None, *, backup: bool = True):
    """Atomically read-modify-write *path* under an exclusive lock.

    *mutator* receives the freshly loaded object (not a snapshot from an
    earlier read) and mutates it in place.  A corrupt existing file raises
    :class:`StoreError` instead of being overwritten.  Returns the written
    object.
    """
    with file_lock(path):
        raw, parsed, err, _ = _read_parsed(path)
        if raw is None:
            data = copy.deepcopy(default)
        elif err is not None:
            raise StoreError(f"{err} — restore {path}.bak or fix the file before continuing")
        else:
            data = parsed
        mutator(data)
        # A rejected/no-op mutation must neither rewrite the file nor rotate
        # the backup history (and must not create a brand-new state file).
        if raw is None:
            if data == default:
                return data
            payload = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        else:
            payload = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            if payload == raw:
                return data
            try:
                if data == json.loads(raw.decode("utf-8")):
                    return data
            except (UnicodeDecodeError, ValueError):
                pass
        _write_json_locked(
            path, data, backup=backup, existing_raw=raw,
            existing_validated=(raw is not None), payload=payload,
        )
        return data


def load_games():
    doc = load_json(paths.GAMES_JSON, {"games": {}}, strict=True)
    if not isinstance(doc, dict):
        raise StoreError(f"{paths.GAMES_JSON}: top-level JSON value must be an object")
    games = doc.get("games", {})
    return games if isinstance(games, dict) else {}


def save_games(games):
    save_json(paths.GAMES_JSON, {"games": games})


def mutate_games(mutator, *, backup: bool = True):
    doc = mutate_json(
        paths.GAMES_JSON,
        lambda d: _mutate_games_doc(d, mutator),
        {"games": {}},
        backup=backup,
    )
    games = doc.get("games", {})
    return games if isinstance(games, dict) else {}


def _mutate_games_doc(doc, mutator):
    if not isinstance(doc, dict):
        raise StoreError(f"{paths.GAMES_JSON}: top-level JSON value must be an object")
    games = doc.get("games")
    if games is None:
        games = doc["games"] = {}
    if not isinstance(games, dict):
        raise StoreError(f"{paths.GAMES_JSON}: 'games' must be an object")
    mutator(games)


def load_config():
    doc = load_json(paths.CONFIG_JSON, {}, strict=True)
    return doc if isinstance(doc, dict) else {}


def save_config(cfg):
    save_json(paths.CONFIG_JSON, cfg)


def mutate_config(mutator, *, backup: bool = True):
    doc = mutate_json(paths.CONFIG_JSON, mutator, {}, backup=backup)
    return doc if isinstance(doc, dict) else {}


def add_game(data):
    holder = {}

    def _add(games):
        gid = unique_id(games, slugify(data.get("name", "")))
        games[gid] = data
        holder["gid"] = gid

    mutate_games(_add)
    return holder["gid"]


def new_game(games, data):
    """Atomically add *data* (kept for legacy callers; ignores stale snapshot)."""
    return add_game(data)


def update_game(games, gid, data):
    def _update(items):
        items[gid] = data

    mutate_games(_update)


def remove_game(gid):
    def _remove(games):
        games.pop(gid, None)

    mutate_games(_remove)


def unique_id(games, base):
    base = base or "game"
    gid, n = base, 2
    while gid in games:
        gid = f"{base}-{n}"
        n += 1
    return gid
