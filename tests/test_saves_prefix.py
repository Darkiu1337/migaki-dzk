"""Unit tests for E2 (saves & snapshots) and E3 (unified prefix manager)."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import zipfile

from core import paths, prefix, saves, upgrade


class SavesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.game_dir = self.root / "Game"
        (self.game_dir / "www" / "save").mkdir(parents=True)
        (self.game_dir / "www" / "save" / "file1.rpgsave").write_bytes(b"SAVE_V1")
        self.backup_root = self.root / "backups"
        self.game = {
            "name": "My RPG",
            "runner": "rpgmaker",
            "path": str(self.game_dir),
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_snapshot_manifest_and_restore_with_pre_restore(self):
        res = saves.create_snapshot("my-rpg", self.game, label="before boss", backup_root=self.backup_root, config={})
        self.assertTrue(res["ok"])
        snap_id = res["id"]
        listed = saves.list_snapshots("my-rpg", backup_root=self.backup_root)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["label"], "before boss")

        save_file = self.game_dir / "www" / "save" / "file1.rpgsave"
        save_file.write_bytes(b"SAVE_CORRUPT")

        restored = saves.restore_snapshot(
            "my-rpg", self.game, snap_id, backup_root=self.backup_root, config={}, check_running=False
        )
        self.assertTrue(restored["ok"])
        self.assertEqual(save_file.read_bytes(), b"SAVE_V1")
        self.assertTrue(restored["pre_restore_id"])
        listed2 = saves.list_snapshots("my-rpg", backup_root=self.backup_root)
        self.assertEqual(len(listed2), 2)
        self.assertTrue(any(s["kind"] == "pre-restore" for s in listed2))

    def test_restore_blocks_when_running_and_rejects_traversal(self):
        res = saves.create_snapshot("my-rpg", self.game, backup_root=self.backup_root, config={})
        self.assertTrue(res["ok"])
        with mock.patch("core.saves.process.find_strays", return_value=[9999]):
            blocked = saves.restore_snapshot(
                "my-rpg", self.game, res["id"], backup_root=self.backup_root, config={}, check_running=True
            )
        self.assertFalse(blocked["ok"])
        self.assertIn("Stop the game", blocked["error"])

        evil_zip = saves.snapshots_dir_for("my-rpg", self.backup_root) / "evil.zip"
        with zipfile.ZipFile(evil_zip, "w") as zf:
            zf.writestr("../escape.txt", "bad")
            zf.writestr("manifest.json", json.dumps({"locations": []}))
        bad_res = saves.restore_snapshot(
            "my-rpg", self.game, "evil.zip", backup_root=self.backup_root, config={}, check_running=False
        )
        self.assertFalse(bad_res["ok"])

        bad_id = saves.restore_snapshot(
            "my-rpg", self.game, "../evil.zip", backup_root=self.backup_root, config={}, check_running=False
        )
        self.assertFalse(bad_id["ok"])

        # Missing sha256 in manifest must be rejected (no silent integrity bypass).
        no_sha_zip = saves.snapshots_dir_for("my-rpg", self.backup_root) / "nosha.zip"
        with zipfile.ZipFile(no_sha_zip, "w") as zf:
            zf.writestr("files/in-0/file1.rpgsave", b"TAMPERED")
            zf.writestr("manifest.json", json.dumps({
                "locations": [{"id": "in-0", "kind": "rpgmaker_mv", "path": str(self.game_dir / "www" / "save"),
                               "files": [{"rel": "file1.rpgsave", "arcname": "files/in-0/file1.rpgsave", "sha256": ""}]}]
            }))
        self.assertFalse(saves.restore_snapshot(
            "my-rpg", self.game, "nosha.zip", backup_root=self.backup_root, config={}, check_running=False
        )["ok"])

        # Both rpgmaker_xp (Save01.rvdata2) and root_sav (savedata.json) in the same folder are kept.
        xp_dir = self.root / "XPGame"
        xp_dir.mkdir()
        (xp_dir / "Save01.rvdata2").write_bytes(b"XP")
        (xp_dir / "savedata.json").write_text("{}", encoding="utf-8")
        det_xp = saves.detect_all_saves("xp", {"name": "XP", "runner": "proton", "path": str(xp_dir / "Game.exe")}, config={})
        kinds_xp = {loc["kind"] for loc in det_xp["locations"]}
        self.assertIn("rpgmaker_xp", kinds_xp)
        self.assertIn("root_sav", kinds_xp)

    def test_custom_save_path_and_external_unity_detection(self):
        custom_dir = self.root / "custom-saves"
        custom_dir.mkdir()
        (custom_dir / "slot0.sav").write_bytes(b"DATA")
        pfx_dir = self.root / "prefixes" / "unity-vn"
        unity_save = pfx_dir / "drive_c" / "users" / "steamuser" / "AppData" / "LocalLow" / "Studio" / "Title"
        unity_save.mkdir(parents=True)
        (unity_save / "save.dat").write_bytes(b"UNITY")
        u_dir = self.root / "UnityGame"
        (u_dir / "Title_Data").mkdir(parents=True)
        (u_dir / "Title_Data" / "app.info").write_text("Studio\nTitle\n", encoding="utf-8")
        exe = u_dir / "Title.exe"
        exe.write_bytes(b"MZ")
        game = {"name": "Unity VN", "runner": "proton", "path": str(exe), "prefix_mode": "game", "save_path": str(custom_dir)}
        with mock.patch.object(paths, "PREFIXES_DIR", str(self.root / "prefixes")):
            det = saves.detect_all_saves("unity-vn", game, config={})
        kinds = {loc["kind"] for loc in det["locations"]}
        self.assertIn("custom", kinds)
        self.assertIn("unity_proton", kinds)

    def test_pre_update_snapshot_created_on_apply_upgrade(self):
        import shutil
        new_dir = self.root / "Game_v2"
        (new_dir / "www" / "save").mkdir(parents=True)
        games_json = self.root / "games.json"
        games_json.write_text(json.dumps({"games": {"my-rpg": self.game}}), encoding="utf-8")
        with mock.patch.object(paths, "GAMES_JSON", str(games_json)):
            res = upgrade.apply_upgrade(
                "my-rpg",
                str(new_dir),
                new_runner="rpgmaker",
                new_version="2.0",
                migrate_saves_flag=True,
                remove_old_folder_flag=False,
                backup_root=self.backup_root,
            )
        self.assertTrue(res["ok"])
        snaps = saves.list_snapshots("my-rpg", backup_root=self.backup_root)
        pre_snaps = [s for s in snaps if s["kind"] == "pre-update"]
        self.assertTrue(pre_snaps)

        # F1: restoring a pre-update snapshot after side-by-side folder move & deletion of old dir succeeds.
        shutil.rmtree(self.game_dir)
        new_save = new_dir / "www" / "save" / "file1.rpgsave"
        new_save.write_bytes(b"BROKEN")
        updated_game = json.loads(games_json.read_text(encoding="utf-8"))["games"]["my-rpg"]
        rest = saves.restore_snapshot(
            "my-rpg", updated_game, pre_snaps[0]["id"],
            backup_root=self.backup_root, config={}, check_running=False,
        )
        self.assertTrue(rest["ok"], rest)
        self.assertEqual(new_save.read_bytes(), b"SAVE_V1")

        # Crafted rel_to_game traversal must still be rejected.
        bad_zip = saves.snapshots_dir_for("my-rpg", self.backup_root) / "badrel.zip"
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zf.writestr("files/in-0/file1.rpgsave", b"X")
            zf.writestr("manifest.json", json.dumps({
                "locations": [{"id": "in-0", "kind": "rpgmaker_mv", "path": "/nonexistent/old/save",
                               "rel_to_game": "../escape",
                               "files": [{"rel": "file1.rpgsave", "arcname": "files/in-0/file1.rpgsave",
                                          "sha256": "0" * 64}]}]
            }))
        bad_rel = saves.restore_snapshot(
            "my-rpg", updated_game, "badrel.zip",
            backup_root=self.backup_root, config={}, check_running=False,
        )
        self.assertFalse(bad_rel["ok"])

    def test_restore_aborts_on_pre_restore_failure_and_upgrade_keeps_both_warnings(self):
        snap = saves.create_snapshot("my-rpg", self.game, label="base", backup_root=self.backup_root)
        self.assertTrue(snap["ok"])
        orig_create = saves.create_snapshot

        def _fail_pre_restore(gid, game, **kwargs):
            if kwargs.get("kind") == "pre-restore":
                return {"ok": False, "error": "disk full"}
            return orig_create(gid, game, **kwargs)

        with mock.patch("core.saves.create_snapshot", side_effect=_fail_pre_restore):
            res = saves.restore_snapshot("my-rpg", self.game, snap["id"], backup_root=self.backup_root, config={})
        self.assertFalse(res["ok"])
        self.assertIn("disk full", res["error"])

        new_dir = self.root / "Game_v3"
        (new_dir / "www" / "save").mkdir(parents=True)
        games_json = self.root / "games.json"
        games_json.write_text(json.dumps({"games": {"my-rpg": self.game}}), encoding="utf-8")
        with mock.patch.object(paths, "GAMES_JSON", str(games_json)), \
             mock.patch("core.saves.create_snapshot", return_value={"ok": False, "error": "snap err"}), \
             mock.patch("core.upgrade.trash_old_folder", return_value={"ok": False, "error": "trash err"}):
            up_res = upgrade.apply_upgrade(
                "my-rpg",
                str(new_dir),
                new_runner="rpgmaker",
                new_version="3.0",
                migrate_saves_flag=True,
                remove_old_folder_flag=True,
                backup_root=self.backup_root,
            )
        self.assertTrue(up_res["ok"])
        self.assertIn("snap err", up_res["old_folder_warning"])
        self.assertIn("trash err", up_res["old_folder_warning"])


class PrefixTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pfx_root = self.root / "prefixes"
        self.pfx_root.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_prefix_resolution_precedence(self):
        game = {"name": "Test", "runner": "proton", "path": "/tmp/foo.exe", "prefix_mode": "game"}
        with mock.patch.object(paths, "PREFIXES_DIR", str(self.pfx_root)):
            r_game = prefix.resolve_prefix("my-custom-gid", game, config={})
            self.assertEqual(r_game["mode"], "game")
            self.assertTrue(r_game["path"].endswith("/my-custom-gid"))
            self.assertTrue(r_game["can_reset_mode"])

            r_shared = prefix.resolve_prefix("my-custom-gid", {**game, "prefix_mode": "shared"}, config={})
            self.assertEqual(r_shared["mode"], "shared")
            self.assertTrue(r_shared["path"].endswith("/default"))
            self.assertFalse(r_shared["can_reset_mode"])

            global_pfx = str(self.root / "global-pfx")
            r_custom = prefix.resolve_prefix("my-custom-gid", game, config={"prefix": global_pfx})
            self.assertEqual(r_custom["mode"], "custom")
            self.assertEqual(r_custom["path"], os.path.abspath(global_pfx))
            self.assertFalse(r_custom["can_reset_mode"])

    def test_verb_validation_and_cmd_building(self):
        self.assertEqual(prefix.validate_winetricks_verbs(["cjkfonts vcrun2022", "cjkfonts"]), ["cjkfonts", "vcrun2022"])
        for bad in ("--force", "a;rm -rf /", "$(id)", ""):
            with self.assertRaises(ValueError):
                prefix.validate_winetricks_verbs([bad])

        game = {"name": "Test", "runner": "proton", "path": "/tmp/foo.exe", "prefix_mode": "game"}
        with mock.patch.object(paths, "PREFIXES_DIR", str(self.pfx_root)), \
             mock.patch("core.prefix.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"):
            cmd = prefix.build_prefix_tool_cmd("gid-1", game, "winetricks", verbs=["cjkfonts"], config={})
        self.assertTrue(cmd["ok"])
        self.assertEqual(cmd["argv"], ["/usr/bin/umu-run", "winetricks", "-q", "cjkfonts"])
        self.assertEqual(cmd["env"]["GAMEID"], "gid-1")
        self.assertTrue(cmd["env"]["WINEPREFIX"].endswith("/gid-1"))

    def test_reset_refuses_shared_and_running_game(self):
        game_shared = {"name": "S", "runner": "proton", "path": "/tmp/a.exe", "prefix_mode": "shared"}
        with mock.patch.object(paths, "PREFIXES_DIR", str(self.pfx_root)), \
             mock.patch.object(paths, "DEFAULT_PREFIX", str(self.pfx_root / "default")):
            r1 = prefix.reset_prefix("g1", game_shared, config={}, games={})
            self.assertFalse(r1["ok"])

            # Collision guard: gid="default" with prefix_mode="game" must never resolve to DEFAULT_PREFIX.
            (self.pfx_root / "default").mkdir()
            game_def = {"name": "Default", "runner": "proton", "path": "/tmp/d.exe", "prefix_mode": "game"}
            r_def = prefix.resolve_prefix("default", game_def, config={})
            self.assertNotEqual(r_def["path"], str(self.pfx_root / "default"))
            self.assertTrue(r_def["path"].endswith("/game-default"))

            # Legacy exe-slug fallback when prefixes/<gid> does not exist yet.
            legacy = self.pfx_root / "game"
            legacy.mkdir()
            r_leg = prefix.resolve_prefix("my-custom-id", {"name": "X", "runner": "proton", "path": "/tmp/Game.exe", "prefix_mode": "game"}, config={})
            self.assertEqual(r_leg["path"], str(legacy))
            self.assertTrue(r_leg["legacy_exe_prefix"])

            iso = self.pfx_root / "g2"
            iso.mkdir()
            game_iso = {"name": "I", "runner": "proton", "path": "/tmp/b.exe", "prefix_mode": "game"}
            with mock.patch("core.prefix._prefix_in_use", return_value=True):
                r2 = prefix.reset_prefix("g2", game_iso, config={}, games={})
            self.assertFalse(r2["ok"])
            self.assertIn("Close", r2["error"])


if __name__ == "__main__":
    unittest.main()
