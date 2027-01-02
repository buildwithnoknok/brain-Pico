# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev356_controls.py - DEV-356, tier S (host Python, no hardware).
#
# The app controls (factory reset, product switch, module search, console log) exist only with
# settings.toml NOKNOK_APP_CONTROLS = 1. Real noknok_main + noknok_rpc + noknok_controls +
# noknok with the hardware stubbed. Proves:
#   - off (key missing, 0, junk): factory_reset / modules.search / log.get are unknown ops and not
#     in hello.ops, hello.controls false, noknok_controls not even imported, a product switch
#     changes nothing; first setup on the hotspot, reboot and settings still work
#   - on: each control answers first and acts after the reply; what is wiped and what stays
#   - modules.search: a failed Store write -> error, no restart
#   - log.get: every line once and in order over the pages, every reply within one TCP segment,
#     ring overflow, bad arguments, noknok.py's own lines are in it
#   - no password in any reply: whole, cut at the line limit, quoted by repr / JSON
#
# Run from the repo root:   python -I tools/test_dev356_controls.py

import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostfs                     # noqa: E402
hostfs.sandbox()                  # the brain's /data is a temporary folder, never the PC's own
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
    for m in ("noknok", "noknok_rpc", "noknok_controls", "noknok_tp_rpc", "noknok_board"):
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

    def run_deferred():
        while rpc._deferred:
            rpc._deferred.pop(0)()
    b.after_reply = run_deferred
    return b


NEW_OPS = ("factory_reset", "modules.search", "log.get")

for label, env in (("key missing", {}), ("= 0", {"NOKNOK_APP_CONTROLS": 0}),
                   ("= yes", {"NOKNOK_APP_CONTROLS": "yes"})):
    print("controls off (%s)" % label)
    b = brain(**env)
    before = json.dumps(b.store.d, sort_keys=True)
    h = b.call("hello")
    check("hello.controls false, ops not listed",
          h["ok"] and h["controls"] is False and not set(NEW_OPS) & set(h["ops"]), h)
    check("ops answer unknown op", all(b.call(op)["error"] == "unknown op: " + op for op in NEW_OPS))
    r = b.call("provision", script_url=GOOD_URL, manifest_url=GOOD_MANIFEST, product_id="other-v1")
    check("product switch refused: controls off",
          r["ok"] is False and r["accepted"] is False and r["error"] == "controls off", r)
    b.after_reply()
    check("nothing saved, wiped or restarted",
          json.dumps(b.store.d, sort_keys=True) == before and not b.did, (b.did, b.store.d))
    check("noknok_controls not imported", "noknok_controls" not in sys.modules)

b = brain()
sys.modules["wifi"].radio.ap_active = True
b.ns["_scan_cache"] = None
r = b.call("provision", ssid="Home", password=PASSWORD, script_url=GOOD_URL, manifest_url=GOOD_MANIFEST)
check("off: first setup on the hotspot still works", r["ok"] and r["mode"] == "setup", r)
sys.modules["wifi"].radio.ap_active = False
r = b.call("reboot")
b.after_reply()
check("off: reboot still works", r["ok"] and b.did == ["flush", "reset"], b.did)

print("controls on")
ON = {"NOKNOK_APP_CONTROLS": 1, "NOKNOK_BLE_POP": POP}
b = brain(**ON)
h = b.call("hello")
check("hello.controls true, ops listed", h["controls"] is True and set(NEW_OPS) <= set(h["ops"]), h["ops"])
r = b.call("modules.search")
check("modules.search replies before it restarts", r["ok"] and r["rebooting"] and not b.did, r)
b.after_reply()
check("... then the list is forgotten and the brain restarts",
      "active" not in b.store.d and b.did == ["flush", "reset"], b.did)
check("... WiFi, roles and settings stay", all(k in b.store.d for k in ("wifi", "roles", "settings", "device_settings")))
r = b.call("modules.search")
check("... again with no list saved: fine", r["ok"], r)

b = brain(**ON)
b.store.broken = True
r = b.call("modules.search")
b.after_reply()
check("modules.search, Store write fails -> cannot save, no restart",
      r["ok"] is False and r["error"] == "cannot save" and not b.did, (r, b.did))

b = brain(**ON)
r = b.call("factory_reset")
check("factory_reset replies before it wipes", r["ok"] and "wifi" in b.store.d and not b.did, r)
b.after_reply()
check("... then wipes everything and restarts",
      not {"wifi", "active", "roles", "settings", "device_settings"} & set(b.store.d)
      and b.did == ["files", "reset"], (b.did, list(b.store.d)))

b = brain(**ON)
r = b.call("provision", script_url=GOOD_URL, manifest_url=GOOD_MANIFEST, product_id="other-v1")
b.after_reply()
check("product switch accepted, request saved, restart",
      r["ok"] and r["mode"] == "switch" and b.store.d["switch"]["product_id"] == "other-v1"
      and b.did == ["flush", "reset"], (r, b.did))

print("log.get")
b = brain(**ON)
ring, log = b.ns["_log_ring"], b.ns["log"]


def read_all(b, since=0):
    got, sizes = [], []
    for _ in range(200):
        r = b.call("log.get", since=since)
        sizes.append(len(json.dumps(r).encode("utf-8")))
        got += [(r["from"] + i, t) for i, t in enumerate(r["lines"])]
        if r["next"] == r["total"]:
            return got, sizes, r
        assert r["next"] > since, "no progress"
        since = r["next"]
    raise AssertionError("never ends")


for i in range(200):
    log("line %03d \u2014 %s" % (i, "\u2014x" * (i % 70)))
got, sizes, last = read_all(b)
kept = b.ns["LOG_RING_LINES"]
check("ring overflow: the last %d lines, once each, in order" % kept,
      [n for n, _ in got] == list(range(last["total"] - kept, last["total"]))
      and [t for _, t in got] == ring, (len(got), last["oldest"], last["total"]))
check("every page fits one TCP segment (max %d B in %d pages)" % (max(sizes), len(sizes)), max(sizes) <= 1100)
r = b.call("log.get")
check("without since: the newest lines, up to the end",
      r["lines"] == ring[-len(r["lines"]):] and r["next"] == r["total"] and len(r["lines"]) > 1
      and r["from"] == r["total"] - len(r["lines"]), r)
check("reading adds no line", b.call("log.get")["total"] == r["total"])
r2 = b.call("log.get", since=r["total"] + 500)
check("since past the end -> empty, next = total", r2["ok"] and r2["lines"] == [] and r2["next"] == r["total"], r2)
check("bad since refused", all(b.call("log.get", since=v).get("error") == "bad since"
                               for v in (-1, "5", 1.5, True, [])))
n = r["total"]
b.nk._print("  all 4 expected module(s) restored")
b.nk._print("part one, ", end="")
b.nk._print("part two\n\nnext line")
tail = [t for _, t in read_all(b, n)[0]]
check("noknok.py's own lines are kept, part lines joined, empty ones dropped",
      tail == ["  all 4 expected module(s) restored", "part one, part two", "next line"], tail)
n = b.call("log.get")["total"]
log("once")
check("a log() line is kept once", b.call("log.get")["total"] == n + 1)
check("boot id: same within a boot, new after a restart",
      b.call("log.get")["boot"] == r["boot"] and brain(**ON).call("log.get")["boot"] != r["boot"])

print("no secrets")
b = brain(**ON)
log = b.ns["log"]
b.ns["pending"]["password"] = "typed-just-now"
log("password is " + PASSWORD + " ok")
log("creds %r" % ({"password": PASSWORD},))
log("body " + json.dumps({"password": PASSWORD}))
log("setup code " + POP + " and typed-just-now")
cap = b.ns["LOG_RING_CHARS"]
stamp = len(b.ns["_timestamp"]())
for k in range(3, len(PASSWORD) + 1):
    log("z" * (cap - stamp - k) + PASSWORD)          # the line limit cuts the password after k chars
text = "\n".join(t for _, t in read_all(b)[0])
forms = [PASSWORD, repr(PASSWORD)[1:-1], json.dumps(PASSWORD)[1:-1], POP, "typed-just-now"]
check("whole / repr / JSON / setup code / typed password masked", not any(f in text for f in forms), text)
check("password cut by the line limit masked", "z" + PASSWORD[:3] not in text, text[-400:])
check("the rest of the line stays", "password is *** ok" in text, text[:200])
b = brain(**ON)
b.store.d["wifi"] = None                              # open network / not set up
b.ns["log"]("hello")
check("no password saved: lines unchanged", b.call("log.get")["lines"][-1].endswith("hello"))

print("\n%s (%d failure%s)" % ("ALL PASS" if not fails else "FAIL", fails, "" if fails == 1 else "s"))
sys.exit(1 if fails else 0)
