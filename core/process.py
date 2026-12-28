import os
import re
import signal
import subprocess
import time

from . import paths


def stray_token(game):
    """Token identifying this game's processes: the full path when available
    (distinguishes same-basename games); callers may also pass a basename."""
    path = str(game.get("path", "") or "").strip()
    if path:
        return path
    return ""


def stray_pattern(token):
    """Regex matching *token* in argv, escaping regex metas and matching both
    Unix and Wine path separators."""
    if not token:
        return ""
    if "/" in token or "\\" in token:
        parts = [p for p in re.split(r"[\\/]+", token) if p]
        pat = r"[\\/]".join(re.escape(p) for p in parts)
        pat += r"(?:[\\/]|$|[\s'\"])"
    elif re.search(r"\s", token):
        pat = re.escape(token)
    else:
        pat = r"[\\/]" + re.escape(token) + r"(?:$|[\s'\"])"
    if pat and pat[0].isalnum():
        pat = "[" + pat[0] + "]" + pat[1:]
    return pat


def _ancestor_pids():
    spared = {os.getpid()}
    pid = os.getpid()
    for _ in range(64):
        try:
            with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
                data = f.read()
            ppid = int(data.rpartition(")")[2].split()[1])
        except (OSError, ValueError, IndexError):
            break
        if ppid <= 1 or ppid in spared:
            break
        spared.add(ppid)
        pid = ppid
    return spared


def _is_nw_runtime(pid, raw_cmd=None):
    """True only for NW.js/Electron processes whose cwd may identify the game.
    Guards against unrelated editors/terminals opened in the game directory."""
    names = {"nw", "nwjs", "nw.exe", "nwjs.exe", "electron", "electron.exe"}
    if raw_cmd is None:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                raw_cmd = f.read()
        except OSError:
            raw_cmd = b""
    argv0 = raw_cmd.split(b"\x00", 1)[0].decode("utf-8", "replace") if raw_cmd else ""
    argv0_norm = argv0.replace("\\", "/").lower()
    if argv0_norm:
        if os.path.basename(argv0_norm) in names or "/rpgmaker-linux/" in argv0_norm:
            return True
    try:
        with open(f"/proc/{pid}/comm", encoding="utf-8", errors="replace") as f:
            comm = f.read().strip().lower()
    except OSError:
        comm = ""
    if comm in names:
        return True
    try:
        exe = os.readlink(f"/proc/{pid}/exe")
    except OSError:
        exe = ""
    if exe:
        exe_norm = exe.replace("\\", "/").lower()
        if os.path.basename(exe_norm) in names or "/rpgmaker-linux/" in exe_norm:
            return True
    return False


def find_strays(token):
    """PIDs matching token in argv, or NW.js/Electron processes whose cwd is
    the game directory (launcher changes cwd without keeping the path in argv).
    Never raises."""
    pat = stray_pattern(token)
    if not pat:
        return []
    token_path = token if ("/" in token or "\\" in token) else ""
    real_token = os.path.realpath(token_path) if token_path else ""
    check_cwd = bool(real_token and os.path.isdir(real_token))
    me = os.getpid()
    try:
        regex = re.compile(pat)
    except re.error:
        regex = None
    found: list[int] = []
    try:
        entries = [e for e in os.listdir("/proc") if e.isdigit()]
    except OSError:
        return []
    for entry in entries:
        pid = int(entry)
        if pid == me:
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                raw_cmd = f.read()
        except OSError:
            continue
        if not raw_cmd:
            continue
        cmd = raw_cmd.replace(b"\x00", b" ").decode("utf-8", "replace")
        matched = bool(regex is not None and regex.search(cmd))
        if not matched and check_cwd and _is_nw_runtime(pid, raw_cmd=raw_cmd):
            try:
                cwd = os.readlink(f"/proc/{pid}/cwd")
                if os.path.realpath(cwd) == real_token:
                    matched = True
            except OSError:
                pass
        if matched:
            found.append(pid)
    return found


def kill_strays(token, grace=2.0):
    """TERM, grace wait (polling early exit), then KILL leftovers. Never kills
    ancestors. Returns True if anything was found."""
    spared = _ancestor_pids()
    pids = [p for p in find_strays(token) if p not in spared]
    if not pids:
        return False
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + max(0.0, float(grace))
    while time.monotonic() < deadline:
        if not any(_pid_alive(p) for p in pids):
            return True
        time.sleep(0.05)
    for pid in pids:
        if not _pid_alive(pid):
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    return True


# Wine/Proton infrastructure processes can legitimately outlive a single game
# session inside a shared prefix; they must not count as "another session"
# when deciding whether a wineserver may be stopped.
_WINE_INFRA_NAMES = frozenset({
    "wineserver", "wineserver64", "services.exe", "winedevice.exe",
    "svchost.exe", "plugplay.exe", "explorer.exe", "rpcss.exe",
    "tabtip.exe", "conhost.exe", "wineboot.exe", "winedbg.exe",
    "wine", "wine64", "wineloader", "wine-preloader",
    "wine64-preloader",
})


def _iter_pids():
    try:
        entries = [e for e in os.listdir("/proc") if e.isdigit()]
    except OSError:
        return []
    return [int(e) for e in entries]


def _proc_argv(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            raw = f.read()
    except OSError:
        return []
    if not raw:
        return []
    parts = raw.split(b"\x00")
    if parts and parts[-1] == b"":
        parts.pop()
    return [p.decode("utf-8", "replace") for p in parts]


def _proc_environ(pid):
    try:
        with open(f"/proc/{pid}/environ", "rb") as f:
            raw = f.read()
    except OSError:
        return {}
    env = {}
    for item in raw.split(b"\x00"):
        if b"=" not in item:
            continue
        key, _, val = item.partition(b"=")
        env[key.decode("utf-8", "replace")] = val.decode("utf-8", "replace")
    return env


def _proc_name(pid):
    try:
        with open(f"/proc/{pid}/comm", encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def _proc_ppid(pid):
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            data = f.read()
        return int(data.rpartition(")")[2].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def _pid_alive(pid):
    """False for gone processes and zombies."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            data = f.read()
        state = data.rpartition(")")[2].split()[0]
        return state != "Z"
    except (OSError, IndexError):
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def _argv_basename(arg):
    return str(arg or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].lower()


def _argv_option(argv, name):
    for i, arg in enumerate(argv):
        if arg == name and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith(name + "="):
            return arg[len(name) + 1:]
    return None


def _pid_prefix_state(pid, prefix, argv=None):
    """True/False when the process is tied to *prefix*, None when unknown."""
    if not prefix:
        return None
    rp = os.path.realpath(os.path.expanduser(str(prefix)))
    env = _proc_environ(pid)
    if "WINEPREFIX" in env:
        try:
            return os.path.realpath(env["WINEPREFIX"]) == rp
        except (OSError, ValueError):
            return False
    raw = " ".join(argv if argv is not None else _proc_argv(pid))
    if prefix in raw or rp in raw:
        return True
    return None


def _descendants(roots):
    if not roots:
        return set()
    parent_map = {}
    children = {}
    for pid in _iter_pids():
        ppid = _proc_ppid(pid)
        parent_map[pid] = ppid
        if ppid is not None:
            children.setdefault(ppid, []).append(pid)
    found = set()
    stack = list(roots)
    while stack:
        pid = stack.pop()
        for child in children.get(pid, ()):
            if child not in found:
                found.add(child)
                stack.append(child)
    return found


def session_stray_pids(exe_path="", gameid="", prefix="",
                       *, include_spared=False):
    """PIDs belonging to one game session.

    Matching is scoped by the full game executable path (Unix or Wine
    separators, or the process cwd). Descendants of matched processes are
    included; self and ancestors are spared unless *include_spared* is true.
    Never raises.
    """
    matched = set()
    exe = str(exe_path or "")
    if exe and not os.path.isabs(exe) and not re.match(r"^[A-Za-z]:[\\/]", exe):
        exe = os.path.abspath(exe)
    if exe:
        try:
            matched.update(find_strays(exe))
        except Exception:
            pass
    me = os.getpid()
    spared = _ancestor_pids()
    direct_ancestors = matched & spared
    for child in _descendants(matched - spared):
        name = (_proc_name(child) or "").lower()
        if name in _WINE_INFRA_NAMES:
            continue
        if not _pid_alive(child):
            continue
        matched.add(child)
    matched -= spared
    if include_spared:
        matched |= direct_ancestors
    matched.discard(me)
    return sorted(matched)


def kill_session_strays(exe_path="", gameid="", prefix="",
                        grace=2.0, kill_wait=1.0):
    """Stop only one game session's processes (never self/ancestors).
    Returns ``{"found": [...], "killed": [...], "remaining": [...]}``.
    """
    spared = _ancestor_pids()
    found = [p for p in session_stray_pids(
        exe_path, gameid=gameid, prefix=prefix,
        include_spared=True) if p not in spared]
    if not found:
        return {"found": [], "killed": [], "remaining": []}
    killed = []
    for pid in found:
        try:
            os.kill(pid, signal.SIGTERM)
            killed.append(pid)
        except OSError:
            pass
    deadline = time.monotonic() + max(0.0, float(grace))
    while time.monotonic() < deadline:
        if not any(_pid_alive(p) for p in found):
            break
        time.sleep(0.05)
    for pid in found:
        if _pid_alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    deadline = time.monotonic() + max(0.0, float(kill_wait))
    while time.monotonic() < deadline:
        if not any(_pid_alive(p) for p in found):
            break
        time.sleep(0.05)
    remaining = session_stray_pids(exe_path, gameid=gameid, prefix=prefix)
    return {"found": found, "killed": killed, "remaining": remaining}


def prefix_has_other_session(prefix, ignore_pids=()):
    """True when a non-Wine-infrastructure process tied to *prefix* is alive
    (e.g. another game using a shared prefix). Used to avoid ``wineserver -k``
    killing someone else's session."""
    if not prefix:
        return False
    rp = os.path.realpath(os.path.expanduser(str(prefix)))
    ignored = set(_ancestor_pids()) | set(int(p) for p in (ignore_pids or ()))
    for pid in _iter_pids():
        if pid in ignored:
            continue
        try:
            with open(f"/proc/{pid}/environ", "rb") as f:
                raw = f.read()
        except OSError:
            continue
        if b"WINEPREFIX=" not in raw:
            continue
        wp = ""
        for item in raw.split(b"\x00"):
            if item.startswith(b"WINEPREFIX="):
                wp = item[11:].decode("utf-8", "replace")
                break
        if not wp:
            continue
        try:
            if os.path.realpath(wp) != rp:
                continue
        except (OSError, ValueError):
            continue
        if not _pid_alive(pid):
            continue
        argv = _proc_argv(pid)
        names = {
            (_proc_name(pid) or "").lower(),
            _argv_basename(argv[0]) if argv else "",
        }
        names.update(_argv_basename(a) for a in argv if a)
        if names & _WINE_INFRA_NAMES:
            continue
        return True
    return False


def wineserver_safe_to_kill(prefix, ignore_pids=()):
    return not prefix_has_other_session(prefix, ignore_pids=ignore_pids)


def kill_group(proc, sig):
    """Signal a runner's whole process group (the wrapper plus the gamescope
    pipeline it started). Returns True if a live group was signaled."""
    try:
        if proc is None or proc.poll() is not None:
            return False
        os.killpg(os.getpgid(proc.pid), sig)
        return True
    except (OSError, ProcessLookupError):
        return False


def stop_session(game_path, timeout=90, runner="proton", gid=""):
    """End a game session and clean up its stray processes.
    Returns ``{"ok": bool, "error": str}``; failures/timeouts are never swallowed."""
    error = ""
    if runner == "rpgmaker":
        try:
            gamedir = game_path if os.path.isdir(game_path) else os.path.dirname(game_path)
            cmd = [os.path.join(paths.SCRIPTS_DIR, "rpgmaker-migaki.sh"),
                   "--stop", "--gamepath", gamedir]
            if gid:
                cmd += ["--gameid", gid]
            res = subprocess.run(cmd, timeout=timeout, capture_output=True, text=True)
            if res.returncode != 0:
                detail = (res.stderr or res.stdout or "").strip().splitlines()
                error = detail[-1] if detail else f"session stop failed (exit {res.returncode})"
        except subprocess.TimeoutExpired:
            error = f"session stop timed out after {timeout}s"
        except (OSError, subprocess.SubprocessError) as exc:
            error = str(exc)
    else:
        res = kill_session_strays(game_path, gameid=gid)
        if res.get("remaining"):
            error = "game processes still running after stop"
    return {"ok": not error, "error": error}
