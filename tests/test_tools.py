"""Unit tests for Migaki's RPG Maker and Ren'Py tool modules.

The suite is intentionally self-contained: every game tree, state file,
backup directory and cache lives under a temporary directory, and no test
performs a network request.
"""
from __future__ import annotations

import json
import os
import pickle
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile
from unittest import mock
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import tools_renpy as renpy_tools
from core import tools_rpgmaker as rpg_tools
from core import tools_rpgmaker_decrypt as rpg_decrypt
from core import tools_unren as unren_tools


class TempDirTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="migaki-tools-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        old_tok = os.environ.get("MIGAKI_LIVE_EDITOR_TOKEN")
        os.environ["MIGAKI_LIVE_EDITOR_TOKEN"] = "test-live-token"
        self.addCleanup(lambda: os.environ.__setitem__("MIGAKI_LIVE_EDITOR_TOKEN", old_tok)
                        if old_tok is not None else os.environ.pop("MIGAKI_LIVE_EDITOR_TOKEN", None))
        self.state_path = self.tmp / "state" / "tools_state.json"
        self.backup_dir = self.tmp / "backups"
        self.cache_dir = self.tmp / "cache" / "urm"

    # -- filesystem helpers -------------------------------------------------

    def write(self, path: Path, text: str, encoding: str = "utf-8") -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding=encoding)
        return path

    def write_bytes(self, path: Path, data: bytes) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def make_mv_game(self, name: str = "mv-game") -> tuple[Path, Path]:
        root = self.tmp / name
        js = root / "www" / "js"
        (js / "plugins").mkdir(parents=True)
        self.write(root / "www" / "index.html", "<html></html>")
        self.write(js / "plugins.js", "var $plugins =\n[\n];\n")
        return root, js

    def make_mz_game(self, name: str = "mz-game") -> tuple[Path, Path]:
        root = self.tmp / name
        js = root / "js"
        (js / "plugins").mkdir(parents=True)
        self.write(root / "index.html", "<html></html>")
        self.write(js / "rmmz_core.js", "// RPG Maker MZ core")
        self.write(js / "plugins.js", "var $plugins =\n[\n];\n")
        return root, js

    def make_renpy_game(self, name: str = "renpy-game") -> tuple[Path, Path]:
        root = self.tmp / name
        game = root / "game"
        (root / "renpy").mkdir(parents=True, exist_ok=True)
        game.mkdir(parents=True, exist_ok=True)
        return root, game


# ---------------------------------------------------------------------------
# RPG Maker
# ---------------------------------------------------------------------------

class RpgMakerTests(TempDirTestCase):
    def test_find_js_dir_mv_mz_and_direct_js(self) -> None:
        mv_root, mv_js = self.make_mv_game("mv")
        self.assertEqual(rpg_tools.find_js_dir(mv_root), mv_js)
        self.assertEqual(rpg_tools.engine_variant(mv_js), "MV")

        mz_root, mz_js = self.make_mz_game("mz")
        self.assertEqual(rpg_tools.find_js_dir(mz_root), mz_js)
        self.assertEqual(rpg_tools.engine_variant(mz_js), "MZ")

        # A path pointing straight at js/ must also resolve.
        self.assertEqual(rpg_tools.find_js_dir(mz_js), mz_js)
        self.assertIsNone(rpg_tools.find_js_dir(self.tmp / "not-a-game"))

    def test_managed_plugins_valid_js_syntax(self) -> None:
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        for key, spec in rpg_tools.PLUGINS.items():
            proc = subprocess.run(
                ["node", "--check", "-"],
                input=spec.source,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"{key} ({spec.filename}): {proc.stderr}")

    def test_install_and_uninstall_every_plugin(self) -> None:
        root, js = self.make_mv_game()
        original = (js / "plugins.js").read_bytes()

        for key, spec in rpg_tools.PLUGINS.items():
            result = rpg_tools.toggle_plugin(
                root, key, True, state_path=self.state_path, backup_dir=self.backup_dir,
                include_user_lang=False,
            )
            self.assertTrue(result["ok"], result)
            self.assertTrue(result["active"])
            self.assertTrue((js / "plugins" / spec.filename).is_file())
            self.assertEqual(
                (js / "plugins" / spec.filename).read_bytes(),
                rpg_tools._expected_plugin_bytes(key, include_user_lang=False),
            )

        text = (js / "plugins.js").read_text(encoding="utf-8")
        for spec in rpg_tools.PLUGINS.values():
            self.assertTrue(rpg_tools.is_plugin_enabled(text, spec.name))

        status = rpg_tools.status(root, state_path=self.state_path)
        self.assertTrue(status["supported"])
        self.assertTrue(all(entry["active"] for entry in status["plugins"].values()))

        for key, spec in rpg_tools.PLUGINS.items():
            result = rpg_tools.toggle_plugin(
                root, key, False, state_path=self.state_path, backup_dir=self.backup_dir
            )
            self.assertTrue(result["ok"], result)
            self.assertFalse(result["active"])
            self.assertFalse((js / "plugins" / spec.filename).exists())

        # The untouched original plugins.js is restored after the last plugin.
        self.assertEqual((js / "plugins.js").read_bytes(), original)

    def test_plugins_js_backup_and_restore(self) -> None:
        root, js = self.make_mv_game()
        original = 'var $plugins =\n[\n    {"name":"SomeGamePlugin","status":true,"description":"x","parameters":{}}\n];\n'
        self.write(js / "plugins.js", original)

        rpg_tools.toggle_plugin(
            root, "hide_textbox", True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        backups = list(self.backup_dir.rglob("plugins.js.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), original)

        rpg_tools.toggle_plugin(
            root, "hide_textbox", False, state_path=self.state_path, backup_dir=self.backup_dir
        )
        restored = (js / "plugins.js").read_text(encoding="utf-8")
        self.assertEqual(restored, original)
        self.assertIn("SomeGamePlugin", restored)

    def test_idempotent_enable_and_disable(self) -> None:
        root, js = self.make_mv_game()
        first = rpg_tools.toggle_plugin(
            root, "no_alt_skip", True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        after_first = (js / "plugins.js").read_bytes()
        second = rpg_tools.toggle_plugin(
            root, "no_alt_skip", True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertTrue(first["ok"])
        self.assertTrue(second["ok"])
        self.assertTrue(second["active"])
        self.assertIn("already", second["message"].lower())
        self.assertEqual((js / "plugins.js").read_bytes(), after_first)

        off_first = rpg_tools.toggle_plugin(
            root, "no_alt_skip", False, state_path=self.state_path, backup_dir=self.backup_dir
        )
        off_second = rpg_tools.toggle_plugin(
            root, "no_alt_skip", False, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertTrue(off_first["ok"])
        self.assertTrue(off_second["ok"])
        self.assertFalse(off_second["active"])

    def test_sync_installed_plugins_updates_outdated_and_skips_unrelated(self) -> None:
        root, js = self.make_mv_game("sync-test")
        # Enable live_editor and hide_textbox, then replace live_editor with an older Migaki copy.
        rpg_tools.toggle_plugin(
            root, "live_editor", True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        rpg_tools.toggle_plugin(
            root, "hide_textbox", True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        live_path = js / "plugins" / "Migaki_LiveEditor.js"
        old_migaki_js = (
            "/*:\n * @author Migaki\n * Installed and managed automatically by Migaki.\n */\n"
            "(function(){ /* old version without set_lang */ })();\n"
        )
        live_path.write_text(old_migaki_js, encoding="utf-8")

        # Simulate a non-Migaki custom file for a disabled plugin: must not be touched.
        custom_path = js / "plugins" / "Migaki_NoAltSkip.js"
        custom_path.write_text("// user custom script\n", encoding="utf-8")

        updated = rpg_tools.sync_installed_plugins(
            root, state_path=self.state_path, backup_dir=self.backup_dir,
            include_user_lang=False,
        )
        self.assertEqual(updated, ["live_editor"])
        self.assertEqual(
            live_path.read_bytes(),
            rpg_tools._expected_plugin_bytes("live_editor", include_user_lang=False),
        )
        self.assertEqual(custom_path.read_text(encoding="utf-8"), "// user custom script\n")

        # Second sync is a no-op because everything is already up to date.
        self.assertEqual(
            rpg_tools.sync_installed_plugins(
                root, state_path=self.state_path, backup_dir=self.backup_dir,
                include_user_lang=False,
            ),
            [],
        )

        # Even if enabled in plugins.js, an unrelated non-Migaki file must not be overwritten.
        self.write(
            js / "plugins.js",
            'var $plugins = [{"name":"Migaki_NoAltSkip","status":true,"description":"x","parameters":{}}];\n',
        )
        self.assertEqual(
            rpg_tools.sync_installed_plugins(
                root, state_path=self.state_path, backup_dir=self.backup_dir,
                include_user_lang=False,
            ),
            [],
        )
        self.assertEqual(custom_path.read_text(encoding="utf-8"), "// user custom script\n")

    def test_preserves_cp932_encoding(self) -> None:
        root, js = self.make_mv_game("cp932")
        original_text = (
            "var $plugins =\n[\n"
            '    {"name":"GameTitle","status":true,"description":"ゲーム","parameters":{}}\n'
            "];\n"
        )
        self.write_bytes(js / "plugins.js", original_text.encode("cp932"))

        rpg_tools.toggle_plugin(
            root, "hide_textbox", True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        raw = (js / "plugins.js").read_bytes()
        decoded = raw.decode("cp932")
        self.assertIn("Migaki_HideTextbox", decoded)
        self.assertIn("ゲーム", decoded)
        self.assertNotIn(b"\xef\xbb\xbf", raw)

        rpg_tools.toggle_plugin(
            root, "hide_textbox", False, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertEqual((js / "plugins.js").read_bytes(), original_text.encode("cp932"))

    def test_preserves_utf8_bom(self) -> None:
        root, js = self.make_mv_game("bom")
        original = b"\xef\xbb\xbf" + b"var $plugins =\n[\n];\n"
        self.write_bytes(js / "plugins.js", original)

        rpg_tools.toggle_plugin(
            root, "save_slots_100", True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        raw = (js / "plugins.js").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn("Migaki_SaveSlots100", raw.decode("utf-8-sig"))

        rpg_tools.toggle_plugin(
            root, "save_slots_100", False, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertEqual((js / "plugins.js").read_bytes(), original)

    def test_detects_and_replaces_legacy_anishade_plugin(self) -> None:
        root, js = self.make_mv_game("legacy")
        self.write(
            js / "plugins.js",
            'var $plugins = [{"name":"AniShade_HideTextbox","status":true,'
            '"description":"AniShade","parameters":{}}];\n',
        )
        self.write(js / "plugins" / "AniShade_HideTextbox.js", "// legacy plugin")

        status = rpg_tools.status(root, state_path=self.state_path)
        self.assertTrue(status["plugins"]["hide_textbox"]["active"])

        result = rpg_tools.toggle_plugin(
            root, "hide_textbox", True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["active"])
        self.assertFalse((js / "plugins" / "AniShade_HideTextbox.js").exists())
        self.assertTrue((js / "plugins" / "Migaki_HideTextbox.js").is_file())
        text = (js / "plugins.js").read_text(encoding="utf-8")
        self.assertFalse(rpg_tools.is_plugin_enabled(text, "AniShade_HideTextbox"))
        self.assertTrue(rpg_tools.is_plugin_enabled(text, "Migaki_HideTextbox"))

        # Disabling again removes the migrated plugin and leaves nothing enabled.
        rpg_tools.toggle_plugin(
            root, "hide_textbox", False, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertFalse(rpg_tools.status(root, state_path=self.state_path)["plugins"]["hide_textbox"]["active"])

    def test_disable_incompatible_mv_save_plugin_on_mz(self) -> None:
        root, js = self.make_mz_game()
        self.write(
            js / "plugins" / "CustomizeMaxSaveFile.js",
            "/*:\n * @target MV\n */\n"
            "DataManager.saveGlobalInfo = function() { this._globalInfo = null; };\n",
        )
        self.write(
            js / "plugins.js",
            'var $plugins = [{"name":"CustomizeMaxSaveFile","status":true,'
            '"description":"legacy MV save plugin","parameters":{}}];\n',
        )

        result = rpg_tools.toggle_plugin(
            root, "save_slots_100", True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertTrue(result["ok"])
        self.assertIn("CustomizeMaxSaveFile", result["disabled_incompatible"])
        text = (js / "plugins.js").read_text(encoding="utf-8")
        self.assertFalse(rpg_tools.is_plugin_enabled(text, "CustomizeMaxSaveFile"))
        self.assertTrue(rpg_tools.is_plugin_enabled(text, "Migaki_SaveSlots100"))

        # MV games must not have their plugins touched by this guard.
        mv_root, mv_js = self.make_mv_game("mv-guard")
        self.write(
            mv_js / "plugins" / "CustomizeMaxSaveFile.js",
            "/*:\n * @target MV\n */\nDataManager.saveGlobalInfo = function() { this._globalInfo = null; };\n",
        )
        self.write(
            mv_js / "plugins.js",
            'var $plugins = [{"name":"CustomizeMaxSaveFile","status":true,"description":"x","parameters":{}}];\n',
        )
        mv_result = rpg_tools.toggle_plugin(
            mv_root, "save_slots_100", True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertEqual(mv_result["disabled_incompatible"], [])

    def test_package_json_inspection_and_repair(self) -> None:
        root, _js = self.make_mv_game("package")
        self.write(root / "www" / "index.html", "<html></html>")
        self.write(
            root / "package.json",
            json.dumps(
                {
                    "name": "game",
                    "main": "www/index.html",
                    "chromium-args": ["--disable-gpu"],
                    "js-flags": "--harmony --harmony-destructuring --expose-gc",
                    "window": {
                        "title": "My Great Game",
                        "width": "816",
                        "height": "624",
                        "icon": "icon/icon.png",
                    },
                }
            ),
        )

        issues = rpg_tools.inspect_package_json(root)
        self.assertTrue(issues)
        joined = "\n".join(issues).lower()
        self.assertIn("name", joined)
        self.assertIn("autoplay", joined)
        self.assertIn("obsolete v8", joined)

        result = rpg_tools.fix_package_json(root, backup_dir=self.backup_dir)
        self.assertTrue(result["ok"], result)
        self.assertIn("package.json", result["touched"])
        self.assertIn(rpg_tools.COMPAT_SHIM_FILE, result["touched"])
        self.assertTrue((root / rpg_tools.COMPAT_SHIM_FILE).is_file())

        package = json.loads((root / "package.json").read_text(encoding="utf-8"))
        self.assertNotEqual(package["name"].lower(), "game")
        self.assertIn("--autoplay-policy=no-user-gesture-required", package["chromium-args"])
        self.assertEqual(package["js-flags"], "--expose-gc")
        self.assertEqual(package["inject_js_start"], rpg_tools.COMPAT_SHIM_FILE)
        self.assertEqual(package["window"]["width"], 816)
        self.assertEqual(package["window"]["height"], 624)
        self.assertNotIn("icon", package["window"])
        self.assertEqual(rpg_tools.inspect_package_json(root), [])

        # A second pass is a no-op.
        again = rpg_tools.fix_package_json(root)
        self.assertTrue(again["ok"])
        self.assertEqual(again["fixes"], [])

    def test_ensure_root_package_json_only_fills_missing_manifest(self) -> None:
        root, _js = self.make_mv_game("ensure-pkg")
        self.write(root / "www" / "index.html", "<html></html>")
        self.write(root / "www" / "package.json", json.dumps({"name": "inner", "main": "index.html"}))
        self.assertFalse((root / "package.json").exists())

        created = rpg_tools.ensure_root_package_json(root)
        self.assertTrue(created["ok"])
        self.assertTrue(created["created"])
        package = json.loads((root / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(package["main"], "www/index.html")
        self.assertTrue(package["name"])
        self.assertFalse((root / rpg_tools.COMPAT_SHIM_FILE).exists())

        # Existing manifests (even unusual ones) are never rewritten.
        self.write(root / "package.json", '{"name": "custom", "main": "www/index.html"}')
        kept = rpg_tools.ensure_root_package_json(root)
        self.assertTrue(kept["ok"])
        self.assertFalse(kept["created"])
        self.assertEqual(json.loads((root / "package.json").read_text(encoding="utf-8"))["name"], "custom")

        with tempfile.TemporaryDirectory() as tmp:
            mz = Path(tmp)
            self.write(mz / "index.html", "<html></html>")
            mz_res = rpg_tools.ensure_root_package_json(mz)
            self.assertTrue(mz_res["created"])
            self.assertEqual(
                json.loads((mz / "package.json").read_text(encoding="utf-8"))["main"],
                "index.html",
            )

            empty = Path(tmp) / "empty"
            empty.mkdir()
            self.assertFalse(rpg_tools.ensure_root_package_json(empty)["created"])

    def test_recognises_legacy_anishade_compat_shim(self) -> None:
        root, _js = self.make_mv_game("legacy-shim")
        self.write(root / "www" / "index.html", "<html></html>")
        self.write(root / rpg_tools.LEGACY_COMPAT_SHIM_FILE, "// legacy shim")
        self.write(
            root / "package.json",
            json.dumps(
                {
                    "name": "LegacyShimGame",
                    "main": "www/index.html",
                    "chromium-args": "--autoplay-policy=no-user-gesture-required",
                    "inject_js_start": rpg_tools.LEGACY_COMPAT_SHIM_FILE,
                    "window": {"title": "Legacy", "width": 816, "height": 624},
                }
            ),
        )
        issues = rpg_tools.inspect_package_json(root)
        self.assertFalse(any("compat" in issue.lower() for issue in issues), issues)

        result = rpg_tools.fix_package_json(root)
        self.assertTrue(result["ok"])
        self.assertNotIn(rpg_tools.COMPAT_SHIM_FILE, result["touched"])
        self.assertFalse((root / rpg_tools.COMPAT_SHIM_FILE).exists())

    def test_status_toggle_and_apply_are_json_serialisable(self) -> None:
        root, _js = self.make_mv_game("json")
        before = rpg_tools.status(root, game_id="my-game", state_path=self.state_path)
        json.dumps(before)
        self.assertIsInstance(before["supported"], bool)
        self.assertIsInstance(before["package_issues"], list)
        self.assertIsInstance(before["package_fixed"], bool)

        toggled = rpg_tools.toggle_plugin(
            root,
            "hide_textbox",
            True,
            game_id="my-game",
            state_path=self.state_path,
            backup_dir=self.backup_dir,
        )
        json.dumps(toggled)
        self.assertIn("disabled_incompatible", toggled)

        fixed = rpg_tools.apply_package_fixes(
            root, game_id="my-game", backup_dir=self.backup_dir, state_path=self.state_path
        )
        json.dumps(fixed)
        self.assertTrue(fixed["ok"])

        after = rpg_tools.status(root, game_id="my-game", state_path=self.state_path)
        json.dumps(after)
        self.assertTrue(after["package_fixed"])
        self.assertTrue(after["plugins"]["hide_textbox"]["active"])

    def test_live_editor_plugin_source_and_lifecycle(self) -> None:
        root, js = self.make_mz_game("live-ed")
        source = rpg_tools.PLUGINS["live_editor"].source
        for token in (
            "ws://127.0.0.1:6678",
            "win_battle",
            "lose_battle",
            "edit_enemy",
            "lock_switch",
            "lock_variable",
            "toggle_all_self_switches",
            "run_common_event",
            "toggle_actor_skill",
            "add_party_actor",
            "open_scene",
            "fix_freeze",
            "eval_js",
            "holdToSpeedUp",
            "infiniteItems",
            "unlockChoices",
            "gain_item",
            "teleport",
            "set_lang",
            "pt-BR",
            "Vencer Batalha",
            "Atravessar Paredes",
            "F7",
        ):
            self.assertIn(token, source)

        on = rpg_tools.toggle_plugin(
            root, "live_editor", True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertTrue(on["ok"])
        self.assertTrue(on["active"])
        self.assertTrue((js / "plugins" / "Migaki_LiveEditor.js").is_file())

        off = rpg_tools.toggle_plugin(
            root, "live_editor", False, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertTrue(off["ok"])
        self.assertFalse(off["active"])
        self.assertFalse((js / "plugins" / "Migaki_LiveEditor.js").exists())

    def test_parse_plugins_status_map_json_and_js_fallback(self) -> None:
        json_text = (
            'var $plugins = [\n'
            '  {"name":"Alpha","status":true,"description":"a","parameters":{}},\n'
            '  {"name":"Beta","status":false,"description":"b","parameters":{}}\n'
            '];\n'
        )
        self.assertEqual(
            rpg_tools._parse_plugins_status_map(json_text),
            {"Alpha": True, "Beta": False},
        )
        js_text = (
            '/* header */\n'
            'var $plugins = [\n'
            '  // comment\n'
            '  {"name":"Gamma","status":true,"description":"g","parameters":{}},\n'
            '  {"name":"Delta","status":false,"description":"d","parameters":{}},\n'
            '];\n'
        )
        self.assertEqual(
            rpg_tools._parse_plugins_status_map(js_text),
            {"Gamma": True, "Delta": False},
        )


# ---------------------------------------------------------------------------
# Ren'Py
# ---------------------------------------------------------------------------

class RenpyFindGameDirTests(TempDirTestCase):
    def test_resolves_root_game_dir_launchers_and_lib_paths(self) -> None:
        root, game = self.make_renpy_game("find")

        self.assertEqual(renpy_tools.find_game_dir(root), game)
        self.assertEqual(renpy_tools.find_game_dir(game), game)

        sh = self.write(root / "find.sh", "#!/bin/sh\n")
        self.assertEqual(renpy_tools.find_game_dir(sh), game)

        exe = self.write(root / "find.exe", "MZ")
        self.assertEqual(renpy_tools.find_game_dir(exe), game)

        lib_python = self.write(root / "lib" / "py3-linux-x86_64" / "python", "ELF")
        self.assertEqual(renpy_tools.find_game_dir(lib_python), game)

        nested = self.write(root / "lib" / "linux-x86_64" / "find", "ELF")
        self.assertEqual(renpy_tools.find_game_dir(nested), game)

        self.assertIsNone(renpy_tools.find_game_dir(self.tmp / "nope"))


class RenpyTextboxTests(TempDirTestCase):
    def test_source_is_complete(self) -> None:
        source = renpy_tools.TEXTBOX_PLUGIN_SOURCE
        self.assertGreater(len(source), 100_000)
        self.assertGreater(source.count("\n"), 2_000)
        self.assertTrue(source.startswith("# Migaki"))
        self.assertIn("init 1100 python in anishade_tb:", source)
        self.assertIn("screen anishade_textbox_editor():", source)
        self.assertIn("screen anishade_tb_launcher():", source)
        self.assertIn("class _AniShadeBarValue", source)
        self.assertTrue(source.rstrip().endswith("action Function(anishade_tb.open_editor)"))
        self.assertNotIn("@@TEXTBOX", source)

    def test_install_uninstall_removes_rpyc_and_rpyb(self) -> None:
        root, game = self.make_renpy_game("textbox")

        result = renpy_tools.toggle_textbox(
            root, True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["active"])
        plugin = game / renpy_tools.TEXTBOX_PLUGIN_FILENAME
        self.assertTrue(plugin.is_file())
        self.assertEqual(plugin.read_text(encoding="utf-8"), renpy_tools.TEXTBOX_PLUGIN_SOURCE)

        self.write(game / renpy_tools.TEXTBOX_COMPILED_FILENAME, "compiled")
        self.write(game / f"{renpy_tools.TEXTBOX_PLUGIN_NAME}.rpyb", "bytecode")

        result = renpy_tools.toggle_textbox(
            root, False, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertTrue(result["ok"])
        self.assertFalse(result["active"])
        self.assertFalse(plugin.exists())
        self.assertFalse((game / renpy_tools.TEXTBOX_COMPILED_FILENAME).exists())
        self.assertFalse((game / f"{renpy_tools.TEXTBOX_PLUGIN_NAME}.rpyb").exists())

    def test_handles_legacy_anishade_textbox(self) -> None:
        root, game = self.make_renpy_game("legacy-textbox")
        legacy_rpy = self.write(game / renpy_tools.LEGACY_TEXTBOX_PLUGIN_FILENAME, "# old editor")
        legacy_rpyc = self.write(game / renpy_tools.LEGACY_TEXTBOX_COMPILED_FILENAME, "compiled")

        status = renpy_tools.status(root, state_path=self.state_path)
        self.assertTrue(status["textbox"]["active"])

        enabled = renpy_tools.toggle_textbox(
            root, True, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertTrue(enabled["active"])
        self.assertFalse(legacy_rpy.exists())
        self.assertFalse(legacy_rpyc.exists())
        self.assertTrue((game / renpy_tools.TEXTBOX_PLUGIN_FILENAME).is_file())

        self.write(game / renpy_tools.TEXTBOX_COMPILED_FILENAME, "compiled")
        disabled = renpy_tools.toggle_textbox(
            root, False, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertFalse(disabled["active"])
        self.assertFalse((game / renpy_tools.TEXTBOX_PLUGIN_FILENAME).exists())
        self.assertFalse((game / renpy_tools.TEXTBOX_COMPILED_FILENAME).exists())

    def test_disabling_legacy_only_install_cleans_artifacts(self) -> None:
        root, game = self.make_renpy_game("legacy-only")
        legacy_rpy = self.write(game / renpy_tools.LEGACY_TEXTBOX_PLUGIN_FILENAME, "# old")
        legacy_rpyc = self.write(game / renpy_tools.LEGACY_TEXTBOX_COMPILED_FILENAME, "compiled")

        result = renpy_tools.toggle_textbox(
            root, False, state_path=self.state_path, backup_dir=self.backup_dir
        )
        self.assertTrue(result["ok"])
        self.assertFalse(result["active"])
        self.assertFalse(legacy_rpy.exists())
        self.assertFalse(legacy_rpyc.exists())


class RenpyDetectorTests(TempDirTestCase):
    def test_detects_settings_in_rpy(self) -> None:
        root, game = self.make_renpy_game("detect-rpy")
        self.write(
            game / "screens.rpy",
            'screen preferences():\n'
            '    text "Textbox Opacity"\n'
            "    $ persistent.textbox_opacity = 0.5\n"
            "    $ persistent.dialogue_font = \"font.ttf\"\n",
        )
        settings = renpy_tools.detect_existing_textbox_settings(root)
        self.assertTrue(settings.detected)
        self.assertIn("box_opacity", settings.categories)
        self.assertIn("font", settings.categories)
        self.assertTrue(settings.evidence)
        json.dumps(settings.categories)

    def test_detects_settings_in_rpy_and_rpyc_and_rpa(self) -> None:
        # .rpyc (legacy raw zlib stream)
        root_c, game_c = self.make_renpy_game("detect-rpyc")
        raw = zlib.compress(
            b"persistent Preference textbox_opacity font size Dialogue Font Text Color"
        )
        self.write_bytes(game_c / "screens.rpyc", raw)
        settings_c = renpy_tools.detect_existing_textbox_settings(root_c)
        self.assertTrue(settings_c.detected)
        self.assertIn("box_opacity", settings_c.categories)
        self.assertIn("font_size", settings_c.categories)

        # .rpa (synthetic RPA-3.0 archive containing screens.rpy)
        root_r, game_r = self.make_renpy_game("detect-rpa")
        body = (
            b'screen preferences():\n'
            b'    $ persistent.textbox_opacity = 0.5\n'
            b'    text "Text Color"\n'
        )
        self.write_bytes(
            game_r / "archive.rpa",
            self.build_rpa({"screens.rpy": body}),
        )
        settings_r = renpy_tools.detect_existing_textbox_settings(root_r)
        self.assertTrue(settings_r.detected)
        self.assertIn("box_opacity", settings_r.categories)

    def build_rpa(self, files: dict[str, bytes]) -> bytes:
        """Build a minimal valid RPA-3.0 archive with a zero XOR key."""
        header_len = len(b"RPA-3.0 ") + 16 + 1 + 8 + 1
        probe = zlib.compress(
            pickle.dumps({name: [(0, len(payload), b"")] for name, payload in files.items()}, protocol=2)
        )
        data_start = header_len + len(probe)
        index = {}
        cursor = data_start
        for name, payload in files.items():
            index[name] = [(cursor, len(payload), b"")]
            cursor += len(payload)
        compressed_index = zlib.compress(pickle.dumps(index, protocol=2))
        self.assertEqual(len(compressed_index), len(probe))
        header = b"RPA-3.0 %016x %08x\n" % (header_len, 0)
        return header + compressed_index + b"".join(files.values())


class RenpyUrmTests(TempDirTestCase):
    def make_urm_zip(self, name: str = "urm.zip", payload: bytes | None = None) -> Path:
        payload = payload or (b"RPA-3.0 " + b"\x00" * 4096)
        archive = self.tmp / name
        with zipfile.ZipFile(archive, "w") as handle:
            handle.writestr("readme.txt", "Universal Ren'Py Mod")
            handle.writestr(renpy_tools.URM_FILENAME, payload)
        return archive

    def test_extract_cache_install_uninstall(self) -> None:
        root, game = self.make_renpy_game("urm")
        archive = self.make_urm_zip()
        payload = renpy_tools.extract_rpa(archive)
        self.assertTrue(payload.startswith(b"RPA-3.0 "))

        release = renpy_tools.UrmRelease(
            version="7.2.1", version_id=1, url="https://example.invalid/urm.zip"
        )
        cached = renpy_tools.cache_from_archive(archive, release, cache_dir=self.cache_dir)
        self.assertEqual(cached.version, "7.2.1")
        self.assertTrue(cached.rpa_path.is_file())
        self.assertEqual(renpy_tools.newest_cached(self.cache_dir).version, "7.2.1")
        self.assertEqual(renpy_tools.verified_rpa(cached), cached.rpa_path)

        result = renpy_tools.toggle_urm(
            root,
            True,
            state_path=self.state_path,
            cache_dir=self.cache_dir,
            backup_dir=self.backup_dir,
            allow_network=False,
        )
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["active"])
        installed = game / renpy_tools.URM_FILENAME
        self.assertTrue(installed.is_file())
        self.assertEqual(installed.read_bytes(), payload)

        status = renpy_tools.status(root, state_path=self.state_path, cache_dir=self.cache_dir)
        self.assertTrue(status["urm"]["active"])
        self.assertEqual(status["urm"]["cached_version"], "7.2.1")

        removed = renpy_tools.toggle_urm(
            root,
            False,
            state_path=self.state_path,
            cache_dir=self.cache_dir,
            backup_dir=self.backup_dir,
            allow_network=False,
        )
        self.assertTrue(removed["ok"])
        self.assertFalse(removed["active"])
        self.assertFalse(installed.exists())

    def test_offline_without_cache_does_not_touch_network(self) -> None:
        root, game = self.make_renpy_game("urm-offline")
        result = renpy_tools.toggle_urm(
            root,
            True,
            state_path=self.state_path,
            cache_dir=self.tmp / "empty-cache",
            backup_dir=self.backup_dir,
            allow_network=False,
        )
        self.assertFalse(result["ok"])
        self.assertFalse(result["active"])
        self.assertIn("not cached", result["message"].lower())
        self.assertFalse((game / renpy_tools.URM_FILENAME).exists())

    def test_invalid_archives_are_rejected(self) -> None:
        with self.assertRaises(renpy_tools.RenpyModError):
            renpy_tools.extract_rpa(self.tmp / "missing.zip")

        bad_zip = self.tmp / "bad.zip"
        with zipfile.ZipFile(bad_zip, "w") as handle:
            handle.writestr("note.txt", "no archive here")
        with self.assertRaises(renpy_tools.RenpyModError):
            renpy_tools.extract_rpa(bad_zip)

        bad_header = self.make_urm_zip("bad-header.zip", payload=b"NOT-RPA" + b"\x00" * 100)
        with self.assertRaises(renpy_tools.RenpyModError):
            renpy_tools.extract_rpa(bad_header)


class RenpyHighLevelTests(TempDirTestCase):
    def test_status_and_toggles_are_json_serialisable(self) -> None:
        root, game = self.make_renpy_game("json-renpy")
        self.write(
            game / "screens.rpy",
            "screen preferences():\n    $ persistent.textbox_opacity = 0.6\n",
        )

        status = renpy_tools.status(
            root, game_id="rp-json", state_path=self.state_path, cache_dir=self.cache_dir
        )
        json.dumps(status)
        self.assertTrue(status["supported"])
        self.assertEqual(status["game_dir"], str(game))
        self.assertFalse(status["urm"]["active"])
        self.assertTrue(status["textbox"]["existing_settings"]["detected"])
        self.assertIsInstance(status["textbox"]["existing_settings"]["categories"], list)

        textbox = renpy_tools.toggle_textbox(
            root, True, game_id="rp-json", state_path=self.state_path, backup_dir=self.backup_dir
        )
        json.dumps(textbox)
        self.assertTrue(textbox["ok"])
        self.assertTrue(textbox["active"])

        urm = renpy_tools.toggle_urm(
            root,
            True,
            game_id="rp-json",
            state_path=self.state_path,
            cache_dir=self.tmp / "empty-cache",
            backup_dir=self.backup_dir,
            allow_network=False,
        )
        json.dumps(urm)
        self.assertFalse(urm["ok"])

        textbox_off = renpy_tools.toggle_textbox(
            root, False, game_id="rp-json", state_path=self.state_path, backup_dir=self.backup_dir
        )
        json.dumps(textbox_off)
        self.assertFalse(textbox_off["active"])

        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertIn("renpy", state)
        self.assertIn("rp-json", state["renpy"])

    def test_unsupported_directory_returns_safe_results(self) -> None:
        status = renpy_tools.status(self.tmp / "plain", state_path=self.state_path)
        json.dumps(status)
        self.assertFalse(status["supported"])
        self.assertEqual(status["game_dir"], "")
        self.assertFalse(status["urm"]["active"])
        self.assertFalse(status["textbox"]["active"])

        result = renpy_tools.toggle_textbox(self.tmp / "plain", True, state_path=self.state_path)
        json.dumps(result)
        self.assertFalse(result["ok"])
        self.assertFalse(result["active"])


class UnRenTests(TempDirTestCase):
    def _build_rpa3(self, files: dict[str, bytes], key: int = 0x12345678) -> bytes:
        header_len = len(b"RPA-3.0 ") + 16 + 1 + 8 + 1
        cursor = header_len
        blobs: list[bytes] = []
        index: dict[str, list[tuple[int, int, bytes]]] = {}
        for name, payload in files.items():
            index[name] = [(cursor ^ key, len(payload) ^ key, b"")]
            blobs.append(payload)
            cursor += len(payload)
        compressed_index = zlib.compress(pickle.dumps(index, protocol=2))
        header = b"RPA-3.0 %016x %08x\n" % (cursor, key)
        return header + b"".join(blobs) + compressed_index

    def _build_rpa2(self, files: dict[str, bytes]) -> bytes:
        header_len = len(b"RPA-2.0 ") + 16 + 1
        cursor = header_len
        blobs: list[bytes] = []
        index: dict[str, list[tuple[int, int]]] = {}
        for name, payload in files.items():
            index[name] = [(cursor, len(payload))]
            blobs.append(payload)
            cursor += len(payload)
        compressed_index = zlib.compress(pickle.dumps(index, protocol=2))
        header = b"RPA-2.0 %016x\n" % cursor
        return header + b"".join(blobs) + compressed_index

    def _build_synthetic_rpyc(self, text: str) -> bytes:
        orig_renpy = sys.modules.get("renpy")
        orig_ast = sys.modules.get("renpy.ast")
        try:
            mod = types.ModuleType("renpy.ast")

            class Say:
                pass

            Say.__module__ = "renpy.ast"
            Say.__qualname__ = "Say"
            mod.Say = Say
            sys.modules["renpy"] = types.ModuleType("renpy")
            sys.modules["renpy.ast"] = mod

            node = Say()
            node.__dict__.update(
                {
                    "filename": "script.rpy",
                    "linenumber": 2,
                    "who": "e",
                    "who_fast": True,
                    "what": text,
                    "with_": None,
                    "interact": True,
                    "attributes": None,
                    "arguments": None,
                    "temporary_attributes": None,
                    "identifier": None,
                    "explicit_identifier": False,
                }
            )
            slot1 = zlib.compress(pickle.dumps(({"version": 5003000}, [node]), protocol=2))
            header = b"RENPY RPC2" + struct.pack("<III", 1, 10 + 24, len(slot1)) + struct.pack("<III", 0, 0, 0)
            return header + slot1
        finally:
            if orig_renpy is not None:
                sys.modules["renpy"] = orig_renpy
            else:
                sys.modules.pop("renpy", None)
            if orig_ast is not None:
                sys.modules["renpy.ast"] = orig_ast
            else:
                sys.modules.pop("renpy.ast", None)

    def test_extract_rpa2_rpa3_skips_urm_and_blocks_traversal(self) -> None:
        root, game = self.make_renpy_game("unren-rpa")
        self.write_bytes(
            game / "scripts.rpa",
            self._build_rpa3(
                {
                    "sub/hello.rpy": b'e "hello"\n',
                    "../escape.txt": b"nope",
                },
                key=0x42424242,
            ),
        )
        self.write_bytes(
            game / "legacy.rpa",
            self._build_rpa2({"images/bg.txt": b"bgdata"}),
        )
        # URM archive must never be unpacked by UnRenPy
        self.write_bytes(
            game / renpy_tools.URM_FILENAME,
            self._build_rpa3({"urm_secret.rpy": b"# urm"}),
        )

        st = unren_tools.status(root, state_path=self.state_path)
        self.assertTrue(st["supported"])
        self.assertEqual(st["rpa_count"], 2)

        res = unren_tools.extract_all_rpas(root)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["extracted"], 2)
        self.assertEqual((game / "sub" / "hello.rpy").read_bytes(), b'e "hello"\n')
        self.assertEqual((game / "images" / "bg.txt").read_bytes(), b"bgdata")
        self.assertFalse((root / "escape.txt").exists())
        self.assertFalse((game / "urm_secret.rpy").exists())

        # Second pass skips existing files unless overwrite=True
        res2 = unren_tools.extract_all_rpas(root, overwrite=False)
        self.assertEqual(res2["extracted"], 0)
        self.assertEqual(res2["skipped"], 2)

    def test_decompile_rpyc_with_bundled_unrpyc(self) -> None:
        root, game = self.make_renpy_game("unren-rpyc")
        self.write_bytes(game / "story.rpyc", self._build_synthetic_rpyc("Migaki UnRenPy works!"))

        res = unren_tools.decompile_rpyc_files(root)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["decompiled"], 1)
        self.assertEqual(res["failed"], 0)
        rpy = game / "story.rpy"
        self.assertTrue(rpy.is_file())
        self.assertIn('e "Migaki UnRenPy works!"', rpy.read_text(encoding="utf-8"))

        # Second pass skips existing .rpy
        res2 = unren_tools.decompile_rpyc_files(root, overwrite=False)
        self.assertEqual(res2["decompiled"], 0)
        self.assertEqual(res2["skipped"], 1)

    def test_tweaks_toggle_and_full_action(self) -> None:
        root, game = self.make_renpy_game("unren-tweaks")
        for key, spec in unren_tools.TWEAKS.items():
            on = unren_tools.toggle_tweak(root, key, True, state_path=self.state_path)
            self.assertTrue(on["ok"], on)
            self.assertTrue(on["active"])
            self.assertTrue((game / spec.filename).is_file())
            self.write(game / f"{spec.stem}.rpyc", "compiled")
            self.write(game / f"{spec.stem}.rpyb", "bytecode")

        st = unren_tools.status(root, state_path=self.state_path)
        json.dumps(st)
        self.assertEqual(st["active_tweak_count"], 4)

        off_all = unren_tools.run_action(root, "tweaks_off", state_path=self.state_path)
        self.assertTrue(off_all["ok"])
        for spec in unren_tools.TWEAKS.values():
            self.assertFalse((game / spec.filename).exists())
            self.assertFalse((game / f"{spec.stem}.rpyc").exists())
            self.assertFalse((game / f"{spec.stem}.rpyb").exists())

        full = unren_tools.run_action(root, "full", state_path=self.state_path)
        json.dumps(full)
        self.assertTrue(full["ok"])
        self.assertEqual(unren_tools.status(root, state_path=self.state_path)["active_tweak_count"], 4)


class UnRenHardeningTests(TempDirTestCase):
    def test_non_object_tools_state_rejected_before_side_effects(self) -> None:
        from core import store
        state = self.tmp / "bad-tools-state.json"
        state.write_text("[]", encoding="utf-8")
        # UnRen toggle must not write the tweak when state is a valid non-object.
        root, game = self.make_renpy_game("bad-state-unren")
        spec = unren_tools.TWEAKS[unren_tools.TWEAK_DEV]
        with self.assertRaises(store.StoreError):
            unren_tools.toggle_tweak(
                root, unren_tools.TWEAK_DEV, True, state_path=state)
        self.assertFalse((game / spec.filename).exists())
        # Ren'Py URM toggle must fail before touching the game tree.
        with self.assertRaises(store.StoreError):
            renpy_tools.toggle_urm(root, False, state_path=state)
        # RPG Maker toggle/package fix must not touch files either.
        rroot, js = self.make_mv_game("bad-state-rpg")
        with self.assertRaises(store.StoreError):
            rpg_tools.toggle_plugin(
                rroot, "hide_textbox", True, state_path=state,
                backup_dir=self.backup_dir)
        self.assertFalse(
            (js / "plugins" / rpg_tools.PLUGINS["hide_textbox"].filename).exists())
        with self.assertRaises(store.StoreError):
            rpg_tools.apply_package_fixes(rroot, state_path=state)
        self.assertEqual(state.read_text(encoding="utf-8"), "[]")

    def test_malicious_rpa_index_pickle_never_executes(self) -> None:
        root, game = self.make_renpy_game("unren-evil")
        marker = self.tmp / "pwned-marker"

        class Evil:
            def __reduce__(self):
                return (open, (str(marker), "w"))

        raw_pickle = zlib.compress(pickle.dumps(Evil(), protocol=2))
        header = b"RPA-3.0 %016x\n" % 0
        offset = len(header)
        header = b"RPA-3.0 %016x\n" % offset
        (game / "evil.rpa").write_bytes(header + raw_pickle)
        res = unren_tools.extract_rpa_archive(game / "evil.rpa", game)
        self.assertFalse(res["ok"])
        self.assertFalse(marker.exists())
        self.assertTrue(res["errors"])
        res_all = unren_tools.extract_all_rpas(root)
        self.assertEqual(res_all["failed_archives"], 1)
        self.assertFalse(marker.exists())

    def test_tweak_backup_and_modified_file_preserved(self) -> None:
        root, game = self.make_renpy_game("unren-backup")
        spec = unren_tools.TWEAKS[unren_tools.TWEAK_DEV]
        target = game / spec.filename
        self.write(target, "# user edit\n")
        on = unren_tools.toggle_tweak(
            root, unren_tools.TWEAK_DEV, True,
            state_path=self.state_path, backup_dir=self.backup_dir,
        )
        self.assertTrue(on["ok"], on)
        backups = list(self.backup_dir.rglob(spec.filename + ".bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "# user edit\n")
        # A user modification after install must not be deleted blindly.
        self.write(target, "# changed by user\n")
        off = unren_tools.toggle_tweak(
            root, unren_tools.TWEAK_DEV, False,
            state_path=self.state_path, backup_dir=self.backup_dir,
        )
        self.assertFalse(off["ok"])
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_text(encoding="utf-8"), "# changed by user\n")

    def test_toggle_tweak_legacy_state_without_sha_and_no_state(self) -> None:
        spec = unren_tools.TWEAKS[unren_tools.TWEAK_DEV]
        # Disabling a managed tweak whose .rpy is gone still removes stale .rpyc.
        root0, game0 = self.make_renpy_game("unren-orphan-rpyc")
        slug0 = unren_tools._game_key(root0, "")
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps({
            "renpy": {slug0: {"unren": {"tweaks": {
                unren_tools.TWEAK_DEV: {"filename": spec.filename}
            }}}}
        }), encoding="utf-8")
        orphan = game0 / f"{spec.stem}.rpyc"
        self.write(orphan, "compiled")
        off0 = unren_tools.toggle_tweak(
            root0, unren_tools.TWEAK_DEV, False, state_path=self.state_path)
        self.assertTrue(off0["ok"], off0)
        self.assertFalse(off0["active"])
        self.assertFalse(orphan.exists())
        # Managed file with no state entry at all is recognized and removed.
        root, game = self.make_renpy_game("unren-legacy-nostate")
        target = self.write(game / spec.filename, spec.source)
        off = unren_tools.toggle_tweak(
            root, unren_tools.TWEAK_DEV, False,
            state_path=self.tmp / "missing-state.json",
        )
        self.assertTrue(off["ok"], off)
        self.assertFalse(off["active"])
        self.assertFalse(target.exists())

        # Legacy state entry (filename only, no sha256) still removes managed content.
        root2, game2 = self.make_renpy_game("unren-legacy-state")
        target2 = self.write(game2 / spec.filename, spec.source)
        slug = unren_tools._game_key(root2, "")
        legacy = {
            "renpy": {
                slug: {
                    "unren": {
                        "tweaks": {
                            unren_tools.TWEAK_DEV: {"filename": spec.filename}
                        }
                    }
                }
            }
        }
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(legacy), encoding="utf-8")
        off2 = unren_tools.toggle_tweak(
            root2, unren_tools.TWEAK_DEV, False, state_path=self.state_path
        )
        self.assertTrue(off2["ok"], off2)
        self.assertFalse(off2["active"])
        self.assertFalse(target2.exists())

        # Modified content without state must be preserved, never deleted.
        root3, game3 = self.make_renpy_game("unren-modified-nostate")
        modified = self.write(game3 / spec.filename, spec.source + "# user edit\n")
        before = modified.read_bytes()
        res = unren_tools.toggle_tweak(
            root3, unren_tools.TWEAK_DEV, False,
            state_path=self.tmp / "no-state-modified.json",
        )
        self.assertFalse(res["ok"])
        self.assertTrue(res["active"])
        self.assertEqual(modified.read_bytes(), before)

        # Same for a legacy state entry without sha256.
        root4, game4 = self.make_renpy_game("unren-modified-legacy")
        modified4 = self.write(game4 / spec.filename, spec.source + "# edited\n")
        before4 = modified4.read_bytes()
        slug4 = unren_tools._game_key(root4, "")
        self.state_path.write_text(json.dumps({
            "renpy": {slug4: {"unren": {"tweaks": {
                unren_tools.TWEAK_DEV: {"filename": spec.filename}
            }}}}
        }), encoding="utf-8")
        res4 = unren_tools.toggle_tweak(
            root4, unren_tools.TWEAK_DEV, False, state_path=self.state_path
        )
        self.assertFalse(res4["ok"])
        self.assertEqual(modified4.read_bytes(), before4)

    def test_decompile_timeout_returns_structured_error(self) -> None:
        import subprocess as _sp
        from unittest import mock
        root, game = self.make_renpy_game("unren-timeout")
        self.write_bytes(game / "story.rpyc", b"not-a-real-rpyc")
        with mock.patch.object(unren_tools.subprocess, "run",
                               side_effect=_sp.TimeoutExpired(cmd="unrpyc", timeout=300)):
            res = unren_tools.decompile_rpyc_files(root, overwrite=True)
        self.assertFalse(res["ok"])
        self.assertIn("timed out", res["message"].lower())
        self.assertTrue(res["logs"])
        json.dumps(res)

    def test_apply_package_fixes_defaults_to_backup_dir(self) -> None:
        root, _js = self.make_mv_game("pkg-default-backup")
        self.write(root / "package.json", json.dumps({"main": "www/index.html"}))
        broken = root / "package.json"
        before = broken.read_bytes()
        with mock.patch.object(rpg_tools.paths, "BACKUPS_DIR", self.backup_dir):
            res = rpg_tools.apply_package_fixes(root, state_path=self.state_path)
        self.assertTrue(res["ok"], res)
        self.assertTrue(list(self.backup_dir.rglob("package.json.bak")))
        self.assertTrue(any(p.read_bytes() == before
                            for p in self.backup_dir.rglob("package.json.bak")))


class RpgMakerDecrypterTests(TempDirTestCase):
    def test_scan_and_decrypt_mv_by_folder_preserving_structure(self) -> None:
        root, _js = self.make_mv_game("mv-dec")
        key = "0123456789abcdef0123456789abcdef"
        self.write(root / "www" / "data" / "System.json", json.dumps({"encryptionKey": key}))

        png1 = rpg_decrypt.PNG_HEADER + b"picture-1-body-bytes"
        png2 = rpg_decrypt.PNG_HEADER + b"nested-picture-2-body"
        png3 = rpg_decrypt.PNG_HEADER + b"face-body-bytes"
        ogg1 = b"OggS\x00\x02\x00\x00\x00\x00\x00\x00\x00\x00\x01\x02audio-payload"

        self.write_bytes(root / "www" / "img" / "pictures" / "cg01.rpgmvp", rpg_decrypt.encrypt_bytes(png1, key))
        self.write_bytes(root / "www" / "img" / "pictures" / "sub" / "cg02.rpgmvp", rpg_decrypt.encrypt_bytes(png2, key))
        self.write_bytes(root / "www" / "img" / "faces" / "hero.rpgmvp", rpg_decrypt.encrypt_bytes(png3, key))
        self.write_bytes(root / "www" / "audio" / "bgm" / "town.rpgmvo", rpg_decrypt.encrypt_bytes(ogg1, key))

        info = rpg_decrypt.scan_game(root)
        json.dumps(info)
        self.assertTrue(info["supported"])
        self.assertEqual(info["engine_variant"], "MV")
        self.assertEqual(info["encryption_key"], key)
        self.assertEqual(info["key_source"], "system_json")
        self.assertEqual(info["image_count"], 3)
        self.assertEqual(info["audio_count"], 1)
        folder_paths = [f["path"] for f in info["folders"]]
        self.assertEqual(folder_paths, ["img/faces", "img/pictures", "img/pictures/sub", "audio/bgm"])

        # Decrypt only pictures + nested pictures subfolder
        res = rpg_decrypt.decrypt_folders(root, folders=["img/pictures", "img/pictures/sub"])
        json.dumps(res)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["decrypted"], 2)
        self.assertEqual(res["failed"], 0)

        out = root / "migaki_decrypted"
        self.assertEqual((out / "img" / "pictures" / "cg01.png").read_bytes(), png1)
        self.assertEqual((out / "img" / "pictures" / "sub" / "cg02.png").read_bytes(), png2)
        self.assertFalse((out / "img" / "faces" / "hero.png").exists())
        self.assertFalse((out / "audio" / "bgm" / "town.ogg").exists())

        # Second pass skips existing files unless overwrite=True
        res2 = rpg_decrypt.decrypt_folders(root, folders=["img/pictures"])
        self.assertEqual(res2["decrypted"], 0)
        self.assertEqual(res2["skipped"], 1)

    def test_mz_recovers_key_from_png_and_supports_keyless_restore(self) -> None:
        root, _js = self.make_mz_game("mz-dec")
        key = "deadbeefcafebabe1122334455667788"
        png = rpg_decrypt.PNG_HEADER + b"mz-boss-sprite-data"
        ogg = b"OggS\x00\x02\x00\x00\x00\x00\x00\x00\x00\x00\xaa\xbbmusic-bytes"

        # No System.json at all — key must be recovered mathematically from the PNG
        self.write_bytes(root / "img" / "enemies" / "boss.png_", rpg_decrypt.encrypt_bytes(png, key))
        self.write_bytes(root / "audio" / "bgm" / "theme.ogg_", rpg_decrypt.encrypt_bytes(ogg, key))

        info = rpg_decrypt.scan_game(root)
        self.assertEqual(info["engine_variant"], "MZ")
        self.assertEqual(info["encryption_key"], key)
        self.assertEqual(info["key_source"], "png_recovered")

        res = rpg_decrypt.decrypt_folders(root, output_subdir="extracted_assets")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["decrypted"], 2)
        self.assertEqual((root / "extracted_assets" / "img" / "enemies" / "boss.png").read_bytes(), png)
        self.assertEqual((root / "extracted_assets" / "audio" / "bgm" / "theme.ogg").read_bytes(), ogg)

        # Direct keyless PNG header restoration works too
        restored = rpg_decrypt.decrypt_bytes(rpg_decrypt.encrypt_bytes(png, key), ".png_", hex_key="")
        self.assertEqual(restored, png)

    def test_sanitize_output_subdir_blocks_traversal(self) -> None:
        safe = rpg_decrypt.sanitize_output_subdir("../../outside/dir")
        self.assertNotIn("..", safe)
        self.assertNotIn("/", safe)


if __name__ == "__main__":
    unittest.main()
