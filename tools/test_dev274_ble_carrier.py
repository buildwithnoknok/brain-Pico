# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev274_ble_carrier.py - DEV-274, host Python, no hardware.
#
# The real noknok_ble.BleCarrier + noknok_ble_session.Session + x25519 run against a fake BLE
# radio / NUS service and an app side written here with CPython's hashlib / hmac:
#   - pure-Python SHA-256 / HMAC of the session == hashlib / hmac (many lengths)
#   - x25519 against the RFC 7748 test vector
#   - plaintext link: hello answered, every other op refused ("encryption required")
#   - right setup code: encrypted hello + provision dispatched, replies decrypt
#   - wrong code: "bad frame" + retry_s, link dropped, next session.start "locked"; the lockout
#     grows (2, 4, 8 s ...), capped at 60 s; a good frame clears the count
#   - replayed and tampered frames refused
#   - push(): only with an open encrypted session, decrypts on the app side, no "id"
#   - idle link dropped after IDLE_S; oversize request refused
# aesio is replaced by a keystream fake (no AES in the CPython stdlib): AES-CTR itself was
# proven against the real S3 brain by the exploration bench and the s3rig client.
#
# Run from the repo root:   python -I tools/test_dev274_ble_carrier.py

import hashlib
import hmac
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)) if not cond and detail else ""))
    if not cond:
        FAILS.append(name)


# ── fakes ─────────────────────────────────────────────────────────────────────
def _ctr_blocks(iv, n):
    """The 16-byte counter blocks AES-CTR uses for n bytes: the IV, +1, +2 ... (128-bit, as
    aesio and Python `cryptography` do). DEV-277: the fake must model this increment, or an
    IV layout whose frames share keystream blocks goes unnoticed (it did in v1)."""
    v = int.from_bytes(iv, "big")
    return [((v + i) % (1 << 128)).to_bytes(16, "big") for i in range((n + 15) // 16)]


class _FakeAES:
    """Keystream fake for aesio.AES(key, MODE_CTR, iv): block i = SHA-256(key | (iv + i))[:16]."""
    def __init__(self, key, mode, iv):
        self.key, self.iv = bytes(key), bytes(iv)

    def encrypt_into(self, src, dst):
        ks = b"".join(hashlib.sha256(self.key + blk).digest()[:16]
                      for blk in _ctr_blocks(self.iv, len(src)))
        for j, b in enumerate(src):
            dst[j] = b ^ ks[j]


aesio = types.ModuleType("aesio")
aesio.MODE_CTR = 6
aesio.AES = _FakeAES
sys.modules["aesio"] = aesio

CLOCK = [1000.0]


class _Conn:
    def __init__(self, radio):
        self.radio = radio

    def disconnect(self):
        self.radio.connected = False
        self.radio.drops += 1


class FakeRadio:
    def __init__(self):
        self.name = ""
        self.advertising = False
        self.connected = False
        self.drops = 0

    def start_advertising(self, *a):
        self.advertising = True

    def stop_advertising(self):
        self.advertising = False

    @property
    def connections(self):
        return [_Conn(self)] if self.connected else []


class FakeUart:
    def __init__(self):
        self.rx = b""
        self.tx = b""

    @property
    def in_waiting(self):
        return len(self.rx)

    def read(self, n):
        d, self.rx = self.rx[:n], self.rx[n:]
        return d

    def write(self, d):
        assert len(d) <= 20, "notification chunk > 20 bytes"
        self.tx += d


def _install_fakes():
    ab = types.ModuleType("adafruit_ble")
    ab.BLERadio = FakeRadio
    adv = types.ModuleType("adafruit_ble.advertising")
    adv.Advertisement = lambda *a, **k: types.SimpleNamespace(complete_name=None)
    std = types.ModuleType("adafruit_ble.advertising.standard")
    std.ProvideServicesAdvertisement = lambda *a, **k: object()
    nordic = types.ModuleType("adafruit_ble.services.nordic")
    nordic.UARTService = FakeUart
    for m in (ab, adv, std, nordic):
        sys.modules[m.__name__] = m
    sys.modules["adafruit_ble.services"] = types.ModuleType("adafruit_ble.services")


_install_fakes()
import noknok_ble                 # noqa: E402
import noknok_ble_session as S    # noqa: E402
import x25519                     # noqa: E402

noknok_ble.time.monotonic = lambda: CLOCK[0]
noknok_ble.time.sleep = lambda s: None


class Disp:
    def __init__(self):
        self.seen = []
        self.msgs = []

    def dispatch(self, msg):
        self.seen.append(msg.get("op"))
        self.msgs.append(msg)
        return {"id": msg.get("id"), "ok": True, "op": msg.get("op")}


# ── app side (independent: hashlib / hmac / x25519 module only for the key pair) ─
class App:
    def __init__(self, pop):
        self.pop = pop
        self.priv = os.urandom(32)
        self.pub = x25519.public_key(self.priv)
        self.nonce = os.urandom(16)
        self.tx = self.rx = 0

    def finish(self, r):
        bpub = bytes.fromhex(r["pub"])
        shared = x25519.x25519(self.priv, bpub)
        k = hashlib.sha256(S.LABEL + shared + self.pub + bpub + self.nonce +
                           bytes.fromhex(r["nonce"]) + self.pop).digest()
        self.k_enc = hashlib.sha256(k + b"enc").digest()
        self.k_mac = hashlib.sha256(k + b"mac").digest()

    def _ctr(self, d, c, data):
        out = bytearray(len(data))
        _FakeAES(self.k_enc, 6, S._iv(d, c)).encrypt_into(data, out)
        return bytes(out)

    def seal(self, obj, counter=None):
        self.tx = self.tx + 1 if counter is None else counter
        ct = self._ctr(1, self.tx, json.dumps(obj).encode())
        mac = hmac.new(self.k_mac, bytes([1]) + self.tx.to_bytes(8, "big") + ct, "sha256").digest()[:16]
        return {"c": self.tx, "e": ct.hex(), "m": mac.hex()}

    def open(self, f):
        c, ct = int(f["c"]), bytes.fromhex(f["e"])
        mac = hmac.new(self.k_mac, bytes([2]) + c.to_bytes(8, "big") + ct, "sha256").digest()[:16]
        assert hmac.compare_digest(mac, bytes.fromhex(f["m"])), "bad mac from brain"
        assert c > self.rx, "replay from brain"
        self.rx = c
        return json.loads(self._ctr(2, c, ct))


def new_carrier(pop=b"4242"):
    d = Disp()
    b = noknok_ble.BleCarrier(d, "noknok-setup-test", logfn=lambda *a: None, pop=pop)
    b.start()
    return b, d


def connect(b):
    b.radio.connected = True
    b.uart.tx = b""
    b.poll()


def send(b, obj):
    """App writes one line; returns the decoded reply lines."""
    b.uart.tx = b""
    b.uart.rx += json.dumps(obj).encode() + b"\n"
    b.poll()
    return [json.loads(l) for l in b.uart.tx.split(b"\n") if l.strip()]


def handshake(b, pop):
    a = App(pop)
    r = send(b, {"id": 1, "op": "session.start", "args": {"pub": a.pub.hex(), "nonce": a.nonce.hex()}})[0]
    if r.get("ok"):
        a.finish(r)
    return a, r


# ── tests ─────────────────────────────────────────────────────────────────────
ok = True
for n in list(range(0, 130)) + [200, 511, 1000]:
    m = os.urandom(n)
    if S.sha256(m) != hashlib.sha256(m).digest() or \
            S.hmac_sha256(b"k" * (n % 70), m) != hmac.new(b"k" * (n % 70), m, "sha256").digest():
        ok = False
check("pure-Python SHA-256 / HMAC == hashlib / hmac (133 lengths)", ok)

k = bytes.fromhex("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4")
u = bytes.fromhex("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c")
check("x25519 RFC 7748 vector", x25519.x25519(k, u).hex() ==
      "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552")

check("available() False without _bleio", noknok_ble.available() is False)


# DEV-277: no counter block (= keystream block) is ever used twice, across frames and directions
def _blocks_used(iv_fn, frames=50, size=noknok_ble.MAX_REQUEST + 64):
    seen, dup = set(), 0
    for d in (S.APP_TO_BRAIN, S.BRAIN_TO_APP):
        for c in range(1, frames + 1):
            for blk in _ctr_blocks(iv_fn(d, c), size):
                dup += blk in seen
                seen.add(blk)
    return dup


check("wire v2: no keystream block reused across frames / directions", _blocks_used(S._iv) == 0)
check("the check catches the v1 IV layout (frame counter in the low bytes)",
      _blocks_used(lambda d, c: bytes([d]) + bytes(7) + c.to_bytes(8, "big")) > 0)
check("wire v2 label", S.LABEL == b"noknok-ble-v2")

b, d = new_carrier()
check("advertising after start()", b.radio.advertising)
connect(b)
r = send(b, {"id": 1, "op": "hello"})
check("plaintext hello answered", r and r[0].get("ok") and r[0].get("op") == "hello", r)
refused = True
for op in ("provision", "factory_reset", "reboot", "wifi.scan", "settings.set", "roles.assign", "status"):
    r = send(b, {"id": 2, "op": op, "args": {}})
    refused &= bool(r) and r[0].get("error") == "encryption required"
check("plaintext provision/factory_reset/reboot/... refused", refused and d.seen == ["hello"], d.seen)
r = send(b, {"id": 2, "op": "hello", "args": {"ack": "j1"}})
check("plaintext hello dispatched WITHOUT args (no ack outside the session)",
      r and r[0].get("ok") and d.msgs[-1].get("args") == {}, d.msgs[-1])

for odd in ("text", [1], 5, None):
    r = send(b, {"id": 7, "op": "session.start", "args": odd})
    check("session.start with args %r: an answer (DEV-493)" % (odd,), r and r[0].get("id") == 7 and r[0].get("error") == "handshake", r)
a, r = handshake(b, b"4242")
check("session.start with the right code", r.get("ok") and r.get("pop") is True, r)
r = send(b, a.seal({"id": 3, "op": "hello", "args": {}}))
check("encrypted hello -> encrypted reply", r and "e" in r[0] and a.open(r[0]).get("ok"), r)
r = send(b, a.seal({"id": 4, "op": "provision", "args": {"ssid": "x", "password": ""}}))
check("encrypted provision dispatched", r and a.open(r[0]).get("op") == "provision" and d.seen[-1] == "provision")
r = send(b, a.seal({"id": 5, "op": "hello", "args": {"ack": "j1"}}))
check("encrypted hello keeps its args (ack)", r and a.open(r[0]).get("ok") and d.msgs[-1].get("args") == {"ack": "j1"},
      d.msgs[-1])

check("push() with an open session", b.push({"event": "join", "state": "joining"}))
ev = a.open(json.loads(b.uart.tx.split(b"\n")[-2]))
check("pushed event decrypts, carries event, no id", ev.get("event") == "join" and "id" not in ev, ev)

replay = a.seal({"id": 5, "op": "hello", "args": {}}, counter=1)
r = send(b, replay)
check("replayed frame refused + link dropped", r and r[0].get("error") == "bad frame" and not b.radio.connected, r)
check("push() refused without a link", b.push({"event": "x"}) is False)

# wrong code -> lockout
b, d = new_carrier()
connect(b)
a, r = handshake(b, b"0000")
r = send(b, a.seal({"id": 2, "op": "hello", "args": {}}))
check("wrong code: bad frame, retry_s 2, link dropped",
      r and r[0].get("error") == "bad frame" and r[0].get("retry_s") == 2 and not b.radio.connected, r)
check("wrong code: nothing dispatched", d.seen == [], d.seen)
connect(b)
r = send(b, {"id": 3, "op": "session.start", "args": {"pub": "00" * 32, "nonce": "00" * 16}})
check("session.start during lockout -> locked", r and r[0].get("error") == "locked" and r[0].get("retry_s"), r)
locks = []
for i in range(7):
    CLOCK[0] += 61
    connect(b)
    a, _ = handshake(b, b"9999")
    r = send(b, a.seal({"id": 9, "op": "hello", "args": {}}))
    locks.append(r[0].get("retry_s"))
check("lockout grows 4,8,16,32 then caps at 60", locks == [4, 8, 16, 32, 60, 60, 60], locks)
CLOCK[0] += 61
connect(b)
a, r = handshake(b, b"4242")
r = send(b, a.seal({"id": 10, "op": "hello", "args": {}}))
check("right code after lockout works, count cleared", r and a.open(r[0]).get("ok") and b._bad == 0)

tam = a.seal({"id": 11, "op": "hello", "args": {}})
tam["e"] = ("0" if tam["e"][0] != "0" else "1") + tam["e"][1:]
r = send(b, tam)
check("tampered frame refused", r and r[0].get("error") == "bad frame", r)

odd = True
for c in (-1, 0, 1 << 64, (1 << 64) + 1):
    CLOCK[0] += 61
    connect(b)
    a, _ = handshake(b, b"4242")
    f = a.seal({"id": 12, "op": "hello", "args": {}})     # counter 1
    f["c"] = c
    r = send(b, f)
    odd &= bool(r) and r[0].get("error") == "bad frame" and not b.radio.connected
check("counter -1 / 0 / 2^64 / 2^64+1 refused (bad frame, link dropped)", odd)
try:
    S.Session().open({"c": (1 << 64) + 1, "e": "00", "m": "00" * 16})
    bounded = False
except ValueError as e:
    bounded = str(e) == "bad counter"
check("open() bounds the counter itself (not via to_bytes)", bounded)

# idle drop, oversize
b, d = new_carrier()
connect(b)
CLOCK[0] += noknok_ble.IDLE_S + 1
b.poll()
check("idle link dropped after IDLE_S", not b.radio.connected and b.stats["idle_drops"] == 1)
connect(b)
b.uart.rx += b"x" * (noknok_ble.MAX_REQUEST + 10)
b.poll()
check("oversize request refused", b"request too large" in b.uart.tx)
b.radio.connected = False
b.radio.advertising = False
b.poll()
check("advertising resumes after a disconnect", b.radio.advertising)

print("RESULT %s (%d failed)" % ("PASS" if not FAILS else "FAIL", len(FAILS)))
sys.exit(1 if FAILS else 0)
