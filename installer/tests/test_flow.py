"""The guided installation against a SIMULATED camera: both firmware versions, dry-run, confirmations, every
'idiot-proof' situation (unplugged cable, closed window, second window, already installed, low battery, refused
camera, failed preparation, unexpected update result), resume, the RAM-key step, and the one-line result."""
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from helpers import (P12, P13, T, MemCamera, RecordingRunner, fresh, have, isolate_state, quiet_ui, tree, paths)
from gx80inst import (EXIT_ABORTED, EXIT_OK, EXIT_REFUSED, EXIT_START, EXIT_VERIFY, EXIT_WRITE, InstallerError)
from gx80inst import camera as cammod
from gx80inst.camera import FakeCamera
from gx80inst.flow import Flow
from gx80inst.state import Lock, Progress, state_dir
from gx80inst.targets import sha

isolate_state()


class FlowBase(unittest.TestCase):
    def setUp(self):
        isolate_state()
        p = mock.patch.object(Flow, "preflight", lambda self, prof, route: None)   # packages are tested elsewhere
        p.start()
        self.addCleanup(p.stop)

    def real_flow(self, cam, answers, rc=0, **kw):
        """Not a dry run: fake camera, recording runner (nothing executed), card steps stubbed."""
        ui = quiet_ui(answers)
        runner = RecordingRunner(ui, dry_run=False, rc=rc)
        flow = Flow(T, ui, cam, runner, dry_run=False, skip_backup=True, **kw)
        flow.prepare_card = lambda prof, purpose: ui.say(f"(test: card {purpose})")
        return flow, ui, runner

    @staticmethod
    def happy(cam, order=None, extra=None):
        order = [] if order is None else order

        def answers(prompt):
            if extra:
                r = extra(prompt)
                if r is not None:
                    return r
            if "continue" in prompt or "ask whether to update" in prompt or "Try again" in prompt:
                return "y"
            if "Type UPDATE" in prompt:
                order.append("UPDATE")
                return "UPDATE"
            if "progress bar" in prompt:
                cam.simulate_flash("keyed" if order.count("UPDATE") == 1 and cam.f.blocks["key"] ==
                                   cam.prof["blocks"]["key"]["official"] else "installed")
                return ""
            return ""
        return answers


class TestDryRun(FlowBase):
    def test_dry_run_both_versions_write_nothing(self):
        for scen in ("stock", "stock,fw=v1.3", "stock,area=0x001,model=DMC-GX85,retail"):
            cam = FakeCamera(T, scen)
            ui = quiet_ui([])                                    # dry-run must not ask anything
            runner = RecordingRunner(ui, dry_run=True)
            work = fresh("dry")
            card = work / "CARD"
            (card / "DCIM").mkdir(parents=True)
            (card / "OLD.BIN").write_bytes(b"x")
            before = tree(card)
            with mock.patch.object(Flow, "preflight", lambda *a: None), \
                    mock.patch("gx80inst.card.verify_package", lambda *a: {}):
                code = Flow(T, ui, cam, runner, dry_run=True, card=str(card)).install()
            self.assertEqual(code, EXIT_OK, (scen, ui.out.getvalue()[-1500:]))
            self.assertEqual(cam.writes, [])
            self.assertEqual(tree(card), before, "dry-run changed the card")
            self.assertEqual(ui.out.getvalue().count("would ask you to type UPDATE"), 2, scen)
            self.assertFalse((state_dir() / "progress.json").exists(), "dry-run saved progress")

    def test_dry_run_v13_uses_builtin_ram_key_and_v13_card_name(self):
        ui = quiet_ui([])
        runner = RecordingRunner(ui, dry_run=True)
        Flow(T, ui, FakeCamera(T, "stock,fw=v1.3"), runner, dry_run=True).install()
        out = ui.out.getvalue()
        self.assertIn("built-in", out)
        self.assertIn("GX80_V13.bin", out)
        self.assertNotIn("pubkey", [c[0] for c in runner.history])

    def test_dry_run_from_keyed_does_only_the_loader_update(self):
        ui = quiet_ui([])
        self.assertEqual(Flow(T, ui, FakeCamera(T, "keyed"), RecordingRunner(ui, True), dry_run=True).install(),
                         EXIT_OK)
        self.assertEqual(ui.out.getvalue().count("would ask you to type UPDATE"), 1)

    def test_remaining_routes(self):
        for prof in (P12, P13):
            r = prof["routes"]
            self.assertEqual(Flow.remaining(prof, r["tested"]["packages"], "stock"), ["key", "loader6"])
            self.assertEqual(Flow.remaining(prof, r["tested"]["packages"], "keyed"), ["loader6"])
            self.assertEqual(Flow.remaining(prof, r["tested"]["packages"], "installed"), [])


class TestRealFlowSimulated(FlowBase):
    def test_full_install_v12_and_v13(self):
        for scen in ("stock", "stock,fw=v1.3"):
            isolate_state()
            cam = FakeCamera(T, scen)
            keys = []
            order = []
            flow, ui, runner = self.real_flow(cam, self.happy(cam, order),
                                              ram_key_fn=lambda prof: (keys.append(prof["id"]), 0)[1])
            self.assertEqual(flow.install(), EXIT_OK, ui.out.getvalue()[-2500:])
            self.assertEqual(order, ["UPDATE", "UPDATE"])
            self.assertEqual(keys, [cam.prof["id"]])          # RAM key exactly once, only after the confirmation
            self.assertTrue(flow.result_line.startswith("DONE"))
            self.assertTrue(Progress().last()["done"])

    def test_already_installed_is_never_flashed_again(self):
        cam = FakeCamera(T, "installed")
        flow, ui, runner = self.real_flow(cam, lambda p: "y", ram_key_fn=lambda prof: self.fail("RAM key"))
        self.assertEqual(flow.install(), EXIT_OK)
        self.assertNotIn("UPDATE", ui.out.getvalue().split("already installed")[1])
        self.assertIn("already installed", ui.out.getvalue())
        self.assertTrue(flow.result_line.startswith("DONE"))

    def test_wrong_confirmation_word_writes_nothing(self):
        cam = FakeCamera(T, "stock")
        called = []
        flow, ui, _ = self.real_flow(cam, self.happy(cam, extra=lambda p: "update" if "Type UPDATE" in p else None),
                                     ram_key_fn=lambda prof: called.append(1) or 0)
        with self.assertRaises(InstallerError) as cm:
            flow.install()
        self.assertEqual(cm.exception.code, EXIT_ABORTED)
        self.assertEqual(called, [])

    def test_low_battery_stops_before_any_write(self):
        cam = FakeCamera(T, "lowbatt")
        called = []
        flow, ui, _ = self.real_flow(cam, self.happy(cam), ram_key_fn=lambda prof: called.append(1) or 0)
        with self.assertRaises(InstallerError) as cm:
            flow.install()
        self.assertEqual(cm.exception.code, EXIT_REFUSED)
        self.assertIn("Charge it completely", ui.out.getvalue())
        self.assertEqual(called, [])

    def test_refused_camera_says_why_and_changes_nothing(self):
        for scen, word in (("version=0x0110", "official firmware 1.3"), ("badmodel", "DMC-GX9"),
                           ("stock,area=0x10d", "region code")):
            cam = FakeCamera(T, scen)
            flow, ui, _ = self.real_flow(cam, self.happy(cam), ram_key_fn=lambda prof: self.fail("write"))
            self.assertEqual(flow.install(), EXIT_REFUSED, scen)
            self.assertIn(word, ui.out.getvalue())
            self.assertTrue(flow.result_line.startswith("NOT DONE"))

    def test_unplugged_cable_mid_way_retries(self):
        cam = FakeCamera(T, "stock")
        state = {"n": 0}

        def extra(prompt):
            if "progress bar" in prompt and state["n"] == 0:
                state["n"] = 1
                cam.unplugged = 2          # the next two connection attempts fail (cable out)
            return None
        flow, ui, _ = self.real_flow(cam, self.happy(cam, extra=extra), ram_key_fn=lambda prof: 0)
        self.assertEqual(flow.install(), EXIT_OK, ui.out.getvalue()[-2000:])
        self.assertIn("cable unplugged", ui.out.getvalue())
        self.assertIn("PLAYBACK, AF/AE LOCK and the RIGHT arrow", ui.out.getvalue())   # service-mode hint

    def test_camera_never_found_gives_up_cleanly(self):
        cam = FakeCamera(T, "stock")
        cam.unplugged = 99
        flow, ui, _ = self.real_flow(cam, lambda p: "y" if "continue" in p or "Try again" in p else "")
        with self.assertRaises(InstallerError) as cm:
            flow.install()
        self.assertEqual(cm.exception.code, EXIT_START)

    def test_failed_ram_key_stops_before_the_update(self):
        cam = FakeCamera(T, "stock")
        flow, ui, _ = self.real_flow(cam, self.happy(cam), ram_key_fn=lambda prof: 3)
        with self.assertRaises(InstallerError) as cm:
            flow.install()
        self.assertEqual(cm.exception.code, EXIT_VERIFY)
        self.assertNotIn("choose Yes on the camera", ui.out.getvalue())

    def test_unexpected_update_result_stops(self):
        cam = FakeCamera(T, "keyed")
        flow, ui, _ = self.real_flow(cam, self.happy(cam, extra=lambda p: "error message, bar stopped"
                                                     if "progress bar" in p else None))
        with self.assertRaises(InstallerError) as cm:
            flow.install()
        self.assertEqual(cm.exception.code, EXIT_VERIFY)

    def test_camera_not_offering_update_stops_safely(self):
        cam = FakeCamera(T, "stock")
        flow, ui, _ = self.real_flow(cam, self.happy(cam, extra=lambda p: "n" if "ask whether to update" in p else None),
                                     ram_key_fn=lambda prof: self.fail("write"))
        with self.assertRaises(InstallerError):
            flow.install()

    def test_closed_window_then_resume(self):
        """Window closed (Ctrl+C) after the first update; the next run says where it stopped and continues."""
        cam = FakeCamera(T, "stock")
        order = []

        def extra(prompt):
            if "Do not press PLAYBACK" in prompt or ("When the camera is on" in prompt and order == ["UPDATE"]
                                                      and cam.f.blocks["key"] != cam.prof["blocks"]["key"]["official"]):
                raise KeyboardInterrupt
            return None
        flow, ui, _ = self.real_flow(cam, self.happy(cam, order, extra=extra), ram_key_fn=lambda prof: 0)
        with self.assertRaises(KeyboardInterrupt):
            flow.install()
        last = Progress().last()
        self.assertFalse(last["done"])
        flow2, ui2, _ = self.real_flow(cam, self.happy(cam), ram_key_fn=lambda prof: self.fail("second RAM key"))
        self.assertEqual(flow2.install(), EXIT_OK, ui2.out.getvalue()[-2000:])
        self.assertIn("Last time the installer stopped at", ui2.out.getvalue())

    def test_region_step_reported_never_automated(self):
        cam = FakeCamera(T, "stock,area=0x109,retail")
        flow, ui, _ = self.real_flow(cam, self.happy(cam), ram_key_fn=lambda prof: 0)
        self.assertEqual(flow.install(), EXIT_OK, ui.out.getvalue()[-1500:])
        self.assertIn("REGION-UNLOCK.md", ui.out.getvalue())
        self.assertIn("REGION-UNLOCK.md", flow.result_line)
        self.assertIn("not been tested", ui.out.getvalue())          # EB is not tested yet
        cam2 = FakeCamera(T, "stock")
        flow2, ui2, _ = self.real_flow(cam2, self.happy(cam2), ram_key_fn=lambda prof: 0)
        flow2.install()
        self.assertNotIn("REGION-UNLOCK", flow2.result_line)

    def test_verify_reports_restriction(self):
        for scen, word in (("installed", "no regional video restrictions"),
                           ("installed,area=0x109,retail", "still has its regional")):
            flow, ui, _ = self.real_flow(FakeCamera(T, scen), [])
            self.assertEqual(flow.verify(), EXIT_OK)
            self.assertIn(word, flow.result_line)
        flow, ui, _ = self.real_flow(FakeCamera(T, "keyed"), [])
        self.assertEqual(flow.verify(), EXIT_VERIFY)


class TestLock(unittest.TestCase):
    def test_second_window_blocked(self):
        isolate_state()
        with Lock():
            with self.assertRaises(InstallerError) as cm:
                Lock().acquire()
            self.assertIn("already running", str(cm.exception))
        Lock().acquire()

    def test_stale_lock_from_closed_window_taken_over(self):
        isolate_state()
        l = Lock()
        l.path.parent.mkdir(parents=True, exist_ok=True)
        import socket
        l.path.write_text(json.dumps({"pid": 999999999, "host": socket.gethostname()}))
        l.acquire()
        self.assertTrue(l.held)
        l.release()


class TestRamKeyBuiltin(unittest.TestCase):
    """The v1.3 RAM key step (same guards as gx80_pubkey_patch.py) against a stand-in transport."""

    def run_with_block(self, block_kind):
        prof = P13
        blk = prof["blocks"]["key"]
        base, key_addr = int(blk["addr"], 16), int(prof["ram_key"]["key_addr"], 16)
        if not have("decrypted_v13/program.plaintext.bin"):
            self.skipTest("decrypted v1.3 missing")
        img = bytearray((paths.repo_root() / "decrypted_v13/program.plaintext.bin").read_bytes()
                        [base - 0x20000:base - 0x20000 + 1024])
        if block_kind == "custom":
            img[key_addr - base:key_addr - base + 64] = bytes.fromhex(T.public_key_le)
        if block_kind == "other":
            img[0] ^= 1
        writes = []

        class Cam:
            usb = object()
            def open(self): pass
            def close(self): pass
            def read(self, addr, n):
                return bytes(img[addr - base:addr - base + n])

        def write_word(usb, addr, value):
            writes.append(addr)
            o = addr - 0x80000000 - base
            img[o:o + 2] = value.to_bytes(2, "little")
        import types
        fake = types.SimpleNamespace(write_word=write_word)
        with mock.patch.dict("sys.modules", {"gx80_policy_probe": fake}):
            rc = cammod.ram_key_apply_builtin(Cam(), T, prof, quiet_ui())
        return rc, writes, img

    def test_official_block_patched_and_verified(self):
        rc, writes, img = self.run_with_block("official")
        self.assertEqual(rc, 0)
        self.assertEqual(len(writes), 32)
        self.assertEqual(sha(bytes(img)), P13["blocks"]["key"]["custom"])

    def test_already_custom_writes_nothing(self):
        rc, writes, _ = self.run_with_block("custom")
        self.assertEqual((rc, writes), (0, []))

    def test_unexpected_block_writes_nothing(self):
        rc, writes, _ = self.run_with_block("other")
        self.assertEqual((rc, writes), (3, []))


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(have("decrypted_v12/program.plaintext.bin", "decrypted_v13/program.plaintext.bin",
                          "dumps/gx80_mem_22m.bin", "dumps/live_data_1d00000.bin"), "images/dumps missing")
class TestEndToEndReplay(FlowBase):
    """SIMULATION: the whole guided installation where every camera read is answered from the recorded memory of
    the owner's camera (v1.2) or its synthetic v1.3 equivalent, through the real collect_facts() address logic.
    The 'flash' is simulated by swapping in the memory image of the installed firmware."""

    class ReplayCam:
        def __init__(self, fw):
            self.fw = fw
            self.mem = MemCamera(fw)
            self.prof = T.profile_by_id(fw)
            self.f = None
            self.flashes = 0

        def facts(self):
            from gx80inst.camera import collect_facts
            return collect_facts(self.mem, T)

        def simulate_flash(self, state):
            self.flashes += 1
            if state == "installed":
                self.mem = MemCamera(self.fw, installed=True)
            else:                                # keyed: official program + project key only
                m = MemCamera(self.fw)
                prog = bytearray(m.prog)
                off = int(self.prof["packages"]["key"]["recipe"][0]["offset"], 16)
                prog[off:off + 64] = bytes.fromhex(T.public_key_le)
                m.prog = bytes(prog)
                self.mem = m

    def test_replayed_install_both_versions(self):
        for fw in ("v1.2", "v1.3"):
            isolate_state()
            cam = self.ReplayCam(fw)
            order = []

            def answers(prompt):
                if "continue" in prompt or "ask whether to update" in prompt:
                    return "y"
                if "Type UPDATE" in prompt:
                    order.append(1)
                    return "UPDATE"
                if "progress bar" in prompt:
                    cam.simulate_flash("keyed" if len(order) == 1 else "installed")
                return ""
            flow, ui, _ = self.real_flow(cam, answers, ram_key_fn=lambda prof: 0)
            self.assertEqual(flow.install(), EXIT_OK, (fw, ui.out.getvalue()[-2500:]))
            self.assertEqual(cam.flashes, 2)
            self.assertIn("region: EG", ui.out.getvalue())
            self.assertTrue(flow.result_line.startswith("DONE"))


class TestMissingPackage(FlowBase):
    def test_missing_package_on_a_computer_that_cannot_build(self):
        from gx80inst import flow as flowmod, package as pkg
        cam = FakeCamera(T, "stock,fw=v1.3")
        flow, ui, _ = self.real_flow(cam, [])
        with mock.patch.object(pkg, "rebuild_prerequisites", lambda: ["a Linux computer"]):
            with self.assertRaises(InstallerError) as cm:
                flow.build_missing(P13, "key")
        self.assertIn("download the complete installer", str(cm.exception))
