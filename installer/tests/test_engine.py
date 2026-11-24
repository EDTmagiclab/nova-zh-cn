"""The engine protocol the native app speaks (gx80inst/engine.py): run the real installation against the simulated camera
in a subprocess, answer every question like a user would, and check what comes out on stdout."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the installer dir on sys.path)

INSTALLER = Path(helpers.__file__).resolve().parent.parent


def run_engine(answers, extra_args=(), cancel_at=None, timeout=120):
    """Start `engine --demo`, answer prompts with `answers(msg) -> value`, return (messages, exit code, stderr)."""
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GX80_DATADIR=tmp, GX80_STATEDIR=str(Path(tmp) / "state"),
                   GX80_WORKDIR=str(Path(tmp) / "work"), PYTHONDONTWRITEBYTECODE="1")
        cmd = [sys.executable, "-W", "ignore", "-m", "gx80inst", "--log-dir", str(Path(tmp) / "logs"),
               "engine", "--demo", *extra_args]
        p = subprocess.Popen(cmd, cwd=str(INSTALLER), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        msgs, bad = [], []
        try:
            for line in p.stdout:
                try:
                    m = json.loads(line)
                except ValueError:
                    bad.append(line)
                    continue
                msgs.append(m)
                if m["t"] == "prompt":
                    if cancel_at is not None and sum(1 for x in msgs if x["t"] == "prompt") >= cancel_at:
                        p.stdin.write(json.dumps({"t": "cancel"}) + "\n")
                    else:
                        p.stdin.write(json.dumps({"t": "reply", "id": m["id"], "value": answers(m)}) + "\n")
                    p.stdin.flush()
                if m["t"] == "done":
                    break
            p.stdin.close()
            p.wait(timeout=timeout)
        finally:
            if p.poll() is None:
                p.kill()
        err = p.stderr.read()
        return msgs, bad, p.returncode, err


def user(m):
    kind = m["kind"]
    return {"screen": "primary", "continue": True, "yesno": True, "wait": "", "update": "", "word": m.get("word", ""),
            "file": "", "text": "1", "choice": 0, "select": 0}[kind]


class TestEngineProtocol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.msgs, cls.bad, cls.code, cls.err = run_engine(user)

    def test_stdout_is_only_protocol(self):
        self.assertEqual(self.bad, [], "non-JSON lines on stdout would corrupt the protocol")
        self.assertEqual(self.msgs[0]["t"], "hello")
        self.assertEqual(self.msgs[0]["protocol"], 1)

    def test_full_installation_in_demo(self):
        done = self.msgs[-1]
        self.assertEqual(done["t"], "done")
        self.assertEqual(done["code"], 0, done)
        self.assertEqual(self.code, 0)
        self.assertTrue(done["next"], "the final screen needs next steps")

    def test_stages_advance_in_order(self):
        phases = [m for m in self.msgs if m["t"] == "phases"]
        names = phases[0]["names"]
        self.assertEqual(names, ["Connect", "Back up", "Update 1", "Update 2", "Finish"])
        idx = [m["index"] for m in phases]
        self.assertEqual(idx[0], 0)
        self.assertEqual(sorted(set(idx)), list(range(len(names))), "every stage is reached")
        self.assertEqual(idx, sorted(idx), "stages never go backwards")

    def test_screens_are_structured(self):
        screens = [m for m in self.msgs if m["t"] == "prompt" and m["kind"] == "screen"]
        self.assertGreaterEqual(len(screens), 10)
        for m in screens:
            self.assertTrue(m["headline"], m)
            self.assertIn(m["style"], ("normal", "warn", "danger"))
            self.assertTrue(m["button"])
        keys = [m["key"] for m in screens]
        for needed in ("risk", "connect", "card-in", "prepare-1", "playback-1", "confirm-1", "update-1", "final"):
            self.assertIn(needed, keys)

    def test_update_confirmation_needs_a_tick(self):
        confirm = next(m for m in self.msgs if m["t"] == "prompt" and m.get("key") == "confirm-1")
        self.assertTrue(confirm["checkbox"], "the irreversible step must ask for an explicit confirmation")
        self.assertEqual(confirm["style"], "danger")
        update = next(m for m in self.msgs if m["t"] == "prompt" and m.get("key") == "update-1")
        self.assertTrue(update["lock"], "the window must not be closable while the camera rewrites its firmware")

    def test_the_card_is_always_chosen_from_a_list(self):
        picks = [m for m in self.msgs if m["t"] == "prompt" and m["kind"] == "select"]
        self.assertTrue(picks, "the user must pick the SD card from a drop-down list")
        for m in picks:
            self.assertEqual(m["key"], "card-pick")
            self.assertGreaterEqual(len(m["options"]), 2, "the demo shows a second disk that must not be taken by mistake")
            self.assertEqual(m["button"], "Use this card")
            self.assertTrue(m["secondary"])

    def test_camera_facts_are_reported(self):
        facts = [m for m in self.msgs if m["t"] == "facts"]
        self.assertTrue(facts)
        self.assertEqual(dict(map(tuple, facts[0]["items"]))["Firmware"], "1.2")


class TestEngineEncoding(unittest.TestCase):
    """The protocol must not depend on the console's code page (Windows: cp1252 would garble the ellipsis and
    accented file names)."""

    def test_output_is_utf8_even_with_a_legacy_console_encoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, GX80_DATADIR=tmp, GX80_STATEDIR=str(Path(tmp) / "s"), GX80_WORKDIR=str(Path(tmp) / "w"),
                       PYTHONIOENCODING="cp1252", PYTHONUTF8="0", PYTHONDONTWRITEBYTECODE="1")
            cmd = [sys.executable, "-W", "ignore", "-X", "utf8=0", "-m", "gx80inst", "--log-dir", str(Path(tmp) / "l"),
                   "engine", "--demo"]
            p = subprocess.Popen(cmd, cwd=str(INSTALLER), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE)
            raw = []
            for line in p.stdout:
                raw.append(line)
                m = json.loads(line.decode("utf-8"))               # must be valid UTF-8, not cp1252
                if m["t"] == "prompt":
                    answer = "primary" if m["kind"] == "screen" else (0 if m["kind"] == "select" else "")
                    p.stdin.write((json.dumps({"t": "reply", "id": m["id"], "value": answer}) + "\n").encode("utf-8"))
                    p.stdin.flush()
                if m["t"] == "working":
                    break
            p.kill()
            text = b"".join(raw).decode("utf-8")
            self.assertIn("\u2026", text, "the ellipsis must arrive as UTF-8")
            self.assertNotIn(b"\r\n", b"".join(raw), "plain newlines")


class TestEngineUninstall(unittest.TestCase):
    """Remove NOVA through the engine protocol (demo camera starting as installed)."""

    def test_uninstall_runs_to_stock(self):
        msgs, bad, code, _ = run_engine(user, extra_args=("--mode", "uninstall", "--simulate", "installed"))
        self.assertEqual(bad, [])
        done = msgs[-1]
        self.assertEqual(done["code"], 0, done)
        self.assertIn("back to Panasonic firmware", done["result"])
        keys = [m.get("key") for m in msgs if m["t"] == "prompt" and m["kind"] == "screen"]
        for needed in ("uninstall-risk", "uninstall-confirm", "uninstall-after"):
            self.assertIn(needed, keys)
        names = [m for m in msgs if m["t"] == "phases"][0]["names"]
        self.assertEqual(names, ["Connect", "Prepare card", "Remove", "Finish"])

    def test_uninstall_on_a_stock_camera_changes_nothing(self):
        msgs, bad, code, _ = run_engine(user, extra_args=("--mode", "uninstall", "--simulate", "stock"))
        self.assertEqual(msgs[-1]["code"], 0)
        self.assertIn("already has Panasonic", msgs[-1]["result"])
        self.assertNotIn("uninstall-confirm", [m.get("key") for m in msgs if m["t"] == "prompt"])

    def test_the_first_screen_offers_install_or_remove(self):
        # no --mode: the engine asks; answer 'secondary' (Remove) and reach the uninstall path
        def choose_remove(m):
            if m.get("key") == "mode":
                return "secondary"
            return user(m)
        msgs, bad, code, _ = run_engine(choose_remove, extra_args=("--simulate", "installed"))
        self.assertEqual(msgs[-1]["code"], 0)
        self.assertIn("back to Panasonic", msgs[-1]["result"])
        mode = next(m for m in msgs if m["t"] == "prompt" and m.get("key") == "mode")
        self.assertEqual(mode["button"], "Install NOVA")
        self.assertIn("Remove NOVA", mode["secondary"])


class TestEngineStops(unittest.TestCase):
    def test_declining_the_risk_screen_stops_cleanly(self):
        msgs, bad, code, _ = run_engine(lambda m: "secondary" if m.get("key") == "risk" else user(m))
        self.assertEqual(bad, [])
        done = msgs[-1]
        self.assertEqual(done["t"], "done")
        self.assertEqual(done["code"], 5)                        # EXIT_ABORTED
        self.assertEqual(code, 5)
        self.assertFalse([m for m in msgs if m["t"] == "step"], "nothing may start after declining")

    def test_cancel_stops_at_the_next_question(self):
        msgs, bad, code, _ = run_engine(user, cancel_at=3)
        self.assertEqual(bad, [])
        self.assertEqual(msgs[-1]["t"], "done")
        self.assertEqual(msgs[-1]["code"], 5)

    def test_declining_the_update_confirmation_writes_nothing(self):
        msgs, bad, code, _ = run_engine(lambda m: "secondary" if str(m.get("key", "")).startswith("confirm") else user(m))
        done = msgs[-1]
        self.assertEqual(done["code"], 5)
        self.assertIn("Nothing was written", done["result"])
        self.assertFalse([m for m in msgs if m["t"] == "prompt" and str(m.get("key", "")).startswith("update-")],
                         "the update screen must not appear after declining")


if __name__ == "__main__":
    unittest.main()
