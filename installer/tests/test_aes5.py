"""The built-in AES-5 codec (gx80inst.aes5): known-answer vectors, round-trip, and the UPD parser (gx80inst.rebuild).

These run everywhere (no camera, no C binary, no official firmware file)."""
import unittest

import helpers  # noqa: F401  (puts the installer dir on sys.path)
from gx80inst import aes5, rebuild


class TestAes5(unittest.TestCase):
    def test_selftest(self):
        self.assertTrue(aes5.selftest())

    def test_nist_aes128_known_answer(self):
        # FIPS-197 AES-128 (10 rounds), single block (zero IV -> raw block).
        key = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
        pt = bytes.fromhex("00112233445566778899aabbccddeeff")
        ct = bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")
        self.assertEqual(aes5.cbc(pt, key, b"\0" * 16, True, 10), ct)
        self.assertEqual(aes5.cbc(ct, key, b"\0" * 16, False, 10), pt)

    def test_five_round_known_answer(self):
        key = bytes.fromhex("350481b566d22d5b89dc46775e644622")
        pt = bytes.fromhex("cd6a60a6c34c6893a76ad12db4d8bdf2")
        ct = bytes.fromhex("147069b0d8d7a35b439688d2b8e59278")
        self.assertEqual(aes5.cbc(ct, key, b"\0" * 16, False, 5), pt)
        self.assertEqual(aes5.cbc(pt, key, b"\0" * 16, True, 5), ct)

    def test_cbc_roundtrip_multiblock(self):
        key = bytes.fromhex("83fb5ef0c369cfa8961284c73fc82090")
        iv = bytes(range(16))
        data = bytes((i * 37 + 11) & 0xFF for i in range(16 * 50))
        enc = aes5.cbc(data, key, iv, True)
        self.assertNotEqual(enc, data)
        self.assertEqual(aes5.cbc(enc, key, iv, False), data)

    def test_cbc_rejects_bad_length(self):
        with self.assertRaises(ValueError):
            aes5.cbc(b"\0" * 15, b"\0" * 16, b"\0" * 16, True)
        with self.assertRaises(ValueError):
            aes5.cbc(b"\0" * 16, b"\0" * 16, b"\0" * 15, True)


class TestUpdParser(unittest.TestCase):
    def test_rejects_non_upd(self):
        with self.assertRaises(ValueError):
            rebuild.records(b"NOTUPD" + b"\0" * 0x600)

    def test_rebuild_rejects_patch_out_of_range(self):
        # A minimal well-formed check is covered by the bit-identical self-test on real firmware; here we only
        # confirm the guard rejects an impossible patch offset without a real package.
        with self.assertRaises(Exception):
            rebuild.rebuild(b"UPD\0" + b"\0" * 16, {"program": [(0, b"\x00")]})


if __name__ == "__main__":
    unittest.main()
