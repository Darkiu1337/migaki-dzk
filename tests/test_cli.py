"""Tests for CLI/validation/detection parity and dependency-free TUI (E2/E8/E9)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import detect


def _write_fake_pe(path: Path, machine: int = 0x8664) -> None:
    buf = bytearray(0x100)
    buf[0:2] = b"MZ"
    import struct
    struct.pack_into("<I", buf, 0x3C, 0x80)
    buf[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", buf, 0x84, machine)
    path.write_bytes(bytes(buf))


class CliValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="migaki-cli-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.lib = self.tmp / "games.json"
        self.env = dict(os.environ, HOME=str(self.home), MIGAKI_GAMES_JSON=str(self.lib),
                        PYTHONPATH=str(ROOT))
        for key in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
            self.env[key] = str(self.home / key.lower())
        self.exe = self.tmp / "Game.exe"
        self.exe.write_bytes(b"MZ")
        self.exe_native = self.tmp / "game.sh"
        self.exe_native.write_text("#!/bin/sh\necho hi\n")
        self.exe_native.chmod(0o755)

    def core(self, *args, check=True):
        proc = subprocess.run([sys.executable, "-m", "core", *args], cwd=str(ROOT),
                              env=self.env, capture_output=True, text=True, timeout=20)
        if check and proc.returncode != 0:
            self.fail(f"core {args} failed: {proc.stdout}\n{proc.stderr}")
        return proc

    def test_add_set_tset_validation_and_duplicate_path(self):
        bad = self.core("add", "--name", "Bad", "--runner", "native", "--path", str(self.exe),
                        check=False)
        self.assertNotEqual(bad.returncode, 0)
        self.assertFalse(self.lib.exists())

        self.core("add", "--name", "Good Game", "--runner", "proton", "--path", str(self.exe))
        gid = json.loads(self.lib.read_text())["games"].keys().__iter__().__next__()
        self.core("set", gid, "fps", "60")
        self.core("tset", gid, "thread", "TextOutA")
        self.core("set", gid, "hud", "true")
        self.core("tset", gid, "enabled", "true")
        games = json.loads(self.lib.read_text())["games"]
        self.assertEqual(games[gid]["fps"], "60")
        self.assertEqual(games[gid]["translate"]["thread"], "TextOutA")
        self.assertEqual(games[gid]["hud"], "1")
        self.assertEqual(games[gid]["translate"]["enabled"], "1")

        before = self.lib.read_bytes()
        for args in (
            ("set", gid, "bogus_field", "x"),
            ("set", gid, "variant", "Nope"),
            ("set", gid, "fps", "fast"),
            ("set", gid, "fps", "60\n"),
            ("set", gid, "lang", "ja_JP.UTF-8\n"),
            ("set", gid, "name", "Bad\nName"),
            ("set", gid, "hud_bg_alpha", "NaN"),
            ("set", gid, "path", str(self.tmp / "missing.exe")),
            ("set", gid, "runner", "bogus"),
            ("tset", gid, "bogus_field", "x"),
            ("tset", gid, "enabled", "maybe"),
        ):
            proc = self.core(*args, check=False)
            self.assertNotEqual(proc.returncode, 0, args)
            self.assertEqual(self.lib.read_bytes(), before, args)

        dup = self.core("add", "--name", "Dup", "--runner", "proton", "--path", str(self.exe),
                        check=False)
        self.assertNotEqual(dup.returncode, 0)
        self.assertIn("Duplicate", dup.stderr + dup.stdout)

    def test_command_rejects_unknown_runner(self):
        self.lib.write_text(json.dumps({"games": {"g": {
            "name": "G", "runner": "bogus", "path": str(self.exe)
        }}}), encoding="utf-8")
        proc = self.core("command", "g", check=False)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Unknown runner", proc.stderr)

    def test_list_json_and_noninteractive_scripts_migaki(self):
        self.core("add", "--name", "CLI Game", "--runner", "proton", "--path", str(self.exe))
        # Shell scripts do not need gum/jq for help/list/detect.
        fakebin = self.tmp / "bin"
        fakebin.mkdir()
        for tool in ("python3", "dirname", "basename", "readlink", "sed", "tr", "cut",
                     "head", "cat", "grep", "env", "mkdir", "uname"):
            found = shutil.which(tool)
            if found:
                (fakebin / tool).symlink_to(found)
        env = dict(self.env)
        env["PATH"] = str(fakebin)
        env["MIGAKI_REPO"] = str(ROOT)
        proc = subprocess.run(["/bin/bash", str(ROOT / "scripts" / "migaki"), "help"],
                              env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Usage:", proc.stdout)
        self.assertNotIn("command not found", proc.stderr)
        proc = subprocess.run(["/bin/bash", str(ROOT / "scripts" / "migaki"), "list", "--json"],
                              env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIn("cli-game", data["games"])
        # Human list must also work with no gum/jq on PATH (Python 3.10 f-string regression).
        proc = subprocess.run(["/bin/bash", str(ROOT / "scripts" / "migaki"), "list"],
                              env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("cli-game", proc.stdout)
        self.assertIn("CLI Game", proc.stdout)
        self.assertNotIn("command not found", proc.stderr)
        proc = subprocess.run(["/bin/bash", str(ROOT / "scripts" / "migaki"), "detect",
                               str(self.exe), "--json"],
                              env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("engine", json.loads(proc.stdout))
        proc = subprocess.run(["/bin/bash", str(ROOT / "scripts" / "migaki"), "detect",
                               str(self.exe)],
                              env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("engine:", proc.stdout)

        # Non-interactive edit uses the shared core validation.
        proc = subprocess.run(["/bin/bash", str(ROOT / "scripts" / "migaki"), "edit",
                               "cli-game", "fps", "vsync"],
                              env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(self.lib.read_text())["games"]["cli-game"]["fps"], "vsync")
        bad = subprocess.run(["/bin/bash", str(ROOT / "scripts" / "migaki"), "edit",
                              "cli-game", "fps", "nope"],
                             env=env, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(bad.returncode, 0)

    def test_cli_does_not_reset_corrupt_library(self):
        self.lib.write_text("{broken", encoding="utf-8")
        env = dict(self.env, PATH=os.environ.get("PATH", ""))
        subprocess.run(["/bin/bash", str(ROOT / "scripts" / "migaki"), "help"],
                       env=env, capture_output=True, text=True, timeout=20)
        subprocess.run(["/bin/bash", str(ROOT / "scripts" / "migaki"), "list", "--json"],
                       env=env, capture_output=True, text=True, timeout=20)
        bad_list = subprocess.run(["/bin/bash", str(ROOT / "scripts" / "migaki"), "list"],
                                  env=env, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(bad_list.returncode, 0)
        self.assertIn("invalid JSON", bad_list.stderr + bad_list.stdout)
        self.assertEqual(self.lib.read_text(encoding="utf-8"), "{broken")

    def test_noninteractive_add_reconciles_renpy_launch_target(self):
        root = self.tmp / "RenNative"
        (root / "renpy").mkdir(parents=True)
        (root / "game").mkdir(parents=True)
        lib = root / "lib" / "py3-linux-x86_64"
        lib.mkdir(parents=True)
        sh = root / "RenNative.sh"
        sh.write_text("#!/bin/sh\n", encoding="utf-8")
        sh.chmod(0o755)
        engine = lib / "RenNative"
        engine.write_bytes(b"\x7fELF")
        engine.chmod(0o755)
        proc = subprocess.run(
            ["/bin/bash", str(ROOT / "scripts" / "migaki"), "add",
             "--name", "Ren Native", "--path", str(root)],
            env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        games = json.loads(self.lib.read_text(encoding="utf-8"))["games"]
        entry = next(iter(games.values()))
        self.assertEqual(entry["runner"], "native")
        self.assertEqual(entry["path"], str(sh))

    def test_global_json_flag_forwards_to_doctor(self):
        scripts = self.tmp / "fake-scripts"
        scripts.mkdir()
        shutil.copy2(ROOT / "scripts" / "migaki", scripts / "migaki")
        (scripts / "migaki-lib.sh").write_text("", encoding="utf-8")
        fake_doctor = scripts / "migaki-doctor.sh"
        fake_doctor.write_text("#!/bin/sh\necho \"doctor_args:$*\"\n", encoding="utf-8")
        fake_doctor.chmod(0o755)
        env = dict(os.environ, HOME=str(self.home))
        proc = subprocess.run(["/bin/bash", str(scripts / "migaki"), "--json",
                               "doctor", "--no-live"],
                              env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "doctor_args:--json --no-live")


class DetectionParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="migaki-parity-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home),
                        MIGAKI_GAMES_JSON=str(self.tmp / "games.json"))

    def bash(self, func, *args):
        script = f'source "{ROOT}/scripts/migaki-lib.sh"; {func} "$@"'
        proc = subprocess.run(["bash", "-c", script, "bash", *map(str, args)],
                              env=self.env, capture_output=True, text=True, timeout=30)
        return proc.stdout

    def test_detect_reconcile_and_launch_target_parity(self):
        # RPG Maker MV folder
        rpg = self.tmp / "RPG"
        (rpg / "www" / "js").mkdir(parents=True)
        (rpg / "www" / "index.html").write_text("<html></html>")
        (rpg / "www" / "js" / "rpg_core.js").write_text("// mv")
        # Ren'Py native with py3-linux-x86_64
        ren = self.tmp / "Ren"
        (ren / "renpy").mkdir(parents=True)
        (ren / "game").mkdir(parents=True)
        (ren / "lib" / "py3-linux-x86_64").mkdir(parents=True)
        sh = ren / "Ren.sh"
        sh.write_text("#!/bin/sh\n")
        sh.chmod(0o755)
        eng = ren / "lib" / "py3-linux-x86_64" / "Ren"
        eng.write_bytes(b"\x7fELF")
        eng.chmod(0o755)
        # Windows exe without extension fallback
        win = self.tmp / "Win"
        win.mkdir()
        odd = win / "Game"
        _write_fake_pe(odd)

        fixtures = [(rpg, "rpgmaker"), (sh, "native"), (odd, "proton")]
        for path, runner in fixtures:
            py_det = "|".join(detect.detect_engine(path))
            self.assertEqual(self.bash("ak_detect_engine", path), py_det, path)
            rec = detect.reconcile(path, runner)
            expected = f"{rec['runner']}|{rec['target']}|{rec['severity']}|{rec['message']}"
            self.assertEqual(self.bash("ak_reconcile", path, runner), expected, path)
            self.assertEqual(self.bash("ak_launch_target", path),
                             detect.launch_target(path), path)


if __name__ == "__main__":
    unittest.main()
