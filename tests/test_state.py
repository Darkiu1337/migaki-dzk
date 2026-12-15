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
        self.assertEqual(names.glossary_path("../evil").rsplit("/", 1)[-1], "evil.json")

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


if __name__ == "__main__":
    unittest.main()
