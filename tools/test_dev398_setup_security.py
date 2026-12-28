# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev398_setup_security.py - DEV-398, tier S (host Python, no hardware).
#
# Setup security (ADR-018 B, C). Real noknok_main + noknok_secret + noknok with the hardware
# stubbed (harness from test_dev35_pairing.py). Proves:
#   - the WiFi password round-trips encrypted; damaged or from another chip -> not used
#   - a plain password (older brain) is converted once: file and Store, also after a power cut
#     at each write; a read-only drive does not cause a write at every start
#   - no plain password in file, Store, nvm record area, log, hello, status or report
#   - setup code: from settings.toml, kept in the Store, "" removes it, a bad one is ignored,
#     a factory reset keeps it and wipes the WiFi; it is masked in the log
#   - hotspot: WPA2 only with a code, open without; hello.setup.protected says which
#   - module search: starts by itself, serves the app meanwhile, again with setup.search,
#     refused outside setup mode
#
# Run from the repo root:   python -I tools/test_dev398_setup_security.py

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


class PowerCut(BaseException):
    pass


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
    for m in ("noknok", "noknok_rpc", "noknok_controls", "noknok_tp_rpc", "noknok_board", "noknok_pair", "noknok_secret"):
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
    b.files = {}
    b.cut = None                     # raise at this write = the plug is pulled there
    def put(path, obj):
        if b.cut == "file": raise PowerCut()
        b.files[path] = json.loads(json.dumps(obj))
        return True
    nk.read_json = lambda path, default=None: b.files.get(path, default)
    nk.write_json_atomic = put
    nk.remove = lambda *f: [b.files.pop(p, None) for p in f]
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


import gc
gc.mem_free = lambda: 100000
gc.mem_alloc = lambda: 50000
CODE = "K7MPQ2WXRT"
F = "/data/wifi.json"


L = brain().ns["_LEGACY_WIFI_FILE"]


def plain_anywhere(b, secret=PASSWORD):
    esc = json.dumps(secret)[1:-1]
    text = json.dumps(b.files, ensure_ascii=False) + json.dumps(b.store.d, ensure_ascii=False)
    return esc in text


def restart(b):
    """The next start of the same brain: RAM state gone, files and Store stay."""
    b.cut = None
    b.ns["_seal_tried"] = b.ns["_legacy_checked"] = False
    b.ns["_code"] = False


print("encryption")
b = brain()
sec = b.ns["sec"]
ok = all(sec.unseal(sec.seal(t)) == t for t in ("a", PASSWORD, "\u00fc\u20ac x", "p" * 32, "p" * 33, "x" * 63))
check("round trip, several lengths and characters", ok)
one, two = sec.seal(PASSWORD), sec.seal(PASSWORD)
check("two saves of the same password look different", one != two)
check("one changed digit is noticed", sec.unseal(one[:-1] + ("0" if one[-1] != "0" else "1")) is None)
check("nonsense is refused", sec.unseal("zz") is None and sec.unseal("") is None and sec.unseal(5) is None)
uid = sys.modules["microcontroller"].cpu.uid
sys.modules["microcontroller"].cpu.uid = bytes([1, 2, 3, 4])
check("another brain cannot read it", sec.unseal(one) is None)
sys.modules["microcontroller"].cpu.uid = uid
check("an open network stays an open network", sec.sealed({"ssid": "x", "password": ""}) == {"ssid": "x", "password": ""})

print("conversion of a brain set up before")
OLD = {"ssid": "Home", "password": PASSWORD, "product_id": "lamp-v1"}
for name, files in (("wifi.json + Store", {F: OLD}), ("old place + Store", {L: OLD}), ("Store only", {})):
    b = brain()
    b.files.update(json.loads(json.dumps(files)))
    got = b.ns["load_wifi_credentials"]()
    check("%s: password readable" % name, got and got["password"] == PASSWORD and "pw" not in got, got)
    check("  and nowhere in plain text", not plain_anywhere(b) and L not in b.files)
    before = json.dumps([b.files, b.store.d])
    restart(b)
    check("  next start: same password, nothing written", b.ns["load_wifi_credentials"]() == got
          and json.dumps([b.files, b.store.d]) == before)
b = brain()
b.files[F] = dict(OLD)
b.cut = "file"
try:
    b.ns["load_wifi_credentials"]()
    check("power cut happened", False)
except PowerCut:
    pass
restart(b)
check("power cut between Store and file: still readable", b.ns["load_wifi_credentials"]()["password"] == PASSWORD)
check("  and converted at that start", not plain_anywhere(b))
b = brain()
b.files[F], b.files[L] = sec.sealed(OLD), dict(OLD)
b.ns["load_wifi_credentials"]()
check("power cut before the old file was deleted: deleted at the next start", not plain_anywhere(b))
b = brain()
b.files[F] = dict(OLD)
b.nk.write_json_atomic = lambda p, o: False
b.ns["load_wifi_credentials"]()
kept = json.dumps(b.store.d)
restart(b)
check("read-only drive: works, no new Store write at each start",
      b.ns["load_wifi_credentials"]()["password"] == PASSWORD and json.dumps(b.store.d) == kept)
b = brain()
b.store.d["wifi"] = dict(OLD, password="", pw="00" * 20)
check("damaged password: not used, no crash", b.ns["load_wifi_credentials"]() is None)
b.ns["save_wifi_credentials"]("New", PASSWORD)
check("a new setup saves it encrypted", b.ns["load_wifi_credentials"]()["password"] == PASSWORD and not plain_anywhere(b))

print("the real Store: nothing left in nvm")
b = brain()
import noknok
nvm = sys.modules["microcontroller"].nvm
st = noknok.Store()
b.nk.store = lambda: st
nvm[3000:3000 + len(PASSWORD)] = PASSWORD.encode()        # an older, longer record left this
st.set("events", ["x"])
st.set("wifi", dict(OLD))
b.ns["load_wifi_credentials"]()
check("password nowhere in nvm after the conversion", PASSWORD.encode() not in bytes(nvm)
      and json.dumps(PASSWORD)[1:-1].encode() not in bytes(nvm))
st2 = noknok.Store()
check("the record is intact", st2.get("events") == ["x"] and st2.get("wifi")["ssid"] == "Home")

print("replies and log")
b = brain(NOKNOK_SETUP_CODE=CODE)
for op, a in (("hello", {}), ("status", {"full": True}), ("report", {})):
    r = json.dumps(b.call(op, **a))
    check("%s: no password, no setup code" % op, CODE not in r and json.dumps(PASSWORD)[1:-1] not in r, r[:200])
check("both are masked in the console log", {PASSWORD, CODE} <= set(b.ns["_log_secrets"]()))

print("setup code")
b = brain(NOKNOK_SETUP_CODE=CODE)
check("taken from settings.toml, copy in the Store", b.ns["_setup_code"]() == CODE and b.store.d.get("setup_code") == CODE)
ENV.pop("NOKNOK_SETUP_CODE"); restart(b)
check("settings.toml lost: the copy still protects", b.ns["_setup_code"]() == CODE)
ENV["NOKNOK_SETUP_CODE"] = "short"; restart(b)
check("a bad code is ignored, the copy stays", b.ns["_setup_code"]() == CODE)
import noknok as _n
gone = _n.Conductor._RESET_KEYS
check("factory reset: WiFi goes, setup code stays", "wifi" in gone and "setup_code" not in gone)
ENV["NOKNOK_SETUP_CODE"] = ""; restart(b)
check("empty: removed", b.ns["_setup_code"]() is None and "setup_code" not in b.store.d)


print("hotspot")
class Mode:
    WPA2, PSK = "WPA2", "PSK"

class Stop(BaseException):
    pass

def setup_run(b, during=None, orphans=False, resets=False):
    """run_ap_provisioning() until the module search is over. Returns start_ap's arguments."""
    seen = {}
    radio = sys.modules["wifi"].radio
    sys.modules["wifi"].AuthMode = Mode
    radio.connected = False
    radio.ipv4_address_ap = "192.168.4.1"
    def start_ap(**k):
        seen.update(k)
        b.order.append("hotspot")
        radio.ap_active = True
    radio.start_ap = start_ap
    radio.stop_ap = radio.stop_station = lambda *a: None
    b.ns["socketpool"].SocketPool = _Any
    b.rpc.start_http = lambda *a, **k: types.SimpleNamespace(server=_Any())
    b.ns["register_routes"] = lambda s: None
    b.ns["_free_tls_room"] = lambda *a: None
    b.ns["_wifi_scan_cache"] = {}
    b.passes, b.order = [], []
    b.rpc.service = lambda force=False: b.passes.append(b.ns["_search"])
    b.searches = []
    class Conductor:
        i2c = i2c_b = picohub = None
        bus_problems = ()
        _registry = {}
        def enumerate_all(self):
            b.searches.append(b.call("hello")["setup"]["search"])
            for _ in range(3):
                b.nk.search_hook()
            if during: during(b)
            return 2
        def orphans(self): return orphans
        def enumerate(self):
            b.order.append("repair")
            if resets: raise Stop()              # with a PicoHub it ends in a hard reset
        def deinit(self): b.order.append("deinit")
    b.nk.Conductor = Conductor
    def sleep(s):
        if b.ns["_search"] in ("done", "failed") and not b.ns["_search_due"]:
            raise Stop()
    b.ns["time"].sleep = sleep
    b.ns["_wait_scan"] = None
    try:
        b.ns["run_ap_provisioning"]()
    except Stop:
        pass
    return seen

b = brain(NOKNOK_SETUP_CODE=CODE)
seen = setup_run(b)
check("with a code: password set, WPA2 only", seen.get("password") == CODE and set(seen.get("authmode", ())) == {"WPA2", "PSK"}, seen)
s = b.call("hello")["setup"]
check("hello says protected", s["protected"] is True, s)
check("module search ran by itself, app served meanwhile", b.searches == ["searching"] and "searching" in b.passes and s["search"] == "done", (b.searches, s))
b2 = brain()
seen = setup_run(b2)
check("without a code: open, hello says so", not seen.get("password") and b2.call("hello")["setup"]["protected"] is False, seen)

print("module search")
r = b2.call("setup.search")
check("setup.search answers at once", r.get("search") == "searching" and b2.ns["_search_due"], r)
def nested(b):
    b.inner = b.ns["get_conductor"]()
    b.again = b.call("setup.search")
seen = setup_run(b2, nested)
check("during a search: no second Conductor, no second search", b2.inner is None and b2.ns["_search"] == "done" and len(b2.searches) == 1)
b2.nk.Conductor = None
b2.ns["_setup_search"]()
check("a search that fails says failed", b2.ns["_search"] == "failed" and b2.nk.search_hook is None)

print("restart before the hotspot, accepted data kept (DEV-479)")
b4 = brain()
setup_run(b4)
check("nothing to repair: hotspot opens, no repair", b4.order[:2] == ["deinit", "hotspot"], b4.order)
setup_run(b4, orphans=True)
check("modules from before the wipe: repaired, buses freed, then the hotspot",
      b4.order[:3] == ["repair", "deinit", "hotspot"], b4.order)
setup_run(b4, orphans=True, resets=True)
check("with a PicoHub: the restart comes before any hotspot", b4.order == ["repair"], b4.order)
b5 = brain()
seen_may = []
def accepted(b):
    seen_may.append(b.nk.may_reset())
    b.ns["pending"]["ready"] = True
    seen_may.append(b.nk.may_reset())
    b.reboot = b.call("reboot")
setup_run(b5, accepted)
check("the search may restart until setup data is accepted, not after", seen_may == [True, False], seen_may)
check("reboot is refused while accepted data waits", b5.reboot.get("error") == "setup_running", b5.reboot)
check("after the search the rule is gone", b5.nk.may_reset is None)
b3 = brain()
check("outside setup mode: refused", b3.call("setup.search").get("ok") is False, b3.call("setup.search"))

print()
print("%s (%d failures)" % ("FAIL" if fails else "ALL PASS", fails))
sys.exit(1 if fails else 0)
