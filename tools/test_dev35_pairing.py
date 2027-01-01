# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev35_pairing.py - DEV-35, tier S (host Python, no hardware).
#
# /rpc pairing and signed requests (ADR-018 R). Real noknok_main + noknok_rpc + noknok_pair +
# noknok with the hardware stubbed (harness copied from test_dev356_controls.py). Proves:
#   - HMAC-SHA256 matches Python's hmac module (RFC 4231 case 2 + random keys)
#   - an unpaired brain (set up before DEV-35) stays open, hello.auth.paired false
#   - pair only in setup mode; up to 4 phones, a fifth -> pair_full; same phone again -> new key
#   - paired, home WiFi: unsigned, wrong signature, other phone's key, unknown phone, replay,
#     old counter, stale boot, changed args / op are refused and change nothing
#   - a valid signed settings.set goes through; signed requests cause no Store write
#   - after a restart (new boot value) the same key works again from counter 1, no new pairing
#   - setup mode stays open (the setup code protects it); hello and pair stay open
#   - old form endpoints (/connect, /roles/*) refused on a paired brain, open in setup mode
#   - controls (factory_reset ...) are on for a paired brain without NOKNOK_APP_CONTROLS
#   - factory reset forgets every phone; the old key is refused afterwards
#   - the key appears in no hello / status / report reply and is in the log filter
#
# Run from the repo root:   python -I tools/test_dev35_pairing.py

import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostfs                   # DEV-441: never the PC's own /data or /wifi.json
hostfs.sandbox()
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)
sys.dont_write_bytecode = True
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


class Radio:
    ap_active = False
    connected = True
    ipv4_address = "192.168.1.50"


ENV = {}
real_getenv = os.getenv
os.getenv = lambda k, d=None: ENV.get(k, d) if k.startswith(("NOKNOK_", "CIRCUITPY_")) else real_getenv(k, d)
SRC = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
PASSWORD = 'Geheim"Wort\\77'
POP = "918273"
GOOD_URL = "https://raw.githubusercontent.com/buildwithnoknok/poc/main/scripts/p.py"
GOOD_MANIFEST = "https://raw.githubusercontent.com/buildwithnoknok/poc/main/manifests/p.json"
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-72s %s %s" % (name, "PASS" if cond else "FAIL", extra if not cond else ""))
    if not cond:
        fails += 1


class FakeStore:
    backend = "nvm"
    def __init__(self):
        self.d = {"wifi": {"ssid": "Home", "password": PASSWORD, "product_id": "lamp-v1"},
                  "active": {"m": {"aa": ["knob", "i2c"]}, "i2c": 1}, "roles": {"r": "aa"},
                  "settings": {"x": 1}, "device_settings": {"y": 2}}
        self.broken = False
    def get(self, k): return self.d.get(k)
    def set(self, k, v):
        if self.broken: return False
        self.d[k] = v
        return True
    def delete(self, k):
        if self.broken: return False
        self.d.pop(k, None)
        return True
    def append(self, k, line, n):
        self.d[k] = (self.d.get(k) or [])[-(n - 1):] + [line]


def brain(**env):
    """A fresh brain after start-up, with these settings.toml keys."""
    ENV.clear()
    ENV.update(env)
    for m in ("noknok", "noknok_rpc", "noknok_controls", "noknok_tp_rpc", "noknok_board", "noknok_pair"):
        sys.modules.pop(m, None)
    for name in ("busio", "board", "digitalio", "socketpool", "ssl", "adafruit_requests",
                 "adafruit_connection_manager", "mdns"):
        stub(name)
    stub("microcontroller", nvm=bytearray(4096), reset=lambda: None,
         cpu=types.SimpleNamespace(uid=bytes([0x1F, 0x87, 0x95, 0x1B])))
    stub("supervisor", reload=lambda: None, runtime=_Any())
    stub("wifi", radio=Radio())
    stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")
    ns = {"__name__": "code_under_test"}
    exec(compile(SRC, "noknok_main.py", "exec"), ns)
    nk, rpc = ns["nk"], ns["rpc"]
    b = types.SimpleNamespace(ns=ns, nk=nk, rpc=rpc, store=FakeStore(), did=[])
    nk.store = lambda: b.store
    nk.hard_reset = lambda *a: b.did.append("reset")
    nk.remove = lambda *f: b.did.append("files") or len(f)
    nk.flush_settings = lambda: b.did.append("flush")
    nk.time = ns["time"] = types.SimpleNamespace(
        sleep=lambda s: None, monotonic=lambda: 12.0, localtime=lambda: None)
    ns["load_wifi_credentials"] = lambda: b.store.d.get("wifi")
    ns["product_script_exists"] = lambda: True
    ns["register_ops"]()
    ctl = sys.modules.get("noknok_controls")
    if ctl:
        ctl.time = nk.time
    b.call = lambda op, **a: rpc.dispatcher().dispatch({"id": 1, "op": op, "args": a})
    b.pair = sys.modules.get("noknok_pair")

    def run_deferred():
        while rpc._deferred:
            rpc._deferred.pop(0)()
    b.after_reply = run_deferred
    return b



import gc, hashlib, hmac, random
gc.mem_free = lambda: 100000      # CircuitPython names, used by status / mem
gc.mem_alloc = lambda: 50000

print("HMAC")
b = brain()
P = b.pair
check("RFC 4231 case 2", P.hmac_sha256(b"Jefe", b"what do ya want for nothing?").hex() ==
      "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843")
rnd = random.Random(35)
ok = True
for n in (0, 1, 32, 63, 64, 65, 100):
    k = bytes(rnd.randrange(256) for _ in range(n))
    d = bytes(rnd.randrange(256) for _ in range(rnd.randrange(300)))
    ok &= P.hmac_sha256(k, d) == hmac.new(k, d, hashlib.sha256).digest()
check("random keys 0..100 bytes == Python hmac", ok)

def signed(b, op, args, phone, key, c, boot=None, argj=None):
    argj = json.dumps(args) if argj is None else argj
    boot = boot or b.pair.BOOT
    return b.rpc.dispatcher().dispatch({"id": 9, "op": op, "argj": argj, "auth": {
        "p": phone, "b": boot, "c": c, "m": b.pair.sign(bytes.fromhex(key), boot, c, op, argj)}})

def setup_mode(on):
    sys.modules["wifi"].radio.ap_active = on

print("unpaired brain (set up before DEV-35)")
b = brain()
h = b.call("hello")
check("hello.auth: paired false, boot 16 hex", h["auth"]["paired"] is False and len(h["auth"]["boot"]) == 16, h.get("auth"))
check("settings.set without signature reaches the handler (open as before)",
      b.call("settings.set", values={"x": 2}).get("scope") == "product")
check("controls stay off without NOKNOK_APP_CONTROLS", h["controls"] is False)
r = b.call("pair", phone="phone-aaaa", name="A")
check("pair outside setup mode refused", r["ok"] is False and r["error"] == "pair_setup_only", r)
check("... and nothing saved", "pair" not in b.store.d)
check("argj (signed form) is understood on an unpaired brain too",
      b.rpc.dispatcher().dispatch({"id": 2, "op": "settings.get", "argj": "{}"})["ok"])

print("pairing in setup mode")
setup_mode(True)
r = b.call("pair", phone="phone-aaaa", name="Pixel")
check("pair in setup mode: phone, 64-hex key, boot", r["ok"] and r["phone"] == "phone-aaaa"
      and len(r["key"]) == 64 and r["boot"] == b.pair.BOOT, r)
KA = r["key"]
r2 = b.call("pair", phone="phone-aaaa", name="Pixel")
check("same phone again: new key, still one phone", r2["ok"] and r2["key"] != KA
      and len(b.store.d["pair"]["p"]) == 1, r2)
OLD_KA, KA = KA, r2["key"]
keys = {"phone-aaaa": KA}
for i in "bcd":
    keys["phone-" + i * 4] = b.call("pair", phone="phone-" + i * 4)["key"]
r = b.call("pair", phone="phone-eeee")
check("fifth phone -> pair_full", r["ok"] is False and r["error"] == "pair_full", r)
check("bad phone id refused", b.call("pair", phone="X!")["error"] == "bad phone")
check("setup mode: unsigned requests still open", b.call("settings.get")["ok"])
setup_mode(False)

print("paired, home WiFi")
before = json.dumps(b.store.d, sort_keys=True)
h = b.call("hello")
check("hello open, auth.paired true", h["ok"] and h["auth"]["paired"] is True)
check("re-paired phone: its first key is dead", signed(b, "settings.get", {}, "phone-aaaa", OLD_KA, 1)["reason"] == "bad_signature")
for op in ("settings.get", "settings.set", "status", "report", "reboot", "provision", "roles.assign", "wifi.scan", "mem"):
    r = b.call(op)
    if not (r["ok"] is False and r["error"] == "unauthorized" and r["reason"] == "not_signed"):
        check("unsigned %s refused" % op, False, r)
        break
else:
    check("every unsigned op except hello/pair -> unauthorized not_signed", True)
check("pair on the home WiFi refused", b.call("pair", phone="phone-zzzz")["error"] == "pair_setup_only")
r = signed(b, "settings.set", {"values": {"x": 5}}, "phone-aaaa", KA, 1)
check("signed settings.set reaches the handler with its args (x checked against the schema)",
      r.get("scope") == "product" and r.get("rejected") == {"x": "unknown setting"}, r)
check("signed settings.get goes through", signed(b, "settings.get", {}, "phone-aaaa", KA, 2)["ok"])
r = signed(b, "settings.set", {"values": {"x": 5}}, "phone-aaaa", KA, 1)
check("replay (same counter) refused, reply says last", r["error"] == "unauthorized" and r["reason"] == "counter" and r["last"] == 2, r)
check("old counter refused", signed(b, "settings.get", {}, "phone-aaaa", KA, 2)["reason"] == "counter")
check("next counter works", signed(b, "settings.get", {}, "phone-aaaa", KA, 3)["ok"])
check("counters are per phone", signed(b, "settings.get", {}, "phone-bbbb", keys["phone-bbbb"], 1)["ok"])
check("another phone's key refused", signed(b, "settings.get", {}, "phone-cccc", keys["phone-bbbb"], 5)["reason"] == "bad_signature")
check("unknown phone refused", signed(b, "settings.get", {}, "phone-eeee", KA, 5)["reason"] == "unknown_phone")
r = signed(b, "settings.get", {}, "phone-aaaa", KA, 9, boot="0" * 16)
check("old boot value refused, reply carries the current one", r["reason"] == "boot" and r["boot"] == b.pair.BOOT, r)
m = b.pair.sign(bytes.fromhex(KA), b.pair.BOOT, 10, "settings.set", '{"values": {"x": 1}}')
r = b.rpc.dispatcher().dispatch({"id": 1, "op": "settings.set", "argj": '{"values": {"x": 999}}',
                                 "auth": {"p": "phone-aaaa", "b": b.pair.BOOT, "c": 10, "m": m}})
check("changed args refused", r["reason"] == "bad_signature", r)
r = b.rpc.dispatcher().dispatch({"id": 1, "op": "settings.reset", "argj": '{"values": {"x": 1}}',
                                 "auth": {"p": "phone-aaaa", "b": b.pair.BOOT, "c": 10, "m": m}})
check("same signature on another op refused", r["reason"] == "bad_signature", r)
r = b.rpc.dispatcher().dispatch({"id": 1, "op": "settings.set", "args": {"values": {"x": 7}},
                                 "auth": {"p": "phone-aaaa", "b": b.pair.BOOT, "c": 11, "m": m}})
check("auth without argj (args not covered) refused", r["reason"] == "not_signed", r)
check("garbage signature refused", b.rpc.dispatcher().dispatch({"id": 1, "op": "settings.get", "argj": "{}", "auth": {"p": "phone-aaaa", "b": b.pair.BOOT, "c": 99, "m": "zz" * 32}})["reason"] == "bad_signature")
check("bool / negative counter refused",
      signed(b, "settings.get", {}, "phone-aaaa", KA, True)["reason"] == "bad counter" and
      signed(b, "settings.get", {}, "phone-aaaa", KA, -4)["reason"] == "bad counter")
check("refusals did not move the counter", signed(b, "settings.get", {}, "phone-aaaa", KA, 13)["ok"])
after = {k: v for k, v in b.store.d.items() if k not in ("settings",)}
bef = {k: v for k, v in json.loads(before).items() if k not in ("settings",)}
check("no Store write from requests or refusals (pair record untouched)", after["pair"] == bef["pair"])

print("legacy form endpoints")
class Req:
    headers = {}
    path = "/connect"
Resp = []
b.ns["Response"] = lambda req, body, **kw: Resp.append((body, kw)) or (body, kw)
r = b.ns["_legacy_refused"](Req())
check("/connect refused with 401 on a paired brain", r is not None and Resp[-1][1].get("status")[0] == 401
      and json.loads(Resp[-1][0])["error"] == "unauthorized", Resp[-1:])
setup_mode(True)
check("... allowed in setup mode", b.ns["_legacy_refused"](Req()) is None)
setup_mode(False)
src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
check("both POST form routes call the guard", src.count("no = _legacy_refused(request)") == 2 and "/roles/detect\", POST" not in src)

print("secrets")
st = b.store
for i, op in enumerate(("hello", "status", "report", "mem")):
    r = signed(b, op, {}, "phone-dddd", keys["phone-dddd"], 100 + i)
    txt = json.dumps(r)
    if not r["ok"] or any(k in txt for k in keys.values()):
        check("no key in %s" % op, False, txt[:200])
        break
else:
    check("no key in hello / status / report / mem replies (all signed, all ok)", True)
check("keys are in the log filter", set(keys.values()) <= set(x for x in b.ns["_log_secrets"]() if x))

print("restart keeps pairing (new boot value, RAM counter gone)")
store = b.store
b = brain()
b.store = store
b.nk.store = lambda: store
b.pair.install(b.rpc.dispatcher(), store, b.ns["_in_setup"], print)
check("boot value changed", b.pair.BOOT != P.BOOT)
check("still paired after restart", b.call("hello")["auth"]["paired"] is True)
check("old request from before the restart refused", signed(b, "settings.get", {}, "phone-aaaa", KA, 50, boot=P.BOOT)["reason"] == "boot")
check("same key, counter 1, works again without pairing", signed(b, "settings.get", {}, "phone-aaaa", KA, 1)["ok"])

print("controls and factory reset on a paired brain")
b2 = brain()
b2.store.d["pair"] = store.d["pair"]
# re-run start-up with the paired Store visible from the first op registration
b2.rpc._dispatcher = None
b2.pair._phones = None
b2.ns["register_ops"]()
h = b2.call("hello")
check("paired brain: controls on without NOKNOK_APP_CONTROLS", h["controls"] is True, h["controls"])
check("unsigned factory_reset refused", b2.call("factory_reset")["error"] == "unauthorized")
r = signed(b2, "factory_reset", {}, "phone-aaaa", KA, 1)
check("signed factory_reset accepted", r["ok"] and r["resetting"], r)
b2.after_reply()
check("factory reset forgot every phone", "pair" not in b2.store.d, list(b2.store.d))
b2.pair._phones = None
check("after the reset: not paired, old key gives nothing (brain open, no phone)",
      b2.call("hello")["auth"]["paired"] is False and signed(b2, "pair", {"phone": "phone-aaaa"}, "phone-aaaa", KA, 2)["error"] == "pair_setup_only")
setup_mode(True)
r = b2.call("pair", phone="phone-aaaa")
setup_mode(False)
check("re-paired after reset: the old key is refused", signed(b2, "settings.get", {}, "phone-aaaa", KA, 3)["reason"] == "bad_signature"
      and signed(b2, "settings.get", {}, "phone-aaaa", r["key"], 4)["ok"])

print("bench client tools/rpc_call.py (AC 7: a script pairs a fresh brain, then settings.set)")
import tempfile
sys.path.insert(0, HERE)
import rpc_call
ENV.clear()
b3 = brain()
b3.store.d.pop("pair", None)
rpc_call._post = lambda host, msg, timeout=25: json.loads(json.dumps(
    b3.rpc.dispatcher().dispatch(json.loads(json.dumps(msg)))))
os.environ["NOKNOK_PAIR_DIR"] = tempfile.mkdtemp()
setup_mode(True)
r = rpc_call.call("192.168.4.1", "pair")
setup_mode(False)
check("rpc_call pair on the hotspot: ok, key saved, key not in the reply",
      r["ok"] and "saved to" in r["key"] and os.listdir(os.environ["NOKNOK_PAIR_DIR"]), r)
check("rpc_call signs: settings.set reaches the handler",
      rpc_call.call("h", "settings.set", {"values": {"x": 1}}).get("scope") == "product")
check("rpc_call second call (counter 1 again) recovers via last+1", rpc_call.call("h", "settings.get")["ok"])
b3.pair.BOOT = "1234567890abcdef"
check("rpc_call after a brain restart (new boot) still works", rpc_call.call("h", "status")["ok"])
saved = os.environ.pop("NOKNOK_PAIR_DIR")
os.environ["NOKNOK_PAIR_DIR"] = tempfile.mkdtemp()
check("a machine without the key is refused", rpc_call.call("h", "settings.get")["error"] == "unauthorized")

print("\n%s (%d failure%s)" % ("ALL PASS" if not fails else "FAIL", fails, "" if fails == 1 else "s"))
sys.exit(1 if fails else 0)
