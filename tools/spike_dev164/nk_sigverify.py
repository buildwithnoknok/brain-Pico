# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# nk_sigverify.py - DEV-164 SPIKE (not production code): Ed25519 signature
# VERIFY only (RFC 8032), pure Python, written for CircuitPython (big ints,
# hashlib.new("sha256") only). Nothing here is secret: it holds no keys.
#
# What it does:
#   verify(pub32, sig64, msg) -> True/False   plain Ed25519 over msg
#   verify_file(pub32, sig64, kind, data)      noknok envelope (see below)
#
# noknok envelope (proposal, ADR draft DEV-164):
#   msg = b"noknok-sig-v1\0" + kind + b"\0" + sha256(file bytes)
#   kind = b"product" | b"release" | b"keys"
#   - the file is hashed natively (hashlib, C), so a 16 KB manifest costs
#     almost nothing; only ~60 bytes go through the slow pure-Python SHA-512.
#   - "kind" stops a valid release-record signature being replayed onto a
#     product manifest (domain separation).
#
# Speed notes: verification needs SHA-512, which CircuitPython's hashlib
# does not offer (to check per port), so a small pure-Python SHA-512 is
# included and used only if hashlib.new("sha512") fails. The point
# arithmetic uses extended coordinates and one joint double-and-add
# (Straus/Shamir) for [S]B - [k]A, then compares the encoding with R
# (so R is never decompressed). Not constant time: verification handles
# only public data, so that does not matter here.

import hashlib

P = 2 ** 255 - 19
L = 2 ** 252 + 27742317777372353535851937790883648493
D = 37095705934669439343138083508754565189542113879843219016388785533085940283555
D2 = (2 * D) % P
SQRT_M1 = 19681161376707505956807079304988542015446066515923890162744021073123829784752
BX = 15112221349535400772501151409588531511454012693041857206046113283949847762202
BY = 46316835694926478169428394003475163141307993866256225615783033603165251855960
B = (BX, BY, 1, BX * BY % P)

# ---------------------------------------------------------------- SHA-512
_K512 = None


def _k512():
    global _K512
    if _K512 is None:
        # first 64 bits of the fractional parts of the cube roots of the
        # first 80 primes (FIPS 180-4), stored as one hex string to keep
        # the .mpy small
        h = (
            "428a2f98d728ae227137449123ef65cdb5c0fbcfec4d3b2fe9b5dba58189dbbc"
            "3956c25bf348b53859f111f1b605d019923f82a4af194f9bab1c5ed5da6d8118"
            "d807aa98a303024212835b0145706fbe243185be4ee4b28c550c7dc3d5ffb4e2"
            "72be5d74f27b896f80deb1fe3b1696b19bdc06a725c71235c19bf174cf692694"
            "e49b69c19ef14ad2efbe4786384f25e30fc19dc68b8cd5b5240ca1cc77ac9c65"
            "2de92c6f592b02754a7484aa6ea6e4835cb0a9dcbd41fbd476f988da831153b5"
            "983e5152ee66dfaba831c66d2db43210b00327c898fb213fbf597fc7beef0ee4"
            "c6e00bf33da88fc2d5a79147930aa72506ca6351e003826f142929670a0e6e70"
            "27b70a8546d22ffc2e1b21385c26c9264d2c6dfc5ac42aed53380d139d95b3df"
            "650a73548baf63de766a0abb3c77b2a881c2c92e47edaee692722c851482353b"
            "a2bfe8a14cf10364a81a664bbc423001c24b8b70d0f89791c76c51a30654be30"
            "d192e819d6ef5218d69906245565a910f40e35855771202a106aa07032bbd1b8"
            "19a4c116b8d2d0c81e376c085141ab532748774cdf8eeb9934b0bcb5e19b48a8"
            "391c0cb3c5c95a634ed8aa4ae3418acb5b9cca4f7763e373682e6ff3d6b2b8a3"
            "748f82ee5defb2fc78a5636f43172f6084c87814a1f0ab728cc702081a6439ec"
            "90befffa23631e28a4506cebde82bde9bef9a3f7b2c67915c67178f2e372532b"
            "ca273eceea26619cd186b8c721c0c207eada7dd6cde0eb1ef57d4f7fee6ed178"
            "06f067aa72176fba0a637dc5a2c898a6113f9804bef90dae1b710b35131c471b"
            "28db77f523047d8432caab7b40c724933c9ebe0a15c9bebc431d67c49c100d4c"
            "4cc5d4becb3e42b6597f299cfc657e2a5fcb6fab3ad6faec6c44198c4a475817"
        )
        _K512 = [int(h[i:i + 16], 16) for i in range(0, len(h), 16)]
    return _K512


_M64 = 0xFFFFFFFFFFFFFFFF


def _rotr(x, n):
    return ((x >> n) | (x << (64 - n))) & _M64


def _sha512_py(data):
    k = _k512()
    h = [0x6a09e667f3bcc908, 0xbb67ae8584caa73b, 0x3c6ef372fe94f82b,
         0xa54ff53a5f1d36f1, 0x510e527fade682d1, 0x9b05688c2b3e6c1f,
         0x1f83d9abfb41bd6b, 0x5be0cd19137e2179]
    ml = len(data)
    data = bytes(data) + b"\x80" + b"\x00" * ((111 - ml) % 128) + (ml * 8).to_bytes(16, "big")
    for off in range(0, len(data), 128):
        w = [int.from_bytes(data[off + 8 * i: off + 8 * i + 8], "big") for i in range(16)]
        for i in range(16, 80):
            a, b = w[i - 15], w[i - 2]
            s0 = _rotr(a, 1) ^ _rotr(a, 8) ^ (a >> 7)
            s1 = _rotr(b, 19) ^ _rotr(b, 61) ^ (b >> 6)
            w.append((w[i - 16] + s0 + w[i - 7] + s1) & _M64)
        a, b, c, d, e, f, g, hh = h
        for i in range(80):
            t1 = (hh + (_rotr(e, 14) ^ _rotr(e, 18) ^ _rotr(e, 41))
                  + ((e & f) ^ (~e & g)) + k[i] + w[i]) & _M64
            t2 = ((_rotr(a, 28) ^ _rotr(a, 34) ^ _rotr(a, 39))
                  + ((a & b) ^ (a & c) ^ (b & c))) & _M64
            hh, g, f, e, d, c, b, a = g, f, e, (d + t1) & _M64, c, b, a, (t1 + t2) & _M64
        h = [(x + y) & _M64 for x, y in zip(h, (a, b, c, d, e, f, g, hh))]
    return b"".join(x.to_bytes(8, "big") for x in h)


def sha512(data):
    try:
        x = hashlib.new("sha512")
        x.update(data)
        return x.digest()
    except Exception:
        return _sha512_py(data)


def sha256(data):
    x = hashlib.new("sha256")
    x.update(data)
    return x.digest()


# ---------------------------------------------------------- curve points
def _add(p, q):
    # extended twisted Edwards addition (a = -1), "add-2008-hwcd-3"
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = (y1 - x1) * (y2 - x2) % P
    b = (y1 + x1) * (y2 + x2) % P
    c = t1 * D2 % P * t2 % P
    d = 2 * z1 * z2 % P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def _dbl(p):
    # "dbl-2008-hwcd"
    x1, y1, z1, _ = p
    a = x1 * x1 % P
    b = y1 * y1 % P
    c = 2 * z1 * z1 % P
    h = a + b
    e = h - (x1 + y1) * (x1 + y1) % P
    g = a - b
    f = c + g
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def _neg(p):
    x, y, z, t = p
    return ((-x) % P, y, z, (-t) % P)


def _decompress(s):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    if y >= P:
        return None
    y2 = y * y % P
    u = (y2 - 1) % P
    v = (D * y2 + 1) % P
    # x = sqrt(u/v) = u v^3 (u v^7)^((p-5)/8)
    v3 = v * v % P * v % P
    x = u * v3 % P * pow(u * v3 % P * v3 % P * v % P, (P - 5) // 8, P) % P
    vx2 = v * x % P * x % P
    if vx2 == u:
        pass
    elif vx2 == (-u) % P:
        x = x * SQRT_M1 % P
    else:
        return None
    if x == 0 and sign:
        return None
    if (x & 1) != sign:
        x = P - x
    return (x, y, 1, x * y % P)


def _encode(p):
    x, y, z, _ = p
    zi = pow(z, P - 2, P)
    x = x * zi % P
    y = y * zi % P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _double_mul(s, bpt, k, apt):
    # [s]bpt + [k]apt with one shared doubling chain (Straus/Shamir)
    ab = _add(bpt, apt)
    r = (0, 1, 1, 0)
    n = max(s.bit_length(), k.bit_length())
    for i in range(n - 1, -1, -1):
        r = _dbl(r)
        bs = (s >> i) & 1
        bk = (k >> i) & 1
        if bs and bk:
            r = _add(r, ab)
        elif bs:
            r = _add(r, bpt)
        elif bk:
            r = _add(r, apt)
    return r


# ------------------------------------------------------------------ API
def verify(pub, sig, msg):
    """Plain Ed25519 (RFC 8032, cofactorless check). Returns True/False."""
    if len(pub) != 32 or len(sig) != 64:
        return False
    a = _decompress(pub)
    if a is None:
        return False
    rb = bytes(sig[:32])
    s = int.from_bytes(sig[32:], "little")
    if s >= L:
        return False          # malleability check (RFC 8032 5.1.7)
    k = int.from_bytes(sha512(rb + bytes(pub) + bytes(msg)), "little") % L
    r = _double_mul(s, B, k, _neg(a))
    return _encode(r) == rb


def envelope(kind, data_sha256):
    return b"noknok-sig-v1\x00" + kind + b"\x00" + data_sha256


def verify_file(pub, sig, kind, data):
    """noknok envelope: Ed25519 over (tag, kind, sha256(data))."""
    return verify(pub, sig, envelope(kind, sha256(data)))
