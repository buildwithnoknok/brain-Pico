# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev396_update.py - DEV-396, tier S (host Python): install and repair with 3 counted attempts.
# Whole starts of the real noknok_main._main(), one after the other, with one Store and one drive;
# only the radio, the web server and the modules are made up. A power cut = the start is abandoned
# at a chosen write.
#   first   - 3 attempts, then the hotspot with the reason; server away, wrong size, wrong sha256
#   switch  - 3 attempts, then the old product
#   time    - a stalled or dripping download ends within 3 minutes and is one attempt
#   release - get everything, then install, number last; one bad part = nothing installed; USB
#   needs   - a product that asks for a newer release brings it
#   repair  - the installed release, not the newest firmware
#   cuts    - power cut at every write of a release update and of a product switch
# Run from the repo root:   python -I tools/test_dev396_update.py
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostfs                   # DEV-441: never the PC's own /data or /wifi.json
hostfs.sandbox()
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time as _time
import types
import zlib

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


class HardReset(BaseException):
    pass


class Reload(BaseException):
    pass


class Reached(BaseException):
    """The start got as far as the step named in args[0]."""


def raiser(exc, *args):
    def f(*a, **k):
        raise exc(*args)
    return f


RR = types.SimpleNamespace(POWER_ON="POWER_ON", SOFTWARE="SOFTWARE", WATCHDOG="WATCHDOG")
RUN = types.SimpleNamespace(STARTUP="STARTUP", REPL_RELOAD="REPL", SUPERVISOR_RELOAD="RELOAD",
                            AUTO_RELOAD="AUTO")
mc = types.ModuleType("microcontroller")
mc.nvm = bytearray(4096)
mc.ResetReason = RR
mc.cpu = types.SimpleNamespace(uid=bytes([0x82, 0x32, 0xA3, 0x24]), reset_reason=RR.SOFTWARE)
mc.reset = raiser(HardReset)
sys.modules["microcontroller"] = mc
sv = types.ModuleType("supervisor")
sv.RunReason = RUN
sv.runtime = types.SimpleNamespace(safe_mode_reason=None, run_reason=RUN.SUPERVISOR_RELOAD)
sv.reload = raiser(Reload)
sys.modules["supervisor"] = sv
for name in ("busio", "board", "digitalio", "socketpool", "ssl", "adafruit_requests",
             "adafruit_connection_manager"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["wifi"] = types.SimpleNamespace(radio=_Any(), AuthMode=_Any())
m = types.ModuleType("adafruit_httpserver")
m.Server, m.Request, m.Response, m.POST = _Any, _Any, _Any, "POST"
sys.modules["adafruit_httpserver"] = m

import noknok as nk        # noqa: E402


class PowerCut(BaseException):
    pass


class Nvm(bytearray):
    def __setitem__(self, k, v):
        tick()
        bytearray.__setitem__(self, k, v)


CUT = {"at": None, "n": 0}


def tick():
    """One write to nvm or to the drive."""
    CUT["n"] += 1
    if CUT["at"] is not None and CUT["n"] == CUT["at"]:
        raise PowerCut()


mc.nvm = Nvm(4096)
mc.cpu.temperature = 25.0
root = tempfile.mkdtemp().replace("\\", "/")
nk.DATA_DIR = root + "/data"
os.makedirs(nk.DATA_DIR)
import noknok_install as ni       # noqa: E402
import noknok_release as nr       # noqa: E402
import noknok_orders as no        # noqa: E402
import noknok_update as nu        # noqa: E402

ENV = {"NOKNOK_USB_DRIVE": 0}
nk.env = lambda k, d=None: ENV.get(k, d)
nk._print = lambda *a, **k: None
nk.clean_tmp = lambda *a: 0
nk.ensure_dir = lambda p: os.makedirs(p.rsplit("/", 1)[0], exist_ok=True)


class _W:
    def __enter__(self): tick(); return self
    def __exit__(self, *a): return False


nk.writable = _W
nk.write_atomic = lambda p, d: (tick(), open(p, "w", newline="").write(d))
ni.SLOTS = (root + "/p0", root + "/p1")
CLK = types.SimpleNamespace(t=1000.0)
FAKE = types.SimpleNamespace(sleep=lambda s: setattr(CLK, "t", CLK.t + s), monotonic=lambda: CLK.t, time=lambda: 1800000000,
                             localtime=lambda *a: _time.localtime(0), struct_time=_time.struct_time)
_time.sleep, _time.monotonic = FAKE.sleep, FAKE.monotonic       # the modules import time themselves
nk.time = FAKE
code = compile(open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read(), "noknok_main.py", "exec")
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-82s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    fails += not cond


# -- the web --------------------------------------------------------------------------------
WEB, ASKED = {}, []


class Resp:
    def __init__(self, data, drip):
        self.status_code, self.headers, self.data, self.drip = (404 if data is None else 200), {}, data or b"", drip

    def iter_content(self, chunk_size=1):
        for i in range(0, len(self.data), chunk_size):
            CLK.t += self.drip
            yield self.data[i:i + chunk_size]

    def json(self): return json.loads(self.data)
    def close(self): pass


NET = {"stall": None, "drip": 0}


class Web:
    def get(self, url, timeout=30):
        ASKED.append(url)
        if NET["stall"] and NET["stall"] in url:
            CLK.t += timeout
            raise OSError(116, "ETIMEDOUT")
        return Resp(WEB.get(url), NET["drip"])


LAMP, NEXT = ni.POC_MAIN + "manifests/lamp.json", ni.POC_MAIN + "manifests/next.json"


def product(src, name, noknok=None, size=0, sha=None):
    text = ("print(%r)\n" % name).encode()
    url = src.replace("manifests", "scripts").replace(".json", ".py")
    WEB[url] = text
    m = {"id": name + "-v1", "version": "1.0.0", "files": [{"dest": "product.py", "url": url, "size": len(text) + size,
                                                            "sha256": sha or hashlib.sha256(text).hexdigest()}]}
    if noknok:
        m["noknok"] = noknok
    WEB[src] = json.dumps(m).encode()


def release(number, versions, brain=None):
    """Publish a release: {type: version}; images are made up, checked for real."""
    rec = json.load(open(os.path.join(HERE, "fixtures", "release", "release.json")))
    rec["noknok"], rec["circuitpython"] = number, "%d.%d.%d" % sys.implementation.version[:3]
    for b in rec["brain"].values():
        b["version"] = brain or VERSION
    for group, ver in (("modules", versions), ("bootloaders", {})):
        for t, e in rec[group].items():
            e["version"] = ver.get(t, e["version"])
            img = ("%s %s " % (t, e["version"])).encode() * 40
            e["url"] = "https://example.org/%s-%s.bin" % (t, e["version"])
            e["size"], e["crc32"], e["sha256"] = len(img), "%08x" % zlib.crc32(img), hashlib.sha256(img).hexdigest()
            WEB[e["url"]] = img
    WEB[nr.RECORD_URL % number] = json.dumps(rec).encode()


# -- the modules ------------------------------------------------------------------------------
MODS = {}                         # uid -> {"type", "bus", "ver"}; survives every restart


class Conductor:
    """A module with "gone" does not answer. "blocked" = it cannot take new firmware."""
    _FW_GROUPS, _USB_FW_GROUPS = nk.Conductor._FW_GROUPS, nk.Conductor._USB_FW_GROUPS
    _TYPE_TO_MF_KEY = nk.Conductor._TYPE_TO_MF_KEY

    def __getattr__(self, name):        # c.knob, c.leds16 ...: what noknok_fit looks at
        key = dict(self._FW_GROUPS + self._USB_FW_GROUPS).get(name)
        if key is None:
            raise AttributeError(name)
        return [self.by_uid(u) for u, m in MODS.items() if m["type"] == key and not m.get("gone")]

    def by_uid(self, uid):
        m = MODS.get(uid)
        return None if m is None or m.get("gone") else types.SimpleNamespace(
            _uid_hex=uid, firmware_version=m["ver"], bootloader=(1, 1, 2, 0, 2) if m["bus"] == "i2c" else None)

    def firmware_report(self, specs, read_layout=False, strict_layout=False):
        out = []
        for uid, m in MODS.items():
            if m.get("gone"):
                continue
            want = (specs.get(m["type"]) or {}).get("version")
            out.append({"uid": uid, "type": m["type"], "bus": m["bus"], "installed": m["ver"], "required": want,
                        "needs_update": bool(want) and nr.vtuple(m["ver"]) < nr.vtuple(want), "blocked": m.get("blocked"),
                        "reason": None, "layout_installed": 2 if m["bus"] == "i2c" else None, "layout_read": m["bus"] == "i2c"})
        return out


FLASH = []
TLS = {"held": False}             # the 64 KB that a Pico keeps for HTTPS


def boot(net=True):
    """One start. Returns how it ended: reload / restart / cut / setup / product."""
    ns = {"__name__": "code_under_test"}
    exec(code, ns)
    boot.ns, boot.events = ns, getattr(boot, "events", [])
    marker = mc.nvm[ns["TLS_RUN_NVM_INDEX"]]
    ns["_is_fresh_start"] = lambda: False
    ns["_fast_boot"] = raiser(Reached, "product")
    ns["event"] = boot.events.append
    ns["log"] = lambda *a, **k: None
    ns["log_new_boot"] = ns["set_signal"] = ns["_report_pin_config"] = ns["_heal_writes"] = lambda *a, **k: True
    ns["_board_line"] = lambda: "host"
    TLS["held"] = False
    ns["_hold_tls_room"], ns["_free_tls_room"] = lambda: TLS.update(held=True), lambda: TLS.update(held=False)
    ns["_release_conductor"] = ns["alert_customer"] = lambda *a: None
    ns["time"] = FAKE
    ns["sync_time_ntp"] = lambda *a: ns.__setitem__("_rtc_synced", True)
    ns["socketpool"] = _Any()
    ns["load_wifi_credentials"] = lambda: nk.store().get("wifi")
    ns["save_wifi_credentials"] = lambda s, p, u, f, i, m=None: nk.store().set("wifi", {
        "ssid": s, "password": p, "script_url": u, "module_firmware": f, "product_id": i, "manifest_url": m})
    ns["product_script_exists"] = lambda: bool(nk.store().get("pslot"))
    ns["connect_wifi"] = lambda *a: net
    ns["_session"] = lambda: (Web(), None)
    ns["get_conductor"] = lambda *a, **k: Conductor()
    ns["_usb_configured"] = lambda: any(m["bus"] == "usb" for m in MODS.values())
    ns["run_ap_provisioning"] = raiser(Reached, "setup")
    ns["run_product"] = ns["start_app_channel"] = ns["safe_idle"] = raiser(Reached, "product")
    ns["rescue_offline"] = lambda: None

    def flash(specs, boots):      # the real cache, made-up modules
        for m in MODS.values():
            want = specs[m["type"]]["version"]
            if m.get("blocked") or nr.vtuple(m["ver"]) >= nr.vtuple(want):
                continue
            image, meta = ns["_cache_open"](m["type"])
            assert bytes(image[0:20]) == ("%s %s " % (m["type"], want)).encode().ljust(20)[:20] or meta["version"] == want
            if m["bus"] == "usb" and m.get("visits", 0) < 2:       # needs restarts, ota-update.md section 6
                m["visits"] = m.get("visits", 0) + 1
                ns["_hard_reset_why"] = "USB"
                continue
            tick()                # the power may go here: the module keeps its old version
            m["ver"] = want
            FLASH.append((m["type"], want))
    real = ns["_flash_from_cache"]
    ns["_flash_from_cache"] = flash
    assert real
    CUT["n"] = 0
    try:
        ns["_main"]()
        return "returned"
    except HardReset:
        return "restart"
    except Reload:
        return "reload"
    except PowerCut:
        return "cut"
    except Reached as e:
        return e.args[0]


def run(limit=40, **k):
    """Starts until something stays: the product or the hotspot. Returns (end, number of starts)."""
    for i in range(1, limit + 1):
        end = boot(**k)
        if end in ("product", "setup", "returned"):
            return end, i
    return "LOOP", limit


nr.platform = lambda: "pico2w"
nk.hard_reset = raiser(HardReset)
ns0 = {"__name__": "code_under_test"}
exec(code, ns0)
VERSION = ns0["CODE_VERSION"]
ns0 = None


def cold(installed=True, rel="2.0.0"):
    CUT["at"] = None
    nk._store = None
    bytearray.__setitem__(mc.nvm, slice(None), bytes(4096))
    shutil.rmtree(root)
    os.makedirs(nk.DATA_DIR)
    WEB.clear(), ASKED.clear(), MODS.clear(), FLASH.clear()
    NET.update(stall=None, drip=0)
    boot.events = []
    product(LAMP, "lamp"), product(NEXT, "next")
    st = nk.store()
    st.set("wifi", {"ssid": "Home", "password": "test-only", "script_url": "s", "manifest_url": LAMP, "product_id": "lamp-v1",
                    "module_firmware": {"knob": {"min": "2.0.0"}}})
    if rel:
        st.set("release", rel)
    MODS.update(k1={"type": "knob", "bus": "i2c", "ver": "2.4.0"}, b1={"type": "buzzer", "bus": "i2c", "ver": "3.6.0"})
    code_of = {v: k for k, v in nk.Conductor._TYPE_TO_MF_KEY.items()}        # as a real brain saves them (DEV-429)
    st.set("state", {u: {"type": code_of[m["type"]], "address": 8} for u, m in MODS.items()})
    release("2.0.0", {})
    release("2.1.0", {"knob": "2.5.0", "buzzer": "3.7.0", "usb_leds_16x": "2.4.0"})
    if installed:
        st.set("inst", None)
        assert run()[0] == "product", boot.events
        mc.nvm[boot.ns["OTA_NVM_INDEX"] if "OTA_NVM_INDEX" in boot.ns else 1] = 1
        boot.events = []
        ASKED.clear()


def now(what):
    return nk.store().get(what)


def slot_text():
    rec = now("pslot")
    return open(ni.SLOTS[rec["n"]] + "/product.py").read() if rec else None


print("first install")
cold(False)
check("installs and runs, no attempt left over", run()[0] == "product" and "lamp" in slot_text() and not now("inst"), boot.events)
for name, setup in (("server away", lambda: WEB.clear()),
                    ("wrong size", lambda: product(LAMP, "lamp", size=3)),
                    ("wrong sha256", lambda: product(LAMP, "lamp", sha="0" * 64))):
    cold(False)
    setup()
    end, n = run()
    last = boot.ns["_last_install"]
    check("%s: 3 attempts, then the hotspot with the reason" % name,
          end == "setup" and last and last["attempts"] == 3 and len(last["reason"]) > 10 and not now("pslot"), (end, n, last))
    check("  ...hello tells the app", boot.ns["_h_hello"]({}, {})["setup"]["last_install"] == last)
    check("  ...WiFi is kept, the next plug-in tries again", now("wifi")["ssid"] == "Home" and not now("inst"))
    product(LAMP, "lamp")
    check("  ...and works once the server is right", run()[0] == "product")
cold(False)
product(LAMP, "lamp", noknok="3.0")
end, n = run()
check("refused product (another major): no second try", end == "setup" and boot.ns["_last_install"]["attempts"] == 1, (end, boot.ns["_last_install"]))

print("product switch")


def switch(src=NEXT):
    nk.store().set("switch", {"script_url": "s2", "manifest_url": src, "product_id": "next-v1", "module_firmware": {}})


cold()
switch()
check("installs, credentials follow", run()[0] == "product" and "next" in slot_text() and now("wifi")["product_id"] == "next-v1"
      and not now("switch"), boot.events)
cold()
product(NEXT, "next", sha="0" * 64)
switch()
end, n = run()
check("bad file: after 3 attempts the old product runs, the app gets the reason",
      end == "product" and "lamp" in slot_text() and not now("switch") and not now("inst") and now("wifi")["product_id"] == "lamp-v1"
      and any("after 3 attempt(s): product.py: sha256" in e for e in boot.events), (end, boot.events))
cold()
real_get = Web.get
tries = []


def flaky(self, url, timeout=30):
    if url == NEXT:
        tries.append(1)
        if len(tries) <= 3:
            raise OSError("reset")
    return real_get(self, url, timeout)


Web.get = flaky
switch()
check("network trouble in the first attempt only: the second one installs", run()[0] == "product" and "next" in slot_text(), boot.events)
Web.get = real_get

print("time limit")
for name, net in (("nothing arrives", {"stall": "next.py"}), ("manifest: nothing arrives", {"stall": "next.json"}),
                  ("one piece every 29 seconds", {"drip": 29})):
    cold()
    product(NEXT, "next")
    WEB[ni.POC_MAIN + "scripts/next.py"] = b"#" * 9000
    switch()
    NET.update(net)
    boot()                                      # asks for the TLS run
    t, asked = CLK.t, len(ASKED)
    end = boot()
    check("%s: over within 3 minutes, counts as one attempt" % name,
          end == "reload" and CLK.t - t <= 180 and now("inst")["n"] == 1, (end, CLK.t - t, now("inst")))
    NET.update(stall=None, drip=0)
cold()
m = json.loads(WEB[NEXT])
for i in range(5):
    m["files"].insert(0, dict(m["files"][-1], dest="extra%d.py" % i, url=ni.POC_MAIN + "scripts/extra%d.py" % i, required=False))
WEB[NEXT] = json.dumps(m).encode()
switch()
NET["stall"] = "extra"
boot()
t = CLK.t
end = boot()
check("five optional files that stall: still over within 3 minutes", end == "reload" and CLK.t - t <= 180, (end, CLK.t - t))
NET["stall"] = None

print("release")


def order(to="2.1.0", **k):
    nk.store().set("orders", {"release": dict({"to": to, "at": 0, "due": 1}, **k), "ok": 1800000000})


def vers():
    return {m["type"]: m["ver"] for m in MODS.values()}


cold()
order()
end = [boot(), boot()]
check("step 1 only fills the cache: no module flashed, old number", end[1] == "reload" and not FLASH and now("release") == "2.0.0"
      and now("orders")["release"]["got"], (end, FLASH, boot.events))
check("step 2 needs no network", boot(net=False) == "reload" and vers() == {"knob": "2.5.0", "buzzer": "3.7.0"}, (vers(), boot.events))
check("  ...number stored, order gone, product runs", now("release") == "2.1.0" and not now("orders").get("release") and run()[0] == "product")
for part in ("knob-2.5.0", "buzzer-3.7.0", "CH32V003"):
    cold()
    url = [u for u in WEB if part in u][0]
    WEB[url] = WEB[url][:-1] + b"X"
    order()
    end = [boot(), boot()]
    check("one bad byte in %s: nothing is installed, reason named" % part,
          not FLASH and now("release") == "2.0.0" and part.split("-")[0].lower() in str(now("orders")["last"]).lower().replace("_s1_", "ch32v003")
          or (not FLASH and "not downloaded" in now("orders")["last"][2]), (FLASH, now("orders")))
    check("  ...old product runs, next attempt in an hour", run()[0] == "product" and now("orders")["release"]["n"] == 1
          and not now("orders")["release"].get("due"))
cold()
del WEB[nr.RECORD_URL % "2.1.0"]
for i in range(3):
    o = dict(now("orders") or {"ok": 1800000000})
    o["release"] = dict(o.get("release") or {"to": "2.1.0", "at": 0}, due=1)
    nk.store().set("orders", o)
    end = run()
check("3 failed attempts: dropped, old product runs", end[0] == "product" and "release" not in now("orders")
      and now("orders")["last"][1] == "dropped", (end, now("orders")))
cold()
release("2.1.0", {"knob": "2.5.0"}, brain="99.0")
order()
boot(), boot()
check("release with a newer brain: refused before any download, reason named",
      "needs brain software 99.0" in now("orders")["last"][2] and not [u for u in ASKED if u.endswith(".bin")], now("orders"))
cold()
MODS["k1"]["blocked"] = "bootloader too old"
order()
run()
check("a module that can never be updated: no second attempt (DEV-505)", "release" not in now("orders"), now("orders"))
check("a module that cannot be updated: the number is not stored", now("release") == "2.0.0" and "bootloader too old" in now("orders")["last"][2], now("orders"))
cold()
MODS["u1"] = {"type": "usb_leds_16x", "bus": "usb", "ver": "2.3.0"}
nk.store().set("usb", {"u1": {"type": "usb_leds_16x"}})
order()
end, n = run()
check("USB module: hard resets in between, then the number", end == "product" and vers()["usb_leds_16x"] == "2.4.0" and now("release") == "2.1.0", (end, n, vers(), boot.events))
cold()
MODS["u1"] = {"type": "usb_leds_16x", "bus": "usb", "ver": "2.3.0", "visits": -99}
nk.store().set("usb", {"u1": {"type": "usb_leds_16x"}})
order()
end, n = run()
check("USB module that never gets ready: ends, no endless restarts", end == "product" and n < 20 and now("release") == "2.0.0", (end, n))
cold()
MODS["n1"] = {"type": "led_button", "bus": "i2c", "ver": "2.4.0"}
order()
run()
check("new module this brain never saw: attempt 1 fails cleanly", now("release") == "2.0.0" and "led_button" in str(now("orders")["last"]), now("orders"))

print("a product that needs a newer release")
for name, first in (("switch", False), ("first install", True)):
    cold(not first)
    src = LAMP if first else NEXT
    product(src, "lamp" if first else "next", noknok="2.1")
    if not first:
        switch()
    end, n = run()
    check("%s: brings release 2.1.0, then installs" % name, end == "product" and now("release") == "2.1.0" and vers()["knob"] == "2.5.0"
          and ("lamp" if first else "next") in slot_text() and not now("inst") and not now("orders").get("release"), (end, n, boot.events))
cold(False)
product(LAMP, "lamp", noknok="2.1", sha="0" * 64)
end, n = run()
check("...and the product still has its 3 attempts after that", end == "setup" and now("release") == "2.1.0"
      and len([u for u in ASKED if u.endswith("lamp.py")]) == 3, (end, [u for u in ASKED if u.endswith("lamp.py")]))
cold(False, rel=None)
product(LAMP, "lamp", noknok="2.1")
end, n = run()
check("brain that was never on a release: the same", end == "product" and now("release") == "2.1.0", (end, n, boot.events))
for name, first in (("switch", False), ("first install", True)):
    cold(not first)
    product(LAMP if first else NEXT, "x", noknok="2.1")
    del WEB[nr.RECORD_URL % "2.1.0"]
    if not first:
        switch()
    end, n = run()
    check("%s, release not available: %s, with the reason" % (name, "hotspot" if first else "old product"),
          end == ("setup" if first else "product") and any("given up" in e and "2.1.0 is not published" in e for e in boot.events)
          and not now("orders").get("release") and now("release") == "2.0.0", (end, n, boot.events))
cold()
product(LAMP, "lamp two", noknok="2.1")
WEB[LAMP] = WEB[LAMP].replace(b'"1.0.0"', b'"1.1.0"').replace(b"lamp two-v1", b"lamp-v1")
nk.store().set("orders", {"product": {"to": "1.1.0", "at": 0, "due": 1}, "ok": 1800000000})
end, n = run()
check("product update: brings the release, loses no attempt", end == "product" and now("release") == "2.1.0" and now("pslot")["ver"] == "1.1.0"
      and not now("inst") and "product" not in now("orders"), (end, n, now("orders"), boot.events))

cold()
product(LAMP, "lamp two", noknok="2.1", sha="0" * 64)
WEB[LAMP] = WEB[LAMP].replace(b'"1.0.0"', b'"1.1.0"').replace(b"lamp two-v1", b"lamp-v1")
nk.store().set("orders", {"product": {"to": "1.1.0", "at": 0, "due": 1}, "ok": 1800000000})
end, n = run()
check("  ...also when the product then fails: that is attempt 1", end == "product" and now("orders")["product"]["n"] == 1, now("orders"))

print("repair")
cold()
ns = boot.ns
got = ns["_resolve_module_firmware"](Web(), {"knob": {"min": "2.0.0"}})[0]
check("brain on release 2.0.0: module firmware of 2.0.0, index.json is not asked",
      got["knob"]["version"] == "2.4.0" and not [u for u in ASKED if "index.json" in u or "modules.json" in u], (got, ASKED))
nk.store().delete("release")
ASKED.clear()
ns["_resolve_module_firmware"](Web(), {"knob": {"min": "2.0.0"}})
check("brain without a release: index.json as before", [u for u in ASKED if "modules.json" in u] != [], ASKED)

print("power cuts")


def cuts(name, prepare, good, starts):
    """Cut the power at every single write of the first `starts` starts, then plug in again."""
    bad, total = [], 0
    for s in range(starts):
        w = 0
        while True:
            w += 1
            prepare()
            for i in range(s):
                boot()
            CUT["at"] = w
            end = boot()
            CUT["at"] = None
            if end != "cut":
                break
            total += 1
            nk._store = None                    # RAM is gone, the Store is read again
            for m in MODS.values():
                m.pop("visits", None)
            end, n = run()
            if not good(end):
                bad.append((s, w, end, n, now("orders"), boot.events[-3:]))
    check("%s: %d cuts, every one ends in a defined state" % (name, total), total >= 5 and not bad, bad[:3])


def rel_prep():
    cold()
    order()


cuts("release update", rel_prep, lambda end: end == "product" and "lamp" in slot_text() and
     (now("release") == "2.1.0") == (vers() == {"knob": "2.5.0", "buzzer": "3.7.0"}) and not (now("orders").get("release") or {}).get("due"), 3)


def sw_prep():
    cold()
    switch()


cuts("product switch", sw_prep, lambda end: end == "product" and not now("switch") and not now("inst")
     and {"next-v1": "next", "lamp-v1": "lamp"}[now("wifi")["product_id"]] in slot_text(), 2)
cuts("first install", lambda: cold(False), lambda end: end == "product" and "lamp" in slot_text(), 2)
cold(False)
for i in range(3):
    boot() if i == 0 else None
    CUT["at"] = 4
    while boot() != "cut":
        pass
    CUT["at"] = None
    nk._store = None
end, n = run()
check("first install cut again and again: hotspot or product, never a loop", end in ("setup", "product"), (end, n))
shutil.rmtree(root, ignore_errors=True)
print("\n%s (%d failures)" % ("FAIL" if fails else "ALL PASS", fails))
sys.exit(1 if fails else 0)
