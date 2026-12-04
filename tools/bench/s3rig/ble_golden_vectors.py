#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# ble_golden_vectors.py - DEV-275: golden test vectors for the BLE setup session (wire v2).
#
# Produces a JSON file that any other implementation of the session (the noknok app in Dart) must
# reproduce byte for byte. Two independent Python implementations make the vectors and check each other:
#   - the BRAIN side = software/noknok_ble_session.Session (pure-Python SHA-256/HMAC + x25519.py),
#     with `aesio` provided by a small shim on top of the `cryptography` package (AES itself is standard;
#     the IV layout and everything around it is the brain's own code);
#   - the APP side = tools/bench/s3rig/s3_ble_setup.AppSession (Python `cryptography`).
# Keys and nonces are FIXED (not random) so the output is reproducible. They are test values only.
#
#   python ble_golden_vectors.py out.json
# Needs: Python 3.10+ with `cryptography`. Exit 0 = vectors written and both sides agree.
import hmac
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "software"))

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes   # noqa: E402
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey  # noqa: E402


class _AES:            # just enough of CircuitPython's aesio for noknok_ble_session
    def __init__(self, key, mode, iv):
        self._enc = Cipher(algorithms.AES(key), modes.CTR(iv)).encryptor()

    def encrypt_into(self, src, dst):
        dst[:] = self._enc.update(bytes(src))


sys.modules["aesio"] = types.SimpleNamespace(AES=_AES, MODE_CTR=6)

import noknok_ble_session as brain_mod   # noqa: E402
import s3_ble_setup                      # noqa: E402

# Fixed test inputs (NOT secrets: published test vectors, never used on a real device).
APP_PRIV = bytes(range(0x01, 0x21))
APP_NONCE = bytes.fromhex("a0a1a2a3a4a5a6a7a8a9aaabacadaeaf")
BRAIN_PRIV = bytes(range(0x40, 0x60))
BRAIN_NONCE = bytes.fromhex("b0b1b2b3b4b5b6b7b8b9babbbcbdbebf")
POP = b"4242"

# Plaintexts as the exact bytes on the wire (inside the frame). Lengths 31, 117, ... so single-block,
# exactly-on-a-boundary-ish and multi-block frames are all covered (a wrong IV layout fails >16 B).
APP_MSGS = [
    b'{"id":2,"op":"hello","args":{}}',
    b'{"id":3,"op":"provision","args":{"ssid":"agent24-open","password":"","join_id":"dev275-golden",'
    b'"script_url":"","force":false}}',
    b'{"id":4,"op":"hello","args":{"ack":"dev275-golden"}}',
]
BRAIN_MSGS = [
    b'{"id": 2, "ok": true, "carrier": "ble", "state": "setup", "device": "noknok-s3-288485653db0"}',
    b'{"id": 3, "ok": true, "accepted": true, "join_id": "dev275-golden", "mode": "ble"}',
    b'{"event": "join", "state": "joining", "join_id": "dev275-golden"}',
    b'{"event": "join", "state": "connected", "join_id": "dev275-golden", "ip": "192.168.1.50"}',
]


def main(out):
    # Brain: its private key and nonce come from os.urandom -> feed the fixed ones.
    feed = [BRAIN_PRIV, BRAIN_NONCE]
    brain_mod.os = types.SimpleNamespace(urandom=lambda n: feed.pop(0))

    app = s3_ble_setup.AppSession(POP)
    app.priv = X25519PrivateKey.from_private_bytes(APP_PRIV)
    app.pub = app.priv.public_key().public_bytes_raw()
    app.nonce = APP_NONCE

    brain = brain_mod.Session(POP)
    hs = brain.start(app.pub.hex(), app.nonce.hex())
    app.finish(hs["pub"], hs["nonce"])
    assert (app.k_enc, app.k_mac) == (brain.k_enc, brain.k_mac), "the two sides derive different keys"
    shared = app.priv.exchange(X25519PublicKey.from_public_bytes(bytes.fromhex(hs["pub"])))

    # app -> brain: AppSession.seal json-dumps a dict, so seal the exact bytes the same way it does.
    app_frames = []
    for pt in APP_MSGS:
        app.tx += 1
        ct = app._ctr(1, app.tx, pt)
        mac = hmac.new(app.k_mac, bytes([1]) + app.tx.to_bytes(8, "big") + ct, "sha256").digest()[:16]
        f = {"c": app.tx, "e": ct.hex(), "m": mac.hex()}
        assert brain.open(f) == pt, "brain cannot open the app frame"
        app_frames.append({"plaintext": pt.decode(), "frame": f})

    brain_frames = []
    for pt in BRAIN_MSGS:
        f = brain.seal(pt)
        assert json.dumps(app.open(f), separators=(",", ":")) == json.dumps(json.loads(pt), separators=(",", ":"))
        brain_frames.append({"plaintext": pt.decode(), "frame": f})

    # Negative cases (a correct implementation must refuse each one).
    t = dict(brain_frames[0]["frame"])
    t["e"] = ("0" if t["e"][0] != "0" else "1") + t["e"][1:]
    m = dict(brain_frames[1]["frame"])
    m["m"] = m["m"][:-1] + ("0" if m["m"][-1] != "0" else "1")
    # a frame sealed by a brain that holds a different setup code
    feed[:] = [BRAIN_PRIV, BRAIN_NONCE]
    other = brain_mod.Session(b"0000")
    other.start(app.pub.hex(), app.nonce.hex())
    wrong = other.seal(BRAIN_MSGS[0])
    negative = {
        "tampered_ciphertext": {"frame": t, "why": "one hex digit of e changed -> bad mac"},
        "tampered_mac": {"frame": m, "why": "last hex digit of m changed -> bad mac"},
        "replay": {"frame": brain_frames[0]["frame"], "why": "counter 1 again after 1..4 were accepted"},
        "wrong_setup_code": {"frame": wrong, "why": "brain used setup code 0000 -> keys differ -> bad mac"},
        "counter_zero": {"frame": dict(brain_frames[0]["frame"], c=0), "why": "counter must be 1 .. 2^64-1"},
        "counter_too_big": {"frame": dict(brain_frames[0]["frame"], c=2 ** 64 + 1),
                            "why": "2^64+1 must be refused, never truncated to 1"},
    }

    doc = {
        "about": "noknok BLE setup session, wire v2 (DEV-277). Generated by brain-Pico "
                 "tools/bench/s3rig/ble_golden_vectors.py from noknok_ble_session.Session (brain) and "
                 "s3_ble_setup.AppSession (app reference). Test values only.",
        "label": brain_mod.LABEL.decode(),
        "pop": POP.decode(),
        "app_priv": APP_PRIV.hex(), "app_pub": app.pub.hex(), "app_nonce": APP_NONCE.hex(),
        "brain_priv": BRAIN_PRIV.hex(), "brain_pub": hs["pub"], "brain_nonce": hs["nonce"],
        "shared": shared.hex(), "k_enc": brain.k_enc.hex(), "k_mac": brain.k_mac.hex(),
        "session_start_reply": {k: hs[k] for k in ("pub", "nonce", "pop")},
        "app_to_brain": app_frames,
        "brain_to_app": brain_frames,
        "negative_app_side": negative,
    }
    with open(out, "w", newline="\n") as fh:
        json.dump(doc, fh, indent=2)
        fh.write("\n")
    print("OK %s: %d app frames, %d brain frames, %d negative cases"
          % (out, len(app_frames), len(brain_frames), len(negative)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "ble_golden_v2.json"))
