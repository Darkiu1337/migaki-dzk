"""Tests for safe local state persistence (E1)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import store


class StoreStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="migaki-state-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_mutate_json_rejects_corrupt_and_recovers_backup(self):
        path = self.tmp / "games.json"
        store.save_json(str(path), {"games": {"a": {"name": "A"}}})
        store.save_json(str(path), {"games": {"a": {"name": "A2"}}})
        self.assertTrue((self.tmp / "games.json.bak").is_file())
        self.assertEqual(store.load_backup(str(path))["games"]["a"]["name"], "A")
        path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(store.StoreError):
            store.mutate_json(str(path), lambda d: d.update({"x": 1}), {})
        self.assertEqual(path.read_text(encoding="utf-8"), "{broken")
        self.assertEqual(store.load_json(str(path), {}, strict=True, recover=True),
                         {"games": {"a": {"name": "A"}}})
        with self.assertRaises(store.StoreError):
            store.load_json(str(path), {}, strict=True)
        # load_json strict=False still tolerates legacy read paths.
        self.assertEqual(store.load_json(str(path), {"fallback": True}), {"fallback": True})

    def test_backup_rotation_keeps_valid_copies(self):
        path = self.tmp / "config.json"
        for i in range(7):
            store.save_json(str(path), {"n": i})
        backups = [self.tmp / "config.json.bak"] + [
            self.tmp / f"config.json.bak.{i}" for i in range(1, 5)
        ]
        self.assertTrue(all(p.is_file() for p in backups))
        vals = [json.loads(p.read_text())["n"] for p in backups]
        self.assertEqual(vals, [5, 4, 3, 2, 1])
        self.assertEqual(json.loads(path.read_text())["n"], 6)

        # A no-op / rejected mutation must not rewrite the file or rotate history.
        before_files = [p.read_bytes() for p in backups] + [path.read_bytes()]
        store.mutate_json(str(path), lambda d: None, {"n": 99})
        after_files = [p.read_bytes() for p in backups] + [path.read_bytes()]
        self.assertEqual(after_files, before_files)

    def test_concurrent_process_mutations_preserve_keys(self):
        path = self.tmp / "games.json"
        jobs = []
        for i in range(8):
            code = (
                "import sys; from core import store; "
                f"store.mutate_json({str(path)!r}, lambda d: d.__setitem__('g{i}', {i}), {{}})"
            )
            env = dict(os.environ, PYTHONPATH=str(ROOT))
            jobs.append(subprocess.Popen([sys.executable, "-c", code], env=env,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         text=True))
        for p in jobs:
            out, err = p.communicate(timeout=20)
            self.assertEqual(p.returncode, 0, err)
        data = json.loads(path.read_text())
        self.assertEqual(set(data.keys()), {f"g{i}" for i in range(8)})

    def test_glossary_save_is_atomic(self):
        sys.path.insert(0, str(ROOT / "translate"))
        import names
        g = names.NameGlossary()
        g.entries = {"凛桜": {"en": "Rio"}}
        path = self.tmp / "glossary.json"
        self.assertTrue(g.save(str(path)))
        self.assertEqual(json.loads(path.read_text())["entries"]["凛桜"]["en"], "Rio")
        home = self.tmp / "home"
        home.mkdir()
        # Exercise the real path helper with an isolated HOME so it can never
        # create ~/.config/migaki/glossary or escape it.
        with mock.patch.dict(os.environ, {"HOME": str(home)}):
            p = names.glossary_path("../evil")
            self.assertTrue(p.startswith(str(home / ".config" / "migaki" / "glossary") + os.sep))
            self.assertEqual(p.rsplit("/", 1)[-1], "evil.json")
            self.assertTrue((home / ".config" / "migaki" / "glossary").is_dir())

    def test_concurrent_tools_state_preserves_games(self):
        state = self.tmp / "tools_state.json"
        jobs = []
        roots = []
        for i in range(4):
            root = self.tmp / f"game-{i}"
            (root / "game").mkdir(parents=True)
            roots.append(root)
            code = (
                "import sys; from core import tools_unren as t; "
                "r = t.toggle_tweak(sys.argv[1], t.TWEAK_DEV, True, "
                "state_path=sys.argv[2]); "
                "assert r['ok'], r"
            )
            env = dict(os.environ, PYTHONPATH=str(ROOT),
                       HOME=str(self.tmp / "home"))
            jobs.append(subprocess.Popen(
                [sys.executable, "-c", code, str(root), str(state)],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        for proc in jobs:
            out, err = proc.communicate(timeout=30)
            self.assertEqual(proc.returncode, 0, out + err)
        data = json.loads(state.read_text(encoding="utf-8"))
        self.assertEqual(len(data["renpy"]), 4)
        for root in roots:
            self.assertIn(root.name, data["renpy"])
            self.assertIn("unren_dev",
                          data["renpy"][root.name]["unren"]["tweaks"])

    def test_concurrent_rpgmaker_tools_state_preserves_games(self):
        state = self.tmp / "rpg-tools_state.json"
        jobs = []
        for i in range(3):
            root = self.tmp / f"rpg-{i}"
            (root / "www" / "js" / "plugins").mkdir(parents=True)
            (root / "www" / "index.html").write_text("<html></html>", encoding="utf-8")
            (root / "www" / "js" / "plugins.js").write_text(
                "var $plugins =\n[\n];\n", encoding="utf-8")
            backup = self.tmp / f"rpg-backup-{i}"
            code = (
                "import sys; from core import tools_rpgmaker as t; "
                "r = t.toggle_plugin(sys.argv[1], 'hide_textbox', True, "
                "game_id=sys.argv[3], state_path=sys.argv[2], "
                "backup_dir=sys.argv[4]); assert r['ok'], r"
            )
            env = dict(os.environ, PYTHONPATH=str(ROOT),
                       HOME=str(self.tmp / "home"))
            jobs.append(subprocess.Popen(
                [sys.executable, "-c", code, str(root), str(state),
                 f"rpg-id-{i}", str(backup)],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True))
        for proc in jobs:
            out, err = proc.communicate(timeout=30)
            self.assertEqual(proc.returncode, 0, out + err)
        data = json.loads(state.read_text(encoding="utf-8"))
        self.assertEqual(len(data["rpgmaker"]), 3)
        for i in range(3):
            self.assertIn("hide_textbox",
                          data["rpgmaker"][f"rpg-id-{i}"]["plugins"])

    def test_harvest_hooks_respects_env_library(self):
        lib = self.tmp / "games.json"
        store.save_json(str(lib), {"games": {"g1": {"name": "G1", "path": "/x/g.exe"}}})
        prefix = self.tmp / "prefix"
        exe = self.tmp / "game.exe"
        exe.write_bytes(b"MZ")
        hooks_dir = prefix / "drive_c" / "Textractor" / "x86"
        hooks_dir.mkdir(parents=True)
        vexe = "Z:" + str(exe).replace("/", "\\")
        (hooks_dir / "SavedHooks.txt").write_text(f"{vexe} , H1 , H2\n", encoding="utf-8")
        env = dict(os.environ, PYTHONPATH=str(ROOT), MIGAKI_GAMES_JSON=str(lib))
        env.pop("MIGAKI_LIVE_EDITOR_TOKEN", None)
        proc = subprocess.run(
            [sys.executable, str(ROOT / "translate" / "harvest-hooks.py"),
             "--exe", str(exe), "--game", "g1", "--prefix", str(prefix)],
            env=env, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(lib.read_text())
        self.assertEqual(data["games"]["g1"]["translate"]["hook_code"], "H1")

        # A missing library must not be created as a side effect of a failed harvest.
        missing = self.tmp / "missing-games.json"
        proc_missing = subprocess.run(
            [sys.executable, str(ROOT / "translate" / "harvest-hooks.py"),
             "--exe", str(exe), "--game", "g1", "--lib", str(missing),
             "--prefix", str(prefix)],
            env=env, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(proc_missing.returncode, 1)
        self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
