"""High-value unit tests for Migaki catalog schema, local detection, icons, and providers."""
from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

from core import catalog_local, icons, library, paths, store
from core.providers import auth, base, covers, dlsite, f95zone, kimochi, ryuugames, vndb


class CatalogSchemaTests(unittest.TestCase):
    def test_legacy_entry_and_catalog_only_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "game.exe")
            open(exe, "wb").close()
            legacy = {"name": "Legacy", "runner": "proton", "path": exe, "variant": "L"}
            self.assertIsNone(library.validate_entry(legacy))
            self.assertFalse(library.has_catalog_data(legacy))
            self.assertFalse(library.is_archived(legacy))

            # Non-archived without path must fail
            self.assertIsNotNone(library.validate_entry({"name": "NoPath", "runner": "proton", "path": ""}))

            # Catalog-only archived entry without path must pass
            cat = library.default_catalog()
            cat["archived"] = "1"
            cat["user_status"] = "waiting_update"
            cat["rating"] = 5
            cat["tags"] = ["rpg", "RPG", "favorite"]
            cat["sources"] = [{
                "provider": "f95zone",
                "id": "2013",
                "url": "https://f95zone.to/threads/2013/",
                "title": "Sample",
                "version": "v1.6",
                "dev_status": "completed",
            }]
            entry = {"name": "Catalog Only", "runner": "proton", "path": "", "catalog": library.normalize_catalog(cat)}
            self.assertIsNone(library.validate_entry(entry))
            self.assertTrue(library.is_archived(entry))
            self.assertTrue(library.has_catalog_data(entry))
            self.assertEqual(entry["catalog"]["tags"], ["rpg", "favorite"])

            # Invalid catalog rating / status / source URL must fail
            self.assertIsNotNone(library.validate_catalog_field("rating", 6))
            self.assertIsNotNone(library.validate_catalog_field("user_status", "bogus"))
            self.assertIsNotNone(library.validate_catalog_field("dev_status", "bogus"))
            self.assertIsNotNone(library.validate_catalog_field("sources", [{"provider": "vndb", "url": "javascript:alert(1)"}]))

            # normalize_edit preserves existing catalog
            edited = library.normalize_edit({"name": "New Name"}, entry)
            self.assertEqual(edited["catalog"]["rating"], 5)

    def test_version_comparison(self):
        self.assertFalse(library.versions_differ("v1.0", "1.0.0"))
        self.assertFalse(library.versions_differ("v1.2", "v1.1"))
        self.assertTrue(library.versions_differ("v0.8", "v0.9"))
        self.assertTrue(library.versions_differ("1.0", "1.0a"))
        self.assertFalse(library.versions_differ("", "v1.0"))
        self.assertFalse(library.versions_differ("v1.0", ""))


class CatalogLocalAndIconsTests(unittest.TestCase):
    def test_local_detection_dlsite_renpy_and_rpgmaker(self):
        with tempfile.TemporaryDirectory() as tmp:
            rp_dir = os.path.join(tmp, "[RJ01014447] My_Novel v0.8.2 [ENG]")
            os.makedirs(os.path.join(rp_dir, "game"))
            with open(os.path.join(rp_dir, "game", "options.rpy"), "w", encoding="utf-8") as f:
                f.write('define config.name = _("My Novel Real")\ndefine config.version = "0.9.0"\n')
            det = catalog_local.detect_local_metadata(rp_dir, runner="native")
            self.assertEqual(det["dlsite_code"], "RJ01014447")
            self.assertEqual(det["engine_title"], "My Novel Real")
            self.assertEqual(det["detected_version"], "0.9.0")
            self.assertEqual(det["suggested_query"], "RJ01014447")

            rm_dir = os.path.join(tmp, "Castle_Tale_v1.4")
            os.makedirs(os.path.join(rm_dir, "www", "data"))
            with open(os.path.join(rm_dir, "www", "data", "System.json"), "w", encoding="utf-8") as f:
                json.dump({"gameTitle": "Castle Tale"}, f)
            det_rm = catalog_local.detect_local_metadata(rm_dir, runner="rpgmaker")
            self.assertEqual(det_rm["engine_title"], "Castle Tale")
            self.assertEqual(det_rm["detected_version"], "v1.4")

            # Underscore delimiter must still detect DLsite code
            det_us = catalog_local.detect_local_metadata(name="My_Game_RJ01014447_v1.0")
            self.assertEqual(det_us["dlsite_code"], "RJ01014447")

    def test_icons_empty_path_guard_and_cover_promotion(self):
        with tempfile.TemporaryDirectory() as tmp:
            icon_dir = os.path.join(tmp, "icons")
            with mock.patch.dict(os.environ, {"MIGAKI_ICON_CACHE": icon_dir}):
                self.assertIsNone(icons.resolve_icon("rpgmaker", "", "cat-only"))
                # Reject path traversal gid and non-raster content
                os.makedirs(icon_dir, exist_ok=True)
                cover_jpg = os.path.join(tmp, "cover.jpg")
                with open(cover_jpg, "wb") as f:
                    f.write(b"\xff\xd8\xff\xe0fakejpg")
                with self.assertRaises(ValueError):
                    icons.promote_cover_as_icon(cover_jpg, "./../escaped")
                self.assertFalse(os.path.exists(os.path.join(tmp, "escaped.jpg")))
                fake_png = os.path.join(tmp, "fake.png")
                with open(fake_png, "wb") as f:
                    f.write(b"not a png")
                with self.assertRaises(ValueError):
                    icons.promote_cover_as_icon(fake_png, "g1")

                old_png = os.path.join(icon_dir, "g1.png")
                with open(old_png, "wb") as f:
                    f.write(b"\x89PNG\r\n\x1a\nold")
                promoted = icons.promote_cover_as_icon(cover_jpg, "g1")
                self.assertTrue(promoted.endswith(".jpg"))
                self.assertFalse(os.path.exists(old_png))
                self.assertEqual(icons.cached_icon("g1"), promoted)


class ProviderParsersAndSecurityTests(unittest.TestCase):
    def test_vndb_dlsite_ryuugames_kimochi_parsers(self):
        v = vndb.parse_vndb_vn({
            "id": "v11",
            "title": "Fate/stay night",
            "released": "2004-01-30",
            "devstatus": 0,
            "developers": [{"name": "TYPE-MOON"}],
            "image": {"url": "https://t.vndb.org/cv/71/89071.jpg"},
            "tags": [{"name": "Urban Fantasy"}],
            "description": "[b]Classic[/b] visual novel.",
        })
        self.assertEqual(v["dev_status"], "completed")
        self.assertEqual(v["developer"], "TYPE-MOON")
        self.assertEqual(v["synopsis"], "Classic visual novel.")
        self.assertEqual(vndb.parse_vndb_id("https://vndb.org/v17"), "v17")

        d = dlsite.parse_dlsite_product({
            "workno": "RJ01014447",
            "work_name": "Sample Work",
            "maker_name": "Circle",
            "regist_date": "2023-01-16 00:00:00",
            "update_date": "2023-02-01 12:42:39",
            "image_main": {"url": "//img.dlsite.jp/sample.jpg"},
            "work_type_string": "RPG",
        })
        self.assertEqual(d["id"], "RJ01014447")
        self.assertEqual(d["cover_url"], "https://img.dlsite.jp/sample.jpg")
        self.assertEqual(d["release_date"], "2023-01-16")

        r = ryuugames.parse_ryuugames_post({
            "id": 42,
            "slug": "my-game-rj01014447",
            "link": "https://www.ryuugames.com/my-game-rj01014447/",
            "title": {"rendered": "[ENG] My Game &#8217;s v1.2 [Completed]"},
            "modified": "2026-12-27T17:03:41",
            "_embedded": {"wp:featuredmedia": [{"source_url": "https://www.ryuugames.com/c.jpg"}]},
        })
        self.assertEqual(r["dev_status"], "completed")
        self.assertEqual(r["version"], "v1.2")
        self.assertEqual(r["extra"]["dlsite_code"], "RJ01014447")
        self.assertIn("’s", r["title"])

        k = kimochi.parse_kimochi_html(
            '<meta property="og:title" content="Test Game v0.5 [RJ01099999]">'
            '<meta property="og:image" content="https://kimochi.info/img.webp">'
            '<meta property="og:description" content="Desc">',
            "https://kimochi.info/test-game/",
        )
        self.assertEqual(k["version"], "v0.5")
        self.assertEqual(k["extra"]["dlsite_code"], "RJ01099999")
        self.assertIsNone(kimochi.parse_kimochi_html("<title>Just a moment...</title>", "https://kimochi.info/x/"))
        mixed = kimochi.parse_kimochi_html("<meta property=\"og:title\" content='Mixed Quote Title'>", "https://kimochi.info/m/")
        self.assertEqual(mixed["title"], "Mixed Quote Title")

    def test_f95zone_checker_latest_and_403(self):
        self.assertEqual(f95zone.parse_thread_id("https://f95zone.to/threads/my-game.2013/"), "2013")
        self.assertEqual(f95zone.parse_checker_payload({"status": "ok", "msg": {"2013": "v1.6", "99": "unknown"}}), {"2013": "v1.6"})
        item = f95zone.parse_f95_latest_item({
            "thread_id": 2013,
            "title": "My Game",
            "creator": "Dev",
            "version": "v1.6",
            "prefixes": ["Ren'Py", "Abandoned"],
            "tags": ["sci-fi"],
            "cover": "//attachments.f95zone.to/c.jpg",
        })
        self.assertEqual(item["dev_status"], "abandoned")
        self.assertEqual(item["cover_url"], "https://attachments.f95zone.to/c.jpg")

        secret_cookie = "xf_session=SUPER_SECRET_TOKEN_XYZ"
        with mock.patch.object(auth, "get_provider_cookie", return_value=secret_cookie), \
             mock.patch.object(f95zone, "safe_http_json", side_effect=base.ProviderError("HTTP 403", provider="f95zone", status_code=403)):
            prov = f95zone.F95zoneProvider()
            with self.assertRaises(base.ProviderError) as ctx:
                prov.search("test")
            self.assertIn("expired", str(ctx.exception).lower())
            self.assertNotIn(secret_cookie, str(ctx.exception))

    def test_cover_security_and_auth_0600_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            covers_dir = os.path.join(tmp, "covers")
            auth_file = os.path.join(tmp, "provider_auth.json")
            # Reject non-HTTPS, invalid port, CGNAT, and private/loopback literals
            with self.assertRaises(base.ProviderError):
                base.validate_https_url("http://example.com/a.png")
            with self.assertRaises(base.ProviderError):
                base.validate_https_url("https://example.com:99999/a.png")
            with self.assertRaises(base.ProviderError):
                base.validate_https_url("https://100.64.0.1/a.png")
            with self.assertRaises(base.ProviderError):
                base.validate_https_url("https://[64:ff9b::127.0.0.1]/a.png")
            with self.assertRaises(base.ProviderError):
                base.validate_https_url("https://127.0.0.1/secret.png")
            with self.assertRaises(base.ProviderError):
                base.validate_https_url("https://192.168.1.10/a.png")

            # Cross-port redirect must strip Cookie/Authorization and close HTTPError
            seen_headers = []
            closed = []

            class _FakeResp:
                status = 200
                headers = {"Content-Type": "image/png"}
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def getcode(self): return 200
                def read(self, n=-1): return b"\x89PNG\r\n\x1a\nok"

            class _FakeRedirect(urllib.error.HTTPError):
                def close(self): closed.append(True)

            def _fake_open(req, timeout=12):
                seen_headers.append(dict(req.header_items()))
                if len(seen_headers) == 1:
                    raise _FakeRedirect(
                        req.full_url, 302, "Found",
                        {"Location": "https://93.184.216.34:8443/next.png"},
                        io.BytesIO(b""),
                    )
                return _FakeResp()

            with mock.patch.object(base._NO_REDIRECT_OPENER, "open", side_effect=_fake_open):
                st_code, _hdrs, body, _final = base.safe_http_request(
                    "https://93.184.216.34/start.png",
                    headers={"Cookie": "s=1", "Authorization": "Bearer t"},
                )
            self.assertEqual(st_code, 200)
            self.assertTrue(body.startswith(b"\x89PNG"))
            self.assertTrue(closed)
            self.assertNotIn("Cookie", seen_headers[1])
            self.assertNotIn("Authorization", seen_headers[1])

            # Reject redirect to loopback IP
            def _bad_redir(req, timeout=12):
                raise _FakeRedirect(
                    req.full_url, 302, "Found",
                    {"Location": "https://127.0.0.1/secret.png"},
                    io.BytesIO(b""),
                )

            with mock.patch.object(base._NO_REDIRECT_OPENER, "open", side_effect=_bad_redir):
                with self.assertRaises(base.ProviderError):
                    base.safe_http_request("https://93.184.216.34/start.png")
            # Release mock HTTPError refs cleanly so unittest reports no ResourceWarning.
            del _fake_open, _bad_redir

            # Reject SVG MIME and PNG MIME with bogus magic bytes
            with mock.patch.object(covers, "safe_http_request", return_value=(200, {"content-type": "image/svg+xml"}, b"<svg/>", "https://example.com/x.svg")):
                with self.assertRaises(base.ProviderError):
                    covers.download_cover("https://example.com/x.svg", covers_dir=covers_dir)
            with mock.patch.object(covers, "safe_http_request", return_value=(200, {"content-type": "image/png"}, b"<html>no</html>", "https://example.com/x.png")):
                with self.assertRaises(base.ProviderError):
                    covers.download_cover("https://example.com/x.png", covers_dir=covers_dir)

            # Accept valid PNG and write inside covers_dir
            png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
            with mock.patch.object(covers, "safe_http_request", return_value=(200, {"content-type": "image/png"}, png_bytes, "https://example.com/c.png")):
                saved = covers.download_cover("https://example.com/c.png", covers_dir=covers_dir)
                self.assertTrue(os.path.isfile(saved))
                self.assertTrue(os.path.realpath(saved).startswith(os.path.realpath(covers_dir) + os.sep))

            # Auth store uses mode 0600 and never leaks cookie in status
            with mock.patch.dict(os.environ, {"MIGAKI_PROVIDER_AUTH_JSON": auth_file}):
                res = auth.set_provider_cookie("f95zone", "xf_session=abc123")
                self.assertTrue(res["configured"])
                self.assertNotIn("abc123", json.dumps(res))
                mode = stat.S_IMODE(os.stat(auth_file).st_mode)
                self.assertEqual(mode, 0o600)
                st = auth.provider_auth_status()
                self.assertTrue(st["providers"]["f95zone"]["configured"])
                self.assertNotIn("abc123", json.dumps(st))
                auth.clear_provider_cookie("f95zone")
                self.assertFalse(os.path.exists(auth_file))

            # Store isolation for catalog-set via temp GAMES_JSON
            gfile = os.path.join(tmp, "games.json")
            with mock.patch.object(paths, "GAMES_JSON", gfile):
                store.save_games({"g1": {"name": "G1", "runner": "proton", "path": ""}})
                g = store.load_games()["g1"]
                self.assertEqual(g["name"], "G1")

    def test_worker_stdin_secret_and_catalog_only_add(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env["MIGAKI_GAMES_JSON"] = os.path.join(tmp, "games.json")
            env["MIGAKI_PROVIDER_AUTH_JSON"] = os.path.join(tmp, "auth.json")
            reqs = "\n".join([
                json.dumps({"id": 1, "args": ["provider-auth-set", "f95zone", "--from-stdin"]}),
                json.dumps({"id": 2, "args": ["provider-auth-set", "f95zone", "--from-stdin"], "stdin": "xf_session=tok123"}),
                json.dumps({"id": 3, "args": ["add", "--name", "CatOnly", "--runner", "proton", "--catalog-only"]}),
            ]) + "\n"
            proc = subprocess.run(
                [sys.executable, "-m", "core", "worker"],
                input=reqs, text=True, capture_output=True, env=env, timeout=10,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            lines = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]
            by_id = {x["id"]: x for x in lines}
            # Request 1 without "stdin" must NOT deadlock or store control JSON
            self.assertTrue(by_id[1]["ok"])
            self.assertFalse(by_id[1]["data"]["configured"])
            # Request 2 stores cookie cleanly with 0600
            self.assertTrue(by_id[2]["ok"])
            self.assertTrue(by_id[2]["data"]["configured"])
            self.assertEqual(stat.S_IMODE(os.stat(env["MIGAKI_PROVIDER_AUTH_JSON"]).st_mode), 0o600)
            # Request 3 adds catalog-only archived entry
            self.assertTrue(by_id[3]["ok"])
            with open(env["MIGAKI_GAMES_JSON"], encoding="utf-8") as gf:
                saved = json.load(gf)["games"]
            self.assertEqual(saved["catonly"]["catalog"]["archived"], "1")


class CatalogAutoEnrichTests(unittest.TestCase):
    def test_title_cleaning_and_strict_confidence_matching(self):
        from core import catalog_enrich
        det_camel = catalog_local.detect_local_metadata(name="BackToThePast-1.00-pc")
        self.assertEqual(det_camel["clean_title"], "Back To The Past")
        self.assertEqual(det_camel["detected_version"], "1.00")

        det_exe = catalog_local.detect_local_metadata(
            path="/games/ADGTH(10.0.1)-pc/All Demons Go To Heaven.exe",
            runner="proton",
            name="ADGTH(10.0.1)-pc",
        )
        self.assertEqual(det_exe["exe_title"], "All Demons Go To Heaven")
        self.assertEqual(det_exe["suggested_query"], "All Demons Go To Heaven")

        det_daily = catalog_local.detect_local_metadata(name="Daily Lives of My Countryside v0.3.5.3 (PC) (Full)")
        self.assertEqual(det_daily["clean_title"], "Daily Lives of My Countryside")

        # True match accepted; WordPress false positive rejected.
        self.assertGreaterEqual(
            catalog_enrich.score_title_match("Dohna Dohna", "Dohna Dohna ~Lets Do Bad Things Together~"),
            catalog_enrich.MATCH_THRESHOLD,
        )
        self.assertLess(
            catalog_enrich.score_title_match("Daily Lives of My Countryside", "Amakano 2 – Perfect Edition"),
            catalog_enrich.MATCH_THRESHOLD,
        )
        self.assertGreaterEqual(
            catalog_enrich.score_title_match("Friendlyhousewife", "Friendly Housewife"),
            catalog_enrich.MATCH_THRESHOLD,
        )

    def test_cascade_order_and_local_vs_provider_icon_policy(self):
        from core import catalog_enrich
        with tempfile.TemporaryDirectory() as tmp:
            icon_dir = os.path.join(tmp, "icons")
            covers_dir = os.path.join(tmp, "covers")
            games_file = os.path.join(tmp, "games.json")
            auth_file = os.path.join(tmp, "provider_auth.json")
            local_game = os.path.join(tmp, "LocalGame")
            os.makedirs(local_game)
            local_icon_png = os.path.join(local_game, "icon.png")
            png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
            with open(local_icon_png, "wb") as f:
                f.write(png_bytes)

            games = {
                "with-local": {"name": "Dohna Dohna", "runner": "rpgmaker", "path": local_game},
                "no-local": {"name": "Crimson Tale [RJ01014447]", "runner": "rpgmaker", "path": ""},
            }
            with mock.patch.dict(os.environ, {
                "MIGAKI_ICON_CACHE": icon_dir,
                "MIGAKI_COVERS_DIR": covers_dir,
                "MIGAKI_PROVIDER_AUTH_JSON": auth_file,
            }), mock.patch.object(paths, "GAMES_JSON", games_file):
                store.save_games(games)

                def _fake_ryuu_search(self, q, limit=6):
                    if "dohna" in q.lower():
                        return [{
                            "provider": "ryuugames", "id": "45090",
                            "url": "https://www.ryuugames.com/dohna/",
                            "title": "Dohna Dohna ~Lets Do Bad Things Together~",
                            "version": "v1.02", "dev_status": "completed",
                            "cover_url": "https://www.ryuugames.com/cover.png",
                            "tags": ["RPG"], "synced_at": "2026-12-27T00:00:00Z", "extra": {},
                        }]
                    return []

                def _fake_dlsite_lookup(self, code):
                    return {
                        "provider": "dlsite", "id": code,
                        "url": f"https://www.dlsite.com/maniax/work/=/product_id/{code}.html",
                        "title": "Crimson Tale Canonical",
                        "version": "", "dev_status": "completed",
                        "developer": "Circle X",
                        "cover_url": "https://img.dlsite.jp/cover.png",
                        "tags": ["VN"], "synced_at": "2026-12-27T00:00:00Z", "extra": {},
                    }

                def _fake_dl_cover(url, **_kw):
                    os.makedirs(covers_dir, exist_ok=True)
                    dst = os.path.join(covers_dir, "dl.png")
                    with open(dst, "wb") as f:
                        f.write(png_bytes)
                    return dst

                with mock.patch.object(ryuugames.RyuugamesProvider, "search", _fake_ryuu_search), \
                     mock.patch.object(dlsite.DlsiteProvider, "lookup", _fake_dlsite_lookup), \
                     mock.patch.object(covers, "download_cover", _fake_dl_cover):
                    dry = catalog_enrich.enrich_games(dry_run=True, rate_delay=0.0)
                    self.assertEqual(dry["matched"], 2)
                    self.assertEqual(dry["by_provider"], {"ryuugames": 1, "dlsite": 1})
                    self.assertEqual(dry["icons_local"], 1)
                    self.assertEqual(dry["icons_provider"], 1)
                    # Dry-run must not rename on disk
                    self.assertEqual(store.load_games()["with-local"]["name"], "Dohna Dohna")

                    live = catalog_enrich.enrich_games(dry_run=False, rate_delay=0.0)
                    self.assertEqual(live["matched"], 2)
                    saved = store.load_games()
                    self.assertEqual(saved["with-local"]["name"], "Dohna Dohna ~Lets Do Bad Things Together~")
                    self.assertEqual(saved["with-local"]["catalog"]["original_name"], "Dohna Dohna")
                    self.assertEqual(saved["with-local"]["catalog"]["icon_source"], "local")
                    self.assertEqual(saved["no-local"]["name"], "Crimson Tale Canonical")
                    self.assertEqual(saved["no-local"]["catalog"]["icon_source"], "provider")
                    self.assertIsNotNone(icons.cached_icon("no-local"))

    def test_r4_strict_matching_rejects_sequel_subtitle_and_generic_titles(self):
        from core import catalog_enrich
        # Reject mismatched or one-sided sequel numbers (Arabic & Roman)
        self.assertLess(
            catalog_enrich.score_title_match("Amakano", "Amakano 2"),
            catalog_enrich.MATCH_THRESHOLD,
        )
        self.assertLess(
            catalog_enrich.score_title_match("Super Hero Adventure 2", "Super Hero Adventure 3"),
            catalog_enrich.MATCH_THRESHOLD,
        )
        self.assertLess(
            catalog_enrich.score_title_match("Chronicles", "Chronicles II"),
            catalog_enrich.MATCH_THRESHOLD,
        )
        # Reject single-word subtitle prefix and loose 2-token substring matches
        self.assertLess(
            catalog_enrich.score_title_match("Summer", "Summer: The Lost Island"),
            catalog_enrich.MATCH_THRESHOLD,
        )
        self.assertLess(
            catalog_enrich.score_title_match("Hero Quest", "Hero Quest Adventures of Darkness"),
            catalog_enrich.MATCH_THRESHOLD,
        )
        # Reject generic titles
        self.assertEqual(catalog_enrich.score_title_match("Game", "Game"), 0.0)
        self.assertEqual(catalog_enrich.score_title_match("RPG", "RPG"), 0.0)
        # Still accept genuine exact / subtitle (>= 2 tokens) / compact matches
        self.assertGreaterEqual(
            catalog_enrich.score_title_match("Dohna Dohna", "Dohna Dohna ~Lets Do Bad Things Together~"),
            catalog_enrich.MATCH_THRESHOLD,
        )
        self.assertGreaterEqual(
            catalog_enrich.score_title_match("Friendlyhousewife", "Friendly Housewife"),
            catalog_enrich.MATCH_THRESHOLD,
        )

    def test_r4_cached_local_icon_preserved_and_stale_provider_ext_replaced(self):
        from core import catalog_enrich
        with tempfile.TemporaryDirectory() as tmp:
            icon_dir = os.path.join(tmp, "icons")
            covers_dir = os.path.join(tmp, "covers")
            games_file = os.path.join(tmp, "games.json")
            os.makedirs(icon_dir, exist_ok=True)
            os.makedirs(covers_dir, exist_ok=True)
            png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
            ico_bytes = b"\x00\x00\x01\x00\x01\x00" + b"\x00" * 16

            # 1) Cached local icon must be preserved even when folder is missing & icoextract absent.
            cached_local = os.path.join(icon_dir, "keep-local.ico")
            with open(cached_local, "wb") as f:
                f.write(ico_bytes)
            with mock.patch.dict(os.environ, {
                "MIGAKI_ICON_CACHE": icon_dir,
                "MIGAKI_COVERS_DIR": covers_dir,
            }), mock.patch.object(paths, "GAMES_JSON", games_file):
                store.save_games({
                    "keep-local": {
                        "name": "Dohna Dohna",
                        "runner": "proton",
                        "path": os.path.join(tmp, "unmounted"),
                        "catalog": {"icon_source": "local"},
                    },
                })
                match = {
                    "provider": "ryuugames", "id": "1",
                    "url": "https://www.ryuugames.com/dohna/",
                    "title": "Dohna Dohna", "version": "v1.0",
                    "dev_status": "completed",
                    "cover_url": "https://www.ryuugames.com/c.png",
                    "tags": [], "synced_at": "2026-12-27T00:00:00Z", "extra": {},
                }
                def _fake_dl(url, **_kw):
                    dst = os.path.join(covers_dir, "c.png")
                    with open(dst, "wb") as f:
                        f.write(png_bytes)
                    return dst
                with mock.patch.object(catalog_enrich.shutil, "which", return_value=None), \
                     mock.patch.object(covers, "download_cover", _fake_dl):
                    dry_upd, dry_sum = catalog_enrich.apply_enrichment(
                        store.load_games()["keep-local"], "keep-local", {}, match, dry_run=True,
                    )
                    self.assertEqual(dry_sum["icon_action"], "local")
                    live_upd, live_sum = catalog_enrich.apply_enrichment(
                        store.load_games()["keep-local"], "keep-local", {}, match, dry_run=False,
                    )
                    self.assertEqual(live_sum["icon_action"], "local")
                    self.assertEqual(live_upd["catalog"]["icon_source"], "local")
                    self.assertTrue(os.path.isfile(cached_local))
                    self.assertFalse(os.path.exists(os.path.join(icon_dir, "keep-local.png")))

                # 2) Stale provider .png removed when resolve_local_icon extracts .ico atomically.
                game_dir = os.path.join(tmp, "exe-game")
                os.makedirs(game_dir)
                exe_path = os.path.join(game_dir, "game.exe")
                with open(exe_path, "wb") as f:
                    f.write(b"MZ" + b"\x00" * 16)
                stale_png = os.path.join(icon_dir, "swap-ico.png")
                with open(stale_png, "wb") as f:
                    f.write(png_bytes)

                def _fake_icoextract(cmd, **_kw):
                    out_path = cmd[2]
                    with open(out_path, "wb") as out:
                        out.write(ico_bytes)
                    return subprocess.CompletedProcess(cmd, 0)

                with mock.patch.object(icons.shutil, "which", return_value="/usr/bin/icoextract"), \
                     mock.patch.object(icons.subprocess, "run", side_effect=_fake_icoextract):
                    res = icons.resolve_local_icon("proton", exe_path, "swap-ico")
                self.assertEqual(res, os.path.realpath(os.path.join(icon_dir, "swap-ico.ico")))
                self.assertTrue(os.path.isfile(res))
                self.assertFalse(os.path.exists(stale_png))

                # 3) Path traversal gid rejected by resolve_local_icon.
                self.assertIsNone(icons.resolve_local_icon("proton", exe_path, "../escape"))

    def test_r4_f95_cookie_priority_linked_tid_and_version_only_save(self):
        from core import catalog_enrich
        with tempfile.TemporaryDirectory() as tmp:
            games_file = os.path.join(tmp, "games.json")
            auth_file = os.path.join(tmp, "provider_auth.json")
            with mock.patch.dict(os.environ, {"MIGAKI_PROVIDER_AUTH_JSON": auth_file}), \
                 mock.patch.object(paths, "GAMES_JSON", games_file):
                auth.set_provider_cookie("f95zone", "xf_session=secret")
                # Case A: F95zone cookie enabled takes priority #1 over ryuugames.
                store.save_games({
                    "p1": {"name": "Crimson Tale", "runner": "proton", "path": ""},
                    "linked-notitle": {
                        "name": "My Game v0.1",
                        "runner": "proton",
                        "path": "",
                        "catalog": {
                            "sources": [{"provider": "f95zone", "id": "12345", "url": "https://f95zone.to/threads/12345/"}],
                        },
                    },
                    "ver-only": {"name": "Alpha-v1.2.3-pc", "runner": "proton", "path": ""},
                })
                f95_search_hit = {
                    "provider": "f95zone", "id": "999",
                    "url": "https://f95zone.to/threads/999/",
                    "title": "Crimson Tale", "version": "v2.0",
                    "dev_status": "ongoing", "tags": [],
                    "synced_at": "2026-12-27T00:00:00Z", "extra": {},
                }
                ryuu_called = []
                def _f95_search(self, q, limit=8, **_kw):
                    if "crimson" in q.lower():
                        return [f95_search_hit]
                    return []
                def _f95_lookup(self, tid):
                    # Linked tid lookup returns version only (no title) -> must NOT fall through to search!
                    return {"provider": "f95zone", "id": tid, "title": "", "version": "v0.9"}
                def _ryuu_search(self, q, limit=6):
                    ryuu_called.append(q)
                    return []

                with mock.patch.object(f95zone.F95zoneProvider, "search", _f95_search), \
                     mock.patch.object(f95zone.F95zoneProvider, "lookup", _f95_lookup), \
                     mock.patch.object(ryuugames.RyuugamesProvider, "search", _ryuu_search):
                    rep = catalog_enrich.enrich_games(dry_run=False, rate_delay=0.0)
                self.assertEqual(rep["by_provider"], {"f95zone": 1})
                saved = store.load_games()
                self.assertEqual(saved["p1"]["catalog"]["sources"][0]["provider"], "f95zone")
                self.assertEqual(saved["linked-notitle"]["catalog"]["latest_version"], "v0.9")
                self.assertEqual(saved["linked-notitle"]["catalog"]["sources"][0]["id"], "12345")
                # Even when match is None, detected_version from folder/name is saved.
                self.assertEqual(saved["ver-only"]["catalog"]["installed_version"], "v1.2.3")
                # p1 matched f95zone so ryuugames was NOT called for Crimson Tale.
                self.assertFalse(any("crimson" in q.lower() for q in ryuu_called))

    def test_r4_merge_preserves_concurrent_user_edits_and_personal_fields(self):
        from core import catalog_enrich
        latest = {
            "name": "User Custom Rename",
            "runner": "proton",
            "path": "",
            "catalog": {
                "archived": "1",
                "user_status": "completed",
                "rating": 5,
                "favorite": "1",
                "notes": "Keep my notes",
                "tags": ["custom"],
                "icon_source": "local",
                "sources": [],
            },
        }
        updated = {
            "name": "Provider Canonical Title",
            "runner": "proton",
            "path": "",
            "catalog": {
                "original_name": "Old Folder Name",
                "preferred_title": "Provider Canonical Title",
                "dev_status": "completed",
                "latest_version": "v1.5",
                "last_checked_at": "2026-12-27T00:00:00Z",
                "icon_source": "provider",
                "tags": ["custom", "RPG"],
                "sources": [],
            },
        }
        match = {
            "provider": "ryuugames", "id": "42",
            "url": "https://www.ryuugames.com/x/",
            "title": "Provider Canonical Title",
            "version": "v1.5", "dev_status": "completed",
            "tags": ["RPG"], "synced_at": "2026-12-27T00:00:00Z", "extra": {},
        }
        merged = catalog_enrich._merge_enrichment_into_latest(
            latest, "Old Folder Name", updated, match, "", "",
        )
        # Concurrent rename and personal fields preserved
        self.assertEqual(merged["name"], "User Custom Rename")
        cat = merged["catalog"]
        self.assertEqual(cat["archived"], "1")
        self.assertEqual(cat["user_status"], "completed")
        self.assertEqual(cat["rating"], 5)
        self.assertEqual(cat["favorite"], "1")
        self.assertEqual(cat["notes"], "Keep my notes")
        # Local icon_source must not be downgraded to provider
        self.assertEqual(cat["icon_source"], "local")
        # Existing + new tags preserved without duplication
        self.assertEqual(cat["tags"], ["custom", "RPG"])

    def test_f95_sanitize_query_and_fallbacks(self):
        from core import catalog_enrich
        # Stopwords, <3-char tokens, possessives, and punctuation stripped; 3-char non-stopwords kept.
        self.assertEqual(f95zone.sanitize_f95_query("Daily Lives of My Countryside"), ["Daily", "Lives", "Countryside"])
        self.assertEqual(f95zone.sanitize_f95_query("Futa's World of NTR"), ["Futa", "World", "NTR"])
        self.assertEqual(f95zone.sanitize_f95_query("The Purple House"), ["Purple", "House"])
        self.assertEqual(f95zone.sanitize_f95_query("IA2: Sin"), ["IA2", "Sin"])

        # UK->US spelling match accepted by strict matcher.
        self.assertGreaterEqual(
            catalog_enrich.score_title_match("Dark Neighbourhood", "Dark Neighborhood"),
            catalog_enrich.MATCH_THRESHOLD,
        )

        # Fallback sequence: UK->US, glued CamelCase, 2-token reduction, glued lowercase prefix/suffix (max 3 calls total).
        def _run_search(query, hit_on):
            calls = []

            def _fake_json(url, **_kw):
                from urllib.parse import parse_qs, urlparse
                q = parse_qs(urlparse(url).query).get("search", [""])[0]
                sort = parse_qs(urlparse(url).query).get("sort", [""])[0]
                calls.append((q, sort))
                if q == hit_on:
                    return {"status": "ok", "msg": {"data": [{"thread_id": 1, "title": "Hit"}]}}
                return {"status": "ok", "msg": {"data": []}}

            with mock.patch.object(f95zone, "F95_MIN_INTERVAL", 0.0), \
                 mock.patch.object(auth, "get_provider_cookie", return_value="xf_session=tok"), \
                 mock.patch.object(f95zone, "safe_http_json", side_effect=_fake_json):
                res = f95zone.F95zoneProvider().search(query, limit=30)
            return res, calls

        res, calls = _run_search("Dark Neighbourhood", "Dark Neighborhood")
        self.assertEqual(len(res), 1)
        self.assertEqual(calls, [("Dark Neighbourhood", "likes"), ("Dark Neighborhood", "likes")])

        res, calls = _run_search("Rule Universe", "RuleUniverse")
        self.assertEqual(len(res), 1)
        self.assertEqual([c[0] for c in calls], ["Rule Universe", "RuleUniverse"])

        res, calls = _run_search("summertimesaga", "summerti")
        self.assertEqual(len(res), 1)
        self.assertEqual([c[0] for c in calls], ["summertimesaga", "summerti"])

        res, calls = _run_search("goodluke", "luke")
        self.assertEqual(len(res), 1)
        self.assertEqual([c[0] for c in calls], ["goodluke", "luke"])

        # Never more than 3 calls even when nothing matches.
        res, calls = _run_search("Alpha Beta Gamma Delta", "__never__")
        self.assertEqual(res, [])
        self.assertLessEqual(len(calls), 3)

        # 403 session expired must NOT trigger fallback retries.
        err_calls = []

        def _fake_403(url, **_kw):
            err_calls.append(url)
            raise base.ProviderError("HTTP 403", provider="f95zone", status_code=403)

        with mock.patch.object(f95zone, "F95_MIN_INTERVAL", 0.0), \
             mock.patch.object(auth, "get_provider_cookie", return_value="xf_session=tok"), \
             mock.patch.object(f95zone, "safe_http_json", side_effect=_fake_403):
            with self.assertRaises(base.ProviderError):
                f95zone.F95zoneProvider().search("summertimesaga")
        self.assertEqual(len(err_calls), 1)

        # allow_fallback=False performs exactly 1 request.
        no_fb_calls = []

        def _fake_empty(url, **_kw):
            no_fb_calls.append(url)
            return {"status": "ok", "msg": {"data": []}}

        with mock.patch.object(f95zone, "F95_MIN_INTERVAL", 0.0), \
             mock.patch.object(auth, "get_provider_cookie", return_value="xf_session=tok"), \
             mock.patch.object(f95zone, "safe_http_json", side_effect=_fake_empty):
            self.assertEqual(f95zone.F95zoneProvider().search("summertimesaga", allow_fallback=False), [])
        self.assertEqual(len(no_fb_calls), 1)

        # HTTP 429 raises helpful message without fallback retries (and respects retry_after field).
        rl_calls = []

        def _fake_429(url, **_kw):
            rl_calls.append(url)
            raise base.ProviderError("HTTP 429", provider="f95zone", status_code=429, retry_after=12.0)

        with mock.patch.object(f95zone, "F95_MIN_INTERVAL", 0.0), \
             mock.patch.object(auth, "get_provider_cookie", return_value="xf_session=tok"), \
             mock.patch.object(f95zone, "safe_http_json", side_effect=_fake_429):
            with self.assertRaises(base.ProviderError) as ctx:
                f95zone.F95zoneProvider().search("summertimesaga")
            self.assertEqual(ctx.exception.status_code, 429)
            self.assertEqual(ctx.exception.retry_after, 12.0)
            self.assertIn("rate limit", str(ctx.exception).lower())
        self.assertEqual(len(rl_calls), 1)

    def test_summary_keeps_errors_when_detected_version_present(self):
        from core import catalog_enrich
        with tempfile.TemporaryDirectory() as tmp:
            games_file = os.path.join(tmp, "games.json")
            auth_file = os.path.join(tmp, "provider_auth.json")
            with mock.patch.dict(os.environ, {"MIGAKI_PROVIDER_AUTH_JSON": auth_file}), \
                 mock.patch.object(paths, "GAMES_JSON", games_file):
                auth.set_provider_cookie("f95zone", "xf_session=tok")
                store.save_games({
                    "rl-game": {"name": "Cool Game v1.0", "runner": "proton", "path": ""},
                })
                with mock.patch.object(f95zone, "F95_MIN_INTERVAL", 0.0), \
                     mock.patch.object(
                         f95zone.F95zoneProvider,
                         "search",
                         side_effect=base.ProviderError("F95zone rate limit reached (HTTP 429).", provider="f95zone", status_code=429),
                     ), \
                     mock.patch.object(ryuugames.RyuugamesProvider, "search", return_value=[]):
                    rep = catalog_enrich.enrich_games(dry_run=True, rate_delay=0.0)
                item = rep["items"][0]
                self.assertFalse(item["matched"])
                self.assertIn("429", item.get("errors", {}).get("f95zone", ""))

    def test_clean_title_fixes_and_renpy_log_title(self):
        self.assertEqual(catalog_local._clean_title("Maji-iki_0.530"), "Maji-iki")
        self.assertEqual(catalog_local._clean_title("MilkHomestead-V1-ApprenticeCut-pc"), "Milk Homestead")
        self.assertEqual(catalog_local._clean_title("SunsetRose-0.5-pc-elite"), "Sunset Rose")
        self.assertEqual(catalog_local._clean_title("SuccubusTrickGUP-0.9.7_Member_Version-pc"), "Succubus Trick GUP")
        self.assertEqual(catalog_local._clean_title("The Milkmaid 0.9.1.5 V"), "The Milkmaid")
        self.assertEqual(catalog_local._clean_title("Violated Max Volume RPG (Eng patch 1.00)"), "Violated Max Volume RPG")
        self.assertEqual(catalog_local._clean_title("goodluke_thegame-1.2(WIP)-win"), "goodluke")
        self.assertEqual(catalog_local._clean_title("IA2-0.60-Alpha-pc-fapfapgames"), "IA2")

        with tempfile.TemporaryDirectory() as tmp:
            log_ok = os.path.join(tmp, "ok")
            os.makedirs(log_ok)
            with open(os.path.join(log_ok, "log.txt"), "w", encoding="utf-8") as f:
                f.write("2026-11-27 18:33:59 UTC\nWindows-10\nRen'Py 8.3.7.25031702\n\nMy_summer_job_Patreon\n0.6b\n")
            det_ok = catalog_local.detect_local_metadata(path=log_ok, runner="proton", name="mysummerjob-0.6b-pc")
            self.assertEqual(det_ok["engine_title"], "My_summer_job_Patreon")
            self.assertEqual(det_ok["name_title"], "mysummerjob")

            log_skip = os.path.join(tmp, "skip")
            os.makedirs(log_skip)
            with open(os.path.join(log_skip, "log.txt"), "w", encoding="utf-8") as f:
                f.write("Wed Nov 11\nLinux\nRen'Py 8.1.0\n\nBootstrap to the start of init took 0.03s\n")
            det_skip = catalog_local.detect_local_metadata(path=log_skip, runner="proton", name="RMAWH-r4.4.1-pc")
            self.assertEqual(det_skip["engine_title"], "")
            self.assertEqual(det_skip["name_title"], "RMAWH")

    def test_f95_numeric_prefixes_and_tags_plus_repair(self):
        from core import catalog_enrich
        # Numeric prefix IDs decoded accurately.
        completed_item = f95zone.parse_f95_latest_item({
            "thread_id": 7030,
            "title": "Dark Neighborhood",
            "version": "Ch. 8 v1.0 Super Gamer",
            "prefixes": [13, 7, 18],
            "tags": [30, 75, 103, 999999],
        })
        self.assertEqual(completed_item["dev_status"], "completed")
        self.assertEqual(completed_item["extra"]["prefixes"], ["VN", "Ren'Py", "Completed"])
        self.assertEqual(completed_item["tags"], ["incest", "milf", "corruption"])

        abandoned_item = f95zone.parse_f95_latest_item({
            "thread_id": 63437,
            "title": "Heart Problems",
            "version": "Christmas Special",
            "prefixes": [13, 7, 22],
            "tags": [45, "custom-tag"],
        })
        self.assertEqual(abandoned_item["dev_status"], "abandoned")
        self.assertEqual(abandoned_item["tags"], ["rpg", "custom-tag"])

        onhold_item = f95zone.parse_f95_latest_item({
            "thread_id": 100,
            "title": "Paused Game",
            "prefixes": [20],
            "tags": [],
        })
        self.assertEqual(onhold_item["dev_status"], "on_hold")

        ongoing_item = f95zone.parse_f95_latest_item({
            "thread_id": 101,
            "title": "Active Game",
            "prefixes": [13, 7],
            "tags": [],
        })
        self.assertEqual(ongoing_item["dev_status"], "ongoing")

        # Offline migration repairs previously saved numeric prefixes/tags without losing custom tags.
        with tempfile.TemporaryDirectory() as tmp:
            games_file = os.path.join(tmp, "games.json")
            with mock.patch.object(paths, "GAMES_JSON", games_file):
                store.save_games({
                    "dark": {
                        "name": "Dark Neighborhood",
                        "runner": "proton",
                        "path": "",
                        "catalog": {
                            "dev_status": "ongoing",
                            "tags": ["30", "75", "999999", "my-custom"],
                            "sources": [{
                                "provider": "f95zone", "id": "7030",
                                "url": "https://f95zone.to/threads/7030/",
                                "dev_status": "ongoing",
                                "extra": {"prefixes": ["13", "7", "18"]},
                            }],
                        },
                    },
                    "manual-override": {
                        "name": "Custom Status",
                        "runner": "proton",
                        "path": "",
                        "catalog": {
                            "dev_status": "on_hold",
                            "tags": [],
                            "sources": [{
                                "provider": "f95zone", "id": "102",
                                "url": "https://f95zone.to/threads/102/",
                                "dev_status": "ongoing",
                                "extra": {"prefixes": ["13", "7", "18"]},
                            }],
                        },
                    },
                })
                rep = catalog_enrich.repair_f95_catalog_entries()
                self.assertEqual(rep["status_fixed"], 1)
                self.assertEqual(rep["tags_fixed"], 1)
                saved = store.load_games()
                self.assertEqual(saved["dark"]["catalog"]["dev_status"], "completed")
                self.assertEqual(saved["dark"]["catalog"]["tags"], ["incest", "milf", "my-custom"])
                self.assertEqual(saved["dark"]["catalog"]["sources"][0]["extra"]["prefixes"], ["VN", "Ren'Py", "Completed"])
                # Explicit manual non-ongoing status preserved on catalog.dev_status.
                self.assertEqual(saved["manual-override"]["catalog"]["dev_status"], "on_hold")

    def test_versions_differ_smart_normalization_and_ignored(self):
        # False positives now suppressed.
        self.assertFalse(library.versions_differ("Chapter_1", "Ch.1"))
        self.assertFalse(library.versions_differ("3.6.5", "Ch.3.6.5"))
        self.assertFalse(library.versions_differ("1.0", "Ch. 8 v1.0 Super Gamer"))
        self.assertFalse(library.versions_differ("V0.5", "v0.5 Alpha"))
        self.assertFalse(library.versions_differ("Chapter10", "Christmas Special"))
        # Ignored version suppresses matching latest, but flags newer releases.
        self.assertFalse(library.versions_differ("v1.0", "Christmas Special", ignored="Christmas Special"))
        self.assertTrue(library.versions_differ("v1.0", "v1.1", ignored="Christmas Special"))
        # Real updates still flagged.
        self.assertTrue(library.versions_differ("v1.0", "v1.0.1"))
        self.assertTrue(library.versions_differ("0.6b", "v0.7"))
        self.assertTrue(library.versions_differ("21.0.0", "v21.0.0 wip.8648"))
        self.assertTrue(library.versions_differ("v0.15.0F", "v0.15.0F HF"))

    def test_parallel_search_providers_order_and_error_isolation(self):
        import time
        from core.providers import base, registry

        class _SlowOk:
            def __init__(self, pid, delay, title):
                self.id = pid
                self.capabilities = base.ProviderCapabilities(can_search=True)
                self._delay = delay
                self._title = title

            def search(self, query, limit=8):
                time.sleep(self._delay)
                return [{"provider": self.id, "id": "1", "title": f"{self._title}:{query}"}]

        class _TimeoutProv:
            def __init__(self, pid):
                self.id = pid
                self.capabilities = base.ProviderCapabilities(can_search=True)

            def search(self, query, limit=8):
                raise base.ProviderError("Network error: The read operation timed out", provider=self.id)

        fake = {
            "f95zone": _TimeoutProv("f95zone"),
            "ryuugames": _SlowOk("ryuugames", 0.08, "RY"),
            "dlsite": _SlowOk("dlsite", 0.08, "DL"),
            "kimochi": _SlowOk("kimochi", 0.08, "KM"),
        }
        with mock.patch.dict(registry.PROVIDERS, fake, clear=True):
            t0 = time.monotonic()
            out = registry.search_providers("Test", ["f95zone", "ryuugames", "dlsite", "kimochi"], limit=5)
            elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 0.22)  # concurrent, not 0.24s+ sequential
        self.assertEqual([r["provider"] for r in out["results"]], ["ryuugames", "dlsite", "kimochi"])
        self.assertIn("f95zone", out["errors"])
        self.assertIn("timed out", out["errors"]["f95zone"])

    def test_f95zone_search_retries_longest_token_on_timeout(self):
        from core.providers import base, f95zone

        seen = []

        def _fake_latest(self, params):
            q = params.get("search", "")
            seen.append(q)
            if " " in q:
                raise base.ProviderError("Network error: The read operation timed out", provider="f95zone")
            return [{"provider": "f95zone", "id": "253115", "title": "Duskthrone: The Forsaken Realm"}]

        prov = f95zone.F95zoneProvider()
        with mock.patch.object(f95zone.F95zoneProvider, "_latest_query", _fake_latest):
            hits = prov.search("Duskthrone: The Forsaken Realm", limit=5)
        self.assertEqual(seen, ["Duskthrone Forsaken Realm", "Duskthrone"])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], "253115")

    def test_e4_multi_provider_update_check_and_dlsite_date_contract(self):
        from core import __main__ as cli_main
        from core.providers import dlsite, ryuugames
        import argparse
        import io

        with tempfile.TemporaryDirectory() as tmp:
            games_file = os.path.join(tmp, "games.json")
            games = {
                "ryuu": {
                    "name": "Ryuu Game",
                    "runner": "proton",
                    "path": "/no/r.exe",
                    "catalog": {
                        "archived": "1",
                        "installed_version": "v1.0",
                        "sources": [{
                            "provider": "ryuugames",
                            "id": "10",
                            "url": "https://www.ryuugames.com/ryuu-game/",
                            "version": "v1.0",
                        }],
                    },
                },
                "dl": {
                    "name": "DL Game",
                    "runner": "proton",
                    "path": "/no/d.exe",
                    "catalog": {
                        "archived": "1",
                        "installed_version": "1.2",
                        "updated_date": "2026-01-10",
                        "sources": [{
                            "provider": "dlsite",
                            "id": "RJ123456",
                            "url": "https://www.dlsite.com/maniax/work/=/product_id/RJ123456.html",
                            "extra": {"last_seen_update_date": "2026-01-10"},
                        }],
                    },
                },
            }
            with open(games_file, "w", encoding="utf-8") as f:
                json.dump({"games": games}, f)

            buf = io.StringIO()
            with mock.patch.object(paths, "GAMES_JSON", games_file), \
                 mock.patch.object(ryuugames.RyuugamesProvider, "lookup", return_value={"version": "v1.2", "updated_date": "2026-12-01", "title": "Ryuu Game", "dev_status": "completed"}), \
                 mock.patch.object(dlsite.DlsiteProvider, "lookup", return_value={"version": "", "updated_date": "2026-12-01", "title": "DL Game", "dev_status": "completed"}), \
                 mock.patch("sys.stdout", buf):
                rc = cli_main._catalog_check_updates(argparse.Namespace(gid=""))
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["ok"])
            self.assertEqual(len(payload["updated"]), 2)

            saved = store.load_json(games_file)["games"]
            self.assertEqual(saved["ryuu"]["catalog"]["latest_version"], "v1.2")
            # CRITICAL: DLsite ISO date must NEVER be written into latest_version!
            self.assertEqual(saved["dl"]["catalog"].get("latest_version", ""), "")
            self.assertEqual(saved["dl"]["catalog"]["sources"][0]["extra"]["latest_update_date"], "2026-12-01")
            self.assertTrue(library.has_catalog_update(saved["dl"]["catalog"]))
            # Ignoring with dlsite-date:<iso> clears the pending flag.
            saved["dl"]["catalog"]["ignored_version"] = "dlsite-date:2026-12-01"
            self.assertFalse(library.has_catalog_update(saved["dl"]["catalog"]))
            # F6: simultaneous semantic + DLsite date updates ignored without clobbering each other.
            saved["dl"]["catalog"]["latest_version"] = "2.0"
            saved["dl"]["catalog"]["ignored_version"] = "2.0"
            self.assertTrue(library.has_catalog_update(saved["dl"]["catalog"]))
            saved["dl"]["catalog"]["sources"][0]["extra"]["ignored_update_date"] = "2026-12-01"
            self.assertFalse(library.has_catalog_update(saved["dl"]["catalog"]))

    def test_unified_versions_letter_patch_and_stage_ordering(self):
        from core import versions
        self.assertFalse(versions.versions_differ("0.6b", "0.6a"))
        self.assertTrue(versions.versions_differ("0.6a", "0.6b"))
        self.assertFalse(versions.versions_differ("1.0", "1.0 beta"))
        self.assertTrue(versions.versions_differ("1.0 beta", "1.0 rc"))
        self.assertTrue(versions.versions_differ("1.0 rc", "1.0"))
        self.assertFalse(library.versions_differ("0.6b", "0.6a"))

    def test_config_dir_isolation_and_metadata_subcommand(self):
        import importlib
        import subprocess
        from core import paths
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, MIGAKI_CONFIG_DIR=tmp, MIGAKI_CACHE_DIR=os.path.join(tmp, "cache"))
            env.pop("MIGAKI_GAMES_JSON", None)
            env.pop("MIGAKI_CONFIG_JSON", None)
            env.pop("MIGAKI_TOOLS_STATE_JSON", None)
            proc = subprocess.run(
                [sys.executable, "-m", "core", "metadata"],
                capture_output=True, text=True, env=env, timeout=10,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            meta = json.loads(proc.stdout)
            self.assertIn("variants", meta)
            self.assertIn("upscale_filters", meta)
            self.assertTrue(any(f.get("value") == "artcnn-c4f16" and f.get("tag") == "ArtCNN" and f.get("neural2x") is True for f in meta["upscale_filters"]))
            self.assertIn("hud_toggles", meta)
            self.assertIn("en_US.UTF-8", meta["locales"])
            check_paths = subprocess.run(
                [sys.executable, "-c", "from core import paths; print(paths.CONFIG_JSON, paths.UPSCALE_JSON, paths.TOOLS_STATE_JSON)"],
                capture_output=True, text=True, env=env, timeout=10,
            )
            self.assertEqual(check_paths.returncode, 0, check_paths.stderr)
            self.assertTrue(all(p.startswith(tmp) for p in check_paths.stdout.strip().split()))


if __name__ == "__main__":
    unittest.main()
