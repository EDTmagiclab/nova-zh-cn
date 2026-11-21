"""Command line, one-line results, the failure screen, launchers (static checks, and real runs where this PC can:
POSIX sh for the Linux/macOS launchers, Wine's cmd for the Windows .bat), byte-compilation under every Python
interpreter on this PC, Python-3.8 syntax compatibility, and a dependency audit (standard library only)."""
import ast
import glob
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from helpers import INSTALLER, REPO, WORK, fresh, have, isolate_state

BASE = isolate_state()
ENV = dict(os.environ)
WINEPREFIX = REPO / "tmp" / "dist_work" / "wineprefix"


def run_cli(*args, input_text=""):
    return subprocess.run([sys.executable, "-m", "gx80inst", *args], cwd=str(INSTALLER), env=ENV,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, input=input_text,
                          timeout=600)


class TestCLI(unittest.TestCase):
    def test_check_simulated_one_line_result(self):
        r = run_cli("check", "--simulate", "stock")
        self.assertEqual(r.returncode, 0, r.stdout)
        lines = r.stdout.strip().splitlines()
        self.assertTrue(lines[-2].startswith("OK: this camera can be used"), lines[-3:])
        log = lines[-1].split("log file: ")[-1].rstrip(")")
        self.assertTrue(Path(log).is_file(), "no log file written")

    def test_check_unknown_version_exit_code(self):
        r = run_cli("check", "--simulate", "v11")
        self.assertEqual(r.returncode, 3)
        self.assertIn("official firmware 1.3", r.stdout)

    def test_check_v13(self):
        r = run_cli("check", "--simulate", "stock,fw=v1.3")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("firmware 1.3", r.stdout)

    def test_simulate_without_dry_run_rejected(self):
        self.assertEqual(run_cli("install", "--simulate", "stock").returncode, 2)

    @unittest.skipUnless(have("candidates/gx80_v12_loader6_v121_signed.bin",
                              "dist/fw13/gx80_v13_loader6_v131_signed.bin"), "package files missing")
    def test_install_dry_run_both_versions(self):
        for scen in ("stock", "stock,fw=v1.3"):
            r = run_cli("install", "--dry-run", "--simulate", scen)
            self.assertEqual(r.returncode, 0, r.stdout[-3000:])
            self.assertTrue(r.stdout.strip().splitlines()[-2].startswith("DONE:"))

    def test_failure_screen_on_refusal(self):
        r = run_cli("install", "--dry-run", "--simulate", "badmodel")
        self.assertEqual(r.returncode, 3)
        self.assertIn("WHAT TO DO NOW", r.stdout)
        self.assertTrue(r.stdout.strip().splitlines()[-2].startswith("NOT DONE"))

    @unittest.skipUnless(have("candidates/gx80_v12_loader6_v121_signed.bin"), "package files missing")
    def test_selftest_command(self):
        r = run_cli("selftest")
        # On this PC everything is present; the result line must be READY or name the problem.
        self.assertIn(r.returncode, (0, 2), r.stdout)
        last = r.stdout.strip().splitlines()[-2]
        self.assertTrue(last.startswith("READY") or last.startswith("NOT READY"), last)
        if r.returncode:
            self.assertIn("PROBLEM:", r.stdout)

    def test_wizard_refuses_when_computer_not_ready(self):
        env = dict(ENV, GX80_REPO=str(fresh("emptyrepo")))
        r = subprocess.run([sys.executable, "-m", "gx80inst", "wizard"], cwd=str(INSTALLER), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, input="", timeout=120)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("NOT DONE", r.stdout)
        self.assertNotIn("Traceback", r.stdout)


class TestLaunchers(unittest.TestCase):
    def test_posix_launchers_parse(self):
        for f in ("install-linux.sh", "install-macos.command"):
            for shell in [s for s in ("sh", "bash", "dash") if shutil.which(s)]:
                r = subprocess.run([shell, "-n", str(INSTALLER / f)], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True)
                self.assertEqual(r.returncode, 0, f"{shell} {f}: {r.stdout}")

    @unittest.skipUnless(shutil.which("shellcheck"), "shellcheck not installed on this PC")
    def test_shellcheck(self):
        r = subprocess.run(["shellcheck", "-s", "sh", str(INSTALLER / "install-linux.sh"),
                            str(INSTALLER / "install-macos.command")], stdout=subprocess.PIPE, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_line_endings(self):
        self.assertIn(b"\r\n", (INSTALLER / "install-windows.bat").read_bytes())
        self.assertNotIn(b"\r\n".replace(b"\n", b""), (INSTALLER / "install-windows.bat").read_bytes()
                         .replace(b"\r\n", b""))      # no lone CR
        for f in ("install-linux.sh", "install-macos.command"):
            self.assertNotIn(b"\r", (INSTALLER / f).read_bytes(), f)
            self.assertTrue((INSTALLER / f).read_bytes().startswith(b"#!/bin/sh\n"), f)
            self.assertTrue(os.access(INSTALLER / f, os.X_OK), f + " is not executable")

    def test_bat_structure(self):
        """Static review aid: every goto/call target exists, parentheses balance, no unescaped ( ) inside echo
        within a block, the venv and pinned libusb are used, and the exit code is passed on."""
        text = (INSTALLER / "install-windows.bat").read_text()
        labels = set(re.findall(r"^:(\w+)", text, re.M))
        for t in re.findall(r"goto\s+:?(\w+)", text, re.I):
            self.assertIn(t, labels | {"eof"}, t)
        depth = 0
        for line in text.splitlines():
            s = re.sub(r"\^.", "", line)
            if s.lstrip().lower().startswith(("rem", "echo")):
                s = s.split("echo", 1)[0] if "echo" in s.lower() and not s.rstrip().endswith("(") else s
            depth += s.count("(") - s.count(")")
            self.assertGreaterEqual(depth, 0, line)
        self.assertEqual(depth, 0)
        self.assertIn("libusb-package==1.0.26.4", text)
        self.assertIn("--require-hashes", text)
        self.assertIn("exit /b %CODE%", text)

    @unittest.skipUnless(shutil.which("sh") and os.name != "nt", "needs a POSIX sh")
    def test_linux_launcher_without_python(self):
        """Simulated PC without Python: PATH holds only the basic tools the launcher needs."""
        bindir = fresh("nopython")
        for tool in ("dirname", "id", "grep", "ls", "printf", "sudo", "udevadm", "cp"):
            p = shutil.which(tool)
            if p:
                os.symlink(p, bindir / tool)
        sh = shutil.which("sh")
        r = subprocess.run([sh, str(INSTALLER / "install-linux.sh"), "selftest"], env={"PATH": str(bindir)},
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, input="", timeout=60)
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("Python 3.8 or newer is needed", r.stdout)

    @unittest.skipUnless(shutil.which("sh") and os.name != "nt", "needs a POSIX sh")
    def test_linux_launcher_runs_selftest(self):
        r = subprocess.run(["sh", str(INSTALLER / "install-linux.sh"), "selftest"], env=ENV,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, input="n\n", timeout=600)
        self.assertIn(r.returncode, (0, 2), r.stdout)
        self.assertIn("Finished", r.stdout)

    @unittest.skipUnless(shutil.which("wine") and (WINEPREFIX / "system.reg").exists(),
                         "wine (with a prepared prefix in tmp/dist_work/wineprefix) not available")
    def test_bat_under_wine_without_python(self):
        """REAL run of the .bat by Wine's cmd.exe (a Windows-compatible interpreter, not Windows itself). The Wine
        prefix has no Python, so the launcher must stop with the plain message and exit code 2."""
        env = dict(ENV, WINEPREFIX=str(WINEPREFIX), WINEDEBUG="-all")
        r = subprocess.run(["wine", "cmd", "/c", "install-windows.bat"], cwd=str(INSTALLER), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, input="\r\n", timeout=300,
                           errors="replace")
        self.assertIn("Python 3.8 or newer is needed", r.stdout)
        self.assertEqual(r.returncode, 2, r.stdout)


class TestPythonPortability(unittest.TestCase):
    SOURCES = sorted(glob.glob(str(INSTALLER / "gx80inst" / "*.py")))

    def test_syntax_python38(self):
        for f in self.SOURCES:
            ast.parse(Path(f).read_text(encoding="utf-8"), f, feature_version=(3, 8))

    def test_no_39_plus_apis(self):
        bad = re.compile(r"\.removeprefix\(|\.removesuffix\(|functools\.cache\b|zoneinfo|\bmatch\s+\w+:|"
                         r"from typing import .*\bTypeAlias|\bstr\s*\|\s*None\s*=")
        for f in self.SOURCES:
            for n, line in enumerate(Path(f).read_text(encoding="utf-8").splitlines(), 1):
                self.assertIsNone(bad.search(line), f"{f}:{n}: {line}")
            text = Path(f).read_text(encoding="utf-8")
            if re.search(r"(->|:)\s*[\w\[\]]+\s*\|\s*None", text) or re.search(r"\blist\[|\bdict\[|\btuple\[", text):
                self.assertIn("from __future__ import annotations", text, f + " uses new-style annotations")

    def test_byte_compile_every_interpreter(self):
        cands = [] if os.name == "nt" else glob.glob("/usr/bin/python3*") + glob.glob("/usr/local/bin/python3*")
        interps = sorted({os.path.realpath(p) for p in cands if re.search(r"python3(\.\d+)?$", p)}
                         | {os.path.realpath(sys.executable)})
        self.assertTrue(interps)
        out = WORK / "pycompile"
        for py in interps:
            r = subprocess.run([py, "-c", "import py_compile,sys\nfor f in sys.argv[1:]: py_compile.compile(f, cfile="
                                f"{str(out)!r}+'/x.pyc', doraise=True)", *self.SOURCES,
                                str(INSTALLER / "tests" / "helpers.py")],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, input="")
            self.assertEqual(r.returncode, 0, f"{py}: {r.stdout}")
        print(f"\n    byte-compiled with: {', '.join(interps)}", end=" ")

    @unittest.skipUnless(hasattr(sys, "stdlib_module_names"), "needs Python 3.10+ to list the standard library")
    def test_dependency_audit_stdlib_only(self):
        std = set(sys.stdlib_module_names)
        allowed = {"gx80inst", "libusb_package",                 # optional wheel, launchers on Windows/macOS
                   "gx80_usb_probe", "gx80_ram_patch", "gx80_policy_probe", "gx80_sign", "nova_card"}  # project files
        for f in self.SOURCES:
            for node in ast.walk(ast.parse(Path(f).read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [node.module.split(".")[0]]
                for n in names:
                    self.assertTrue(n in std or n in allowed, f"{f}: imports {n}")

    def test_no_large_files_under_tmp(self):
        for f in self.SOURCES:
            text = Path(f).read_text(encoding="utf-8")
            for m in re.finditer(r"['\"]/tmp/[^'\"]*", text):
                self.assertIn("lumix-firmware-research", m.group(0), f"{f}: {m.group(0)} (only a read-only fallback)")

    def test_pinned_hashes_file(self):
        req = (INSTALLER / "requirements-launcher.txt").read_text()
        self.assertIn("libusb-package==1.0.26.4", req)
        self.assertGreaterEqual(req.count("--hash=sha256:"), 3)


if __name__ == "__main__":
    unittest.main()
