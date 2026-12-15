"""Tests for translation hardening and runtime security helpers (E4/E5/E7)."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "translate"))

from core import process, translate_settings


class TranslateHardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="migaki-tr-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_render_vbs_is_safe_for_hostile_paths(self):
        import render_vbs
        template = ROOT / "translate" / "launch.vbs.template"
        out = render_vbs.render(
            str(template), "0",
            r"Z:\home\John's $Game [1]\game.exe",
            r"Z:\home\John's $Game [1]",
            r"Z:\home\John's $Game [1]\ゲーム.exe", arch="x64",
        )
        text = out.decode("ascii")  # must be ASCII (ChrW for unicode)
        self.assertIn(r"C:\Textractor\x64", text)
        self.assertIn("ChrW(", text)
        self.assertIn("John's $Game [1]", text)
        dest = self.tmp / "game.vbs"
        rc = render_vbs.main([str(template), str(dest), "--style", "0",
                              "--base", "b", "--dir", "d", "--exe", "e"])
        self.assertEqual(rc, 0)
        self.assertTrue(dest.is_file())

    def test_stray_pattern_distinguishes_same_basename_games(self):
        a = "/games/A/Game.exe"
        b = "/games/B/Game.exe"
        pat = process.stray_pattern(a)
        self.assertIsNotNone(re.search(pat, "/games/A/Game.exe"))
        self.assertIsNotNone(re.search(pat, r"Z:\games\A\Game.exe"))
        self.assertIsNone(re.search(pat, "/games/B/Game.exe"))
        self.assertIsNone(re.search(pat, r"Z:\games\B\Game.exe"))
        self.assertNotEqual(process.stray_pattern(a), process.stray_pattern(b))

    def test_ws_bridge_requires_token_and_rejects_origin_and_big_frames(self):
        import websocket
        import ws_bridge
        server = ws_bridge.WSBridgeServer(port=0, token="secret-token",
                                          allow_unauthenticated=False).start()
        self.addCleanup(lambda: server._sock and server._sock.close())
        url = f"ws://127.0.0.1:{server.port}/"
        # Missing/invalid token is rejected at the HTTP handshake.
        with self.assertRaises(Exception):
            websocket.create_connection(url, timeout=2, suppress_origin=True)
        with self.assertRaises(Exception):
            websocket.create_connection(url + "?token=wrong", timeout=2, suppress_origin=True)
        # Valid token connects.
        ws = websocket.create_connection(url + "?token=secret-token", timeout=2,
                                         suppress_origin=True)
        ws.close()
        # Non-localhost Origin is rejected even with valid token.
        with socket.create_connection(("127.0.0.1", server.port), timeout=2) as s:
            s.sendall(
                b"GET /?token=secret-token HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Origin: https://evil.example\r\nUpgrade: websocket\r\n"
                b"Connection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                b"Sec-WebSocket-Version: 13\r\n\r\n"
            )
            self.assertTrue(s.recv(64).startswith(b"HTTP/1.1 403"))
        # Oversized frame header closes the connection without allocating it.
        with socket.create_connection(("127.0.0.1", server.port), timeout=2) as s:
            s.sendall(
                b"GET /?token=secret-token HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Upgrade: websocket\r\nConnection: Upgrade\r\n"
                b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                b"Sec-WebSocket-Version: 13\r\n\r\n"
            )
            resp = s.recv(4096)
            self.assertIn(b"101 Switching Protocols", resp)
            s.sendall(b"\x81\xff" + struct.pack(">Q", 2 * 1024 * 1024))
            s.settimeout(2)
            self.assertEqual(s.recv(16), b"")

    def test_translate_config_preserves_unknown_and_validates(self):
        cfg = self.tmp / "config.json"
        cfg.write_text('{"unknown_key": 1, "tgtlang": "ja"}', encoding="utf-8")
        with mock.patch.object(translate_settings, "config_path", lambda: str(cfg)):
            data = translate_settings.get_config()
            self.assertEqual(data["tgtlang"], "ja")
            self.assertIn("unknown_key", data)
            updated = translate_settings.set_config("tgtlang", "pt-BR")
            self.assertEqual(updated["tgtlang"], "pt-BR")
            raw = json.loads(cfg.read_text())
            self.assertEqual(raw["unknown_key"], 1)
            with self.assertRaises(ValueError):
                translate_settings.set_config("context_lines", "999")
            with self.assertRaises(ValueError):
                translate_settings.set_config("not_a_key", "x")
            self.assertEqual(json.loads(cfg.read_text())["context_lines"] if "context_lines" in json.loads(cfg.read_text()) else None, None)

    def test_glossary_roundtrip_and_validation(self):
        import names
        gpath = self.tmp / "gloss.json"
        with mock.patch.object(names, "glossary_path", lambda gid: str(gpath)):
            res = translate_settings.save_glossary("g1", [
                {"ja": "凛桜", "en": "Rio", "source": "user"},
                {"ja": "小花衣", "en": "Kohanai"},
            ])
            self.assertTrue(res["ok"])
            got = translate_settings.get_glossary("g1")
            self.assertEqual(len(got["entries"]), 2)
            with self.assertRaises(ValueError):
                translate_settings.save_glossary("g1", [{"ja": "x" * 201, "en": "y"}])

    def test_deepl_rejects_personal_profile(self):
        try:
            import deepl_cdp
        except Exception as exc:  # optional runtime deps
            self.skipTest(f"deepl_cdp unavailable: {exc}")
        obj = object.__new__(deepl_cdp.BraveCDP)
        obj.port = 9222
        obj.config = {"brave_profile": "~/.config/BraveSoftware/Brave-Browser/Default",
                      "debugport": 9222}
        with self.assertRaises(RuntimeError):
            obj._profile_dir()


if __name__ == "__main__":
    unittest.main()
