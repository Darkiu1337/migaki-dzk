"""Tests for core/upgrade.py: version comparison, matching, save migration, safe Trash, and scan_folder integration."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import detect, store, upgrade


class VersionCompareTests(unittest.TestCase):
    def test_compare_versions_ordering(self):
        self.assertEqual(upgrade.compare_versions("0.6b", "0.7"), 1)
        self.assertEqual(upgrade.compare_versions("0.7", "0.6b"), -1)
        self.assertEqual(upgrade.compare_versions("0.6", "0.6a"), 1)
        self.assertEqual(upgrade.compare_versions("0.6a", "0.6b"), 1)
        self.assertEqual(upgrade.compare_versions("v0.3.5", "v0.3.5.3"), 1)
        self.assertEqual(upgrade.compare_versions("Ch. 5 P3", "Ch. 6 P1"), 1)
        self.assertEqual(upgrade.compare_versions("0.9 alpha", "0.9 beta"), 1)
        self.assertEqual(upgrade.compare_versions("0.9 beta", "0.9"), 1)
        self.assertEqual(upgrade.compare_versions("v1.0", "1.0.0"), 0)
        self.assertIsNone(upgrade.compare_versions("", "0.7"))
        self.assertIsNone(upgrade.compare_versions("0.7", ""))


class UpgradeIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="migaki-upgrade-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.games_json = self.tmp / "games.json"
        self.upscale_json = self.tmp / "upscale.json"
        self.backup_root = self.tmp / "backups"
        self.trash_home = self.tmp / "xdg_data"
        self.trash_home.mkdir()
        self.parent = self.tmp / "Games"
        self.parent.mkdir()
        self._patches = [
            mock.patch("core.paths.GAMES_JSON", str(self.games_json)),
            mock.patch("core.paths.UPSCALE_JSON", str(self.upscale_json)),
            mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.trash_home)}),
        ]
        for p in self._patches:
            p.start()
            self.addCleanup(p.stop)

    def _make_rpgmaker_mv(self, folder_name: str, title: str = "Village Tale", saves: dict[str, bytes] | None = None) -> Path:
        root = self.parent / folder_name
        (root / "www" / "js").mkdir(parents=True)
        (root / "www" / "data").mkdir(parents=True)
        (root / "www" / "index.html").write_text("<html></html>", encoding="utf-8")
        (root / "www" / "js" / "rpg_core.js").write_text("// core", encoding="utf-8")
        (root / "www" / "data" / "System.json").write_text(json.dumps({"gameTitle": title}), encoding="utf-8")
        if saves:
            sdir = root / "www" / "save"
            sdir.mkdir(parents=True)
            for fn, data in saves.items():
                (sdir / fn).write_bytes(data)
        return root

    def _make_rpgmaker_mz(self, folder_name: str, title: str = "Village Tale", saves: dict[str, bytes] | None = None) -> Path:
        root = self.parent / folder_name
        (root / "js").mkdir(parents=True)
        (root / "data").mkdir(parents=True)
        (root / "index.html").write_text("<html></html>", encoding="utf-8")
        (root / "js" / "rmmz_core.js").write_text("// mz", encoding="utf-8")
        (root / "data" / "System.json").write_text(json.dumps({"gameTitle": title}), encoding="utf-8")
        if saves:
            sdir = root / "save"
            sdir.mkdir(parents=True)
            for fn, data in saves.items():
                (sdir / fn).write_bytes(data)
        return root

    def _make_renpy_native(self, folder_name: str, stem: str, version: str = "", saves: dict[str, bytes] | None = None) -> Path:
        root = self.parent / folder_name
        (root / "renpy").mkdir(parents=True)
        (root / "game").mkdir(parents=True)
        sh = root / f"{stem}.sh"
        sh.write_text("#!/bin/sh\n", encoding="utf-8")
        sh.chmod(0o755)
        if version:
            (root / "game" / "options.rpy").write_text(f'define config.version = "{version}"\n', encoding="utf-8")
        if saves:
            sdir = root / "game" / "saves"
            sdir.mkdir(parents=True)
            for fn, data in saves.items():
                (sdir / fn).write_bytes(data)
        return root

    def test_match_cross_runner_dlsite_and_no_false_matches(self):
        new_renpy = self._make_renpy_native("mysummerjob-0.7-pc", "mysummerjob")
        games = {
            "mysummerjob-0-6b-pc": {
                "name": "My Summer Job",
                "runner": "proton",
                "path": str(self.parent / "mysummerjob-0.6b-pc" / "mysummerjob.exe"),
                "catalog": {"archived": "1", "installed_version": "0.6b"},
            },
            "other-game": {
                "name": "Winter Cabin",
                "runner": "native",
                "path": str(self.parent / "winter" / "winter.sh"),
                "catalog": {"archived": "0", "installed_version": "1.0"},
            },
        }
        m = upgrade.match_existing_game(str(new_renpy / "mysummerjob.sh"), runner="native", games=games)
        self.assertTrue(m["matched"])
        self.assertEqual(m["gid"], "mysummerjob-0-6b-pc")
        self.assertEqual(m["relation"], "upgrade")
        self.assertEqual(m["new_version"], "0.7")

        # DLsite code match across different folder names
        dl_new = self._make_rpgmaker_mv("Completely Different Name RJ01589226 v1.2", title="Totally Other")
        dl_games = {
            "dlsite-item": {
                "name": "Osananajimi to Natsu no Nanokakkan",
                "runner": "rpgmaker",
                "path": str(self.parent / "Old Title - RJ01589226"),
                "catalog": {"sources": [{"provider": "dlsite", "id": "RJ01589226"}]},
            }
        }
        m2 = upgrade.match_existing_game(str(dl_new), runner="rpgmaker", games=dl_games)
        self.assertTrue(m2["matched"])
        self.assertEqual(m2["gid"], "dlsite-item")
        self.assertEqual(m2["match_reason"], "dlsite_code")

        # Distinct games must not false-match
        unrelated = self._make_rpgmaker_mv("Game 2", title="Game 2")
        games_distinct = {
            "game-1": {"name": "Game 1", "runner": "rpgmaker", "path": str(self.parent / "Game 1")}
        }
        m3 = upgrade.match_existing_game(str(unrelated), runner="rpgmaker", games=games_distinct)
        self.assertFalse(m3["matched"])

    def test_migrate_saves_mv_to_mv_and_mz_and_backup_on_collision(self):
        old_mv = self._make_rpgmaker_mv("Village Tale v0.3", saves={"file1.rpgsave": b"OLD_SAVE_1", "global.rpgsave": b"G"})
        new_mv = self._make_rpgmaker_mv("Village Tale v0.4", saves={"file1.rpgsave": b"NEW_EXISTING"})
        res = upgrade.migrate_saves(str(old_mv), str(new_mv), gid="village", backup_root=self.backup_root)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["copied"], 2)
        self.assertEqual(res["backed_up"], 1)
        self.assertEqual((new_mv / "www" / "save" / "file1.rpgsave").read_bytes(), b"OLD_SAVE_1")
        self.assertEqual((new_mv / "www" / "save" / "global.rpgsave").read_bytes(), b"G")
        backup_file = Path(res["backup_dir"]) / "www" / "save" / "file1.rpgsave"
        self.assertEqual(backup_file.read_bytes(), b"NEW_EXISTING")

        # Cross-layout MV www/save -> MZ save/
        new_mz = self._make_rpgmaker_mz("Village Tale MZ v1.0")
        res_mz = upgrade.migrate_saves(str(old_mv), str(new_mz), gid="village-mz", backup_root=self.backup_root)
        self.assertTrue(res_mz["ok"], res_mz)
        self.assertEqual((new_mz / "save" / "file1.rpgsave").read_bytes(), b"OLD_SAVE_1")

        # XP/VX/VXAce root-level saves
        old_xp = self.parent / "XPGame v1.0"
        new_xp = self.parent / "XPGame v1.1"
        old_xp.mkdir()
        new_xp.mkdir()
        (old_xp / "Save01.rvdata2").write_bytes(b"XPDATA")
        res_xp = upgrade.migrate_saves(str(old_xp), str(new_xp), gid="xp", backup_root=self.backup_root)
        self.assertTrue(res_xp["ok"], res_xp)
        self.assertEqual((new_xp / "Save01.rvdata2").read_bytes(), b"XPDATA")

        # Ren'Py in-folder saves
        old_rp = self._make_renpy_native("Novel v0.1", "novel", saves={"1-1-LT1.save": b"RP1", "persistent": b"PERS"})
        new_rp = self._make_renpy_native("Novel v0.2", "novel")
        res_rp = upgrade.migrate_saves(str(old_rp), str(new_rp), gid="novel", backup_root=self.backup_root)
        self.assertTrue(res_rp["ok"], res_rp)
        self.assertEqual((new_rp / "game" / "saves" / "1-1-LT1.save").read_bytes(), b"RP1")

    def test_trash_old_folder_safety_and_wrapper_cleanup(self):
        wrapper = self.parent / "WrapOld"
        old_dir = wrapper / "InnerGame"
        new_dir = self.parent / "NewGame"
        old_dir.mkdir(parents=True)
        new_dir.mkdir()
        (old_dir / "keep.txt").write_text("hi", encoding="utf-8")

        # Refuses protected dir, home, root, overlapping new_folder, and referenced folder
        self.assertFalse(upgrade.trash_old_folder(str(self.parent), protected_dirs=[str(self.parent)])["ok"])
        self.assertFalse(upgrade.trash_old_folder(str(Path.home()))["ok"])
        self.assertFalse(upgrade.trash_old_folder("/")["ok"])
        self.assertFalse(upgrade.trash_old_folder(str(wrapper), new_folder=str(old_dir))["ok"])
        ref_games = {"other": {"name": "Other", "runner": "rpgmaker", "path": str(old_dir)}}
        self.assertFalse(upgrade.trash_old_folder(str(old_dir), new_folder=str(new_dir), games=ref_games)["ok"])

        # Mock gio absent -> uses FreeDesktop Trash fallback into temp XDG_DATA_HOME
        with mock.patch("shutil.which", return_value=None):
            res = upgrade.trash_old_folder(
                str(old_dir),
                new_folder=str(new_dir),
                games=ref_games,
                skip_gids={"other"},
                protected_dirs=[str(self.parent)],
            )
        self.assertTrue(res["ok"], res)
        self.assertFalse(old_dir.exists())
        self.assertFalse(wrapper.exists())  # empty single-child wrapper removed
        self.assertTrue(self.parent.exists())  # protected parent preserved
        trashed = self.trash_home / "Trash" / "files" / "InnerGame" / "keep.txt"
        self.assertEqual(trashed.read_text(encoding="utf-8"), "hi")

    def test_apply_upgrade_preserves_catalog_aborts_on_copy_error_and_merges(self):
        old_mv = self._make_rpgmaker_mv("Village Tale v0.3", saves={"file1.rpgsave": b"SAVE03"})
        new_mv = self._make_rpgmaker_mv("Village Tale v0.4")
        store.save_json(str(self.games_json), {
            "games": {
                "village-v03": {
                    "name": "Village Tale",
                    "runner": "rpgmaker",
                    "path": str(old_mv),
                    "variant": "Soft_L",
                    "catalog": {
                        "archived": "0",
                        "user_status": "playing",
                        "rating": 5,
                        "favorite": "1",
                        "notes": "Keep my notes",
                        "installed_version": "0.3",
                        "latest_version": "0.4",
                        "ignored_version": "0.4",
                        "sources": [{"provider": "f95zone", "id": "12345"}],
                    },
                },
                "village-v04-dup": {
                    "name": "Village Tale v0.4",
                    "runner": "rpgmaker",
                    "path": str(new_mv),
                    "catalog": {"installed_version": "0.4"},
                },
            }
        })
        store.save_json(str(self.upscale_json), {"games": {"village-v03": {"filter": "cunny"}}})

        # Failure in save migration must abort without modifying games.json or removing old folder.
        with mock.patch("shutil.copy2", side_effect=OSError("disk full")):
            fail_res = upgrade.apply_upgrade(
                "village-v03",
                str(new_mv),
                new_runner="rpgmaker",
                new_version="0.4",
                migrate_saves_flag=True,
                remove_old_folder_flag=True,
                backup_root=self.backup_root,
            )
        self.assertFalse(fail_res["ok"])
        self.assertTrue(old_mv.is_dir())
        self.assertEqual(store.load_games()["village-v03"]["path"], str(old_mv))

        # Successful upgrade + merge + save migration + trash
        with mock.patch("shutil.which", return_value=None):
            ok_res = upgrade.apply_upgrade(
                "village-v03",
                str(new_mv),
                new_runner="rpgmaker",
                new_version="0.4",
                migrate_saves_flag=True,
                remove_old_folder_flag=True,
                merge_remove_gid="village-v04-dup",
                protected_dirs=[str(self.parent)],
                backup_root=self.backup_root,
            )
        self.assertTrue(ok_res["ok"], ok_res)
        self.assertEqual(ok_res["saves_copied"], 1)
        self.assertTrue(ok_res["old_folder_removed"])
        self.assertEqual(ok_res["merged_removed_gid"], "village-v04-dup")
        self.assertFalse(old_mv.exists())
        self.assertEqual((new_mv / "www" / "save" / "file1.rpgsave").read_bytes(), b"SAVE03")

        games_after = store.load_games()
        self.assertIn("village-v03", games_after)
        self.assertNotIn("village-v04-dup", games_after)
        g = games_after["village-v03"]
        self.assertEqual(g["path"], str(new_mv))
        self.assertEqual(g["variant"], "Soft_L")
        self.assertEqual(g["catalog"]["archived"], "0")
        self.assertEqual(g["catalog"]["installed_version"], "0.4")
        self.assertEqual(g["catalog"]["ignored_version"], "")
        self.assertEqual(g["catalog"]["user_status"], "playing")
        self.assertEqual(g["catalog"]["rating"], 5)
        self.assertEqual(g["catalog"]["notes"], "Keep my notes")

    def test_scan_folder_upgrades_siblings_and_library_pairs(self):
        # 1. Existing old RPG Maker on disk + new folder on disk
        old_mv = self._make_rpgmaker_mv("Village Tale v0.3", saves={"file1.rpgsave": b"S"})
        new_mv = self._make_rpgmaker_mv("Village Tale v0.4")
        # 2. Un-cataloged sibling pair
        self._make_rpgmaker_mv("Island Story v0.1", title="Island Story", saves={"file1.rpgsave": b"IS"})
        self._make_rpgmaker_mv("Island Story v0.2", title="Island Story")
        # 3. Existing archived old + installed new duplicate pair in library
        msj_new = self._make_renpy_native("mysummerjob-0.7-pc", "mysummerjob")

        games = {
            "village": {
                "name": "Village Tale",
                "runner": "rpgmaker",
                "path": str(old_mv),
                "catalog": {"installed_version": "0.3"},
            },
            "mysummerjob-0-6b-pc": {
                "name": "My Summer Job",
                "runner": "proton",
                "path": str(self.parent / "mysummerjob-0.6b-pc" / "mysummerjob.exe"),
                "catalog": {
                    "archived": "1",
                    "installed_version": "0.6b",
                    "sources": [{"provider": "f95zone", "id": "290773"}],
                },
            },
            "mysummerjob-0-7-pc": {
                "name": "mysummerjob-0.7-pc",
                "runner": "native",
                "path": str(msj_new / "mysummerjob.sh"),
                "catalog": {"archived": "0", "installed_version": "0.7"},
            },
        }
        res = detect.scan_folder(str(self.parent), games=games)
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["removed"]), 0)

        # Island Story collapses to v0.2 with v0.1 as older_folders
        self.assertEqual(len(res["ready"]), 1)
        self.assertEqual(res["ready"][0]["version"], "v0.2")
        self.assertEqual(len(res["ready"][0]["older_folders"]), 1)
        self.assertEqual(res["ready"][0]["older_folders"][0]["saves"]["total_files"], 1)

        # Upgrades contains both Village Tale and My Summer Job merge
        up_by_gid = {u["gid"]: u for u in res["upgrades"]}
        self.assertIn("village", up_by_gid)
        self.assertTrue(up_by_gid["village"]["old_folder_exists"])
        self.assertEqual(up_by_gid["village"]["saves"]["total_files"], 1)
        self.assertEqual(up_by_gid["village"]["merge_remove_gid"], "")

        self.assertIn("mysummerjob-0-6b-pc", up_by_gid)
        self.assertEqual(up_by_gid["mysummerjob-0-6b-pc"]["merge_remove_gid"], "mysummerjob-0-7-pc")

    def test_build_library_index_matches_linear_match_existing_game(self):
        new_mv = self._make_rpgmaker_mv("Village Tale v0.4")
        old_mv = self._make_rpgmaker_mv("Village Tale v0.3")
        games = {
            "g-alpha": {
                "name": "Alpha",
                "runner": "proton",
                "path": str(self.parent / "alpha" / "Game.exe"),
                "catalog": {"sources": [{"provider": "dlsite", "id": "RJ123456"}]},
            },
            "g-village": {
                "name": "Village Tale",
                "runner": "rpgmaker",
                "path": str(old_mv),
                "catalog": {"installed_version": "0.3"},
            },
        }
        lib_index = upgrade.build_library_index(games)
        linear = upgrade.match_existing_game(str(new_mv), runner="rpgmaker", name="Village Tale v0.4", games=games)
        indexed = upgrade.match_existing_game(
            str(new_mv), runner="rpgmaker", name="Village Tale v0.4",
            games=games, library_index=lib_index,
        )
        self.assertEqual(indexed, linear)
        self.assertTrue(indexed["matched"])
        self.assertEqual(indexed["gid"], "g-village")

    def test_trash_folder_cli_skip_gid(self):
        import json
        import subprocess
        import sys
        # Put a deep folder (>=3 parts) inside self.parent so safety checks pass.
        shared = self._make_rpgmaker_mv("SharedGame")
        single = self._make_rpgmaker_mv("SingleGame")
        games_file = self.tmp / "games.json"
        games_file.write_text(json.dumps({
            "games": {
                "g-shared-1": {"name": "Shared 1", "runner": "rpgmaker", "path": str(shared)},
                "g-shared-2": {"name": "Shared 2", "runner": "rpgmaker", "path": str(shared)},
                "g-single": {"name": "Single", "runner": "rpgmaker", "path": str(single)},
            }
        }), encoding="utf-8")
        xdg_data = self.tmp / "xdg-data"
        xdg_data.mkdir()
        env = dict(
            os.environ,
            MIGAKI_GAMES_JSON=str(games_file),
            XDG_DATA_HOME=str(xdg_data),
            PATH="/nonexistent-trash-bin",
        )
        # Skipping only one of two games sharing the folder must still refuse.
        res_block = subprocess.run(
            [sys.executable, "-m", "core", "trash-folder", str(shared), "--skip-gid", "g-shared-1", "--json"],
            capture_output=True, text=True, env=env, timeout=10,
        )
        self.assertNotEqual(res_block.returncode, 0)
        self.assertTrue(shared.is_dir())
        # Skipping the sole owning game succeeds and moves it to the isolated XDG Trash.
        res_ok = subprocess.run(
            [sys.executable, "-m", "core", "trash-folder", str(single), "--skip-gid", "g-single", "--json"],
            capture_output=True, text=True, env=env, timeout=10,
        )
        self.assertEqual(res_ok.returncode, 0, res_ok.stdout + res_ok.stderr)
        self.assertTrue(json.loads(res_ok.stdout)["ok"])
        self.assertFalse(single.exists())
        self.assertTrue((xdg_data / "Trash" / "files").is_dir())


if __name__ == "__main__":
    unittest.main()
