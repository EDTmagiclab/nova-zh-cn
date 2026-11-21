"""SD card handling and everything platform-dependent, with the platform SIMULATED on this Linux PC:
card discovery on Windows (drive letters), macOS (/Volumes) and Linux (/media, /run/media), case-insensitive names,
spaces and non-ASCII characters in paths, Windows path strings, read-only and full cards, libusb lookup."""
import hashlib
import os
import shutil
import unittest
import zipfile
from pathlib import Path, PureWindowsPath
from unittest import mock

from helpers import P12, P13, REPO, T, fake_profile, fresh, isolate_state, paths, quiet_ui, tree
from gx80inst import EXIT_ABORTED, EXIT_START, EXIT_VERIFY, InstallerError, usbshim
from gx80inst import card as cardmod

isolate_state()


def make_card(base: Path, name="CARD", dcim="DCIM"):
    c = base / name
    (c / dcim / "100_PANA").mkdir(parents=True)
    (c / dcim / "100_PANA" / "P1000001.JPG").write_bytes(b"photo")
    return c


class CardBase(unittest.TestCase):
    def setUp(self):
        self.work = fresh("card")
        self.card = make_card(self.work)
        (self.card / "OLD.BIN").write_bytes(b"old")
        self.prof = fake_profile(self.work)
        p = mock.patch.object(cardmod, "verify_package", lambda t, prof, name: {"ok": True})
        p.start()
        self.addCleanup(p.stop)


class TestCardLayouts(CardBase):
    def test_flash_key_layout(self):
        cardmod.prepare(T, self.prof, self.card, "flash:key", quiet_ui(["y"]))
        self.assertEqual(hashlib.sha256((self.card / "GX80_V12.bin").read_bytes()).hexdigest(),
                         self.prof["packages"]["key"]["sha256"])
        self.assertFalse((self.card / "OLD.BIN").exists())
        self.assertEqual(len(list((self.card / "GX80HOLD").rglob("OLD.BIN"))), 1)
        self.assertTrue((self.card / "DCIM" / "100_PANA" / "P1000001.JPG").exists())
        cardmod.check_card(T, self.prof, self.card, "flash:key", quiet_ui())

    def test_v13_card_uses_v13_name(self):
        p13 = fake_profile(self.work, P13)
        cardmod.prepare(T, p13, self.card, "flash:loader6", quiet_ui(["y"]))
        self.assertTrue((self.card / "GX80_V13.bin").is_file())
        self.assertTrue((self.card / "GX80LDR.BIN").is_file())

    def test_flash_loader_layout_has_test_payload(self):
        cardmod.prepare(T, self.prof, self.card, "flash:loader6", quiet_ui(["y"]))
        self.assertEqual((self.card / "GX80LDR.BIN").read_bytes(), (REPO / "loader/payload_a.bin").read_bytes())

    def test_dry_run_changes_nothing(self):
        before = tree(self.card)
        cardmod.prepare(T, self.prof, self.card, "flash:loader6", quiet_ui([]), dry_run=True)
        self.assertEqual(tree(self.card), before)

    def test_user_says_no(self):
        before = tree(self.card)
        with self.assertRaises(InstallerError) as cm:
            cardmod.prepare(T, self.prof, self.card, "flash:key", quiet_ui(["n"]))
        self.assertEqual(cm.exception.code, EXIT_ABORTED)
        self.assertEqual(tree(self.card), before)

    def test_corrupted_copy_detected(self):
        cardmod.prepare(T, self.prof, self.card, "flash:key", quiet_ui(["y"]))
        with open(self.card / "GX80_V12.bin", "r+b") as f:
            f.write(b"X")
        with self.assertRaises(InstallerError) as cm:
            cardmod.check_card(T, self.prof, self.card, "flash:key", quiet_ui())
        self.assertEqual(cm.exception.code, EXIT_VERIFY)

    def test_final_cleanup_keeps_user_files(self):
        cardmod.prepare(T, self.prof, self.card, "flash:loader6", quiet_ui(["y"]))
        (self.card / "NOVA.CFG").write_bytes(b"cfg")
        cardmod.prepare(T, self.prof, self.card, "final", quiet_ui(["y"]))
        self.assertFalse((self.card / "GX80_V12.bin").exists())
        self.assertFalse((self.card / "GX80LDR.BIN").exists())
        self.assertTrue((self.card / "NOVA.CFG").exists())

    def test_final_leaves_a_real_nova_payload_alone(self):
        (self.card / "GX80LDR.BIN").write_bytes(b"GXLD-not-the-test-payload")
        cardmod.prepare(T, self.prof, self.card, "final", quiet_ui(["y"]))
        self.assertTrue((self.card / "GX80LDR.BIN").exists())

    @unittest.skipUnless((paths.DIST_DIR / "out" / "NOVA-0.9.0-dev.zip").is_file(), "no NOVA release zip")
    def test_final_with_nova_release(self):
        z = paths.DIST_DIR / "out" / "NOVA-0.9.0-dev.zip"
        cardmod.prepare(T, self.prof, self.card, "final", quiet_ui(["y"]), nova_zip=z)
        for n in zipfile.ZipFile(z).namelist():
            if "/" not in n and n.upper().endswith(".BIN"):
                self.assertTrue((self.card / n).exists(), n)

    def test_restore_layout(self):
        cardmod.prepare(T, self.prof, self.card, "restore", quiet_ui(["y"]))
        self.assertEqual(hashlib.sha256((self.card / "GX80_V12.bin").read_bytes()).hexdigest(),
                         self.prof["packages"]["identical"]["sha256"])


class TestCardProblems(CardBase):
    def test_not_formatted_in_camera(self):
        plain = self.work / "plain"
        plain.mkdir()
        with self.assertRaises(InstallerError) as cm:
            cardmod.prepare(T, self.prof, plain, "flash:key", quiet_ui(["y"]))
        self.assertEqual(cm.exception.code, EXIT_START)
        self.assertIn("format it there", str(cm.exception))

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0,
                     "POSIX permissions only (root ignores them; Windows has no chmod 555)")
    def test_read_only_card(self):
        self.card.chmod(0o555)
        self.addCleanup(self.card.chmod, 0o755)
        with self.assertRaises(InstallerError) as cm:
            cardmod.prepare(T, self.prof, self.card, "flash:key", quiet_ui(["y"]))
        self.assertIn("LOCK", str(cm.exception))

    def test_card_full(self):
        full = shutil._ntuple_diskusage(total=64 << 20, used=63 << 20, free=1 << 20)
        with mock.patch.object(cardmod.shutil, "disk_usage", lambda p: full):
            with self.assertRaises(InstallerError) as cm:
                cardmod.prepare(T, self.prof, self.card, "flash:key", quiet_ui(["y"]))
        self.assertIn("enough free space", str(cm.exception))
        self.assertIn("1 GB", str(cm.exception))

    def test_card_path_missing(self):
        self.assertIn("not found", cardmod.check_ready(self.work / "gone", 10)[0])

    def test_lower_case_names_on_fat(self):
        """FAT/exFAT are case-insensitive: an existing lower-case dcim and gx80_v12.bin are recognised."""
        c = make_card(self.work, "LOWER", dcim="dcim")
        (c / "gx80_v12.bin").write_bytes(b"older copy")
        self.assertTrue(cardmod.has_dcim(c))
        cardmod.prepare(T, self.prof, c, "flash:key", quiet_ui(["y"]))
        names = [p.name for p in c.iterdir() if p.is_file()]
        self.assertEqual(len([n for n in names if n.upper() == "GX80_V12.BIN"]), 1)

    def test_spaces_and_non_ascii_paths(self):
        for name in ("My Card", "Kärtchen ñ 写真", "SD (E)"):
            c = make_card(self.work, name)
            cardmod.prepare(T, self.prof, c, "flash:key", quiet_ui(["y"]))
            self.assertTrue((c / "GX80_V12.bin").is_file(), name)


class TestCardDiscovery(unittest.TestCase):
    def setUp(self):
        self.work = fresh("discover")

    def test_windows_drive_letters(self):
        present = {"D:\\", "E:\\", "Z:\\"}
        roots = cardmod.candidate_roots("Windows", exists=lambda p: p in present)
        self.assertEqual([str(r) for r in roots], ["D:\\", "E:\\", "Z:\\"])
        self.assertTrue(all(isinstance(r, PureWindowsPath) for r in roots))

    def test_macos_volumes(self):
        listing = {"/Volumes": ["Macintosh HD", "LUMIX", "NO NAME"]}
        roots = cardmod.candidate_roots("Darwin", exists=lambda p: True, listdir=lambda b: listing.get(b, []))
        self.assertEqual(roots, [Path("/Volumes/LUMIX"), Path("/Volumes/NO NAME")])

    def test_linux_media_and_run_media(self):
        listing = {"/media/anna": ["LUMIX"], "/run/media/anna": ["3031-6633"], "/media": ["anna"], "/mnt": []}
        roots = cardmod.candidate_roots("Linux", user="anna", exists=lambda p: True,
                                        listdir=lambda b: listing.get(b, []))
        self.assertIn(Path("/media/anna/LUMIX"), roots)
        self.assertIn(Path("/run/media/anna/3031-6633"), roots)

    def test_find_cards_filters_by_dcim(self):
        a = make_card(self.work, "CAM")
        b = self.work / "USBSTICK"
        b.mkdir()
        self.assertEqual(cardmod.find_cards(roots=[a, b]), [a])


class TestLibusbLookup(unittest.TestCase):
    def test_bundled_library_used_when_system_has_none(self):
        fake = fresh("libusb") / "libusb-1.0.dll"
        fake.write_bytes(b"x")
        with mock.patch.dict(os.environ, {"GX80_LIBUSB": str(fake)}):
            self.assertEqual(usbshim.bundled_library(), str(fake))

    def test_missing_libusb_reported_in_plain_words(self):
        from gx80inst import cli
        ui = quiet_ui()
        with mock.patch.object(cli.usbshim, "libusb_available", lambda: None):
            code = cli.selftest(T, ui)
        self.assertEqual(code, EXIT_START)
        self.assertIn("USB library (libusb) is missing", ui.out.getvalue())

    def test_real_camera_refuses_without_libusb(self):
        from gx80inst import camera
        with mock.patch.object(camera.usbshim, "libusb_available", lambda: None):
            with self.assertRaises(InstallerError) as cm:
                camera.RealCamera(T, quiet_ui()).open()
        self.assertIn("libusb", str(cm.exception))

    def test_usb_hints_cover_platform_errors(self):
        from gx80inst.camera import usb_hint
        self.assertIn("udev", usb_hint("libusb -3 (access denied)"))
        self.assertIn("Zadig", usb_hint("libusb -12"))
        self.assertIn("service-mode", usb_hint("expected exactly one 04da:2370 device, found 0"))


if __name__ == "__main__":
    unittest.main()


class TestNovaReleaseVersion(unittest.TestCase):
    def make_zip(self, manifest):
        import json
        z = fresh("novazip") / "NOVA-x.zip"
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("NOVA-MANIFEST.json", json.dumps(manifest))
        return z

    def test_untagged_release_is_v12_only(self):
        z = self.make_zip({"version": "0.9.0"})
        cardmod.nova_release_matches(P12, z)
        with self.assertRaises(InstallerError) as cm:
            cardmod.nova_release_matches(P13, z)
        self.assertIn("firmware 1.3", str(cm.exception))

    def test_tagged_v13_release(self):
        z = self.make_zip({"version": "1.0.0", "firmware": "1.3"})
        cardmod.nova_release_matches(P13, z)
        with self.assertRaises(InstallerError):
            cardmod.nova_release_matches(P12, z)
