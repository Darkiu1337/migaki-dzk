"""Unit tests for E5 (portable library export/import and FreeDesktop .desktop shortcuts)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import zipfile

from core import desktop_entry, paths, portable


class PortableTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.games_json = self.root / "games.json"
        self.upscale_json = self.root / "upscale.json"
        self.config_json = self.root / "config.json"
        self.covers_dir = self.root / "covers"
        self.covers_dir.mkdir()
        (self.covers_dir / "demo.jpg").write_bytes(b"\xff\xd8\xffFAKE")

        self.games_json.write_text(json.dumps({
            "games": {
                "alpha": {
                    "name": "Alpha",
                    "runner": "proton",
                    "path": "/nonexistent/alpha.exe",
                    "variant": "L",
                    "catalog": {"archived": "1", "user_status": "completed", "tags": ["vn", "sci-fi"]},
                }
            }
        }), encoding="utf-8")
        self.upscale_json.write_text(json.dumps({"games": {"alpha": {"filter": "cunny"}}}), encoding="utf-8")
        self.config_json.write_text(json.dumps({
            "language": "pt-BR",
            "theme_mode": "omarchy",
            "gui_font": "Inter",
            "f95_cookie": "SECRET_COOKIE_SHOULD_NEVER_EXPORT",
            "api_token": "SECRET_TOKEN",
            "prefix": "/home/secret/prefix",
        }), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _patches(self):
        return (
            mock.patch.object(paths, "GAMES_JSON", str(self.games_json)),
            mock.patch.object(paths, "UPSCALE_JSON", str(self.upscale_json)),
            mock.patch.object(paths, "CONFIG_JSON", str(self.config_json)),
            mock.patch.object(paths, "COVERS_DIR", str(self.covers_dir)),
        )

    def test_export_excludes_secrets_and_roundtrips_merge_replace(self):
        out_zip = self.root / "export.migaki.zip"
        out_csv = self.root / "export.csv"
        p1, p2, p3, p4 = self._patches()
        with p1, p2, p3, p4:
            exp = portable.export_library(str(out_zip), include_covers=True, fmt="zip")
            self.assertTrue(exp["ok"])
            self.assertEqual(exp["covers_count"], 1)

            with zipfile.ZipFile(out_zip, "r") as zf:
                names = set(zf.namelist())
                self.assertNotIn("provider_auth.json", names)
                cfg = json.loads(zf.read("config.json").decode("utf-8"))
                self.assertEqual(cfg["language"], "pt-BR")
                self.assertEqual(cfg["theme_mode"], "omarchy")
                self.assertEqual(cfg["gui_font"], "Inter")
                self.assertNotIn("f95_cookie", cfg)
                self.assertNotIn("api_token", cfg)
                self.assertNotIn("prefix", cfg)

            exp_csv = portable.export_library(str(out_csv), fmt="csv")
            self.assertTrue(exp_csv["ok"])
            self.assertIn("Alpha", out_csv.read_text(encoding="utf-8"))

            # Replace local library with another game, then dry-run + merge back.
            self.games_json.write_text(json.dumps({
                "games": {
                    "beta": {"name": "Beta", "runner": "native", "path": "/no/beta.sh", "catalog": {"archived": "1"}}
                }
            }), encoding="utf-8")
            dry = portable.import_library(str(out_zip), mode="merge", dry_run=True)
            self.assertTrue(dry["ok"])
            self.assertEqual(dry["added"], 1)
            self.assertNotIn("alpha", json.loads(self.games_json.read_text())["games"])

            merged = portable.import_library(str(out_zip), mode="merge", dry_run=False)
            self.assertTrue(merged["ok"])
            g_after_merge = json.loads(self.games_json.read_text())["games"]
            self.assertEqual(set(g_after_merge.keys()), {"alpha", "beta"})
            c_after_merge = json.loads(self.config_json.read_text())
            self.assertEqual(c_after_merge["theme_mode"], "omarchy")
            self.assertEqual(c_after_merge["gui_font"], "Inter")

            replaced = portable.import_library(str(out_zip), mode="replace", dry_run=False)
            self.assertTrue(replaced["ok"])
            g_after_replace = json.loads(self.games_json.read_text())["games"]
            self.assertEqual(set(g_after_replace.keys()), {"alpha"})

    def test_import_rejects_zip_slip(self):
        bad_zip = self.root / "bad.zip"
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zf.writestr("../pwn.txt", "nope")
            zf.writestr("games.json", json.dumps({"games": {}}))
        p1, p2, p3, p4 = self._patches()
        with p1, p2, p3, p4:
            res = portable.import_library(str(bad_zip), mode="merge", dry_run=True)
        self.assertFalse(res["ok"])

        # Empty object `{}` must be rejected and replace must refuse wiping existing library.
        empty_zip = self.root / "empty-entry.zip"
        with zipfile.ZipFile(empty_zip, "w") as zf:
            zf.writestr("games.json", json.dumps({"games": {"broken": {}}}))
            zf.writestr("covers/evil.sh", "#!/bin/sh\n")
        with p1, p2, p3, p4:
            rep = portable.import_library(str(empty_zip), mode="replace", dry_run=False)
            self.assertFalse(rep["ok"])
            self.assertIn("alpha", json.loads(self.games_json.read_text())["games"])
            dry = portable.import_library(str(empty_zip), mode="merge", dry_run=True)
            self.assertEqual(dry["skipped"], 1)
            self.assertEqual(dry["covers_count"], 0)

    def test_import_stages_covers_before_mutating_stores(self):
        orig_games_text = self.games_json.read_text(encoding="utf-8")
        overflow_zip = self.root / "overflow.migaki.zip"
        incoming = {
            "games": {
                "gamma": {"name": "Gamma", "runner": "native", "path": "/no/gamma.sh", "catalog": {"archived": "1"}}
            }
        }
        with zipfile.ZipFile(overflow_zip, "w") as zf:
            zf.writestr("games.json", json.dumps(incoming))
            zf.writestr("covers/big.png", b"\x89PNG" + b"X" * 256)
        real_read = portable._read_zip_entry_bounded

        def _fail_on_cover(zf, name, limit_remaining):
            if name == "covers/big.png":
                raise ValueError("Archive exceeds safety size limit.")
            return real_read(zf, name, limit_remaining)

        p1, p2, p3, p4 = self._patches()
        with p1, p2, p3, p4, mock.patch.object(portable, "_read_zip_entry_bounded", side_effect=_fail_on_cover):
            res = portable.import_library(str(overflow_zip), mode="replace", dry_run=False)
        self.assertFalse(res["ok"])
        self.assertEqual(self.games_json.read_text(encoding="utf-8"), orig_games_text)


class DesktopEntryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.apps = Path(self.tmp.name) / "applications"

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_escape_status_and_safe_remove(self):
        game = {"name": "My Game\nBad\\Line", "runner": "proton", "path": "/tmp/g.exe"}
        created = desktop_entry.create_desktop_entry("my-game", game, apps_dir=self.apps)
        self.assertTrue(created["ok"])
        p = Path(created["path"])
        txt = p.read_text(encoding="utf-8")
        self.assertIn("Name=My Game Bad\\\\Line", txt)
        self.assertIn("X-Migaki-GameId=my-game", txt)
        self.assertTrue(desktop_entry.desktop_entry_status("my-game", apps_dir=self.apps)["managed"])

        # Refuse to delete or overwrite a file without the matching X-Migaki-GameId marker.
        p.write_text("[Desktop Entry]\nName=Foreign\n", encoding="utf-8")
        self.assertFalse(desktop_entry.create_desktop_entry("my-game", game, apps_dir=self.apps)["ok"])
        refused = desktop_entry.remove_desktop_entry("my-game", apps_dir=self.apps)
        self.assertFalse(refused["ok"])
        self.assertTrue(p.exists())
        p.unlink()

        # Verify double-layer backslash escaping for FreeDesktop Exec= paths.
        self.assertEqual(desktop_entry._quote_exec_arg(r"/tmp/a\b c/migaki"), '"/tmp/a\\\\\\\\b c/migaki"')

        # Remove succeeds once marker matches.
        desktop_entry.create_desktop_entry("my-game", game, apps_dir=self.apps)
        removed = desktop_entry.remove_desktop_entry("my-game", apps_dir=self.apps)
        self.assertTrue(removed["ok"])
        self.assertFalse(p.exists())

        # Archived game refuses shortcut creation.
        arch = {"name": "Old", "runner": "proton", "path": "", "catalog": {"archived": "1"}}
        self.assertFalse(desktop_entry.create_desktop_entry("old", arch, apps_dir=self.apps)["ok"])


if __name__ == "__main__":
    unittest.main()
