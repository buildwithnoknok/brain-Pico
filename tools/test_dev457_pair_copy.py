# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev457_pair_copy.py - DEV-457, tier S (host Python, no hardware).
#
# The second copy of the paired phones in wifi.json. Real noknok_main + noknok (Store, factory reset)
# + noknok_pair + noknok_secret + noknok_rpc on a simulated nvm and drive. A power cut at an nvm write
# leaves the sector empty (Pico 2 W: erase, then write), at a file write the old file (write + rename).
#   1 Store lost: still paired, unsigned refused, same key works, the owner can restore settings
#   2 brain set up before: gets the copy at the next start, once; a cut at EVERY write of that start
#     (the real _main() included, with every start marker set) and of the start after a loss costs neither the WiFi data nor the pairing
#   3 factory reset: both copies gone, old key refused; a cut at every write of the reset never leaves
#     a brain that is on the WiFi without its phones
#   4 WiFi change, product data, further phone, same phone again: both copies the same
#   5 never paired: stays open, no copy
#   6 the key is readable in no file, reply or log line; a copy from another brain is not used
#
# Run from the repo root:   python -I tools/test_dev457_pair_copy.py

import contextlib
import io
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
import gc
gc.mem_free = lambda: 100000
gc.mem_alloc = lambda: 50000

SRC = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
real_getenv = os.getenv
os.getenv = lambda k, d=None: d if k.startswith(("NOKNOK_", "CIRCUITPY_")) else real_getenv(k, d)
PASSWORD, F = "test-password-1", "/data/wifi.json"
UID = bytes([0x1F, 0x87, 0x95, 0x1B])
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-78s %s %s" % (name, "PASS" if cond else "FAIL", extra if not cond else ""))
    if not cond:
        fails += 1


class PowerCut(BaseException):
    pass


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


class World:
    """What survives a restart: nvm and drive. cut = number of the write that gets the power cut."""
    def __init__(self):
        self.nvm, self.files, self.n, self.cut, self.uid = bytearray(b"\xff" * 4096), {}, 0, None, UID
        self.readonly = False
        self.log = io.StringIO()

    def write(self):
        self.n += 1
        return self.cut == self.n

    def copy(self):
        w = World()
        w.nvm, w.files, w.uid = bytearray(self.nvm), json.loads(json.dumps(self.files)), self.uid
        return w


class Nvm:
    def __init__(self, w): self.w = w
    def __len__(self): return 4096
    def __getitem__(self, i): return self.w.nvm[i]
    def __setitem__(self, i, v):
        if self.w.write():
            self.w.nvm[:] = b"\xff" * 4096
            raise PowerCut()
        self.w.nvm[i] = v


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m


def start(w, run=True):
    """One start of the brain. run: up to the point where the home WiFi would be joined."""
    for m in [m for m in sys.modules if m.startswith("noknok")]:
        del sys.modules[m]
    for name in ("busio", "board", "digitalio", "socketpool", "ssl", "adafruit_requests",
                 "adafruit_connection_manager", "mdns"):
        stub(name)
    stub("microcontroller", nvm=Nvm(w), reset=lambda: None, cpu=types.SimpleNamespace(uid=w.uid))
    stub("supervisor", reload=lambda: None, runtime=_Any())
    stub("wifi", radio=types.SimpleNamespace(ap_active=False, connected=True, ipv4_address="192.168.1.50"))
    stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")
    ns = {"__name__": "code_under_test"}
    b = types.SimpleNamespace(ns=ns, w=w, c=0)
    with contextlib.redirect_stdout(w.log):
        exec(compile(SRC, "noknok_main.py", "exec"), ns)
        nk, rpc = b.nk, b.rpc = ns["nk"], ns["rpc"]

        def put(path, obj):
            if w.readonly:
                return False
            if w.write():
                raise PowerCut()
            w.files[path] = json.loads(json.dumps(obj))
            return True

        def remove(*paths):
            n = 0
            for p in paths:
                if p in w.files:
                    if w.write():
                        raise PowerCut()
                    del w.files[p]
                    n += 1
            return n
        nk.read_json = lambda p, default=None: json.loads(json.dumps(w.files[p])) if p in w.files else default
        nk.write_json_atomic, nk.remove, nk.hard_reset = put, remove, lambda *a: None
        nk.time = ns["time"] = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: 12.0, localtime=lambda: None)
        ns["product_script_exists"] = lambda: True
        b.pair = sys.modules["noknok_pair"]
        if run:
            b.creds = ns["load_wifi_credentials"]()
            ns["register_ops"]()
    return b


def call(b, op, **a):
    with contextlib.redirect_stdout(b.w.log):
        return b.rpc.dispatcher().dispatch({"id": 1, "op": op, "args": a})


def signed(b, op, key, phone="phone-aaaa", **a):
    argj, b.c = json.dumps(a), b.c + 1
    with contextlib.redirect_stdout(b.w.log):
        return b.rpc.dispatcher().dispatch({"id": 9, "op": op, "argj": argj, "auth": {
            "p": phone, "b": b.pair.BOOT, "c": b.c,
            "m": b.pair.sign(bytes.fromhex(key), b.pair.BOOT, b.c, op, argj)}})


def pair(b, phone="phone-aaaa"):
    sys.modules["wifi"].radio.ap_active = True
    try:
        return call(b, "pair", phone=phone, name="Pixel \u00fc")
    finally:
        sys.modules["wifi"].radio.ap_active = False


def save(b, ssid="Home", **k):
    with contextlib.redirect_stdout(b.w.log):
        return b.ns["save_wifi_credentials"](ssid, PASSWORD, **k)


def protected(b, key):
    """Paired, unsigned refused, this key works."""
    return (call(b, "hello")["auth"]["paired"] is True and call(b, "settings.get").get("error") == "unauthorized"
            and signed(b, "settings.get", key)["ok"])


def copies_equal(b):
    rec = b.nk.store().get("pair")
    return bool(rec) and b.ns["_open_phones"](b.w.files[F].get("phones")) == rec


def new_brain():
    w = World()
    b = start(w)
    key = pair(b)["key"]
    save(b, product_id="lamp-v1")
    return w, key


def set_up_before():
    """A paired brain of an older version: no copy in the file."""
    w, key = new_brain()
    del w.files[F]["phones"]
    return w, key


def lost(w):
    w.nvm[:] = b"\xff" * 4096


def every_cut(make, action):
    """action(world) again and again, the plug pulled at write 1, 2, 3 ... until none is left."""
    n = 0
    while True:
        w, key = make()
        w.n, w.cut = 0, n + 1
        try:
            action(w)
            w.cut = None
            return
        except PowerCut:
            n += 1
        w.cut = None
        yield n, w, key


print("1 Store lost")
w, key = new_brain()
check("after the setup: phones in Store and file, the same", copies_equal(start(w)))
lost(w)
b = start(w)
check("still paired, unsigned refused, the same key works", protected(b, key))
check("WiFi data there too", b.creds and b.creds["ssid"] == "Home" and b.creds["password"] == PASSWORD, b.creds)
check("the credentials handed on do not carry the phones", "phones" not in b.creds and "phones" not in b.nk.store().get("wifi"))
check("history says so", "restored from wifi.json (1)" in json.dumps(b.nk.store().get("events")), b.nk.store().get("events"))
r = signed(b, "settings.set", key, values={"x": 1}, restore=True)
check("signed settings restore reaches the handler (DEV-217)", r.get("error") != "unauthorized" and "origin" in r or r["ok"], r)
check("unsigned one refused", call(b, "settings.set", values={"x": 1}, restore=True)["error"] == "unauthorized")
check("old form endpoints refused", b.ns["_legacy_refused"](types.SimpleNamespace(path="/connect", headers={})) is not None)
w.n = 0
b = start(w)
check("the start after that writes nothing", protected(b, key) and w.n == 0, w.n)

print("2 brain set up before")
w, key = set_up_before()
b = start(w)
check("copy made at the next start, still paired", copies_equal(b) and protected(b, key))
w.n = 0
b = start(w)
check("then no further write", w.n == 0 and protected(b, key), w.n)
w, key = set_up_before()
w.readonly = True
b = start(w)
w.n = 0
b.ns["load_wifi_credentials"]()
check("drive read-only: still paired, no copy, no writes", protected(b, key) and w.n == 0 and "phones" not in w.files[F])


def old_no_store_wifi():
    w, key = set_up_before()
    start(w).nk.store().delete("wifi")
    w.files[F].pop("phones", None)
    return w, key


def after_loss():
    w, key = new_brain()
    lost(w)
    return w, key


def plain_before():
    """Password not encrypted yet (before code.py 0.94), paired."""
    w, key = set_up_before()
    w.files[F] = {"ssid": "Home", "password": PASSWORD, "product_id": "lamp-v1"}
    b = start(w, run=False)
    b.nk.store().set("wifi", dict(w.files[F]))
    return w, key


for name, make in (("first start after the update", set_up_before), ("  same, no WiFi copy in the Store", old_no_store_wifi),
                   ("  same, password still plain", plain_before), ("start after a loss", after_loss)):
    n, bad = 0, []
    for n, w, key in every_cut(make, start):
        b = start(w)
        if not (b.creds and b.creds["password"] == PASSWORD and protected(b, key)):
            bad.append(n)
    check("%s: cut at each of %d writes, nothing lost" % (name, n), n and not bad, (n, bad))



class End(BaseException):
    pass


def main_start(w):
    """The real _main() after a power-on, up to the start of the product (fast path)."""
    b = start(w, run=False)
    ns = b.ns

    def end(*a, **k):
        raise End()
    RR = types.SimpleNamespace(POWER_ON=1, SOFTWARE=2, WATCHDOG=3, RESET_PIN=4)
    sup, mc = sys.modules["supervisor"], sys.modules["microcontroller"]
    sup.RunReason = types.SimpleNamespace(STARTUP=1)
    sup.runtime = types.SimpleNamespace(run_reason=1)
    mc.ResetReason, mc.cpu.reset_reason = RR, RR.POWER_ON
    sup.reload = ns["_fast_boot"] = end
    ns["set_signal"] = ns["_report_pin_config"] = ns["_settings_back"] = lambda *a, **k: None
    ns["_heal_writes"], ns["_image_step"], b.nk.clean_tmp = lambda *a, **k: True, lambda: None, lambda *a: 0
    with contextlib.redirect_stdout(w.log):
        try:
            ns["_main"]()
        except End:
            return b
    raise AssertionError("_main() returned")


def marked():
    """Set up before, and every marker that the start clears is set."""
    w, key = set_up_before()
    ns = start(w, run=False).ns
    for i, v in (("REWIFI_NVM_INDEX", "REWIFI_ARMED"), ("WFIX_NVM_INDEX", "WFIX_DONE"), ("SM_NVM_INDEX", "SM_MAGIC")):
        w.nvm[ns[i]] = ns[v]
    w.nvm[ns["CRASH_NVM_INDEX"]] = ns["CRASH_MAGIC"] | 2
    return w, key


n, bad = 0, []
for n, w, key in every_cut(marked, main_start):
    b = start(w)
    if not (b.creds and b.creds["password"] == PASSWORD and protected(b, key)):
        bad.append(n)
check("whole start, all start markers set: cut at each of %d writes, nothing lost" % n, n >= 4 and not bad, (n, bad))

print("3 factory reset")
w, key = new_brain()
b = start(w)
with contextlib.redirect_stdout(w.log):
    b.nk.factory_reset()
b = start(w)
check("both copies gone, no WiFi data", not w.files.get(F) and not b.nk.store().get("pair") and b.creds is None, w.files)
new = pair(b)["key"]
save(b, "Other")
b = start(w)
check("new setup: old key refused, new one works", signed(b, "settings.get", key).get("reason") == "bad_signature" and protected(b, new))
lost(w)
b = start(w)
check("  also after a loss", signed(b, "settings.get", key).get("reason") == "bad_signature" and protected(b, new))


def reset(w):
    w.files["/data/product.py"] = "x"         # deleted after wifi.json: a cut in between counts too
    b = start(w)
    with contextlib.redirect_stdout(w.log):
        b.nk.factory_reset()


n, bad, both = 0, [], [0, 0]
for n, w, key in every_cut(new_brain, reset):
    b = start(w)
    on_wifi = b.creds is not None
    both[on_wifi] += 1
    if on_wifi and not protected(b, key):
        bad.append(n)
    if not on_wifi:
        # Setup mode now; the next owner's setup must not bring the old phone back
        k2 = pair(b, "phone-bbbb")["key"]
        save(b, "Other")
        lost(w)
        b = start(w)
        if signed(b, "settings.get", key).get("error") != "unauthorized" or not signed(b, "settings.get", k2, "phone-bbbb")["ok"]:
            bad.append(-n)
check("cut at each of %d writes: never on the WiFi without its phones" % n, all(both) and not bad, (n, bad, both))

print("4 both copies stay the same")
w, key = new_brain()
b = start(w)
save(b, "New WiFi", product_id="other-v1")
check("WiFi change and product switch", copies_equal(b) and w.files[F]["ssid"] == "New WiFi" and protected(b, key))
k2 = pair(b, "phone-bbbb")["key"]
check("further phone: copied at once", copies_equal(b) and len(b.nk.store().get("pair")["p"]) == 2)
k3 = pair(b)["key"]
check("same phone again: copied at once", copies_equal(b))
lost(w)
b = start(w)
check("after a loss: both phones, only the newest keys", protected(b, k3) and signed(b, "settings.get", k2, "phone-bbbb")["ok"]
      and signed(b, "settings.get", key).get("reason") == "bad_signature")
for i in "cd":
    pair(b, "p" * 27 + "-" + i * 4)
size = len(json.dumps(w.files[F]))
lost(w)
b = start(w)
check("4 phones: all back (file %d bytes)" % size, len(b.nk.store().get("pair")["p"]) == 4 and protected(b, k3))
w, key = new_brain()
b = start(w)
w.readonly = True
k2 = pair(b)["key"]
w.readonly = False
b = start(w)
check("copy refused at the pairing: the next start makes it", copies_equal(b) and protected(b, k2))
w, key = new_brain()
b = start(w)
b.ns["_write_creds"] = lambda s: 1 / 0
r = pair(b)
check("copy fails with an error: the pairing still answers", r["ok"] and protected(b, r["key"]), r)

print("5 never paired")
w = World()
b = start(w)
save(b)
b = start(w)
check("open as before, no copy", call(b, "hello")["auth"]["paired"] is False and call(b, "settings.get")["ok"] and "phones" not in w.files[F])
lost(w)
check("  also after a loss", call(start(w), "settings.get")["ok"])

print("6 the key is not readable")
w, key = new_brain()
lost(w)
b = start(w)
text = json.dumps(w.files) + "".join(json.dumps(signed(b, op, key, **a)) for op, a in (("status", {"full": True}), ("report", {}), ("hello", {})))
check("not in the file, status, report or hello", key not in text and "phone-aaaa" not in json.dumps(w.files))
check("not in the log", key not in w.log.getvalue() and "restored from wifi.json" in w.log.getvalue())
w2 = w.copy()
lost(w2)
w2.uid = bytes(4)
b = start(w2)
check("copied to another brain: not used, no crash", b.nk.store().get("pair") is None)
for bad in ("zz", "00" * 40, 5, w.files[F]["phones"][:-1] + "x"):
    w2 = w.copy()
    lost(w2)
    w2.files[F]["phones"] = bad
    b = start(w2)
    if b.nk.store().get("pair") is not None or not b.creds:
        check("damaged copy %r" % (bad,), False)
        break
else:
    check("damaged copy: not used, WiFi data still fine, no crash", True)

print("\n%s (%d failure%s)" % ("ALL PASS" if not fails else "FAIL", fails, "" if fails == 1 else "s"))
sys.exit(1 if fails else 0)
