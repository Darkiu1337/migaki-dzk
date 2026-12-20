"""Tests for translation hardening and runtime security helpers (E4/E5/E7)."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "translate"))

from core import process, translate_settings


class TranslateHardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="migaki-tr-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_render_vbs_is_safe_for_hostile_paths(self):
        import render_vbs
        template = ROOT / "translate" / "launch.vbs.template"
        out = render_vbs.render(
            str(template), "0",
            r"Z:\home\John's $Game [1]\game.exe",
            r"Z:\home\John's $Game [1]",
            r"Z:\home\John's $Game [1]\ゲーム.exe", arch="x64",
        )
        text = out.decode("ascii")  # must be ASCII (ChrW for unicode)
        self.assertIn(r"C:\Textractor\x64", text)
        self.assertIn("ChrW(", text)
        self.assertIn("John's $Game [1]", text)
        dest = self.tmp / "game.vbs"
        rc = render_vbs.main([str(template), str(dest), "--style", "0",
                              "--base", "b", "--dir", "d", "--exe", "e"])
        self.assertEqual(rc, 0)
        self.assertTrue(dest.is_file())

    def test_stray_pattern_distinguishes_same_basename_games(self):
        a = "/games/A/Game.exe"
        b = "/games/B/Game.exe"
        pat = process.stray_pattern(a)
        self.assertIsNotNone(re.search(pat, "/games/A/Game.exe"))
        self.assertIsNotNone(re.search(pat, r"Z:\games\A\Game.exe"))
        self.assertIsNone(re.search(pat, "/games/B/Game.exe"))
        self.assertIsNone(re.search(pat, r"Z:\games\B\Game.exe"))
        self.assertNotEqual(process.stray_pattern(a), process.stray_pattern(b))
        self.assertIsNone(re.search(process.stray_pattern("/games/A"), "/games/AB/Game.exe"))
        self.assertIsNone(re.search(process.stray_pattern("/games/A/Game"), "/games/A/Game_en.exe"))

    def test_ws_bridge_requires_token_and_rejects_origin_and_big_frames(self):
        import websocket
        import ws_bridge
        server = ws_bridge.WSBridgeServer(port=0, token="secret-token",
                                          allow_unauthenticated=False).start()
        self.addCleanup(lambda: server._sock and server._sock.close())
        url = f"ws://127.0.0.1:{server.port}/"
        # Missing/invalid token is rejected at the HTTP handshake.
        with self.assertRaises(Exception):
            websocket.create_connection(url, timeout=2, suppress_origin=True)
        with self.assertRaises(Exception):
            websocket.create_connection(url + "?token=wrong", timeout=2, suppress_origin=True)
        # Valid token connects.
        ws = websocket.create_connection(url + "?token=secret-token", timeout=2,
                                         suppress_origin=True)
        ws.close()
        # Non-localhost Origin is rejected even with valid token.
        with socket.create_connection(("127.0.0.1", server.port), timeout=2) as s:
            s.sendall(
                b"GET /?token=secret-token HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Origin: https://evil.example\r\nUpgrade: websocket\r\n"
                b"Connection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                b"Sec-WebSocket-Version: 13\r\n\r\n"
            )
            self.assertTrue(s.recv(64).startswith(b"HTTP/1.1 403"))
        # Oversized frame header closes the connection without allocating it.
        with socket.create_connection(("127.0.0.1", server.port), timeout=2) as s:
            s.sendall(
                b"GET /?token=secret-token HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Upgrade: websocket\r\nConnection: Upgrade\r\n"
                b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                b"Sec-WebSocket-Version: 13\r\n\r\n"
            )
            resp = s.recv(4096)
            self.assertIn(b"101 Switching Protocols", resp)
            s.sendall(b"\x81\xff" + struct.pack(">Q", 2 * 1024 * 1024))
            s.settimeout(2)
            self.assertEqual(s.recv(16), b"")

    def test_translate_config_preserves_unknown_and_validates(self):
        cfg = self.tmp / "config.json"
        cfg.write_text('{"unknown_key": 1, "tgtlang": "ja"}', encoding="utf-8")
        with mock.patch.object(translate_settings, "config_path", lambda: str(cfg)):
            data = translate_settings.get_config()
            self.assertEqual(data["tgtlang"], "ja")
            self.assertIn("unknown_key", data)
            updated = translate_settings.set_config("tgtlang", "pt-BR")
            self.assertEqual(updated["tgtlang"], "pt-BR")
            raw = json.loads(cfg.read_text())
            self.assertEqual(raw["unknown_key"], 1)
            with self.assertRaises(ValueError):
                translate_settings.set_config("context_lines", "999")
            with self.assertRaises(ValueError):
                translate_settings.set_config("not_a_key", "x")
            self.assertEqual(json.loads(cfg.read_text())["context_lines"] if "context_lines" in json.loads(cfg.read_text()) else None, None)
            non_object = self.tmp / "array-config.json"
            non_object.write_text("[]", encoding="utf-8")
            with mock.patch.object(translate_settings, "config_path", lambda: str(non_object)):
                with self.assertRaises(Exception) as ctx:
                    translate_settings.set_config("tgtlang", "en")
                self.assertNotIsInstance(ctx.exception, TypeError)
            self.assertEqual(non_object.read_text(encoding="utf-8"), "[]")
        missing = str(self.tmp / "missing-config.json")
        with mock.patch.dict(os.environ, {"MIGAKI_TRANSLATE_CONFIG": missing}):
            self.assertEqual(translate_settings.config_path(), missing)
            import cfg as tr_cfg
            raw_sample = json.loads((ROOT / "translate" / "config.json.sample").read_text())
            self.assertEqual(tr_cfg.load_config().get("brave_profile"),
                             os.path.expanduser(raw_sample.get("brave_profile", "~/.cache/vn-translate/brave-cdp-profile")))

    def test_glossary_roundtrip_and_validation(self):
        import names
        gpath = self.tmp / "gloss.json"
        with mock.patch.object(names, "glossary_path", lambda gid: str(gpath)):
            res = translate_settings.save_glossary("g1", [
                {"ja": "凛桜", "en": "Rio", "source": "user"},
                {"ja": "小花衣", "en": "Kohanai"},
            ])
            self.assertTrue(res["ok"])
            got = translate_settings.get_glossary("g1")
            self.assertEqual(len(got["entries"]), 2)
            with self.assertRaises(ValueError):
                translate_settings.save_glossary("g1", [{"ja": "x" * 201, "en": "y"}])
            with self.assertRaises(ValueError):
                translate_settings.save_glossary(
                    "g1", got["entries"], expected_revision="stale")
            with mock.patch.object(translate_settings, "status",
                                   return_value={"bridge_up": True}):
                with self.assertRaises(ValueError):
                    translate_settings.save_glossary(
                        "g1", got["entries"], check_session=True)

    def test_translate_status_has_no_misleading_running_flag(self):
        with mock.patch.object(translate_settings.store, "load_games",
                               return_value={"g1": {"translate": {}}}), \
             mock.patch.object(translate_settings.process, "translate_bridge_ok",
                               return_value=False), \
             mock.patch.object(translate_settings.process, "textbox_pids",
                               return_value=[]):
            st = translate_settings.status("g1")
        self.assertNotIn("running", st)
        self.assertFalse(st["bridge_up"])
        self.assertFalse(st["textbox_running"])

    def test_deepl_rejects_personal_profile(self):
        try:
            import deepl_cdp
        except Exception as exc:  # optional runtime deps
            self.skipTest(f"deepl_cdp unavailable: {exc}")
        obj = object.__new__(deepl_cdp.BraveCDP)
        obj.port = 9222
        obj.config = {"brave_profile": "~/.config/BraveSoftware/Brave-Browser/Default",
                      "debugport": 9222}
        with self.assertRaises(RuntimeError):
            obj._profile_dir()

    def test_deepl_rejects_symlink_to_personal_profile(self):
        try:
            import deepl_cdp
        except Exception as exc:  # optional runtime deps
            self.skipTest(f"deepl_cdp unavailable: {exc}")
        home = self.tmp / "home"
        blocked = home / ".config" / "BraveSoftware" / "Brave-Browser" / "Default"
        blocked.mkdir(parents=True)
        link = self.tmp / "profile-link"
        link.symlink_to(blocked)
        obj = object.__new__(deepl_cdp.BraveCDP)
        obj.port = 9222
        obj.config = {"brave_profile": str(link), "debugport": 9222}
        with mock.patch.dict(os.environ, {"HOME": str(home)}):
            with self.assertRaises(RuntimeError):
                obj._profile_dir()

    def test_render_vbs_rejects_quotes_controls_and_invalid_options(self):
        import render_vbs
        template = str(ROOT / "translate" / "launch.vbs.template")
        good = dict(style="0", game_base=r"Z:\g\game.exe",
                    game_dir=r"Z:\g", game_exe=r"Z:\g\game.exe", arch="x64")
        for field in ("game_base", "game_dir", "game_exe"):
            for bad in ('bad"path', "line\nbreak", "line\rbreak", "nul\x00byte",
                        "ctrl\x1bchar"):
                kwargs = dict(good)
                kwargs[field] = bad
                with self.assertRaises(ValueError, msg=f"{field}={bad!r}"):
                    render_vbs.render(template, **kwargs)
        for style in ("2", "-1", "abc", "", "01"):
            with self.assertRaises(ValueError, msg=f"style={style!r}"):
                render_vbs.render(template, style="".join([style]) if style else "",
                                  game_base=good["game_base"],
                                  game_dir=good["game_dir"],
                                  game_exe=good["game_exe"])
        for arch in ("arm64", "X64", "", "x86_64"):
            with self.assertRaises(ValueError, msg=f"arch={arch!r}"):
                render_vbs.render(template, style="0",
                                  game_base=good["game_base"],
                                  game_dir=good["game_dir"],
                                  game_exe=good["game_exe"], arch=arch)
        dest = self.tmp / "bad.vbs"
        rc = render_vbs.main([template, str(dest), "--style", "0",
                              "--base", 'bad"path', "--dir", r"Z:\g",
                              "--exe", r"Z:\g\game.exe"])
        self.assertEqual(rc, 1)
        self.assertFalse(dest.exists())

    def _spawn_fake(self, args, cwd=None, env=None):
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)", *args],
            cwd=cwd, env=env, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        self.addCleanup(self._stop_proc, proc)
        return proc

    @staticmethod
    def _stop_proc(proc):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)

    def _dead(self, proc, timeout=5.0):
        deadline = time.monotonic() + timeout
        while proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        return proc.poll() is not None

    def test_session_stop_is_scoped_by_path_vbs_gameid_and_prefix(self):
        dir_a = self.tmp / "games" / "A"
        dir_b = self.tmp / "games" / "B"
        dir_a.mkdir(parents=True)
        dir_b.mkdir(parents=True)
        exe_a = dir_a / "Game.exe"
        exe_b = dir_b / "Game.exe"
        exe_a.write_bytes(b"MZ")
        exe_b.write_bytes(b"MZ")
        prefix = self.tmp / "prefix"
        other_prefix = self.tmp / "other-prefix"
        env_prefix = dict(os.environ, WINEPREFIX=str(prefix))
        env_other = dict(os.environ, WINEPREFIX=str(other_prefix))

        p_a = self._spawn_fake([str(exe_a)])
        p_a_wine = self._spawn_fake(
            ["Z:" + str(exe_a).replace("/", "\\")])
        p_b = self._spawn_fake([str(exe_b)])
        p_ws_a = self._spawn_fake(["wscript.exe", r"C:\hook\game-a.vbs"])
        p_ws_a2 = self._spawn_fake(["tyrano_hook.py", "--gameid=gid-a"])
        p_ws_prefixed = self._spawn_fake(
            ["wscript.exe", r"C:\hook\game-a-extra.vbs"])
        p_ws_b = self._spawn_fake(["wscript.exe", r"C:\hook\game-b.vbs"])
        p_ty_a = self._spawn_fake(
            ["/repo/translate/tyrano_hook.py", "--gameid", "gid-a"])
        p_ty_b = self._spawn_fake(
            ["/repo/translate/tyrano_hook.py", "--gameid", "gid-b"])
        p_tx_a = self._spawn_fake(
            [r"C:\Textractor\x64\Textractor.exe"], env=env_prefix)
        p_tx_other = self._spawn_fake(
            [r"C:\Textractor\x64\Textractor.exe"], env=env_other)

        res = process.kill_session_strays(
            str(exe_a), vbs_id="game-a", gameid="gid-a",
            prefix=str(prefix), grace=0.3, kill_wait=0.5)
        self.assertEqual(res["remaining"], [], res)
        for proc in (p_a, p_a_wine, p_ws_a, p_ws_a2, p_ty_a, p_tx_a):
            self.assertTrue(self._dead(proc), f"pid {proc.pid} should be stopped")
        for proc in (p_b, p_ws_prefixed, p_ws_b, p_ty_b, p_tx_other):
            self.assertIsNone(proc.poll(), f"pid {proc.pid} must be spared")

    def test_session_stop_spares_self_and_ancestors(self):
        game = self.tmp / "Anc"
        game.mkdir()
        exe = game / "Game.exe"
        exe.write_bytes(b"MZ")
        proc = self._spawn_fake([str(exe)])
        with mock.patch.object(process, "_ancestor_pids",
                               return_value={os.getpid(), proc.pid}):
            res = process.kill_session_strays(
                str(exe), grace=0.2, kill_wait=0.2)
        self.assertEqual(res["found"], [])
        self.assertIsNone(proc.poll())

    def test_prefix_other_session_blocks_wineserver_kill(self):
        prefix = self.tmp / "shared-prefix"
        other = self.tmp / "isolated-prefix"
        env = dict(os.environ, WINEPREFIX=str(prefix))
        proc = self._spawn_fake(["game.exe"], env=env)
        try:
            self.assertTrue(process.prefix_has_other_session(str(prefix)))
            self.assertFalse(process.wineserver_safe_to_kill(str(prefix)))
            self.assertFalse(process.prefix_has_other_session(str(other)))
            infra = self._spawn_fake(["services.exe"], env=env)
            self._stop_proc(proc)
            self.assertFalse(process.prefix_has_other_session(str(prefix)))
            self._stop_proc(infra)
        finally:
            self._stop_proc(proc)

    def test_find_strays_matches_nw_cwd_for_only_that_game(self):
        game_a = self.tmp / "NW" / "A"
        game_b = self.tmp / "NW" / "B"
        game_a.mkdir(parents=True)
        game_b.mkdir(parents=True)
        script = self.tmp / "nw"
        script.write_text("#!/bin/sh\nsleep 60\n", encoding="utf-8")
        script.chmod(0o755)
        proc = subprocess.Popen(
            [str(script), "--ozone-platform=x11"], cwd=game_a,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self._stop_proc, proc)
        deadline = time.monotonic() + 3
        found = []
        while time.monotonic() < deadline:
            found = process.find_strays(str(game_a))
            if proc.pid in found:
                break
            time.sleep(0.02)
        self.assertIn(proc.pid, found)
        self.assertNotIn(proc.pid, process.find_strays(str(game_b)))
        common = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"], cwd=game_a,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self._stop_proc, common)
        time.sleep(0.1)
        self.assertNotIn(common.pid, process.find_strays(str(game_a)))

    def test_ak_kill_strays_uses_game_cwd_and_spares_other_game(self):
        game_a = self.tmp / "RPG" / "A"
        game_b = self.tmp / "RPG" / "B"
        game_a.mkdir(parents=True)
        game_b.mkdir(parents=True)
        script = self.tmp / "nw"
        script.write_text("#!/bin/sh\nsleep 60\n", encoding="utf-8")
        script.chmod(0o755)
        proc_a = subprocess.Popen(
            [str(script), "--ozone-platform=x11"], cwd=game_a,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        proc_b = subprocess.Popen(
            [str(script), "--ozone-platform=x11"], cwd=game_b,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self._stop_proc, proc_a)
        self.addCleanup(self._stop_proc, proc_b)
        script_cmd = (
            f'source "{ROOT}/scripts/migaki-lib.sh"; ak_kill_strays "$1"'
        )
        env = dict(os.environ, HOME=str(self.tmp / "home"))
        res = subprocess.run(
            ["/bin/bash", "-c", script_cmd, "bash", str(game_a)],
            env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(self._dead(proc_a))
        self.assertIsNone(proc_b.poll())

    def _make_fake_renpy_distro(self, name):
        root = self.tmp / name
        lib = root / "lib" / "py3-linux-x86_64"
        lib.mkdir(parents=True)
        (root / "renpy").mkdir()
        (root / "game").mkdir()
        engine = lib / name
        engine.write_text("#!/usr/bin/env python3\nimport time\ntime.sleep(60)\n",
                          encoding="utf-8")
        engine.chmod(0o755)
        launcher = root / f"{name}.sh"
        launcher.write_text(
            "#!/bin/sh\nDIR=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\n"
            f"exec \"$DIR/lib/py3-linux-x86_64/{name}\" \"$@\"\n",
            encoding="utf-8")
        launcher.chmod(0o755)
        return root, engine, launcher

    def test_native_takeover_kills_renpy_engine_under_lib(self):
        _, engine_a, launcher_a = self._make_fake_renpy_distro("RenA")
        _, engine_b, _ = self._make_fake_renpy_distro("RenB")
        old = subprocess.Popen([str(engine_a)], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
        other = subprocess.Popen([str(engine_b)], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
        self.addCleanup(self._stop_proc, old)
        self.addCleanup(self._stop_proc, other)
        time.sleep(0.2)
        env = dict(os.environ, HOME=str(self.tmp / "home"),
                   DISABLE_VKBASALT="1")
        runner = subprocess.Popen(
            ["/bin/bash", str(ROOT / "scripts" / "native-migaki.sh"),
             "--gl", "auto", str(launcher_a)],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self._stop_proc, runner)
        self.assertTrue(self._dead(old, timeout=8.0),
                        "stale Ren'Py engine under lib/ was not stopped")
        self.assertIsNone(other.poll(), "unrelated Ren'Py game was killed")

    def test_rpgmaker_stop_without_gameid_ends_matching_bridge(self):
        home = self.tmp / "home"
        (home / ".config" / "migaki").mkdir(parents=True)
        game_a = self.tmp / "rpgA"
        game_b = self.tmp / "rpgB"
        game_a.mkdir()
        game_b.mkdir()
        bridge_a = self._spawn_fake(
            ["rpgmaker_bridge.py", "--port", "0", "--gameid", "gid-a",
             "--gamepath", str(game_a)])
        bridge_b = self._spawn_fake(
            ["rpgmaker_bridge.py", "--port", "0", "--gameid", "gid-b",
             "--gamepath", str(game_b)])
        env = dict(os.environ, HOME=str(home),
                   XDG_CONFIG_HOME=str(home / ".config"),
                   XDG_CACHE_HOME=str(home / ".cache"))
        res = subprocess.run(
            ["/bin/bash", str(ROOT / "scripts" / "rpgmaker-migaki.sh"),
             "--stop", "--gamepath", str(game_a)],
            env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(self._dead(bridge_a, timeout=3.0))
        self.assertIsNone(bridge_b.poll())

    def test_token_files_are_secured_and_symlink_safe(self):
        import ws_bridge
        home = self.tmp / "token-home"
        home.mkdir()
        token_path = home / "bridge.token"
        token_path.write_text("existing-token-1234567890\n", encoding="utf-8")
        token_path.chmod(0o644)
        with mock.patch.dict(os.environ, {
            "HOME": str(home),
            "MIGAKI_BRIDGE_TOKEN_FILE": str(token_path),
        }):
            os.environ.pop("MIGAKI_BRIDGE_TOKEN", None)
            self.assertEqual(ws_bridge.get_bridge_token(), "existing-token-1234567890")
            self.assertEqual(stat.S_IMODE(token_path.stat().st_mode), 0o600)
            # A symlink token path is not read; generation replaces it safely.
            target = home / "target.token"
            target.write_text("target-token-1234567890\n", encoding="utf-8")
            link = home / "link.token"
            link.symlink_to(target)
            with mock.patch.dict(os.environ, {
                "MIGAKI_BRIDGE_TOKEN_FILE": str(link)}):
                os.environ.pop("MIGAKI_BRIDGE_TOKEN", None)
                tok = ws_bridge.get_bridge_token(create=True)
                self.assertTrue(tok)
                self.assertFalse(link.is_symlink())
                self.assertEqual(stat.S_IMODE(link.stat().st_mode), 0o600)
                self.assertEqual(target.read_text(encoding="utf-8"),
                                 "target-token-1234567890\n")

    def test_ws_bridge_handshake_deadline_stops_slowloris(self):
        import ws_bridge
        with mock.patch.object(ws_bridge, "HANDSHAKE_TIMEOUT", 0.3), \
             mock.patch.object(ws_bridge, "MAX_CLIENTS", 2):
            server = ws_bridge.WSBridgeServer(
                port=0, token="secret-token", allow_unauthenticated=False).start()
            self.addCleanup(lambda: server._sock and server._sock.close())
            sock = socket.create_connection(("127.0.0.1", server.port), timeout=2)
            sock.settimeout(0.05)
            start = time.monotonic()
            closed = False
            while time.monotonic() - start < 1.2:
                try:
                    sock.sendall(b"G")
                except OSError:
                    closed = True
                    break
                try:
                    if sock.recv(16) == b"":
                        closed = True
                        break
                except socket.timeout:
                    pass
                time.sleep(0.05)
            sock.close()
            self.assertTrue(closed, "slow handshake was not closed at deadline")
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                with server.lock:
                    if server._pending == 0:
                        break
                time.sleep(0.02)
            with server.lock:
                self.assertEqual(server._pending, 0)

    def test_vn_launch_stop_scopes_session_without_umu(self):
        home = self.tmp / "home"
        (home / ".config" / "migaki").mkdir(parents=True)
        prefix = self.tmp / "vn-prefix"
        proton = self.tmp / "fake-proton"
        (proton / "files" / "bin").mkdir(parents=True)
        (proton / "proton").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (proton / "proton").chmod(0o755)
        wslog = self.tmp / "wineserver.log"
        ws = proton / "files" / "bin" / "wineserver"
        ws.write_text(
            f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> {str(wslog)!r}\n",
            encoding="utf-8")
        ws.chmod(0o755)
        (home / ".config" / "migaki" / "config.json").write_text(json.dumps({
            "prefix": str(prefix), "proton": str(proton), "wow64": "0",
        }), encoding="utf-8")
        dir_a = self.tmp / "vnA"
        dir_b = self.tmp / "vnB"
        dir_a.mkdir()
        dir_b.mkdir()
        exe_a = dir_a / "Game.exe"
        exe_b = dir_b / "Game.exe"
        exe_a.write_bytes(b"MZ" + b"\x00" * 128)
        exe_b.write_bytes(b"MZ" + b"\x00" * 128)
        proc_a = self._spawn_fake([str(exe_a)])
        proc_b = self._spawn_fake([str(exe_b)])
        env = dict(os.environ, HOME=str(home),
                   XDG_CONFIG_HOME=str(home / ".config"),
                   XDG_CACHE_HOME=str(home / ".cache"))
        env.pop("WAYLAND_DISPLAY", None)
        res = subprocess.run(
            ["/bin/bash", str(ROOT / "translate" / "vn-launch.sh"),
             "--stop-exe", str(exe_a), "--gameid", "game-a"],
            env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(self._dead(proc_a))
        self.assertIsNone(proc_b.poll())
        self.assertIn("session ended", res.stdout)
        self.assertTrue(wslog.is_file())
        self.assertIn("-k", wslog.read_text(encoding="utf-8"))

    def test_ws_bridge_origin_prefix_and_limits_and_full_duplex(self):
        import websocket
        import ws_bridge
        server = ws_bridge.WSBridgeServer(port=0, token="secret-token",
                                          allow_unauthenticated=False).start()
        self.addCleanup(lambda: server._sock and server._sock.close())
        url = f"ws://127.0.0.1:{server.port}/"

        def raw_handshake(origin):
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as s:
                s.sendall((
                    "GET /?token=secret-token HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                    f"Origin: {origin}\r\nUpgrade: websocket\r\n"
                    "Connection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                    "Sec-WebSocket-Version: 13\r\n\r\n"
                ).encode())
                return s.recv(128)

        for bad in ("http://127.0.0.1.evil.example",
                    "http://localhost.evil.example",
                    "http://127.0.0.1@evil.example",
                    "https://evil.example/127.0.0.1",
                    "chrome-extension://not-a-valid-id",
                    "chrome-extension://mnbfjcnejicgljdjlkaoedcikljlgepa:1234",
                    f"http://127.0.0.1:{server.port + 1}",
                    f"http://localhost:{server.port + 1}"):
            self.assertTrue(raw_handshake(bad).startswith(b"HTTP/1.1 403"), bad)
        self.assertIn(b"101 Switching Protocols",
                      raw_handshake("chrome-extension://mnbfjcnejicgljdjlkaoedcikljlgepa"))
        self.assertIn(b"101 Switching Protocols",
                      raw_handshake("chrome-extension://mnbfjcnejicgljdjlkaoedcikljlgepa/"))
        self.assertIn(b"101 Switching Protocols",
                      raw_handshake(f"http://127.0.0.1:{server.port}"))
        self.assertIn(b"101 Switching Protocols",
                      raw_handshake(f"http://localhost:{server.port}"))

        with mock.patch.object(ws_bridge, "MAX_CLIENTS", 2), \
             mock.patch.object(ws_bridge, "HANDSHAKE_TIMEOUT", 1.0):
            raw = [socket.create_connection(("127.0.0.1", server.port), timeout=2)
                   for _ in range(2)]
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                with server.lock:
                    pending = server._pending
                if pending >= 2:
                    break
                time.sleep(0.02)
            self.assertEqual(server._pending, 2)
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as extra:
                extra.settimeout(2)
                self.assertEqual(extra.recv(1), b"")
            for s in raw:
                s.close()
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                with server.lock:
                    pending = server._pending
                if pending == 0:
                    break
                time.sleep(0.02)
            server._sock.close()

        server2 = ws_bridge.WSBridgeServer(port=0, token="secret-token",
                                           allow_unauthenticated=False).start()
        self.addCleanup(lambda: server2._sock and server2._sock.close())
        with mock.patch.object(ws_bridge, "MAX_CLIENTS", 2):
            clients = [
                websocket.create_connection(
                    f"ws://127.0.0.1:{server2.port}/?token=secret-token",
                    timeout=2, suppress_origin=True)
                for _ in range(2)
            ]
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and server2.count() < 2:
                time.sleep(0.02)
            self.assertEqual(server2.count(), 2)
            with socket.create_connection(("127.0.0.1", server2.port), timeout=2) as extra:
                extra.settimeout(2)
                self.assertEqual(extra.recv(1), b"")
            for c in clients:
                c.close()

        # Broadcast must not leave a socket timeout behind that closes an idle
        # client/reader after SEND_TIMEOUT; full duplex stays alive.
        server3 = ws_bridge.WSBridgeServer(port=0, token="secret-token",
                                           allow_unauthenticated=False).start()
        self.addCleanup(lambda: server3._sock and server3._sock.close())
        with mock.patch.object(ws_bridge, "SEND_TIMEOUT", 0.2):
            url3 = f"ws://127.0.0.1:{server3.port}/?token=secret-token"
            a = websocket.create_connection(url3, timeout=3, suppress_origin=True)
            b = websocket.create_connection(url3, timeout=3, suppress_origin=True)
            self.addCleanup(a.close)
            self.addCleanup(b.close)
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and server3.count() < 2:
                time.sleep(0.02)
            server3.broadcast("hello")
            self.assertEqual(a.recv(), "hello")
            self.assertEqual(b.recv(), "hello")
            time.sleep(0.5)
            b.send("uplink")
            self.assertEqual(a.recv(), "uplink")
            self.assertEqual(server3.count(), 2)


if __name__ == "__main__":
    unittest.main()
