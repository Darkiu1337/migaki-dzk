"""Tests for safe archive extraction, doctor JSON and uninstall dry-run (E8/E11)."""
from __future__ import annotations

import io
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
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
            self.assertFalse(out.exists(), "failed extraction must not leave dest")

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
            root = tarfile.TarInfo("./")
            root.type = tarfile.DIRTYPE
            tf.addfile(root)
            data = b"ok"
            ti = tarfile.TarInfo("./dir/file.txt")
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        dest = self.tmp / "goodout"
        res = self.run_safe("tar", good, dest)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual((dest / "dir" / "file.txt").read_text(), "ok")

    def test_tar_hardlink_preserves_original(self):
        archive = self.tmp / "hardlink.tar"
        with tarfile.open(archive, "w") as tf:
            data = b"original-content"
            first = tarfile.TarInfo("dir/a.txt")
            first.size = len(data)
            tf.addfile(first, io.BytesIO(data))
            link = tarfile.TarInfo("dir/b.txt")
            link.type = tarfile.LNKTYPE
            link.linkname = "dir/a.txt"
            tf.addfile(link)
        dest = self.tmp / "hardlink-out"
        res = self.run_safe("tar", archive, dest)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue((dest / "dir" / "a.txt").is_file())
        self.assertTrue((dest / "dir" / "b.txt").is_file())
        self.assertEqual((dest / "dir" / "a.txt").read_text(), "original-content")
        self.assertEqual((dest / "dir" / "b.txt").read_text(), "original-content")

    def test_shell_scripts_syntax(self):
        scripts = [ROOT / "install.sh", ROOT / "uninstall.sh"]
        scripts += list((ROOT / "scripts").glob("*.sh"))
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


class ScriptHardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="migaki-hardening-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_uninstall_dry_run_runtime_flag(self):
        root = self.tmp / "repo"
        root.mkdir()
        shutil.copy2(ROOT / "uninstall.sh", root / "uninstall.sh")
        sentinels = []
        for comp in ("gamescope", "proton", "rpgmaker-linux"):
            d = root / "runtime" / comp
            d.mkdir(parents=True)
            f = d / "keep-sentinel"
            f.write_text("x")
            sentinels.append(f)
        home = self.tmp / "home"
        home.mkdir()
        env = dict(os.environ, HOME=str(home))
        proc = subprocess.run(["bash", str(root / "uninstall.sh"), "--dry-run"],
                              env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("would keep runtime component", proc.stdout)
        self.assertNotIn("would remove runtime component", proc.stdout)
        proc2 = subprocess.run(
            ["bash", str(root / "uninstall.sh"), "--dry-run", "--remove-runtime"],
            env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertIn("would remove runtime component", proc2.stdout)
        for sentinel in sentinels:
            self.assertTrue(sentinel.is_file(), sentinel)

    def test_install_json_set_key_invalid_json_preserves_file_and_concurrent(self):
        install = ROOT / "install.sh"
        bad = self.tmp / "bad.json"
        bad.write_text("{broken", encoding="utf-8")
        before = bad.read_bytes()
        code_invalid = (
            'install="$1"; shift; set --; source "$install"; '
            'json_set_key "$config" key value 0'
        )
        env = dict(os.environ, HOME=str(self.tmp / "home"))
        proc = subprocess.run(
            ["/bin/bash", "-c", code_invalid, "bash", str(install)],
            env=dict(env, config=str(bad)),
            capture_output=True, text=True, timeout=20)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(bad.read_bytes(), before)
        self.assertIn("refusing to overwrite invalid JSON", proc.stderr)

        good = self.tmp / "config.json"
        good.write_text('{"existing": 1}', encoding="utf-8")
        jobs = []
        for i in range(6):
            code = (
                'install="$1"; shift; set --; source "$install"; '
                'json_set_key "$config" "$key" "$value" 0'
            )
            jobs.append(subprocess.Popen(
                ["/bin/bash", "-c", code, "bash", str(install)],
                env=dict(env, config=str(good), key=f"k{i}", value=f"v{i}"),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        for job in jobs:
            out, err = job.communicate(timeout=30)
            self.assertEqual(job.returncode, 0, out + err)
        data = json.loads(good.read_text(encoding="utf-8"))
        self.assertEqual(data["existing"], 1)
        self.assertEqual({k: data[k] for k in data if k.startswith("k")},
                         {f"k{i}": f"v{i}" for i in range(6)})

        # A concurrent lock holder must serialize the read-modify-write.
        ready = self.tmp / "ready"
        locker = subprocess.Popen(
            [sys.executable, "-c",
             "import fcntl, os, sys, time; "
             "fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o600); "
             "fcntl.flock(fd, fcntl.LOCK_EX); "
             "open(sys.argv[2], 'w').write('ready'); time.sleep(0.7)",
             str(good) + ".lock", str(ready)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: locker.poll() is None and locker.kill())
        deadline = time.monotonic() + 5
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(ready.exists())
        code = (
            'install="$1"; shift; set --; source "$install"; '
            'json_set_key "$config" locked yes 0'
        )
        job = subprocess.Popen(
            ["/bin/bash", "-c", code, "bash", str(install)],
            env=dict(env, config=str(good)),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.15)
        self.assertIsNone(job.poll(), "json_set_key should block on the lock")
        out, err = job.communicate(timeout=10)
        self.assertEqual(job.returncode, 0, out + err)
        data = json.loads(good.read_text(encoding="utf-8"))
        self.assertEqual(data["locked"], "yes")
        self.assertEqual(data["existing"], 1)
        locker.wait(timeout=5)


class DoctorJsonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="migaki-doctor-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.scripts = self.tmp / "scripts"
        self.scripts.mkdir()
        shutil.copy2(ROOT / "scripts" / "migaki-doctor.sh",
                     self.scripts / "migaki-doctor.sh")
        self.fakebin = self.tmp / "bin"
        self.fakebin.mkdir()
        for name in ("umu-run",):
            p = self.fakebin / name
            p.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            p.chmod(0o755)
        manifest = self.tmp / "vkBasalt.json"
        manifest.write_text(json.dumps({"layer": {"library_path": str(self.tmp / "libvkbasalt.so")}}),
                            encoding="utf-8")
        (self.tmp / "libvkbasalt.so").write_text("fake lib")
        stub = (
            "#!/bin/bash\n"
            f"MIGAKI_ROOT={shlex.quote(str(ROOT))}\n"
            f"MIGAKI_SHADER_DIR={shlex.quote(str(ROOT / 'shaders'))}\n"
            f"MIGAKI_RUNTIME_DIR={shlex.quote(str(self.tmp / 'runtime'))}\n"
            'MIGAKI_CONFIG="$HOME/.config/migaki/config.json"\n'
            'ak_config_get() { printf \'%s\' "${2:-}"; }\n'
            f'ak_vkbasalt_manifest() {{ printf \'%s\' {shlex.quote(str(manifest))}; }}\n'
            f'ak_vkbasalt_lib() {{ printf \'%s\' {shlex.quote(str(self.tmp / "libvkbasalt.so"))}; }}\n'
            'ak_is_preset() { return 0; }\n'
            'ak_render_preset_conf() { printf \'effects = test\\n\' > "$2"; return 0; }\n'
            'ak_proton_resolve() { return 1; }\n'
            'ak_rpgmaker_bin() { return 1; }\n'
            'ak_display_gpu_vendor() { return 1; }\n'
            'ak_output_gpu_vendor() { return 1; }\n'
        )
        (self.scripts / "migaki-lib.sh").write_text(stub, encoding="utf-8")

    def run_doctor(self, home):
        env = {k: v for k, v in os.environ.items() if k != "WAYLAND_DISPLAY"}
        env.update(
            HOME=str(home),
            PATH=f"{self.fakebin}:{os.environ.get('PATH', '')}",
            XDG_SESSION_TYPE="x11",
            XDG_CONFIG_HOME=str(home / ".config"),
            XDG_CACHE_HOME=str(home / ".cache"),
        )
        proc = subprocess.run(
            ["/bin/bash", str(self.scripts / "migaki-doctor.sh"),
             "--from-gui", "--no-live", "--json"],
            env=env, capture_output=True, text=True, timeout=90)
        return proc, json.loads(proc.stdout)

    def test_json_ok_with_skips_and_failure_invalid_schema(self):
        home = self.tmp / "home"
        home.mkdir()
        proc, data = self.run_doctor(home)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIs(data["ok"], True)
        self.assertTrue(any(c["skipped"] for c in data["checks"]))
        self.assertTrue(all(c["ok"] for c in data["checks"]))

        cfg = home / ".config" / "migaki"
        cfg.mkdir(parents=True)
        (cfg / "games.json").write_text('{"games": []}', encoding="utf-8")
        proc2, data2 = self.run_doctor(home)
        self.assertEqual(proc2.returncode, 1, proc2.stdout + proc2.stderr)
        self.assertIs(data2["ok"], False)
        self.assertTrue(any(
            not c["ok"] and "games" in c["message"].lower()
            for c in data2["checks"]
        ), data2)

        # Archived games whose old local path is gone must not fail doctor.
        (cfg / "games.json").write_text(json.dumps({
            "games": {
                "arch-game": {
                    "name": "Archived Game",
                    "runner": "proton",
                    "path": str(self.tmp / "gone" / "Game.exe"),
                    "catalog": {"archived": "1"},
                }
            }
        }), encoding="utf-8")
        proc3, data3 = self.run_doctor(home)
        self.assertEqual(proc3.returncode, 0, proc3.stdout + proc3.stderr)
        self.assertIs(data3["ok"], True)

    def test_ak_discrete_gpu_name_uses_cached_details_without_vulkaninfo(self):
        home = self.tmp / "home-gpu"
        cache_dir = home / ".cache" / "migaki"
        cache_dir.mkdir(parents=True)
        # Compute real DRM fingerprint in the same 0x/| format as core.system.
        fp_proc = subprocess.run(
            [sys.executable, "-c", "from core import system; print(system.gpu_fingerprint())"],
            capture_output=True, text=True, cwd=str(ROOT), timeout=10,
        )
        self.assertEqual(fp_proc.returncode, 0, fp_proc.stderr)
        fp = fp_proc.stdout.strip()
        if not fp:
            self.skipTest("no DRM PCI devices on host")
        (cache_dir / "gpus.json").write_text(json.dumps({
            "fingerprint": fp,
            "gpus": ["auto (discrete GPU preferred)", "NVIDIA Cached Test GPU"],
            "details": [{"name": "NVIDIA Cached Test GPU", "type": "DISCRETE_GPU", "pci_id": "10de:0000"}],
        }), encoding="utf-8")
        # Provide a poison vulkaninfo on PATH to fail if invoked.
        bin_dir = self.tmp / "gpu-bin"
        bin_dir.mkdir(exist_ok=True)
        fake_vk = bin_dir / "vulkaninfo"
        fake_vk.write_text("#!/bin/sh\necho SHOULD_NOT_RUN >&2\nexit 99\n", encoding="utf-8")
        fake_vk.chmod(0o755)
        env = dict(os.environ, HOME=str(home), PATH=f"{bin_dir}:{os.environ.get('PATH', '')}")
        lib = ROOT / "scripts" / "migaki-lib.sh"
        res = subprocess.run(
            ["bash", "-c", f'source "{lib}" && ak_discrete_gpu_name'],
            capture_output=True, text=True, env=env, timeout=10,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "NVIDIA Cached Test GPU")
        self.assertNotIn("SHOULD_NOT_RUN", res.stderr)


if __name__ == "__main__":
    unittest.main()
