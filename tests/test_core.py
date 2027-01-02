"""Unit tests for Migaki core engine detection, command building, and upscale logic."""
from __future__ import annotations

import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import commands, detect, library, store, upscale


def _write_fake_pe(path: Path, machine: int) -> None:
    """Create a minimal valid PE header with the requested COFF Machine word."""
    buf = bytearray(0x100)
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 0x3C, 0x80)
    buf[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", buf, 0x84, machine)
    path.write_bytes(bytes(buf))


class UpscaleStateValidationTests(unittest.TestCase):
    def test_set_filter_and_render_reject_non_object_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "upscale.json"
            path.write_text("[]", encoding="utf-8")
            with mock.patch("core.paths.UPSCALE_JSON", str(path)):
                with self.assertRaises(store.StoreError):
                    upscale.set_filter("game", "fsr")
                with self.assertRaises(store.StoreError):
                    upscale.set_render("game", "960x540")
            self.assertEqual(path.read_text(encoding="utf-8"), "[]")


class DetectTests(unittest.TestCase):
    def test_detects_rpgmaker_mv_and_mz(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "MyRPG"
            (root / "www" / "js").mkdir(parents=True)
            (root / "www" / "index.html").write_text("<html></html>")
            (root / "www" / "js" / "rpg_core.js").write_text("// mv")

            eng, runner, conf, det_root, detail = detect.detect_engine(root)
            self.assertEqual(eng, "rpgmaker-mv")
            self.assertEqual(runner, "rpgmaker")
            self.assertEqual(conf, "high")
            self.assertEqual(det_root, str(root))
            self.assertIn("MV", detail)

            # Selecting www/ subfolder normalizes back to parent root.
            eng2, _, _, det_root2, _ = detect.detect_engine(root / "www")
            self.assertEqual(eng2, "rpgmaker-mv")
            self.assertEqual(det_root2, str(root))

    def test_detects_webview2_nested_rpgmaker_and_sibling_modules(self):
        from core import catalog_local, icons, tools_rpgmaker, tools_rpgmaker_decrypt, upgrade

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "WebViewRPG"
            files = root / "Files"
            (files / "js").mkdir(parents=True)
            (files / "data").mkdir(parents=True)
            (files / "icon").mkdir(parents=True)
            (root / "Save").mkdir(parents=True)
            (root / "Save" / "config.rmmzsave").write_bytes(b"cfg")

            (files / "index.html").write_text(
                "<html><head><title>Portable Title</title></head></html>",
                encoding="utf-8",
            )
            (files / "js" / "rmmz_core.js").write_text("// mz", encoding="utf-8")
            (files / "js" / "plugins.js").write_text(
                "var $plugins = [];\n", encoding="utf-8"
            )
            (files / "js" / "portable.js").write_text(
                "window.installWardStorage = function(){};\n", encoding="utf-8"
            )
            (files / "data" / "System.json").write_text(
                json.dumps({
                    "gameTitle": "WebView Adventure",
                    "advanced": {"screenWidth": 1280, "screenHeight": 720},
                }),
                encoding="utf-8",
            )
            icon_file = files / "icon" / "icon.png"
            icon_file.write_bytes(b"\x89PNG\r\n\x1a\nfake")

            exe = root / "MyGame.exe"
            buf = bytearray(0x200)
            buf[0:2] = b"MZ"
            struct.pack_into("<I", buf, 0x3C, 0x80)
            buf[0x80:0x84] = b"PE\0\0"
            struct.pack_into("<H", buf, 0x84, 0x8664)
            buf[0x120:0x120 + len(b"ICoreWebView2")] = b"ICoreWebView2"
            exe.write_bytes(bytes(buf))

            self.assertTrue(detect.is_webview2_exe(exe))

            # Folder, .exe, and Files/ subdir all normalize to root + rpgmaker runner.
            for probe in (root, exe, files):
                summary = detect.detect_summary(probe)
                self.assertEqual(summary["engine"], "rpgmaker-mv", str(probe))
                self.assertEqual(summary["runner"], "rpgmaker", str(probe))
                self.assertEqual(summary["confidence"], "high", str(probe))
                self.assertEqual(summary["root"], str(root), str(probe))
                self.assertIn("WebView2 portable", summary["detail"], str(probe))
                self.assertTrue(summary["supports_rpgmaker_tools"], str(probe))
                self.assertEqual(summary["candidates"], [], str(probe))

            layout = detect.rpgmaker_layout(root)
            self.assertEqual(layout["layout"], "nested")
            self.assertEqual(layout["web_root"], str(files))
            self.assertEqual(layout["core"], "MZ")
            self.assertTrue(layout["is_webview2"])
            self.assertTrue(layout["has_ward_portable"])
            self.assertEqual(layout["save_dir"], str(root / "Save"))
            self.assertEqual(layout["title"], "WebView Adventure")
            self.assertEqual((layout["width"], layout["height"]), (1280, 720))
            self.assertEqual(layout["icon"], "icon/icon.png")

            # scan_folder places it in ready with runner == rpgmaker.
            scan = detect.scan_folder(tmp, games={})
            self.assertTrue(scan["ok"])
            ready = [item for item in scan["ready"] if item["folder"] == str(root)]
            self.assertEqual(len(ready), 1)
            self.assertEqual(ready[0]["runner"], "rpgmaker")

            # Sibling modules reuse the nested web root cleanly.
            self.assertEqual(upscale.engine_base(str(root), "rpgmaker"), "1280x720")
            self.assertEqual(tools_rpgmaker.find_js_dir(root), files / "js")
            g_root, a_root, variant = tools_rpgmaker_decrypt.resolve_roots(root)
            self.assertEqual((g_root, a_root, variant), (root, files, "MZ"))

            # ensure_root_package_json must never pollute the game folder.
            ens = tools_rpgmaker.ensure_root_package_json(root)
            self.assertTrue(ens["ok"])
            self.assertFalse(ens["created"])
            self.assertTrue(ens.get("nested"))
            self.assertFalse((root / "package.json").exists())

            meta = catalog_local.detect_local_metadata(str(root), "rpgmaker", root.name)
            self.assertEqual(meta["engine_title"], "WebView Adventure")

            icon_src = icons.find_local_icon_source("rpgmaker", str(root))
            self.assertEqual(icon_src, ("img", str(icon_file)))

            saves = upgrade.detect_folder_saves(str(root), "rpgmaker", str(root), "rpgmaker")
            self.assertEqual(saves["total_files"], 1)
            self.assertEqual(saves["locations"][0]["rel_src"], "Save")
            self.assertEqual(saves["locations"][0]["rel_dst"], "Save")

    def test_detects_rpgmaker_alternate_patched_exe_and_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "DualLangRPG"
            (root / "www" / "js").mkdir(parents=True)
            (root / "www" / "index.html").write_text("<html></html>")
            (root / "www" / "js" / "rpg_core.js").write_text("// mv")
            _write_fake_pe(root / "Game.exe", 0x014C)
            en_exe = root / "Game_en.exe"
            _write_fake_pe(en_exe, 0x8664)

            # Selecting the folder still defaults to rpgmaker, but exposes all candidates.
            folder_summary = detect.detect_summary(root)
            self.assertEqual(folder_summary["engine"], "rpgmaker-mv")
            self.assertEqual(folder_summary["runner"], "rpgmaker")
            self.assertTrue(folder_summary["supports_rpgmaker_tools"])
            cand_paths = [c["path"] for c in folder_summary["candidates"]]
            self.assertEqual(cand_paths, [str(root), str(en_exe), str(root / "Game.exe")])

            # Picking Game_en.exe directly keeps Proton + Game_en.exe while preserving RPG Maker tools.
            exe_summary = detect.detect_summary(en_exe)
            self.assertEqual(exe_summary["engine"], "rpgmaker-mv")
            self.assertEqual(exe_summary["runner"], "proton")
            self.assertEqual(exe_summary["target"], str(en_exe))
            self.assertTrue(exe_summary["supports_rpgmaker_tools"])
            self.assertEqual(len(exe_summary["candidates"]), 3)

    def test_detects_renpy_native_vs_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            nat = Path(tmp) / "RenNative"
            (nat / "renpy").mkdir(parents=True)
            (nat / "game").mkdir(parents=True)
            (nat / "lib" / "py3-linux-x86_64").mkdir(parents=True)
            sh = nat / "RenNative.sh"
            sh.write_text("#!/bin/sh\n")
            sh.chmod(0o755)
            bin_eng = nat / "lib" / "py3-linux-x86_64" / "RenNative"
            bin_eng.write_bytes(b"\x7fELF")
            bin_eng.chmod(0o755)
            exe = nat / "RenNative.exe"
            _write_fake_pe(exe, 0x8664)

            summary = detect.detect_summary(exe)
            self.assertEqual(summary["engine"], "renpy-native")
            self.assertEqual(summary["runner"], "native")
            self.assertEqual(summary["target"], str(sh))
            self.assertTrue(summary["supports_renpy_tools"])

            # Windows-only Ren'Py routes native pick to proton automatically.
            win = Path(tmp) / "RenWin"
            (win / "renpy").mkdir(parents=True)
            (win / "game").mkdir(parents=True)
            wexe = win / "RenWin.exe"
            _write_fake_pe(wexe, 0x014C)
            rec = detect.reconcile(wexe, "native")
            self.assertEqual(rec["runner"], "proton")
            self.assertEqual(rec["target"], str(wexe))
            self.assertEqual(detect.pe_arch(wexe), "x86")

    def test_validate_rejects_windows_pe_on_native_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "Game.exe"
            _write_fake_pe(exe, 0x8664)
            err = library.validate_entry({"runner": "native", "path": str(exe)})
            self.assertIsNotNone(err)
            self.assertIn("Windows .exe", err)


class LibraryValidationEdgeTests(unittest.TestCase):
    def test_newline_control_ids_name_and_nonfinite_alpha(self):
        self.assertIsNone(library.validate_field("fps", "60"))
        self.assertIsNone(library.validate_field("fps", "vsync"))
        self.assertIsNotNone(library.validate_field("fps", "60\n"))
        self.assertIsNotNone(library.validate_field("fps", "60\r"))
        self.assertIsNone(library.validate_field("lang", "ja_JP.UTF-8"))
        self.assertIsNone(library.validate_field("lang", ""))
        self.assertIsNotNone(library.validate_field("lang", "ja_JP.UTF-8\n"))
        self.assertIsNotNone(library.validate_id("game\n"))
        self.assertIsNotNone(library.validate_id("game\x00"))
        self.assertIsNone(library.validate_id("game-1"))
        self.assertIsNotNone(library.validate_field("name", "Bad\nName"))
        self.assertIsNotNone(library.validate_field("name", "Bad\x01Name"))
        self.assertIsNotNone(library.validate_field("name", "   "))
        self.assertIsNone(library.validate_field("hud_bg_alpha", "0.5"))
        for bad in ("NaN", "nan", "inf", "-inf", "Infinity"):
            self.assertIsNotNone(
                library.validate_field("hud_bg_alpha", bad), bad
            )

    def test_bool_fields_align_with_allowed_fields(self):
        self.assertTrue(library.BOOL_FIELDS)
        self.assertLessEqual(library.BOOL_FIELDS, library.ALLOWED_FIELDS)
        for field in library.BOOL_FIELDS:
            self.assertIsNone(library.validate_field(field, "1"), field)
            self.assertIsNone(library.validate_field(field, "0"), field)
            self.assertIsNotNone(library.validate_field(field, "maybe"), field)


class CommandAndUpscaleTests(unittest.TestCase):
    def test_proton_command_includes_renpy_renderer_and_wow64(self):
        game = {
            "runner": "proton",
            "path": "/games/VN/Game.exe",
            "variant": "Soft_L",
            "fps": "60",
            "hud": "1",
            "gpu": "auto (discrete GPU preferred)",
            "prefix_mode": "game",
            "lang": "ja_JP.UTF-8",
            "wow64": "0",
            "renpy_renderer": "gl2",
        }
        argv = commands.build_command(game, "vn")
        self.assertIn("--no-wow64", argv)
        self.assertIn("--hud", argv)
        self.assertIn("--renpy-renderer", argv)
        self.assertIn("gl2", argv)
        self.assertIn("--prefix-mode", argv)
        self.assertIn("game", argv)

    def test_proton_command_passes_wayland_flag(self):
        game_on = {
            "runner": "proton",
            "path": "/games/VN/Game.exe",
            "variant": "L",
            "wayland": "1",
        }
        game_off = dict(game_on, wayland="0")
        game_unset = {"runner": "proton", "path": "/games/VN/Game.exe", "variant": "L"}
        self.assertIn("--wayland", commands.build_command(game_on, "vn"))
        self.assertIn("--no-wayland", commands.build_command(game_off, "vn"))
        # Native Wayland is off by default; unset leaves the choice to runner config (default off).
        unset_argv = commands.build_command(game_unset, "vn")
        self.assertNotIn("--wayland", unset_argv)
        self.assertNotIn("--no-wayland", unset_argv)
        normalized = library.normalize_edit({"runner": "proton", "path": "/games/VN/Game.exe"}, game_on)
        self.assertEqual(normalized.get("wayland"), "1")

    def test_hud_command_encodes_overlay_options(self):
        game = {
            "runner": "proton",
            "path": "/games/VN/Game.exe",
            "variant": "L",
            "hud": "1",
            "hud_ram": "1",
            "hud_temp": "1",
            "hud_position": "bottom-right",
            "hud_font_size": "28",
            "hud_bg_alpha": "0.25",
            "hud_extra": "round_corners=6",
        }
        cfg = commands.hud_config(game)
        parts = cfg.split(",")
        for token in ("fps", "frametime", "frame_timing", "gpu_stats", "cpu_stats",
                      "ram", "gpu_temp", "cpu_temp", "position=bottom-right",
                      "font_size=28", "background_alpha=0.25", "round_corners=6"):
            self.assertIn(token, parts)
        self.assertIn("vram=0", parts)
        self.assertIn("gpu_power=0", parts)

        argv = commands.build_command(game, "vn")
        self.assertIn("--hud", argv)
        self.assertEqual(argv[argv.index("--hud-config") + 1], cfg)
        # A/B baseline never carries the overlay.
        self.assertNotIn("--hud-config", commands.build_unfiltered_command(game, "vn"))

        off = dict(game, hud="0")
        self.assertEqual(commands.hud_config(off), "")
        self.assertNotIn("--hud", commands.build_command(off, "vn"))

    def test_hud_config_sanitizes_invalid_values(self):
        game = {"runner": "native", "path": "/games/a", "hud": "1",
                "hud_position": "middle", "hud_font_size": "999", "hud_bg_alpha": "5"}
        cfg = commands.hud_config(game)
        self.assertIn("position=top-left", cfg)
        self.assertIn("font_size=48", cfg)
        self.assertIn("background_alpha=1", cfg)

    def test_run_mode_and_restore_when_upscale_and_shaders_toggle(self):
        both = {"runner": "proton", "path": "/g/a.exe", "upscale": "1", "shaders": "1", "variant": "L", "hud": "0"}
        only_up = {"runner": "proton", "path": "/g/a.exe", "upscale": "1", "shaders": "0", "variant": "L", "hud": "0"}
        with mock.patch("core.upscale.filter_for", return_value="cunny-4x24"), \
             mock.patch("os.access", return_value=True):
            mode_both = commands.run_mode(both, "g1")
            mode_up = commands.run_mode(only_up, "g1")
            argv_both = commands.build_command(both, "g1")
            argv_up = commands.build_command(only_up, "g1")
        self.assertIn("shaders L", mode_both)
        self.assertIn("2x upscale", mode_both)
        self.assertIn("--restore", argv_both)
        self.assertIn("--fps", argv_both)
        self.assertEqual(argv_both[argv_both.index("--fps") + 1], "off")
        self.assertIn("2x upscale", mode_up)
        self.assertNotIn("shaders L", mode_up)
        self.assertNotIn("--restore", argv_up)

    def test_upscale_passes_per_game_gamescope_args(self):
        game = {"runner": "proton", "path": "/g/a.exe", "upscale": "1",
                "shaders": "0", "variant": "L", "hud": "0",
                "gamescope_args": "--force-grab-cursor"}
        with mock.patch("core.upscale.filter_for", return_value="cunny"), \
             mock.patch("os.access", return_value=True):
            argv = commands.build_command(game, "g1")
        self.assertIn("--gs-args", argv)
        self.assertEqual(argv[argv.index("--gs-args") + 1], "--force-grab-cursor")
        self.assertIn("--", argv)
        self.assertLess(argv.index("--gs-args"), argv.index("--"))
        self.assertEqual(argv[-1], "/g/a.exe")

    def test_engine_base_detects_mz_mv_plugins_and_renpy(self):
        with tempfile.TemporaryDirectory() as tmp:
            mz = Path(tmp) / "MZ"
            (mz / "data").mkdir(parents=True)
            (mz / "data" / "System.json").write_text(
                '{"advanced": {"screenWidth": 1280, "screenHeight": 720}}', encoding="utf-8"
            )
            self.assertEqual(upscale.engine_base(str(mz), "rpgmaker"), "1280x720")

            mv = Path(tmp) / "MV"
            (mv / "www" / "js").mkdir(parents=True)
            (mv / "www" / "js" / "plugins.js").write_text(
                'var $plugins = [{"name":"Community_Basic","status":true,"parameters":{"screenWidth":"1024","screenHeight":"576"}}];',
                encoding="utf-8",
            )
            self.assertEqual(upscale.engine_base(str(mv), "rpgmaker"), "1024x576")

            rp = Path(tmp) / "Ren"
            (rp / "game").mkdir(parents=True)
            (rp / "game" / "gui.rpy").write_text("init python:\n    gui.init(1280, 720)\n", encoding="utf-8")
            self.assertEqual(upscale.engine_base(str(rp / "Ren.sh"), "native"), "1280x720")

    def test_upscale_verdict_math(self):
        rec_exact = upscale.recommend(
            {"observed_input": "960x540", "observed_cnn": "1920x1080", "render": "960x540"},
            mon=(1920, 1080),
        )
        self.assertEqual(rec_exact["verdict"], "exact")
        self.assertEqual(rec_exact["scale"], 1.0)

        rec_down = upscale.recommend(
            {"observed_input": "1280x720", "observed_cnn": "2560x1440", "render": "1280x720"},
            mon=(1920, 1080),
        )
        self.assertEqual(rec_down["verdict"], "downscale")
        self.assertGreater(rec_down["scale"], 1.0)
        self.assertIn("supersampling", rec_down["note"])
        self.assertNotIn("960x540", rec_down["note"])

        self.assertEqual(upscale.default_render((1920, 1080)), "1280x720")
        self.assertEqual(upscale.default_render((1920, 1200)), "1280x800")
        self.assertEqual(upscale.default_render((2560, 1440)), "1280x720")
        self.assertEqual(upscale.default_render((3840, 2160)), "1920x1080")

        rec_ss = upscale.recommend(
            {"observed_input": "", "observed_cnn": "", "render": "2880x1620", "filter": "linear"},
            mon=(1920, 1080),
        )
        self.assertEqual(rec_ss["verdict"], "supersample")
        self.assertAlmostEqual(rec_ss["scale"], 1.5, places=3)
        self.assertIn("supersampling", rec_ss["note"])

        rec_ss_warn = upscale.recommend(
            {"observed_input": "", "observed_cnn": "", "render": "2880x1620", "filter": "fsrcnnx-16"},
            mon=(1920, 1080),
        )
        self.assertIn("Bilinear", rec_ss_warn["note"])

    def test_clear_restore_presets_and_render(self):
        import subprocess
        from core import paths, system
        data = json.loads(Path(paths.PRESETS_JSON).read_text(encoding="utf-8"))
        presets = system.list_presets()
        cat_ids = {entry["id"] for entry in system.variant_catalog()}
        for name in ("Clear_Restore", "Clear_Restore_AA", "Clear_Restore_Vivid"):
            self.assertIn(name, data)
            self.assertIn(name, presets)
            self.assertIn(name, cat_ids)
        for old in ("Clear", "Clear_Vivid", "Clear_AA"):
            self.assertNotIn(old, data)
            self.assertNotIn(old, presets)
            self.assertNotIn(old, cat_ids)
        r_legacy = subprocess.run(
            ["bash", "-c",
             f'source "{os.path.join(paths.SCRIPTS_DIR, "migaki-lib.sh")}"; ak_variant Clear'],
            capture_output=True, text=True,
        )
        self.assertEqual(r_legacy.returncode, 0, msg=r_legacy.stderr)
        self.assertEqual(r_legacy.stdout.strip(), "Clear_Restore")
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("Clear_Restore", "Clear_Restore_AA", "Clear_Restore_Vivid"):
                out_conf = os.path.join(tmp, f"{name}.conf")
                r = subprocess.run(
                    ["bash", "-c",
                     f'source "{os.path.join(paths.SCRIPTS_DIR, "migaki-lib.sh")}"; '
                     f'ak_render_preset_conf "{name}" "{out_conf}" "{paths.SHADERS_DIR}"'],
                    capture_output=True, text=True,
                )
                self.assertEqual(r.returncode, 0, msg=r.stderr)
                txt = Path(out_conf).read_text(encoding="utf-8")
                self.assertIn("effects = ", txt)
                self.assertIn("ClearDeband.fx", txt)
                self.assertIn("ClearClarity.fx", txt)
                self.assertIn("dlsSharpness = ", txt)

    def test_new_3d_upscale_filters_and_gamescope_dry_run(self):
        import re
        import subprocess
        from core import paths
        expected = (
            "fsrcnnx-8", "fsrcnnx-16",
            "anime4k-3d", "anime4k-3d-aa",
            "artcnn-c4f16", "artcnn-c4f16-ds", "artcnn-c4f32-ds",
        )
        gs_sh = os.path.join(paths.SCRIPTS_DIR, "gamescope-migaki.sh")
        for flt in expected:
            self.assertEqual(upscale.normalize_filter(flt), flt)
            self.assertIn(flt, upscale.NEURAL_2X_FILTERS)
            r = subprocess.run(
                ["bash", gs_sh, "--filter", flt, "--dry-run", "--", "/bin/true"],
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, msg=f"{flt}: {r.stderr}")
            self.assertRegex(r.stdout, rf"-F\s+{re.escape(flt)}\b")

    def test_dxvk_af_validation_and_proton_composition(self):
        import subprocess
        from core import paths
        for good in ("", "off", "4", "8", "16"):
            self.assertIsNone(library.validate_field("dxvk_af", good))
        self.assertIsNotNone(library.validate_field("dxvk_af", "32"))
        self.assertIsNotNone(library.validate_field("dxvk_af", "2"))

        game = {"runner": "proton", "path": "/g/a.exe", "fps": "60", "dxvk_af": "16"}
        argv = commands.build_command(game, "g1")
        self.assertIn("--dxvk-af", argv)
        self.assertEqual(argv[argv.index("--dxvk-af") + 1], "16")

        game_off = {"runner": "proton", "path": "/g/a.exe", "fps": "60", "dxvk_af": "off"}
        self.assertNotIn("--dxvk-af", commands.build_command(game_off, "g1"))

        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = os.path.join(tmp, "Game.exe")
            Path(fake_exe).write_bytes(b"MZ")
            r = subprocess.run(
                ["bash", os.path.join(paths.SCRIPTS_DIR, "proton-migaki.sh"),
                 "--variant", "Clear_Restore", "--fps", "60", "--dxvk-af", "16",
                 "--dry-run", fake_exe],
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, msg=r.stderr)
            self.assertIn("af=16", r.stdout)
            self.assertIn("fps=60", r.stdout)

    def test_fps_method_and_present_mode(self):
        import subprocess
        from core import paths
        for good in ("", "auto", "dxvk", "late", "early"):
            self.assertIsNone(library.validate_field("fps_method", good))
        self.assertIsNotNone(library.validate_field("fps_method", "scanline"))
        for good in ("", "auto", "fifo", "mailbox", "fifo_relaxed", "immediate"):
            self.assertIsNone(library.validate_field("present_mode", good))
        self.assertIsNotNone(library.validate_field("present_mode", "triple"))

        p_argv = commands.build_command(
            {"runner": "proton", "path": "/g/a.exe", "fps": "60",
             "fps_method": "early", "present_mode": "mailbox"}, "g1"
        )
        self.assertEqual(p_argv[p_argv.index("--fps-method") + 1], "early")
        self.assertEqual(p_argv[p_argv.index("--present-mode") + 1], "mailbox")

        n_argv = commands.build_command(
            {"runner": "native", "path": "/g/a", "fps": "60",
             "fps_method": "dxvk", "present_mode": "fifo"}, "g1"
        )
        self.assertNotIn("--fps-method", n_argv)
        self.assertEqual(n_argv[n_argv.index("--present-mode") + 1], "fifo")

        r_argv = commands.build_command(
            {"runner": "rpgmaker", "path": "/g/a", "fps": "60",
             "fps_method": "late", "present_mode": "immediate"}, "g1"
        )
        self.assertEqual(r_argv[r_argv.index("--fps-method") + 1], "late")
        self.assertEqual(r_argv[r_argv.index("--present-mode") + 1], "immediate")

        lib_sh = os.path.join(paths.SCRIPTS_DIR, "migaki-lib.sh")
        r_mh = subprocess.run(
            ["bash", "-c",
             f'source "{lib_sh}"; unset MANGOHUD MANGOHUD_CONFIG; '
             'ak_mangohud_env 60 0 "" early mailbox; '
             'printf "%s|%s" "${MANGOHUD:-}" "${MANGOHUD_CONFIG:-}"'],
            capture_output=True, text=True,
        )
        self.assertEqual(r_mh.returncode, 0, msg=r_mh.stderr)
        self.assertEqual(
            r_mh.stdout,
            "1|fps_limit=60,fps_limit_method=early,vulkan_present_mode=mailbox,no_display",
        )

        # Verify proton-migaki.sh routes early/late to MangoHud (no DXVK maxFrameRate)
        # and auto/dxvk to DXVK (no MANGOHUD when HUD=0).
        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = os.path.join(tmp, "Game.exe")
            Path(fake_exe).write_bytes(b"MZ")
            fake_umu = os.path.join(tmp, "umu-run")
            Path(fake_umu).write_text(
                '#!/bin/sh\nprintf "DXVK=%s|MH=%s|MHC=%s\\n" "${DXVK_CONFIG:-}" "${MANGOHUD:-}" "${MANGOHUD_CONFIG:-}"\n',
                encoding="utf-8",
            )
            os.chmod(fake_umu, 0o755)
            env = dict(os.environ)
            env["PATH"] = f"{tmp}:{env.get('PATH', '')}"
            env.pop("DXVK_CONFIG", None)
            env.pop("MANGOHUD", None)
            env.pop("MANGOHUD_CONFIG", None)

            r_early = subprocess.run(
                ["bash", os.path.join(paths.SCRIPTS_DIR, "proton-migaki.sh"),
                 "--variant", "Clear_Restore", "--fps", "60",
                 "--fps-method", "early", "--present-mode", "mailbox", fake_exe],
                capture_output=True, text=True, env=env,
            )
            self.assertEqual(r_early.returncode, 0, msg=r_early.stderr)
            self.assertNotIn("maxFrameRate", r_early.stdout)
            self.assertIn("MH=1", r_early.stdout)
            self.assertIn(
                "MHC=fps_limit=60,fps_limit_method=early,vulkan_present_mode=mailbox,no_display",
                r_early.stdout,
            )

            r_auto = subprocess.run(
                ["bash", os.path.join(paths.SCRIPTS_DIR, "proton-migaki.sh"),
                 "--variant", "Clear_Restore", "--fps", "60",
                 "--fps-method", "auto", fake_exe],
                capture_output=True, text=True, env=env,
            )
            self.assertEqual(r_auto.returncode, 0, msg=r_auto.stderr)
            self.assertIn("maxFrameRate = 60", r_auto.stdout)
            self.assertIn("MH=|", r_auto.stdout)

    def test_persistent_core_worker_rpc(self):
        import subprocess
        import sys
        with subprocess.Popen(
            [sys.executable, "-m", "core", "worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as proc:
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(json.dumps({"id": 1, "args": ["variants"]}) + "\n")
            proc.stdin.write(json.dumps({"id": 2, "args": ["protons"]}) + "\n")
            proc.stdin.flush()
            proc.stdin.close()
            lines = [json.loads(ln) for ln in proc.stdout.read().splitlines() if ln.strip()]
            proc.wait(timeout=10)
            self.assertEqual(proc.returncode, 0)
            by_id = {r["id"]: r for r in lines}
            self.assertIn(1, by_id)
            self.assertTrue(by_id[1]["ok"])
            self.assertTrue(by_id[1]["data"].get("variants"))
            self.assertIn(2, by_id)
            self.assertTrue(by_id[2]["ok"])
            self.assertTrue(by_id[2]["data"].get("protons"))


class FolderScanTests(unittest.TestCase):
    def test_scan_folder_directives_duplicates_and_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp) / "Games"
            parent.mkdir()

            # 1. Ren'Py native with BOTH Linux .sh runtime and Windows .exe -> native auto-selected
            ren_nat = parent / "RenNative"
            (ren_nat / "renpy").mkdir(parents=True)
            (ren_nat / "game").mkdir(parents=True)
            (ren_nat / "lib" / "py3-linux-x86_64").mkdir(parents=True)
            sh = ren_nat / "RenNative.sh"
            sh.write_text("#!/bin/sh\n")
            sh.chmod(0o755)
            eng = ren_nat / "lib" / "py3-linux-x86_64" / "RenNative"
            eng.write_bytes(b"\x7fELF")
            eng.chmod(0o755)
            _write_fake_pe(ren_nat / "RenNative.exe", 0x8664)

            # 2. Ren'Py Windows-only (1 exe) -> proton ready
            ren_win1 = parent / "RenWinSingle"
            (ren_win1 / "renpy").mkdir(parents=True)
            (ren_win1 / "game").mkdir(parents=True)
            _write_fake_pe(ren_win1 / "RenWinSingle.exe", 0x8664)

            # 3. Ren'Py Windows-only (2 exes) -> needs_selection
            ren_win2 = parent / "RenWinMulti"
            (ren_win2 / "renpy").mkdir(parents=True)
            (ren_win2 / "game").mkdir(parents=True)
            _write_fake_pe(ren_win2 / "RenWinMulti.exe", 0x8664)
            _write_fake_pe(ren_win2 / "RenWinMulti_32.exe", 0x014C)

            # 4. RPG Maker MV (with Game.exe present) -> rpgmaker Linux runner
            rm_mv = parent / "RpgMV"
            (rm_mv / "www" / "js").mkdir(parents=True)
            (rm_mv / "www" / "index.html").write_text("<html></html>")
            (rm_mv / "www" / "js" / "rpg_core.js").write_text("// mv")
            _write_fake_pe(rm_mv / "Game.exe", 0x8664)

            # 5. RPG Maker MZ -> rpgmaker Linux runner
            rm_mz = parent / "RpgMZ"
            (rm_mz / "js").mkdir(parents=True)
            (rm_mz / "index.html").write_text("<html></html>")
            (rm_mz / "js" / "rmmz_core.js").write_text("// mz")

            # 6. RPG Maker 2003 -> proton ready
            rm_2k = parent / "Rpg2003"
            rm_2k.mkdir()
            (rm_2k / "RPG_RT.ldb").write_bytes(b"ldb")
            _write_fake_pe(rm_2k / "RPG_RT.exe", 0x014C)

            # 7. RPG Maker VX Ace (encrypted archive) -> proton ready
            rm_ace = parent / "RpgVXAce"
            rm_ace.mkdir()
            (rm_ace / "Game.rgss3a").write_bytes(b"RGSSAD\x00\x03")
            _write_fake_pe(rm_ace / "Game.exe", 0x014C)

            # 8. Multi-exe Proton game with utility + helper exe (helper filtered out, Game.exe ranked #1)
            multi = parent / "MultiProton"
            multi.mkdir()
            _write_fake_pe(multi / "Config.exe", 0x014C)
            _write_fake_pe(multi / "Game.exe", 0x8664)
            _write_fake_pe(multi / "UnityCrashHandler64.exe", 0x8664)

            # 9. Wrapped folder (Parent/CoolWrap_v1/Game/) -> uses wrapper name "CoolWrap_v1"
            wrap = parent / "CoolWrap_v1" / "Game"
            wrap.mkdir(parents=True)
            (wrap / "Data").mkdir()
            (wrap / "Data" / "System.rvdata2").write_bytes(b"data")
            _write_fake_pe(wrap / "Game.exe", 0x014C)

            # 10. Non-game folder -> skipped
            (parent / "RandomDocs").mkdir()
            (parent / "RandomDocs" / "notes.txt").write_text("hi")

            # 11. Already in library + legacy duplicate entry + deleted folder entry
            already = parent / "AlreadyInLib"
            already.mkdir()
            already_exe = already / "Already.exe"
            _write_fake_pe(already_exe, 0x8664)

            existing_games = {
                "already-1": {"name": "Already", "runner": "proton", "path": str(already_exe)},
                "already-dup": {"name": "Already Dup", "runner": "proton", "path": str(already_exe)},
                "deleted-1": {"name": "Gone Game", "runner": "proton", "path": str(parent / "DeletedDir" / "Game.exe")},
            }

            res = detect.scan_folder(parent, games=existing_games)
            self.assertTrue(res["ok"])

            ready_by_name = {item["name"]: item for item in res["ready"]}
            self.assertEqual(ready_by_name["RenNative"]["runner"], "native")
            self.assertEqual(ready_by_name["RenNative"]["target"], str(sh))
            self.assertEqual(ready_by_name["RenWinSingle"]["runner"], "proton")
            self.assertEqual(ready_by_name["RpgMV"]["runner"], "rpgmaker")
            self.assertEqual(ready_by_name["RpgMV"]["target"], str(rm_mv))
            self.assertEqual(ready_by_name["RpgMZ"]["runner"], "rpgmaker")
            self.assertEqual(ready_by_name["Rpg2003"]["runner"], "proton")
            self.assertEqual(ready_by_name["RpgVXAce"]["runner"], "proton")
            self.assertEqual(ready_by_name["CoolWrap_v1"]["runner"], "proton")

            sel_by_name = {item["folder_name"]: item for item in res["needs_selection"]}
            self.assertEqual(set(sel_by_name.keys()), {"RenWinMulti", "MultiProton"})
            multi_cands = [c["filename"] for c in sel_by_name["MultiProton"]["candidates"]]
            self.assertEqual(multi_cands, ["Game.exe", "Config.exe"])
            self.assertTrue(sel_by_name["MultiProton"]["candidates"][0]["recommended"])
            self.assertFalse(sel_by_name["MultiProton"]["candidates"][1]["recommended"])

            self.assertEqual(len(res["already_in_library"]), 1)
            self.assertEqual(res["already_in_library"][0]["folder_name"], "AlreadyInLib")
            self.assertEqual(len(res["duplicate_entries"]), 1)
            self.assertEqual(res["duplicate_entries"][0]["gid"], "already-dup")
            self.assertEqual(res["duplicate_entries"][0]["kept_gid"], "already-1")
            self.assertEqual(len(res["removed"]), 1)
            self.assertEqual(res["removed"][0]["gid"], "deleted-1")
            self.assertEqual(res["removed"][0]["reason"], "folder_removed")
            self.assertIn("RandomDocs", res["skipped"])

    def test_scan_folder_cli_json(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp) / "Games"
            (parent / "DemoMV" / "www" / "js").mkdir(parents=True)
            (parent / "DemoMV" / "www" / "index.html").write_text("<html></html>")
            (parent / "DemoMV" / "www" / "js" / "rpg_core.js").write_text("// mv")
            games_file = Path(tmp) / "games.json"
            games_file.write_text(json.dumps({"games": {}}), encoding="utf-8")
            env = dict(os.environ, MIGAKI_GAMES_JSON=str(games_file))
            proc = subprocess.run(
                [sys.executable, "-m", "core", "scan-folder", "--json", str(parent)],
                capture_output=True, text=True, env=env, timeout=10,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual(len(payload["ready"]), 1)
            self.assertEqual(payload["ready"][0]["runner"], "rpgmaker")

    def test_gpu_pci_id_skips_probe_when_fingerprint_cached(self):
        from unittest import mock
        from core import paths, system
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "gpus.json"
            cache.write_text(json.dumps({
                "fingerprint": "0x10de:0x1234",
                "gpus": ["auto (discrete GPU preferred)", "NVIDIA Test GPU"],
                "details": [{"name": "NVIDIA Test GPU", "type": "DISCRETE_GPU", "pci_id": "10de:1234"}],
            }), encoding="utf-8")
            with mock.patch.object(paths, "GPU_CACHE", str(cache)), \
                 mock.patch.object(system, "gpu_fingerprint", return_value="0x10de:0x1234"), \
                 mock.patch.object(system, "_drm_pci_ids_by_vendor", return_value={}), \
                 mock.patch.object(system, "list_gpu_details") as probe:
                self.assertEqual(system.gpu_pci_id("Unknown Renamed GPU"), "")
                probe.assert_not_called()

    def test_e1_launch_overrides_and_gameid(self):
        game = {
            "name": "VN Test",
            "runner": "proton",
            "path": "/tmp/vn.exe",
            "variant": "L",
            "proton": "GE-Proton9-20",
            "launch_env": "# comment\nFOO=bar\nENABLE_VKBASALT=1\n",
            "launch_args": '-windowed --title "Hello World"',
        }
        self.assertIsNone(library.validate_field("launch_env", game["launch_env"]))
        self.assertIsNone(library.validate_field("launch_args", game["launch_args"]))
        self.assertIsNotNone(library.validate_field("launch_env", "BAD LINE"))
        self.assertIsNotNone(library.validate_field("launch_args", '"unclosed'))

        argv = commands.build_command(game, gid="my-vn")
        self.assertIn("--gameid", argv)
        self.assertEqual(argv[argv.index("--gameid") + 1], "my-vn")
        self.assertIn("--proton", argv)
        self.assertEqual(argv[argv.index("--proton") + 1], "GE-Proton9-20")
        sep = argv.index("--")
        self.assertEqual(argv[sep - 1], "/tmp/vn.exe")
        self.assertEqual(argv[sep + 1:], ["-windowed", "--title", "Hello World"])

        normal_env = commands.extra_env(game, unfiltered=False)
        self.assertEqual(normal_env["FOO"], "bar")
        self.assertEqual(normal_env["ENABLE_VKBASALT"], "1")
        ab_env = commands.extra_env(game, unfiltered=True)
        self.assertEqual(ab_env["FOO"], "bar")
        self.assertNotIn("ENABLE_VKBASALT", ab_env)

    def test_upscale_ignores_dummy_window_sizes(self):
        import subprocess
        from unittest import mock
        from core import paths, upscale

        with tempfile.TemporaryDirectory() as tmp:
            up_json = Path(tmp) / "upscale.json"
            with mock.patch.object(paths, "UPSCALE_JSON", str(up_json)), \
                 mock.patch.object(upscale, "monitor_size", return_value=(1920, 1080)):
                # 1. recommend() ignores stale 1x1 entry
                stale_rec = upscale.recommend(
                    {"observed_input": "1x1", "observed_cnn": "2x2", "updated": "2026-12-31T00:00:00Z"},
                    mon=(1920, 1080),
                )
                self.assertEqual(stale_rec["verdict"], "disabled")
                self.assertEqual(stale_rec["scale"], 0.0)
                self.assertIn("not measured yet", stale_rec["note"])

                # 2. note() ignores 1x1 without creating or overwriting a valid profile
                upscale.note("demo", input="1x1", cnn="2x2", out="1920x1080")
                self.assertFalse(up_json.exists())

                upscale.note("demo", input="1280x720", cnn="2560x1440", out="1920x1080")
                saved_before = json.loads(up_json.read_text(encoding="utf-8"))
                self.assertEqual(saved_before["games"]["demo"]["observed_input"], "1280x720")

                rec_after = upscale.note("demo", input="1x1", cnn="2x2", out="1920x1080")
                saved_after = json.loads(up_json.read_text(encoding="utf-8"))
                self.assertEqual(saved_after["games"]["demo"]["observed_input"], "1280x720")
                self.assertEqual(saved_after["games"]["demo"]["observed_cnn"], "2560x1440")
                self.assertEqual(rec_after["verdict"], "downscale")

            # 3. gamescope-migaki.sh ignores <64x64 lines and keeps last valid observation
            fake_home = Path(tmp) / "home"
            cfg_dir = fake_home / ".config" / "migaki"
            cfg_dir.mkdir(parents=True)
            log_dir = Path(tmp) / "logs"
            stub_gs = Path(tmp) / "fake-gamescope"
            stub_gs.write_text(
                "#!/bin/sh\n"
                "cat \"$FAKE_GS_OUTPUT\"\n",
                encoding="utf-8",
            )
            stub_gs.chmod(0o755)
            repo_root = Path(__file__).resolve().parent.parent
            gs_script = repo_root / "scripts" / "gamescope-migaki.sh"

            env_base = os.environ.copy()
            env_base["HOME"] = str(fake_home)
            env_base["MIGAKI_GAMESCOPE"] = str(stub_gs)
            env_base["UPSCALE_LOG_DIR"] = str(log_dir)

            # Only 1x1 emitted: upscale.json must not be created or cleared
            only_dummy = Path(tmp) / "only_dummy.log"
            only_dummy.write_text(
                "MIGAKI_UPSCALE input=1x1 cnn=2x2 out=1920x1080\n",
                encoding="utf-8",
            )
            env = dict(env_base, FAKE_GS_OUTPUT=str(only_dummy))
            proc = subprocess.run(
                [str(gs_script), "--filter", "fsrcnnx-16", "--render", "1600x900",
                 "--output", "1920x1080", "--refresh", "60", "--gameid", "dummy-test", "--", "true"],
                capture_output=True, text=True, env=env, timeout=10,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse((cfg_dir / "upscale.json").exists())

            # Mixed: 1x1 -> 1280x720 -> trailing 1x1 must record 1280x720
            mixed = Path(tmp) / "mixed.log"
            mixed.write_text(
                "MIGAKI_UPSCALE input=1x1 cnn=2x2 out=1920x1080\n"
                "noiseMIGAKI_UPSCALE input=1280x720 cnn=2560x1440 out=1920x1080\n"
                "MIGAKI_UPSCALE input=1x1 cnn=2x2 out=1920x1080\n",
                encoding="utf-8",
            )
            env = dict(env_base, FAKE_GS_OUTPUT=str(mixed))
            proc = subprocess.run(
                [str(gs_script), "--filter", "fsrcnnx-16", "--render", "1600x900",
                 "--output", "1920x1080", "--refresh", "60", "--gameid", "mixed-test", "--", "true"],
                capture_output=True, text=True, env=env, timeout=10,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads((cfg_dir / "upscale.json").read_text(encoding="utf-8"))
            self.assertEqual(data["games"]["mixed-test"]["observed_input"], "1280x720")
            self.assertEqual(data["games"]["mixed-test"]["observed_cnn"], "2560x1440")

    def test_upscale_note_render_sets_render_set_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            up_path = Path(tmp) / "upscale.json"
            with mock.patch.object(upscale.paths, "UPSCALE_JSON", str(up_path)), \
                 mock.patch.object(store.paths, "GAMES_JSON", str(Path(tmp) / "games.json")), \
                 mock.patch.object(upscale, "monitor_size", return_value=(1920, 1080)):
                upscale.note("my-game", render="1024x576")
                saved = json.loads(up_path.read_text(encoding="utf-8"))["games"]["my-game"]
                self.assertEqual(saved["render"], "1024x576")
                self.assertTrue(saved["render_set"])
                self.assertEqual(upscale.profile("my-game")["render"], "1024x576")

    def test_gpu_pci_id_auto_prefers_boot_vga_zero_amd_dgpu(self):
        from core import system
        fake_entries = [("intel", "8086:9bc4", 1), ("amd", "1002:73ff", 0)]
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(system.paths, "GPU_CACHE", str(Path(tmp) / "missing.json")), \
             mock.patch.object(system, "_drm_pci_entries", return_value=fake_entries):
            self.assertEqual(system.gpu_pci_id("auto (discrete GPU preferred)"), "1002:73ff")
            self.assertEqual(system.gpu_vendor_for_pci("1002:73ff"), "amd")


if __name__ == "__main__":
    unittest.main()
