"""Unit tests for F95zone download parsing, hoster resolution, updater, and enhanced local detection."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest import mock
import zipfile

from core import catalog_local, downloader, f95_downloads, store, updater, upgrade


class EnhancedLocalDetectionTests(unittest.TestCase):
    def test_unity_app_info_and_developer(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp) / "MyGame_0.2.0"
            data_dir = game_dir / "MyGame_Data"
            data_dir.mkdir(parents=True)
            (game_dir / "MyGame.exe").write_bytes(b"MZ" + b"\x00" * 64)
            (data_dir / "app.info").write_text("Cool Studio\nCool Adventure\n", encoding="utf-8")
            res = catalog_local.detect_local_metadata(str(game_dir / "MyGame.exe"), "proton", "MyGame_0.2.0")
            self.assertEqual(res["engine_title"], "Cool Adventure")
            self.assertEqual(res["detected_developer"], "Cool Studio")
            self.assertEqual(res["detected_version"], "0.2.0")

    def test_unity_acronym_expansion_spooky_milk_life(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp) / "SML_0.0.5"
            data_dir = game_dir / "SML_Data"
            data_dir.mkdir(parents=True)
            (game_dir / "SML.exe").write_bytes(b"MZ" + b"\x00" * 64)
            (data_dir / "app.info").write_text("DefaultCompany\nSML\n", encoding="utf-8")
            (data_dir / "data.unity3d").write_bytes(
                b"\x00" * 128 + b"menu/spooky-milk-life-2\x00" + b"static memory layout\x00"
            )
            res = catalog_local.detect_local_metadata(str(game_dir / "SML.exe"), "proton", "SML_0.0.5")
            self.assertEqual(res["acronym_title"], "Spooky Milk Life")
            self.assertEqual(res["engine_title"], "Spooky Milk Life")
            self.assertEqual(res["suggested_query"], "Spooky Milk Life")
            self.assertEqual(res["detected_developer"], "")

    def test_acronym_rejects_code_jargon(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp) / "SML_1.0"
            data_dir = game_dir / "SML_Data"
            data_dir.mkdir(parents=True)
            (game_dir / "SML.exe").write_bytes(b"MZ" + b"\x00" * 64)
            (data_dir / "data.unity3d").write_bytes(b"shader matrix layout static memory list")
            res = catalog_local.detect_local_metadata(str(game_dir / "SML.exe"), "proton", "SML_1.0")
            self.assertEqual(res["acronym_title"], "")

    def test_rpgmaker_game_ini_and_package_json_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            xp = Path(tmp) / "XPGame"
            xp.mkdir()
            (xp / "Game.ini").write_text("[Game]\nTitle=Moonlit Garden\n", encoding="utf-8")
            self.assertEqual(catalog_local.detect_local_metadata(str(xp), "proton", "XPGame")["engine_title"], "Moonlit Garden")

            mv = Path(tmp) / "MVGame"
            mv.mkdir()
            (mv / "package.json").write_text(json.dumps({"name": "nw", "window": {"title": "Starfall Chronicle"}}), encoding="utf-8")
            self.assertEqual(catalog_local.detect_local_metadata(str(mv), "rpgmaker", "MVGame")["engine_title"], "Starfall Chronicle")

    def test_godot_project_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            gd = Path(tmp) / "GDGame"
            gd.mkdir()
            (gd / "project.godot").write_text('[application]\nconfig/name="Crimson Echoes"\n', encoding="utf-8")
            self.assertEqual(catalog_local.detect_local_metadata(str(gd), "native", "GDGame")["engine_title"], "Crimson Echoes")

    def test_pe_version_info_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "Launcher.exe"
            blob = (
                b"MZ" + b"\x00" * 62
                + "StringFileInfo".encode("utf-16-le") + b"\x00\x00"
                + "CompanyName\x00".encode("utf-16-le") + b"\x00\x00"
                + "Nebula Works\x00".encode("utf-16-le") + b"\x00\x00"
                + "ProductName\x00".encode("utf-16-le") + b"\x00\x00"
                + "Aurora Tales\x00".encode("utf-16-le")
            )
            exe.write_bytes(blob)
            res = catalog_local.detect_local_metadata(str(exe), "proton", "AT")
            self.assertEqual(res["engine_title"], "Aurora Tales")
            self.assertEqual(res["detected_developer"], "Nebula Works")

    def test_sidecar_f95_and_vndb_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            gd = Path(tmp) / "GameX"
            gd.mkdir()
            (gd / "game.url").write_text(
                "[InternetShortcut]\nURL=https://f95zone.to/threads/some-game.123456/\n",
                encoding="utf-8",
            )
            (gd / "README.txt").write_text("VNDB: https://vndb.org/v45678\n", encoding="utf-8")
            res = catalog_local.detect_local_metadata(str(gd), "proton", "GameX")
            self.assertEqual(res["f95_thread_id"], "123456")
            self.assertEqual(res["vndb_id"], "v45678")


class F95DownloadsParserTests(unittest.TestCase):
    SAMPLE_HTML = """
    <html><body>
    <article class="message-body js-selectToQuote">
      <b>Version</b>: v2.3.1<br />
      <a href="https://www.patreon.com/creator">Patreon</a>
      <a href="https://discord.gg/abc">Discord</a>
      <div style="text-align: center"><b>DOWNLOAD</b><br />
      Password: mypass123<br />
      <b>Win/Linux</b>:
        <a href="https://drive.usercontent.google.com/download?id=FILEID1" class="link">GDRIVE</a> -
        <a href="https://f95zone.to/dl/100/?k=1" class="has-favicon" style="background-image: url(&quot;https://external-content.duckduckgo.com/ip3/gofile.io.ico&quot;);">GOFILE</a> -
        <a href="https://f95zone.to/dl/100/?k=2" class="has-favicon" style="background-image: url(&quot;https://external-content.duckduckgo.com/ip3/mega.nz.ico&quot;);">MEGA</a>
      <br />
      <b>Android</b>:
        <span class="u-hidden js-noSelectToQuote"><a href="https://f95zone.to/dl/100/?k=hidden">HIDDEN</a></span>
        <a href="https://f95zone.to/dl/100/?k=3" class="has-favicon" style="background-image: url(&quot;https://external-content.duckduckgo.com/ip3/pixeldrain.com.ico&quot;);">PIXELDRAIN</a>
      <br />
      <div class="bbCodeSpoiler">
        <button type="button" class="button bbCodeSpoiler-button"><span>Compressed</span></button>
        <div class="bbCodeSpoiler-content">
          <b>Win</b>: <a href="https://pixeldrain.com/u/abc123">PIXELDRAIN</a>
        </div>
      </div>
      </div>
    </article>
    </body></html>
    """

    def test_parses_groups_skips_hidden_and_sorts_mirrors(self):
        res = f95_downloads.parse_f95_thread_downloads(self.SAMPLE_HTML, "99999")
        self.assertTrue(res["ok"])
        self.assertEqual(res["version"], "v2.3.1")
        self.assertEqual(res["password_hint"], "mypass123")
        groups = res["groups"]
        self.assertEqual(len(groups), 3)
        # Sorted: pc/main -> pc/compressed -> android/main
        self.assertEqual((groups[0]["platform"], groups[0]["category"]), ("pc", "main"))
        self.assertEqual((groups[1]["platform"], groups[1]["category"]), ("pc", "compressed"))
        self.assertEqual((groups[2]["platform"], groups[2]["category"]), ("android", "main"))
        # Direct Google Drive mirror should be sorted first in pc/main.
        self.assertTrue(groups[0]["mirrors"][0]["direct_downloadable"])
        self.assertEqual(groups[0]["mirrors"][0]["host_name"], "Google Drive")
        # u-hidden link must be skipped.
        all_labels = [m["label"] for g in groups for m in g["mirrors"]]
        self.assertNotIn("HIDDEN", all_labels)
        self.assertNotIn("Patreon", all_labels)
        self.assertNotIn("Discord", all_labels)
        # Direct Pixeldrain inside Compressed spoiler.
        self.assertTrue(groups[1]["mirrors"][0]["direct_downloadable"])
        self.assertEqual(groups[1]["mirrors"][0]["host_name"], "Pixeldrain")


class DownloaderResolverTests(unittest.TestCase):
    def test_refuses_f95_dl_gate(self):
        res = downloader.resolve_download_url("https://f95zone.to/dl/1234/?k=abc")
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("needs_browser"))

    def test_resolves_pixeldrain_file(self):
        with mock.patch("core.downloader.base.safe_http_json", return_value={"name": "Game_v2.zip", "size": 12345}):
            res = downloader.resolve_download_url("https://pixeldrain.com/u/XYZ123")
        self.assertTrue(res["ok"])
        self.assertEqual(res["direct_url"], "https://pixeldrain.com/api/file/XYZ123?download")
        self.assertEqual(res["filename"], "Game_v2.zip")
        self.assertEqual(res["size"], 12345)

    def test_resolves_gofile_guest_account(self):
        def _fake_json(url, **_kwargs):
            if "api.gofile.io/accounts" in url:
                return {"data": {"token": "tok123"}}
            return {
                "data": {
                    "children": {
                        "1": {"type": "file", "name": "readme.txt", "size": 100, "link": "https://store1.gofile.io/r.txt"},
                        "2": {"type": "file", "name": "Game_2.0.zip", "size": 999999, "link": "https://store1.gofile.io/Game_2.0.zip"},
                    }
                }
            }
        with mock.patch("core.downloader.base.safe_http_json", side_effect=_fake_json):
            res = downloader.resolve_download_url("https://gofile.io/d/ABCDEF")
        self.assertTrue(res["ok"])
        self.assertEqual(res["filename"], "Game_2.0.zip")
        self.assertIn("accountToken=tok123", res["headers"]["Cookie"])

    def test_resolves_gdrive(self):
        res = downloader.resolve_download_url("https://drive.google.com/file/d/1AbCdEfGh/view?usp=sharing")
        self.assertTrue(res["ok"])
        self.assertIn("id=1AbCdEfGh", res["direct_url"])

    def test_parses_cascade_list_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            done_zip = Path(tmp) / "Game_v2.zip"
            done_zip.write_bytes(b"zip")
            payload = {
                "items": [
                    {"id": "1", "name": "Movie.mp4", "status": "completed", "savePath": "/tmp/Movie.mp4", "size": 100},
                    {"id": "2", "name": "Game_v2.zip", "status": "completed", "savePath": str(done_zip), "size": 3},
                    {"id": "3", "name": "Patch.7z", "status": "downloading", "savePath": str(Path(tmp) / "Patch.7z"), "size": 100, "received": 50, "speed": 10},
                ]
            }
            items = downloader.parse_cascade_list_json(payload)
            self.assertEqual([i["id"] for i in items], ["3", "2"])


class UpdaterEndToEndTests(unittest.TestCase):
    def _make_rpg_zip(self, zip_path: Path, root_name: str, marker: str, mz_layout: bool = False):
        with zipfile.ZipFile(zip_path, "w") as zf:
            if mz_layout:
                zf.writestr(f"{root_name}/index.html", "<html></html>")
                zf.writestr(f"{root_name}/js/rmmz_core.js", marker)
                zf.writestr(f"{root_name}/data/System.json", json.dumps({"gameTitle": "Test RPG"}))
            else:
                zf.writestr(f"{root_name}/www/index.html", "<html></html>")
                zf.writestr(f"{root_name}/www/js/rpg_core.js", marker)
                zf.writestr(f"{root_name}/www/data/System.json", json.dumps({"gameTitle": "Test RPG"}))

    def test_rejects_path_traversal_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            z = Path(tmp) / "bad.zip"
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("../evil.txt", "boom")
            res = updater.extract_archive_safe(str(z), str(Path(tmp) / "out"))
            self.assertFalse(res["ok"])
            self.assertFalse((Path(tmp) / "evil.txt").exists())

    def test_side_by_side_rpgmaker_mv_to_mz_migrates_saves_and_trashes_old(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp) / "cfg"
            cfg_dir.mkdir()
            games_json = cfg_dir / "games.json"
            data_home = Path(tmp) / "xdg_data"
            install_dir = Path(tmp) / "Games"
            old_dir = install_dir / "TestRPG_v1.0"
            (old_dir / "www" / "js").mkdir(parents=True)
            (old_dir / "www" / "save").mkdir(parents=True)
            (old_dir / "www" / "index.html").write_text("<html></html>")
            (old_dir / "www" / "js" / "rpg_core.js").write_text("v1")
            (old_dir / "www" / "save" / "file1.rpgsave").write_text("SAVE_DATA_1")
            archive = Path(tmp) / "TestRPG_v2.0.zip"
            self._make_rpg_zip(archive, "TestRPG_v2.0", "v2", mz_layout=True)

            env = {
                "MIGAKI_GAMES_JSON": str(games_json),
                "MIGAKI_CONFIG_JSON": str(cfg_dir / "config.json"),
                "XDG_DATA_HOME": str(data_home),
            }
            with mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(store.paths, "GAMES_JSON", str(games_json)), \
                 mock.patch.object(store.paths, "CONFIG_JSON", str(cfg_dir / "config.json")), \
                 mock.patch.object(updater.process, "find_strays", return_value=[]), \
                 mock.patch.object(upgrade.shutil, "which", return_value=None):
                store.save_json(str(games_json), {
                    "games": {
                        "testrpg": {
                            "name": "Test RPG",
                            "runner": "rpgmaker",
                            "path": str(old_dir),
                            "catalog": {"installed_version": "1.0", "latest_version": "2.0", "ignored_version": "2.0"},
                        }
                    }
                })
                res = updater.install_game_update(
                    "testrpg",
                    install_dir=str(install_dir),
                    archive_path=str(archive),
                    new_version="2.0",
                    migrate_saves=True,
                    remove_old=True,
                )
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["saves_copied"], 1)
                self.assertEqual(res["installed_version"], "2.0")
                new_save = install_dir / "TestRPG_v2.0" / "save" / "file1.rpgsave"
                self.assertTrue(new_save.exists())
                self.assertEqual(new_save.read_text(), "SAVE_DATA_1")
                self.assertFalse(old_dir.exists())
                games = store.load_games()
                self.assertEqual(games["testrpg"]["path"], str(install_dir / "TestRPG_v2.0"))
                self.assertEqual(games["testrpg"]["catalog"]["ignored_version"], "")

    def test_in_place_same_folder_name_atomic_swap(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp) / "cfg"
            cfg_dir.mkdir()
            games_json = cfg_dir / "games.json"
            data_home = Path(tmp) / "xdg_data"
            install_dir = Path(tmp) / "Games"
            same_dir = install_dir / "TestRPG"
            (same_dir / "www" / "js").mkdir(parents=True)
            (same_dir / "www" / "save").mkdir(parents=True)
            (same_dir / "www" / "index.html").write_text("<html></html>")
            (same_dir / "www" / "js" / "rpg_core.js").write_text("OLD_MARKER")
            (same_dir / "www" / "save" / "file1.rpgsave").write_text("INPLACE_SAVE")
            archive = Path(tmp) / "TestRPG_v2.0.tar.gz"
            stage = Path(tmp) / "src" / "TestRPG"
            (stage / "www" / "js").mkdir(parents=True)
            (stage / "www" / "index.html").write_text("<html></html>")
            (stage / "www" / "js" / "rpg_core.js").write_text("NEW_MARKER")
            with tarfile.open(archive, "w:gz") as tf:
                tf.add(stage, arcname="TestRPG")

            env = {
                "MIGAKI_GAMES_JSON": str(games_json),
                "MIGAKI_CONFIG_JSON": str(cfg_dir / "config.json"),
                "XDG_DATA_HOME": str(data_home),
            }
            with mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(store.paths, "GAMES_JSON", str(games_json)), \
                 mock.patch.object(store.paths, "CONFIG_JSON", str(cfg_dir / "config.json")), \
                 mock.patch.object(updater.process, "find_strays", return_value=[]), \
                 mock.patch.object(upgrade.shutil, "which", return_value=None):
                store.save_json(str(games_json), {
                    "games": {
                        "testrpg": {
                            "name": "Test RPG",
                            "runner": "rpgmaker",
                            "path": str(same_dir),
                            "catalog": {"installed_version": "1.0"},
                        }
                    }
                })
                res = updater.install_game_update(
                    "testrpg",
                    install_dir=str(install_dir),
                    archive_path=str(archive),
                    new_version="2.0",
                    migrate_saves=True,
                    remove_old=True,
                )
                self.assertTrue(res["ok"], res)
                self.assertEqual((same_dir / "www" / "js" / "rpg_core.js").read_text(), "NEW_MARKER")
                self.assertEqual((same_dir / "www" / "save" / "file1.rpgsave").read_text(), "INPLACE_SAVE")

    @unittest.skipUnless(shutil.which("7z"), "7z not installed")
    def test_7z_archive_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src" / "MyGame"
            src.mkdir(parents=True)
            (src / "readme.txt").write_text("hello 7z")
            arc = Path(tmp) / "MyGame.7z"
            subprocess.run(["7z", "a", str(arc), str(src)], check=True, capture_output=True)
            out = Path(tmp) / "out"
            res = updater.extract_archive_safe(str(arc), str(out))
            self.assertTrue(res["ok"], res)
            self.assertEqual((out / "MyGame" / "readme.txt").read_text(), "hello 7z")


class HardeningAndCachingTests(unittest.TestCase):
    def test_base_gzip_decompress_and_bomb_limit(self):
        import gzip
        from core.providers import base
        raw = gzip.compress(b"hello compressed world")
        self.assertEqual(base._decompress_bounded(raw, "gzip", 1024, "test", 200), b"hello compressed world")
        bomb = gzip.compress(b"A" * 10000)
        with self.assertRaises(base.ProviderError):
            base._decompress_bounded(bomb, "gzip", 1024, "test", 200)

    def test_f95_cache_force_stale_fallback_and_no_beacon_false_positive(self):
        sample_html = (
            '<html><head><title>Thread</title>'
            '<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script></head>'
            '<body data-logged-in="true">'
            '<article class="message-body"><div style="text-align:center"><b>DOWNLOAD</b><br />'
            '<b>Win</b>: <a href="https://pixeldrain.com/u/abc123">PIXELDRAIN</a></div></article>'
            '</body></html>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            calls = {"n": 0}
            f95_downloads._THREAD_CACHE.clear()
            f95_downloads._CF_COOLDOWN_UNTIL = 0.0

            def _fake_ok(*_a, **_kw):
                calls["n"] += 1
                return 200, {}, sample_html.encode("utf-8"), "https://f95zone.to/threads/77777/"

            with mock.patch.dict(os.environ, {"MIGAKI_CACHE_DIR": tmp}, clear=False), \
                 mock.patch.object(f95_downloads.auth, "get_provider_cookie", return_value="xf_user=1"), \
                 mock.patch.object(f95_downloads, "THREAD_MIN_INTERVAL", 0.0), \
                 mock.patch.object(f95_downloads.base, "safe_http_request", side_effect=_fake_ok):
                r1 = f95_downloads.fetch_f95_thread_downloads("77777")
                self.assertTrue(r1["ok"], r1)
                self.assertFalse(r1.get("cached", False))
                self.assertEqual(calls["n"], 1)

                # Second call hits cache (zero HTTP requests).
                r2 = f95_downloads.fetch_f95_thread_downloads("77777")
                self.assertTrue(r2["ok"])
                self.assertTrue(r2.get("cached"))
                self.assertEqual(calls["n"], 1)

                # Force bypass fetches again; if CF challenge hits, falls back to stale cache.
                def _fake_cf(*_a, **_kw):
                    calls["n"] += 1
                    return 403, {"cf-mitigated": "challenge"}, b"<title>Just a moment...</title>", "https://f95zone.to/threads/77777/"

                with mock.patch.object(f95_downloads.base, "safe_http_request", side_effect=_fake_cf):
                    r3 = f95_downloads.fetch_f95_thread_downloads("77777", force=True)
                    self.assertTrue(r3["ok"])
                    self.assertTrue(r3.get("cached"))
                    self.assertIn("browser verification", r3.get("stale_warning", "").lower())
                    self.assertEqual(calls["n"], 2)

            f95_downloads._THREAD_CACHE.clear()
            f95_downloads._CF_COOLDOWN_UNTIL = 0.0

    def test_downloader_segmented_falls_back_to_single_stream(self):
        import io
        payload = b"X" * (5 * 1024 * 1024)

        class _FakeResp(io.BytesIO):
            def __init__(self, data: bytes):
                super().__init__(data)
                self.headers = {"Content-Length": str(len(data))}

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                self.close()

        def _fake_open(_url, headers, **_kw):
            if "Range" in headers:
                raise ConnectionResetError("Server dropped range segment")
            return _FakeResp(payload), "https://example.com/game.zip"

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(downloader, "_probe_url", return_value=("https://example.com/game.zip", "game.zip", len(payload), True)), \
             mock.patch.object(downloader, "_open_ssrf_safe_stream", side_effect=_fake_open):
            res = downloader.download_file("https://example.com/game.zip", tmp, connections=4)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["size"], len(payload))

    def test_same_folder_rollback_and_stray_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp) / "cfg"
            cfg_dir.mkdir()
            games_json = cfg_dir / "games.json"
            install_dir = Path(tmp) / "Games"
            same_dir = install_dir / "ActualFolderName"
            (same_dir / "www" / "js").mkdir(parents=True)
            (same_dir / "www" / "index.html").write_text("<html></html>")
            (same_dir / "www" / "js" / "rpg_core.js").write_text("OLD_MARKER")
            archive = Path(tmp) / "ActualFolderName_v2.0.tar.gz"
            stage = Path(tmp) / "src" / "ActualFolderName"
            (stage / "www" / "js").mkdir(parents=True)
            (stage / "www" / "index.html").write_text("<html></html>")
            (stage / "www" / "js" / "rpg_core.js").write_text("NEW_MARKER")
            with tarfile.open(archive, "w:gz") as tf:
                tf.add(stage, arcname="ActualFolderName")

            seen_tokens = []

            def _fake_strays(tok):
                seen_tokens.append(tok)
                return []

            env = {
                "MIGAKI_GAMES_JSON": str(games_json),
                "MIGAKI_CONFIG_JSON": str(cfg_dir / "config.json"),
            }
            with mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(store.paths, "GAMES_JSON", str(games_json)), \
                 mock.patch.object(store.paths, "CONFIG_JSON", str(cfg_dir / "config.json")), \
                 mock.patch.object(updater.process, "find_strays", side_effect=_fake_strays), \
                 mock.patch.object(updater.upgrade, "apply_upgrade", return_value={"ok": False, "error": "boom"}):
                store.save_json(str(games_json), {
                    "games": {
                        "unrelated-gid": {
                            "name": "Actual Folder",
                            "runner": "rpgmaker",
                            "path": str(same_dir),
                            "catalog": {"installed_version": "1.0"},
                        }
                    }
                })
                res = updater.install_game_update(
                    "unrelated-gid",
                    install_dir=str(install_dir),
                    archive_path=str(archive),
                    new_version="2.0",
                    migrate_saves=False,
                    remove_old=True,
                )
            self.assertFalse(res["ok"])
            self.assertEqual(seen_tokens, [str(same_dir)])
            # Original folder must be rolled back intact after apply_upgrade failure.
            self.assertTrue((same_dir / "www" / "js" / "rpg_core.js").is_file())
            self.assertEqual((same_dir / "www" / "js" / "rpg_core.js").read_text(), "OLD_MARKER")
            self.assertEqual([p for p in install_dir.iterdir() if ".migaki-" in p.name], [])


if __name__ == "__main__":
    unittest.main()
