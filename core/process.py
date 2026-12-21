import json
import os
import re
import signal
import subprocess
import sys
import time

from . import paths, store, system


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


def _is_nw_runtime(pid):
    """True only for NW.js/Electron processes whose cwd may identify the game.
    Guards against unrelated editors/terminals opened in the game directory."""
    names = {"nw", "nwjs", "nw.exe", "nwjs.exe", "electron", "electron.exe"}
    try:
        with open(f"/proc/{pid}/comm", encoding="utf-8", errors="replace") as f:
            comm = f.read().strip().lower()
    except OSError:
        comm = ""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            raw = f.read()
        argv0 = raw.split(b"\x00", 1)[0].decode("utf-8", "replace")
    except OSError:
        argv0 = ""
    try:
        exe = os.readlink(f"/proc/{pid}/exe")
    except OSError:
        exe = ""
    bases = {
        comm,
        os.path.basename(argv0.replace("\\", "/")).lower(),
        os.path.basename(exe.replace("\\", "/")).lower(),
    }
    if bases & names:
        return True
    for path in (argv0, exe):
        if path and "/rpgmaker-linux/" in path.replace("\\", "/").lower():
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
        cmd = raw_cmd.replace(b"\x00", b" ").decode("utf-8", "replace")
        matched = bool(regex is not None and regex.search(cmd))
        if not matched and check_cwd and _is_nw_runtime(pid):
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


def session_stray_pids(exe_path="", vbs_id="", gameid="", prefix="",
                       *, include_spared=False):
    """PIDs belonging to one VN/RPG Maker translation session.

    Matching is scoped by the full game executable path (Unix or Wine
    separators, or the process cwd), the per-game ``<id>.vbs`` hook script,
    the Tyrano hook's exact ``--gameid`` and Textractor under *prefix*.
    Descendants of matched processes are included; self and ancestors are
    spared unless *include_spared* is true. Never raises.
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
    vbs_name = str(vbs_id or "").strip().lower()
    if vbs_name and not vbs_name.endswith(".vbs"):
        vbs_name += ".vbs"
    gid = str(gameid or "")
    me = os.getpid()
    for pid in _iter_pids():
        if pid == me:
            continue
        argv = _proc_argv(pid)
        if not argv:
            continue
        bases = {_argv_basename(a) for a in argv if a}
        if vbs_name and any(_argv_basename(a) == vbs_name for a in argv) \
                and ("wscript.exe" in bases or "wscript" in bases):
            matched.add(pid)
        if gid and "tyrano_hook.py" in bases \
                and _argv_option(argv, "--gameid") == gid:
            matched.add(pid)
        if prefix and ("textractor.exe" in bases or "textractorcli.exe" in bases):
            state = _pid_prefix_state(pid, prefix, argv)
            # Unknown (no WINEPREFIX env and no prefix in argv) still belongs
            # to the single active session; an explicit different prefix does not.
            if state is not False:
                matched.add(pid)
    spared = _ancestor_pids()
    direct_ancestors = matched & spared
    # Descendants are only collected from non-spared roots so a spared
    # ancestor (e.g. a wrapper whose argv mentions the game) can never drag
    # unrelated sibling processes into the kill set.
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


def kill_session_strays(exe_path="", vbs_id="", gameid="", prefix="",
                        grace=2.0, kill_wait=1.0):
    """Stop only one VN/RPG Maker session's processes (never self/ancestors).
    Returns ``{"found": [...], "killed": [...], "remaining": [...]}``.
    """
    spared = _ancestor_pids()
    found = [p for p in session_stray_pids(
        exe_path, vbs_id=vbs_id, gameid=gameid, prefix=prefix,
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
    remaining = session_stray_pids(
        exe_path, vbs_id=vbs_id, gameid=gameid, prefix=prefix)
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
        env = _proc_environ(pid)
        wp = env.get("WINEPREFIX")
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


def bridge_ws_url(url="ws://127.0.0.1:6677"):
    """Local bridge URL with the shared token query when available."""
    try:
        if paths.TRANSLATE_DIR not in sys.path:
            sys.path.insert(0, paths.TRANSLATE_DIR)
        from ws_bridge import authenticated_ws_url
        return authenticated_ws_url(url)
    except Exception:
        return url


def translate_bridge_ok(url="ws://127.0.0.1:6677"):
    """True when something answers :6677 with an authenticated ws handshake.
    Never probe with bare TCP: the stock bridge panics on non-handshakes
    (see docs/translate.md)."""
    try:
        import websocket
        ws = websocket.create_connection(bridge_ws_url(url), timeout=3, suppress_origin=True)
        ws.close()
        return True
    except Exception:
        return False


_TEXTBOX_CMDLINE_RE = re.compile(r"textbox\.py --start-workers")


def textbox_pids():
    """PIDs of a running textbox backend (workers = owns the translator)."""
    me = os.getpid()
    found = []
    for pid in _iter_pids():
        if pid == me:
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\x00", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if _TEXTBOX_CMDLINE_RE.search(cmd):
            found.append(str(pid))
    return found


def _translate_config_path():
    return os.environ.get("MIGAKI_TRANSLATE_CONFIG") or os.path.join(
        paths.TRANSLATE_DIR, "config.json")


def translate_cdp_profile():
    """(full path, basename) of the isolated translator-browser profile.
    Never the real browser profile — automation always gets its own dir."""
    try:
        with open(_translate_config_path(), encoding="utf-8") as f:
            prof = (json.load(f) or {}).get("brave_profile", "")
    except (OSError, ValueError):
        prof = ""
    prof = os.path.expanduser(os.path.expandvars(
        prof or "~/.cache/vn-translate/brave-cdp-profile"))
    base = os.path.basename(prof.rstrip("/")) or "brave-cdp-profile"
    return prof, base


def textbox_brave_pattern():
    """pkill -f pattern matching ONLY translator browsers: the isolated
    profile marker in the cmdline, whatever the binary."""
    _, base = translate_cdp_profile()
    esc = "".join(("\\" + ch) if ch in ".+*?()[]{}^$|\\" else ch for ch in base)
    if esc and esc[0].isalnum():
        return f"user-data-dir=[^ ]*[{esc[0]}]{esc[1:]}"
    return f"user-data-dir=[^ ]*{esc}"


_BLOCKED_PROFILE_ROOTS = (
    "~/.config/BraveSoftware", "~/.config/brave", "~/.config/Brave-Browser",
    "~/.config/chromium", "~/.config/google-chrome",
    "~/.config/google-chrome-beta", "~/.config/microsoft-edge",
    "~/.config/vivaldi", "~/.config/opera",
)


def is_safe_automation_profile(path):
    """False for a real browser profile (or a bare home/config/cache root).
    Automation may only touch its own isolated --user-data-dir."""
    if not path:
        return False
    p = os.path.realpath(os.path.expanduser(path))
    home = os.path.expanduser("~")
    for blocked in _BLOCKED_PROFILE_ROOTS:
        rb = os.path.realpath(os.path.expanduser(blocked))
        if p == rb or p.startswith(rb + os.sep):
            return False
    for root in (home, os.path.join(home, ".config"), os.path.join(home, ".cache")):
        if p == os.path.realpath(root):
            return False
    return True


def translate_cdp_port():
    try:
        with open(_translate_config_path(), encoding="utf-8") as f:
            return int((json.load(f) or {}).get("debugport", 9222))
    except (OSError, ValueError, TypeError):
        return 9222


def purge_browser_session(profile=None):
    """Drop the isolated browser's session files so a fresh launch can never
    session-restore a pile of DeepL tabs (docs/translate.md). Guarded."""
    prof = profile or translate_cdp_profile()[0]
    if not is_safe_automation_profile(prof):
        return False
    import shutil
    default = os.path.join(os.path.expanduser(prof), "Default")
    removed = False
    for name in ("Current Session", "Current Tabs", "Last Session", "Last Tabs"):
        f = os.path.join(default, name)
        if os.path.isfile(f):
            try:
                os.remove(f)
                removed = True
            except OSError:
                pass
    sessions = os.path.join(default, "Sessions")
    if os.path.isdir(sessions):
        try:
            shutil.rmtree(sessions)
            removed = True
        except OSError:
            pass
    return removed


def _browser_is_ours(profile, port):
    """True only when a live process was started with BOTH our isolated
    --user-data-dir and the CDP port (so a user's own browser is never hit)."""
    rp = os.path.realpath(os.path.expanduser(profile))
    user_arg = f"--user-data-dir={rp}"
    port_arg = f"--remote-debugging-port={port}"
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return False
    for pid in pids:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmd = f.read().decode("utf-8", "replace")
        except OSError:
            continue
        if user_arg in cmd and port_arg in cmd:
            return True
    return False


def close_translator_browser(timeout=4):
    """Close the translator browser's tabs and exit it cleanly (no session
    restore), never touching a browser that isn't ours. Never raises."""
    port = translate_cdp_port()
    profile = translate_cdp_profile()[0]
    if not is_safe_automation_profile(profile) or not _browser_is_ours(profile, port):
        return False
    try:
        import requests
        import websocket
        ver = requests.get(f"http://127.0.0.1:{port}/json/version", timeout=2).json()
        targets = requests.get(f"http://127.0.0.1:{port}/json/list", timeout=2).json()
        if not _browser_is_ours(profile, port):  # recheck after the probes
            return False
        ws = websocket.create_connection(ver["webSocketDebuggerUrl"], timeout=3)
        for t in targets:
            if t.get("type") == "page" and t.get("id"):
                ws.send(json.dumps({"id": 1, "method": "Target.closeTarget",
                                    "params": {"targetId": t["id"]}}))
                try:
                    ws.recv()
                except Exception:
                    pass
        ws.send(json.dumps({"id": 2, "method": "Browser.close"}))
        try:
            ws.recv()
        except Exception:
            pass
        ws.close()
        return True
    except Exception:
        return False


def kill_group(proc, sig):
    """Signal a runner's whole process group (the wrapper plus the gamescope
    pipeline it started, or the textbox backend plus its translator browser).
    Returns True if a live group was signaled."""
    try:
        if proc is None or proc.poll() is not None:
            return False
        os.killpg(os.getpgid(proc.pid), sig)
        return True
    except (OSError, ProcessLookupError):
        return False


def kill_orphan_browsers():
    """Orphaned translator browsers (backend died without cleanup): only the
    isolated CDP profile ever matches — real browsers are safe. Returns True
    when a kill landed."""
    try:
        r = subprocess.run(["pkill", "-f", textbox_brave_pattern()],
                           capture_output=True, timeout=10)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def translate_wedge_pids(game_base=""):
    """PIDs of wedged translate containers: umu-run ... hook .vbs older than
    ~3 min while no game/hooker process lives and the bridge is down.
    That's the wineserver -w stall signature (see docs/translate.md)."""
    try:
        out = subprocess.run(["ps", "-eo", "pid,etimes,args"], capture_output=True,
                             text=True, timeout=10).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return []
    game_alive = False
    old_launchers = []
    gb = os.path.basename(game_base or "").lower()
    for line in out:
        parts = line.split(None, 2)
        if len(parts) != 3:
            continue
        pid, etime, args = parts
        if not pid.isdigit():
            continue
        if ("umu-run" in args and "hook" in args and ".vbs" in args
                and "ps -eo" not in args):
            try:
                if int(etime) > 180:
                    old_launchers.append(int(pid))
            except ValueError:
                pass
        low = args.lower()
        if (("textractor.exe" in low or (gb and gb in low))
                and "umu-run" not in low and "ps -eo" not in args):
            game_alive = True
    if old_launchers and not game_alive and not translate_bridge_ok():
        return old_launchers
    return []


def stop_session(game_path, timeout=90, runner="proton", gid=""):
    """End a translation session: game hooks, textbox backend and its browser
    (a backend left running keeps translating and re-shows). The rpgmaker
    runner also drops the injected page hook and the :6677 relay. Returns
    ``{"ok": bool, "error": str}``; failures/timeouts are never swallowed."""
    error = ""
    try:
        if runner == "rpgmaker":
            gamedir = game_path if os.path.isdir(game_path) else os.path.dirname(game_path)
            cmd = [os.path.join(paths.SCRIPTS_DIR, "rpgmaker-migaki.sh"),
                   "--stop", "--gamepath", gamedir]
            if gid:
                cmd += ["--gameid", gid]
        else:
            cmd = [os.path.join(paths.TRANSLATE_DIR, "vn-launch.sh"),
                   "--stop-exe", game_path]
            if gid:
                cmd += ["--gameid", gid]
        res = subprocess.run(cmd, timeout=timeout, capture_output=True, text=True)
        if res.returncode != 0:
            detail = (res.stderr or res.stdout or "").strip().splitlines()
            error = detail[-1] if detail else "session stop failed (exit {})".format(
                res.returncode)
    except subprocess.TimeoutExpired:
        error = "session stop timed out after {}s".format(timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        error = str(exc)
    # The textbox backend is a single global worker process; a session stop
    # must end it or it keeps translating/re-showing after Stop.
    textbox = textbox_pids()
    if textbox:
        tb_ints = []
        for p in textbox:
            try:
                pid = int(p)
                tb_ints.append(pid)
                os.kill(pid, signal.SIGTERM)
            except (OSError, ValueError):
                pass
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and any(_pid_alive(pid) for pid in tb_ints):
            time.sleep(0.05)
        for pid in tb_ints:
            if _pid_alive(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
        if textbox_pids() and not error:
            error = "textbox backend still running after stop"
    return {"ok": not error, "error": error}


def spawn_textbox(gid=None):
    """Start the textbox backend (single instance, stderr kept). Returns
    (proc, message). proc is None on failure/refusal."""
    argv = [os.path.join(paths.TRANSLATE_DIR, paths.TEXTBOX_PROG), "--start-workers"]
    env = dict(os.environ)
    show_browser = False
    try:
        game = store.load_games().get(gid or "")
        tr = (game or {}).get("translate") or {}
        if gid:
            # Live-follow this game's stored thread (picker takes effect
            # without restarting the session).
            argv += ["--gameid", gid]
        # Tyrano/Electron and RPGMaker MV/MZ use their hook's synthetic,
        # pre-selected thread; a stale Textractor thread must not mask it.
        engine = system.translate_engine((game or {}).get("path", ""))
        thread = "" if engine in ("tyrano", "rpgmaker") else (tr.get("thread") or "").strip()
        if thread:
            argv += ["--thread", thread]
        show_browser = tr.get("show_browser") == "1"
    except Exception:
        pass
    # Per-game: whether the DeepL browser window is visible (hidden = headless).
    env["VN_BROWSER_HIDDEN"] = "0" if show_browser else "1"
    if textbox_pids():
        return None, "textbox: already running (one instance only)."
    try:
        logdir = os.path.expanduser("~/.cache/migaki")
        os.makedirs(logdir, exist_ok=True)
        logpath = os.path.join(logdir, "textbox.log")
        fd = os.open(logpath, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.chmod(logpath, 0o600)
        except OSError:
            pass
        logf = os.fdopen(fd, "ab", buffering=0)
    except OSError:
        logf = subprocess.DEVNULL
    try:
        proc = subprocess.Popen(argv, stdout=logf, stderr=logf,
                                stdin=subprocess.DEVNULL, start_new_session=True,
                                env=env)
        return proc, "textbox: started (stderr -> ~/.cache/migaki/textbox.log)"
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"textbox: could not open ({e})"
