"""Pure-Python port of the project's offline codec (panasonic_aes5.c), so package rebuild/self-test needs no C
compiler and runs on Windows and macOS as well as Linux. No camera I/O, no networking.

It computes the same result as the reference C file: standard AES-128 primitives (same S-box and key schedule) run
for FIVE rounds, CBC chaining. Here it uses 32-bit T-tables (the usual fast AES formulation) instead of the C code's
byte loops; the output is byte-for-byte identical, which the installer confirms by rebuilding the known-good
candidate packages and checking they match their published SHA-256 (package.rebuild_selftest), and tests/test_aes5.py
checks the two known-answer vectors.
"""
from __future__ import annotations

import struct


def _mul(a: int, b: int) -> int:
    r = 0
    for _ in range(8):
        if b & 1:
            r ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1B
        b >>= 1
    return r


def _rotate(v: int, c: int) -> int:
    return ((v << c) | (v >> (8 - c))) & 0xFF


def _init_sbox():
    box = [0] * 256
    inv = [0] * 256
    for value in range(256):
        rec = 1 if value else 0
        for _ in range(254):
            rec = _mul(rec, value)
        mapped = (rec ^ _rotate(rec, 1) ^ _rotate(rec, 2) ^ _rotate(rec, 3) ^ _rotate(rec, 4) ^ 0x63) & 0xFF
        box[value] = mapped
        inv[mapped] = value
    return box, inv


BOX, INVERSE = _init_sbox()


def _w(a, b, c, d):
    return (a << 24) | (b << 16) | (c << 8) | d


def _rotr(word, n):
    return ((word >> n) | (word << (32 - n))) & 0xFFFFFFFF


# Forward T-tables (SubBytes + ShiftRows + MixColumns) and inverse T-tables (equivalent inverse cipher).
TE0 = [_w(_mul(BOX[x], 2), BOX[x], BOX[x], _mul(BOX[x], 3)) for x in range(256)]
TE1 = [_rotr(TE0[x], 8) for x in range(256)]
TE2 = [_rotr(TE0[x], 16) for x in range(256)]
TE3 = [_rotr(TE0[x], 24) for x in range(256)]
TD0 = [_w(_mul(INVERSE[x], 14), _mul(INVERSE[x], 9), _mul(INVERSE[x], 13), _mul(INVERSE[x], 11)) for x in range(256)]
TD1 = [_rotr(TD0[x], 8) for x in range(256)]
TD2 = [_rotr(TD0[x], 16) for x in range(256)]
TD3 = [_rotr(TD0[x], 24) for x in range(256)]


def expand_key(key: bytes, rounds: int) -> list:
    assert len(key) == 16
    schedule = list(key) + [0] * (16 * (rounds + 1) - 16)
    constant = 1
    for position in range(16, 16 * (rounds + 1), 4):
        temp = schedule[position - 4:position]
        if position % 16 == 0:
            first = temp[0]
            temp = [BOX[temp[1]], BOX[temp[2]], BOX[temp[3]], BOX[first]]
            temp[0] ^= constant
            constant = _mul(constant, 2)
        for i in range(4):
            schedule[position + i] = schedule[position - 16 + i] ^ temp[i]
    return schedule


def _round_key_words(schedule: list, rounds: int) -> list:
    return [struct.unpack_from(">I", bytes(schedule[16 * r:16 * r + 16]), j * 4)[0]
            for r in range(rounds + 1) for j in range(4)]


def _inv_mix_word(word: int) -> int:
    b = [(word >> 24) & 0xFF, (word >> 16) & 0xFF, (word >> 8) & 0xFF, word & 0xFF]
    return _w(*[_mul(b[i], 14) ^ _mul(b[(i + 1) % 4], 11) ^ _mul(b[(i + 2) % 4], 13) ^ _mul(b[(i + 3) % 4], 9)
               for i in range(4)])


class _Codec:
    def __init__(self, key: bytes, rounds: int):
        self.rounds = rounds
        self.ek = _round_key_words(expand_key(key, rounds), rounds)
        ek = self.ek
        dk = list(ek[4 * rounds:4 * rounds + 4])
        for r in range(rounds - 1, 0, -1):
            dk += [_inv_mix_word(ek[4 * r + j]) for j in range(4)]
        dk += list(ek[0:4])
        self.dk = dk

    def enc_cbc(self, data: bytes, iv: bytes) -> bytes:
        ek, r = self.ek, self.rounds
        T0, T1, T2, T3, B = TE0, TE1, TE2, TE3, BOX
        n = len(data) // 16
        W = struct.unpack(">%dI" % (4 * n), data)
        out = [0] * (4 * n)
        p0, p1, p2, p3 = struct.unpack(">4I", iv)
        for i in range(0, 4 * n, 4):
            s0 = W[i] ^ p0 ^ ek[0]; s1 = W[i + 1] ^ p1 ^ ek[1]
            s2 = W[i + 2] ^ p2 ^ ek[2]; s3 = W[i + 3] ^ p3 ^ ek[3]
            k = 4
            for _ in range(r - 1):
                t0 = T0[s0 >> 24] ^ T1[(s1 >> 16) & 255] ^ T2[(s2 >> 8) & 255] ^ T3[s3 & 255] ^ ek[k]
                t1 = T0[s1 >> 24] ^ T1[(s2 >> 16) & 255] ^ T2[(s3 >> 8) & 255] ^ T3[s0 & 255] ^ ek[k + 1]
                t2 = T0[s2 >> 24] ^ T1[(s3 >> 16) & 255] ^ T2[(s0 >> 8) & 255] ^ T3[s1 & 255] ^ ek[k + 2]
                t3 = T0[s3 >> 24] ^ T1[(s0 >> 16) & 255] ^ T2[(s1 >> 8) & 255] ^ T3[s2 & 255] ^ ek[k + 3]
                s0, s1, s2, s3 = t0, t1, t2, t3
                k += 4
            p0 = ((B[s0 >> 24] << 24) | (B[(s1 >> 16) & 255] << 16) | (B[(s2 >> 8) & 255] << 8) | B[s3 & 255]) ^ ek[k]
            p1 = ((B[s1 >> 24] << 24) | (B[(s2 >> 16) & 255] << 16) | (B[(s3 >> 8) & 255] << 8) | B[s0 & 255]) ^ ek[k + 1]
            p2 = ((B[s2 >> 24] << 24) | (B[(s3 >> 16) & 255] << 16) | (B[(s0 >> 8) & 255] << 8) | B[s1 & 255]) ^ ek[k + 2]
            p3 = ((B[s3 >> 24] << 24) | (B[(s0 >> 16) & 255] << 16) | (B[(s1 >> 8) & 255] << 8) | B[s2 & 255]) ^ ek[k + 3]
            out[i] = p0; out[i + 1] = p1; out[i + 2] = p2; out[i + 3] = p3
        return struct.pack(">%dI" % (4 * n), *out)

    def dec_cbc(self, data: bytes, iv: bytes) -> bytes:
        dk, r = self.dk, self.rounds
        T0, T1, T2, T3, I = TD0, TD1, TD2, TD3, INVERSE
        n = len(data) // 16
        W = struct.unpack(">%dI" % (4 * n), data)
        out = [0] * (4 * n)
        c0p, c1p, c2p, c3p = struct.unpack(">4I", iv)
        for i in range(0, 4 * n, 4):
            c0 = W[i]; c1 = W[i + 1]; c2 = W[i + 2]; c3 = W[i + 3]
            s0 = c0 ^ dk[0]; s1 = c1 ^ dk[1]; s2 = c2 ^ dk[2]; s3 = c3 ^ dk[3]
            k = 4
            for _ in range(r - 1):
                t0 = T0[s0 >> 24] ^ T1[(s3 >> 16) & 255] ^ T2[(s2 >> 8) & 255] ^ T3[s1 & 255] ^ dk[k]
                t1 = T0[s1 >> 24] ^ T1[(s0 >> 16) & 255] ^ T2[(s3 >> 8) & 255] ^ T3[s2 & 255] ^ dk[k + 1]
                t2 = T0[s2 >> 24] ^ T1[(s1 >> 16) & 255] ^ T2[(s0 >> 8) & 255] ^ T3[s3 & 255] ^ dk[k + 2]
                t3 = T0[s3 >> 24] ^ T1[(s2 >> 16) & 255] ^ T2[(s1 >> 8) & 255] ^ T3[s0 & 255] ^ dk[k + 3]
                s0, s1, s2, s3 = t0, t1, t2, t3
                k += 4
            d0 = ((I[s0 >> 24] << 24) | (I[(s3 >> 16) & 255] << 16) | (I[(s2 >> 8) & 255] << 8) | I[s1 & 255]) ^ dk[k]
            d1 = ((I[s1 >> 24] << 24) | (I[(s0 >> 16) & 255] << 16) | (I[(s3 >> 8) & 255] << 8) | I[s2 & 255]) ^ dk[k + 1]
            d2 = ((I[s2 >> 24] << 24) | (I[(s1 >> 16) & 255] << 16) | (I[(s0 >> 8) & 255] << 8) | I[s3 & 255]) ^ dk[k + 2]
            d3 = ((I[s3 >> 24] << 24) | (I[(s2 >> 16) & 255] << 16) | (I[(s1 >> 8) & 255] << 8) | I[s0 & 255]) ^ dk[k + 3]
            out[i] = d0 ^ c0p; out[i + 1] = d1 ^ c1p; out[i + 2] = d2 ^ c2p; out[i + 3] = d3 ^ c3p
            c0p, c1p, c2p, c3p = c0, c1, c2, c3
        return struct.pack(">%dI" % (4 * n), *out)


def cbc(data: bytes, key: bytes, iv: bytes, encrypt: bool, rounds: int = 5) -> bytes:
    """CBC over the whole buffer. Matches the C tool's chaining exactly."""
    if len(data) % 16:
        raise ValueError("length must be a multiple of 16")
    if len(iv) != 16:
        raise ValueError("iv must be 16 bytes")
    codec = _Codec(key, rounds)
    return codec.enc_cbc(data, iv) if encrypt else codec.dec_cbc(data, iv)


def selftest() -> bool:
    """Same two known-answer vectors as the C tool: NIST AES-128 (10 rounds) and one physical five-round block."""
    # One block with a zero IV behaves as a raw block (CBC with IV 0), so these are plain known-answer tests.
    k10 = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
    ct10 = bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")
    pt10 = bytes.fromhex("00112233445566778899aabbccddeeff")
    if cbc(ct10, k10, b"\0" * 16, False, 10) != pt10:
        return False
    if cbc(pt10, k10, b"\0" * 16, True, 10) != ct10:
        return False
    k5 = bytes.fromhex("350481b566d22d5b89dc46775e644622")
    ct5 = bytes.fromhex("147069b0d8d7a35b439688d2b8e59278")
    pt5 = bytes.fromhex("cd6a60a6c34c6893a76ad12db4d8bdf2")
    if cbc(ct5, k5, b"\0" * 16, False, 5) != pt5:
        return False
    if cbc(pt5, k5, b"\0" * 16, True, 5) != ct5:
        return False
    return all(INVERSE[BOX[i]] == i for i in range(256))
