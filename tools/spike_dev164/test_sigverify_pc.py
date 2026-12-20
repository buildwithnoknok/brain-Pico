# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-164 spike, PC side: correctness of nk_sigverify against the RFC 8032
# vectors and the 'cryptography' library, negative cases, and PC timing
# relative to the brain's own x25519.py (same big-int style of code, already
# runs on both brains), so a brain time can be estimated before a rig is free.
# Run:  python -I test_sigverify_pc.py <path-to-brain-Pico/software>
import sys, os, time, hashlib, random, tracemalloc
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
brain_sw = sys.argv[1] if len(sys.argv) > 1 else None
import nk_sigverify as nv
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

H = bytes.fromhex
fails = 0


def check(name, ok):
    global fails
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        fails += 1


# RFC 8032 section 7.1, tests 1-3 (public key, message, signature)
RFC = [
    ("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
    ("fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
]
for i, (pk, m, sg) in enumerate(RFC, 1):
    check("RFC 8032 test %d" % i, nv.verify(H(pk), H(sg), H(m)))
    bad = bytearray(H(sg)); bad[5] ^= 1
    check("RFC 8032 test %d, flipped R bit refused" % i, not nv.verify(H(pk), bytes(bad), H(m)))

# pure-Python SHA-512 against hashlib
sha_ok = True
for n in (0, 1, 55, 56, 111, 112, 127, 128, 129, 1000):
    d = os.urandom(n)
    if nv._sha512_py(d) != hashlib.sha512(d).digest():
        sha_ok = False
check("pure-Python SHA-512 matches hashlib (10 lengths)", sha_ok)

# random keys signed by 'cryptography', verified here (envelope format)
rnd_ok = True
for _ in range(50):
    sk = Ed25519PrivateKey.generate()
    pub = sk.public_key().public_bytes_raw()
    data = os.urandom(random.randint(0, 16384))
    msg = nv.envelope(b"product", hashlib.sha256(data).digest())
    sig = sk.sign(msg)
    if not nv.verify_file(pub, sig, b"product", data):
        rnd_ok = False
    # negatives: other kind, changed data, changed sig, other key
    if nv.verify_file(pub, sig, b"release", data):
        rnd_ok = False
    if data and nv.verify_file(pub, sig, b"product", data[:-1] + bytes([data[-1] ^ 1])):
        rnd_ok = False
    s2 = bytearray(sig); s2[40] ^= 0x10
    if nv.verify_file(pub, bytes(s2), b"product", data):
        rnd_ok = False
    other = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    if nv.verify_file(other, sig, b"product", data):
        rnd_ok = False
check("50 random keys/files: valid accepted; wrong kind, data, sig, key refused", rnd_ok)

# malleability: s + L must be refused
sk = Ed25519PrivateKey.generate(); pub = sk.public_key().public_bytes_raw()
sig = sk.sign(b"x")
s = int.from_bytes(sig[32:], "little") + nv.L
check("s >= L refused", not nv.verify(pub, sig[:32] + s.to_bytes(32, "little"), b"x"))
check("short sig refused", not nv.verify(pub, sig[:63], b"x"))
check("invalid public key refused", not nv.verify(b"\xff" * 32, sig, b"x"))

# ---------------------------------------------------------------- timing
def bench(fn, n):
    fn()
    t = time.perf_counter()
    for _ in range(n):
        fn()
    return (time.perf_counter() - t) / n * 1000


data = os.urandom(5200)                      # size of the biggest real manifest today
msg = nv.envelope(b"product", hashlib.sha256(data).digest())
sig = sk.sign(msg)
t_verify = bench(lambda: nv.verify_file(pub, sig, b"product", data), 30)
orig = nv.sha512
nv.sha512 = nv._sha512_py
t_verify_py = bench(lambda: nv.verify_file(pub, sig, b"product", data), 30)
t_sha_py = bench(lambda: nv._sha512_py(sig[:32] + pub + msg), 200)
nv.sha512 = orig
t_sha256_16k = bench(lambda: hashlib.sha256(os.urandom(0) + data * 3).digest(), 200)

print()
print("PC timings (CPython %s), ms per call:" % sys.version.split()[0])
print("  verify_file, 5.2 KB manifest, hashlib SHA-512 : %.2f" % t_verify)
print("  verify_file, pure-Python SHA-512 (brain case) : %.2f" % t_verify_py)
print("    of which pure-Python SHA-512 of %d bytes  : %.3f" % (len(sig[:32] + pub + msg), t_sha_py))
if brain_sw:
    sys.path.insert(0, brain_sw)
    import x25519
    priv = os.urandom(32)
    peer = x25519.public_key(os.urandom(32))
    t_x = bench(lambda: x25519.x25519(priv, peer), 30)
    print("  brain x25519.x25519 (BLE setup, runs on S3)   : %.2f" % t_x)
    print("  ratio verify(pure SHA-512) / x25519           : %.2f" % (t_verify_py / t_x))

tracemalloc.start()
nv.verify_file(pub, sig, b"product", data)
cur, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()
print("  CPython peak allocation during one verify     : %d bytes (CPython objects are bigger than CP's)" % peak)
print("  source size nk_sigverify.py                   : %d bytes" % os.path.getsize(nv.__file__))
print()
print("RESULT:", "ALL PASS" if not fails else "%d FAIL" % fails)
sys.exit(1 if fails else 0)
