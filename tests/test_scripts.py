"""Tests for safe archive extraction, doctor JSON and uninstall dry-run (E8/E11)."""
from __future__ import annotations

import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAFE = ROOT / "scripts" / "safe_extract.py"


class SafeExtractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="migaki-scripts-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_safe(self, kind, archive, dest, *extra):
        return subprocess.run([sys.executable, str(SAFE), kind, str(archive), str(dest), *extra],
                              capture_output=True, text=True, timeout=20)

    def test_zip_valid_and_traversal_rejected(self):
        good = self.tmp / "good.zip"
        with zipfile.ZipFile(good, "w") as z:
            z.writestr("a/b.txt", "hello")
        dest = self.tmp / "out"
        res = self.run_safe("zip", good, dest)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual((dest / "a" / "b.txt").read_text(), "hello")

        for name in ("../escape.txt", "/abs.txt"):
            bad = self.tmp / f"bad{name.replace('/', '_')}.zip"
            with zipfile.ZipFile(bad, "w") as z:
                z.writestr(name, "no")
            out = self.tmp / f"out{name.replace('/', '_')}"
            res = self.run_safe("zip", bad, out)
            self.assertNotEqual(res.returncode, 0, name)
            self.assertFalse((self.tmp / "escape.txt").exists())
            self.assertFalse((self.tmp / "abs.txt").exists())

    def test_zip_limits_symlink_and_size(self):
        link = self.tmp / "link.zip"
        with zipfile.ZipFile(link, "w") as z:
            info = zipfile.ZipInfo("evil-link")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, "/etc/passwd")
        res = self.run_safe("zip", link, self.tmp / "linkout")
        self.assertNotEqual(res.returncode, 0)

        big = self.tmp / "big.zip"
        with zipfile.ZipFile(big, "w") as z:
            z.writestr("data.bin", b"x" * 1000)
        res = self.run_safe("zip", big, self.tmp / "bigout", "100")
        self.assertNotEqual(res.returncode, 0)

    def test_tar_traversal_and_symlink_escape_rejected(self):
        bad = self.tmp / "bad.tar"
        with tarfile.open(bad, "w") as tf:
            data = b"nope"
            ti = tarfile.TarInfo("../escape.txt")
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        res = self.run_safe("tar", bad, self.tmp / "tarout")
        self.assertNotEqual(res.returncode, 0)
        self.assertFalse((self.tmp / "escape.txt").exists())

        sym = self.tmp / "sym.tar"
        with tarfile.open(sym, "w") as tf:
            ti = tarfile.TarInfo("link")
            ti.type = tarfile.SYMTYPE
            ti.linkname = "/etc/passwd"
            tf.addfile(ti)
        res = self.run_safe("tar", sym, self.tmp / "symout")
        self.assertNotEqual(res.returncode, 0)

        good = self.tmp / "good.tar"
        with tarfile.open(good, "w") as tf:
            data = b"ok"
            ti = tarfile.TarInfo("dir/file.txt")
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        dest = self.tmp / "goodout"
        res = self.run_safe("tar", good, dest)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual((dest / "dir" / "file.txt").read_text(), "ok")

    def test_shell_scripts_syntax(self):
        scripts = [ROOT / "install.sh", ROOT / "uninstall.sh"]
        scripts += list((ROOT / "scripts").glob("*.sh"))
        scripts += list((ROOT / "translate").glob("*.sh"))
        for path in scripts:
            res = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"{path}: {res.stderr}")

    def test_uninstall_dry_run_lists_and_preserves(self):
        home = self.tmp / "home"
        bin_dir = home / ".local" / "bin"
        bin_dir.mkdir(parents=True)
        link = bin_dir / "rpgmaker-linux"
        link.symlink_to("/nonexistent/rpgmaker-linux")
        env = dict(os.environ, HOME=str(home))
        proc = subprocess.run(["bash", str(ROOT / "uninstall.sh"), "--dry-run"],
                              env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("dry-run complete", proc.stdout)
        self.assertIn("rpgmaker-linux", proc.stdout)
        self.assertTrue(link.is_symlink())

    def test_doctor_json_is_read_only(self):
        home = self.tmp / "home"
        cfg = home / ".config" / "migaki"
        cfg.mkdir(parents=True)
        config = cfg / "config.json"
        config.write_text(json.dumps({"language": "en"}), encoding="utf-8")
        sentinel = cfg / "vkbasalt-L.conf"
        sentinel.write_text("# sentinel\n", encoding="utf-8")
        before_cfg = config.read_bytes()
        before_sentinel = sentinel.read_bytes()
        env = dict(os.environ, HOME=str(home), PATH=os.environ.get("PATH", ""))
        proc = subprocess.run(["/bin/bash", str(ROOT / "scripts" / "migaki-doctor.sh"),
                               "--from-gui", "--no-live", "--json"],
                              env=env, capture_output=True, text=True, timeout=90)
        data = json.loads(proc.stdout)
        self.assertIn("checks", data)
        self.assertTrue(all("id" in c and "ok" in c and "severity" in c and "message" in c
                            for c in data["checks"]))
        self.assertEqual(config.read_bytes(), before_cfg)
        self.assertEqual(sentinel.read_bytes(), before_sentinel)


if __name__ == "__main__":
    unittest.main()
