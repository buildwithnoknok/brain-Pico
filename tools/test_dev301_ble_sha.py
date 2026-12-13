# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev301_ble_sha.py - DEV-301, tier S (host Python, no hardware).
#
# noknok_ble_session 1.1.0 uses hashlib for SHA-256 only on CircuitPython 11.0.0 FINAL or later (the
# PSA leak fix #11995); every older or pre-release build keeps the pure-Python SHA-256. Proves:
#   gate     - hashlib_safe() for the release strings we meet (10.3.1, 11.0.0-alpha/beta/rc, dev
#              builds with -N-gSHA, 11.0.0, 11.0.1, 12.0.0, garbage)
#   host     - on host Python (no os.uname on Windows / not a CircuitPython release) the pure code runs
#   same     - sha256() through the hashlib branch == sha256_py() == hashlib for lengths 0..300 and
#              multi-part input (one and several 64-byte blocks, padding edges 55/56/63/64)
#   hmac     - hmac_sha256() == Python's hmac (both branches), incl. a key longer than 64 bytes
#
# Run from the repo root:   python -I tools/test_dev301_ble_sha.py

import hashlib
import hmac
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))
import noknok_ble_session as s  # noqa: E402

fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-70s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    if not cond:
        fails += 1


check("module version is 1.1.0", s.__version__ == "1.1.0", s.__version__)

cases = {
    "10.3.1": False, "10.3.2": False, "11.0.0-alpha.3": False, "11.0.0-beta.0": False,
    "11.0.0-beta.0-170-g22f8155": False, "11.0.0-rc.1": False, "11.0.0": True,
    "11.0.0-12-g490c2d0": True, "11.0.1": True, "11.1.0-beta.1": False, "12.0.0": True,
    "": False, "x.y": False,
}
# the default reads os.uname().version (first word), not .release: a beta-derived build says release "11.0.0"
class _U:
    def __init__(self, version, release="11.0.0"):
        self.version, self.release = version, release
_real = getattr(s.os, "uname", None)
for ver, want in (("11.0.0-beta.0-64-g22f815517 on 2026-12-04", False), ("11.0.0 on 2026-12-13", True)):
    s.os.uname = (lambda v=ver: _U(v))
    check("default gate, version %r -> %s" % (ver[:30], want), s.hashlib_safe() is want, s.hashlib_safe())
if _real is None:
    del s.os.uname
else:
    s.os.uname = _real
for rel, want in cases.items():
    check("gate %-28r -> %s" % (rel, want), s.hashlib_safe(rel) is want, s.hashlib_safe(rel))

check("host Python runs the pure-Python SHA (no CircuitPython release)", s.SHA_IMPL == "python", s.SHA_IMPL)

msgs = [bytes((i * 7 + j) & 0xFF for j in range(n)) for i, n in enumerate(range(0, 301))]
for impl in ("python", "hashlib"):
    s._hashlib = hashlib if impl == "hashlib" else None
    bad = [len(m) for m in msgs if s.sha256(m) != hashlib.sha256(m).digest()]
    check("%s branch: sha256 == hashlib for lengths 0..300" % impl, not bad, bad[:5])
    parts = (b"noknok-ble-v2", b"a" * 55, b"b" * 9, b"", b"c" * 64)
    check("%s branch: multi-part == joined" % impl,
          s.sha256(*parts) == hashlib.sha256(b"".join(parts)).digest())
    for key in (b"k" * 32, b"K" * 100):
        msg = b"\x01" + (5).to_bytes(8, "big") + b"ciphertext" * 7
        check("%s branch: hmac_sha256 == hmac (key %d B)" % (impl, len(key)),
              s.hmac_sha256(key, msg) == hmac.new(key, msg, hashlib.sha256).digest())
s._hashlib = None
check("sha256_py is always the pure code", s.sha256_py(b"abc") == hashlib.sha256(b"abc").digest())

print("RESULT %s (%d failed)" % ("PASS" if fails == 0 else "FAIL", fails))
sys.exit(1 if fails else 0)
