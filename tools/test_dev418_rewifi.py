# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev418_rewifi.py - DEV-418 (D-049) + DEV-427 (D-052), tier S (host Python, simulated radio and clock).
#
# Real noknok_main + noknok_rpc + noknok_rewifi. The nvm survives a restart, the RAM does not. Proves:
#   opens      - after 3 minutes without WiFi since the plug-in, for 10 minutes, once per plug-in; not after a
#                WiFi drop, not on a normal start, not again after a soft or hard restart, again after a new plug-in
#   protected  - WPA2 with the setup code; no code = it stays closed
#   only WiFi  - hello, wifi.scan, wifi.change; everything else is refused, also on an unpaired brain
#   change     - new WiFi works: saved, product kept; does not work: old one kept, reason told, hotspot stays open
#   restart    - Pico: exactly one when it is back online (old or new WiFi, during or after the 10 minutes),
#                also with a soft reload in between; ESP32-S3: none; no loop
#   radio      - no scan while the hotspot is open or shortly after a join attempt, none after an auth failure
#
# Run from the repo root:   python -I tools/test_dev418_rewifi.py
import gc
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


gc.mem_free = lambda: 60000         # CircuitPython only
gc.mem_alloc = lambda: 100000
CLK = types.SimpleNamespace(t=0.0)
JOIN = 3.6                       # s a join takes in the background
NETS = {"Home": ("homepass1", -50), "NewNet": ("newpass12", -55), "Weak": ("weakpass1", -88)}


class Radio:
    """A join started by connect() goes on in the background, as measured on the Pico 2 W.
    sticky = the ESP32-S3 (bench 24 Dec 2026): another password for the same network is ignored until the
    station was restarted."""
    def __init__(self, sticky=False):
        self.sticky, self.last, self.restarts = sticky, None, 0
        self.on = {"NewNet", "Weak"}         # networks in the air
        self.ap_active = self.connected = False
        self.ipv4_address = None
        self.joining, self.job = None, None
        self.scans, self.kicks, self.bad, self.ap = [], [], [], []
        self.ap_fail = 0
        self.err = None                      # connect() raises this text at once
    def tick(self):
        if self.job and CLK.t >= self.job[0] + JOIN:
            ssid, pw = self.job[1:]
            self.job = None
            if ssid in self.on and NETS[ssid][0] == pw:
                self.connected, self.ipv4_address, self.ssid = True, "192.168.1.50", ssid
        if self.connected and self.ssid not in self.on:
            self.connected, self.ipv4_address = False, None
    def connect(self, ssid, password, timeout=None):
        if self.err:
            self.kicks.append((CLK.t, ssid))
            raise ConnectionError(self.err)
        self.kicks.append((CLK.t, ssid))
        if self.sticky and self.last and self.last[0] == ssid:
            password = self.last[1]
        self.last = (ssid, password)
        self.job = (CLK.t, ssid, password)
        CLK.t += timeout
        self.tick()
        if not self.connected:
            raise ConnectionError("Unknown failure 1")
    def start_ap(self, **k):
        if self.ap_fail:
            self.ap_fail -= 1
            raise RuntimeError("AP could not be started")
        self.ap.append((CLK.t, k))
        self.ap_active = True
    def stop_ap(self): self.ap_active = False
    def stop_dhcp_ap(self): self.dhcp_stops = getattr(self, "dhcp_stops", 0) + 1
    def stop_station(self): self.last = self.job = None; self.restarts += 1
    def start_station(self): pass
    def start_scanning_networks(self):
        self.scans.append(CLK.t)
        if self.ap_active: self.bad.append("scan with the hotspot open")
        if self.kicks and CLK.t - self.kicks[-1][0] < 6: self.bad.append("scan right after a join attempt")
        CLK.t += 1.5
        return [types.SimpleNamespace(ssid=s, rssi=NETS[s][1], authmode=()) for s in self.on]
    def stop_scanning_networks(self): pass
    ipv4_gateway = None
    def ping(self, *a, **k): return 0.001


class FakeStore:
    backend = "nvm"
    def __init__(self): self.d = {}
    def get(self, k): return self.d.get(k)
    def set(self, k, v): self.d[k] = v; return True
    def delete(self, k): self.d.pop(k, None); return True
    def append(self, k, line, n): self.d[k] = (self.d.get(k) or [])[-(n - 1):] + [line]


ENV = {}
SRC = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
real_getenv = os.getenv
os.getenv = lambda k, d=None: ENV.get(k, d) if k.startswith(("NOKNOK_", "CIRCUITPY_")) else real_getenv(k, d)
CODE = compile(SRC, "noknok_main.py", "exec")
CREDS = {"ssid": "Home", "password": "homepass1", "script_url": "https://x/p.py", "module_firmware": {"a": 1},
         "product_id": "lamp-v1", "manifest_url": "https://x/p.json"}
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-82s %s %s" % (name, "PASS" if cond else "FAIL", extra if not cond else ""))
    fails += not cond


class Reset(BaseException):
    """The chip restarted."""


class Reasons:
    POWER_ON, SOFTWARE, WATCHDOG, RESET_PIN = "POWER_ON", "SOFTWARE", "WATCHDOG", "RESET_PIN"


class Brain:
    def __init__(self, family="rp2350", code="ABCDEFGH23", on=(), nvm=None):
        self.family, self.nvm = family, nvm if nvm is not None else bytearray(b"\xff" * 4096)
        self.store, self.files, self.resets, self.ops_seen = FakeStore(), {}, [], None
        self.code, self.air = code, set(on) | {"NewNet", "Weak"}
        self.write_ok = True

    def start(self, reason="POWER_ON", fresh=True):
        """A start of the brain with its product. fresh=False = soft reload (the clock runs on)."""
        ENV.clear()
        ENV["NOKNOK_SETUP_CODE"] = self.code
        if fresh:
            CLK.t = 0.0
            self.reason = reason
        CLK.t += 2.0
        for m in [m for m in sys.modules if m.startswith("noknok")]:
            sys.modules.pop(m)
        for name in ("busio", "digitalio", "ssl", "adafruit_requests", "adafruit_connection_manager", "mdns"):
            stub(name)
        stub("board", board_id="raspberry_pi_pico2_w")
        stub("socketpool", SocketPool=_Any)
        stub("microcontroller", nvm=self.nvm, ResetReason=Reasons, reset=lambda: None,
             cpu=types.SimpleNamespace(uid=bytes([0x1F, 0x87, 0x95, 0x1B]), reset_reason=self.reason))
        stub("supervisor", reload=lambda: None, RunReason=types.SimpleNamespace(STARTUP=1, RELOAD=2),
             runtime=types.SimpleNamespace(run_reason=1 if fresh else 2))
        self.radio = Radio(self.family == "esp32s3")
        sys.platform = "Espressif" if self.family == "esp32s3" else "RP2350"
        self.radio.on = self.air                 # shared: the world does not restart
        stub("wifi", radio=self.radio, AuthMode=types.SimpleNamespace(WPA2="WPA2", PSK="PSK", OPEN="OPEN"),
             PowerManagement=types.SimpleNamespace(NONE=0))
        stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")
        fake = types.SimpleNamespace(monotonic=lambda: CLK.t, monotonic_ns=lambda: int(CLK.t * 1e9),
                                     sleep=lambda s: setattr(CLK, "t", CLK.t + s), localtime=lambda *a: None,
                                     time=lambda: 0)
        real_time = sys.modules["time"]
        sys.modules["time"] = fake
        try:
            ns = {"__name__": "code_under_test"}
            exec(CODE, ns)
        finally:
            sys.modules["time"] = real_time
        self.ns, self.nk, self.rpc = ns, ns["nk"], ns["rpc"]
        nk, rpc = self.nk, self.rpc
        self.log = []
        nk._print = lambda *a, **k: self.log.append(" ".join(str(x) for x in a))
        rpc._logfn = nk._print
        nk.time = rpc.time = ns["time"] = self.fake = fake
        nk.store = lambda: self.store
        nk.flush_settings = lambda: None
        nk._board = types.SimpleNamespace(profile=lambda: {"family": self.family, "board": "b", "setup": (), "usb_host": None},
                                          summary=lambda: None, describe=lambda: "b")
        nk.read_json = lambda path, default=None: self.files.get(path, default)
        def put(path, obj):
            if not self.write_ok: return False
            self.files[path] = json.loads(json.dumps(obj)); return True
        nk.write_json_atomic = put
        nk.remove = lambda *f: [self.files.pop(p, None) for p in f]
        sys.modules["microcontroller"].reset = self._reset
        rpc.start_http = self._http
        rpc.stop_http = lambda: setattr(rpc, "_carrier", None)
        ns["_after_join"] = lambda: self.log.append("AFTER_JOIN")
        ns["product_script_exists"] = lambda: True
        ns["_mdns_wanted"] = lambda: False
        if not self.files:
            ns["save_wifi_credentials"](*[CREDS[k] for k in ("ssid", "password", "script_url", "module_firmware",
                                                             "product_id", "manifest_url")])
        ns["_rewifi_boot"](ns["_is_fresh_start"]())
        ns["start_app_channel"]()
        return self

    def _http(self, *a, **k):
        self.rpc._carrier = types.SimpleNamespace(server=1, poll=lambda: None, stop=lambda: None)
        self.http_at = CLK.t
        return self.rpc._carrier

    def _reset(self):
        self.resets.append(CLK.t)
        raise Reset()

    def run(self, seconds, until=None):
        """The product runs. True when it ended by a restart of the brain."""
        end = CLK.t + seconds
        try:
            while CLK.t < end:
                self.radio.tick()
                self.rpc.service(force=True)
                if until and until():
                    return False
                CLK.t += 0.1
        except Reset:
            return True
        return False

    def go(self, seconds, reason="SOFTWARE"):
        """run(), and start again after every restart the brain makes itself."""
        end, n = seconds, 0
        while end > 0 and n < 10:
            t = CLK.t
            if not self.run(end):
                return n
            end -= CLK.t - t
            n += 1
            self.start(reason)
        return n

    def open(self): return self.radio.ap_active
    def call(self, op, **a): return self.rpc.dispatcher().dispatch({"id": 1, "op": op, "args": a})
    def saved(self): return self.ns["load_wifi_credentials"]()


# start() runs `import time` in noknok_rewifi later, from inside the loop: give it the fake clock too
class _Finder:
    def find_spec(self, name, path=None, target=None):
        if name != "noknok_rewifi": return None
        import importlib.util
        spec = importlib.util.spec_from_file_location(name, os.path.join(SW, name + ".py"))
        load = spec.loader.exec_module
        def exec_module(mod):
            load(mod)
            mod.time = B[0].fake
        spec.loader.exec_module = exec_module
        return spec


sys.meta_path.insert(0, _Finder())
B = [None]


def brain(**k):
    B[0] = Brain(**k)
    return B[0]


def opened(b, s=230):
    b.run(s, until=b.open)
    return b.open()


print("opens")
b = brain().start()
b.run(178)
check("not before 3 minutes", not b.radio.ap and CLK.t >= 178)
check("opens within 15 s after 3 minutes", opened(b, 20), CLK.t)
t_open = CLK.t
k = b.radio.ap[0][1]
check("WPA2 only, with the setup code", k.get("password") == "ABCDEFGH23" and tuple(k.get("authmode")) == ("WPA2", "PSK"), k)
check("network list was read before, in 3 passes", len(b.radio.scans) == 3 and max(b.radio.scans) < t_open)
check("product loop is not setup mode", b.ns["_in_setup"]() is False)
kicks = len(b.radio.kicks)
b.run(590)
check("still open after 9 min 50 s, home WiFi tried all the time", b.open() and len(b.radio.kicks) - kicks >= 8)
b.run(15)
check("closed after 10 minutes", not b.open())
check("Pico: the address service is stopped with it (DEV-113)", getattr(b.radio, "dhcp_stops", 0) == 1)
check("ops as before after closing", "wifi.change" not in b.rpc.dispatcher().ops()
      and b.rpc.dispatcher().authorize is sys.modules["noknok_pair"].authorize)
b.run(3600)
check("not a second time on this plug-in", len(b.radio.ap) == 1)
check("never a scan at a bad moment", not b.radio.bad, b.radio.bad)
b.start(fresh=False).run(1200)
check("not after a soft reload", not b.radio.ap)
b.start("SOFTWARE").run(1200)
check("not after a hard restart of its own", not b.radio.ap)
b.start("RESET_PIN")
check("again after the next plug-in (a PicoHub reports RESET_PIN)", opened(b))

b = brain(on=["Home"]).start()
b.run(60)
check("normal start: online, nothing loaded, marker byte untouched",
      b.radio.connected and "noknok_rewifi" not in sys.modules and b.nvm[27] == 0xFF and b.rpc.link_hook is None)
b.air.discard("Home"); b.run(1500)
check("WiFi drop later: no hotspot", not b.radio.ap)
b.air.add("Home")
check("... and no restart when it is back", b.go(120) == 0 and b.radio.connected)
b.air.discard("Home"); b.start(fresh=False).run(1200)
check("soft reload 25 min after the plug-in, WiFi away: no hotspot", not b.radio.ap)

b = brain(on=["Home"]).start(); b.air.discard("Home"); b.run(100); b.air.add("Home"); b.run(60)
check("WiFi back after 100 s: no hotspot, no restart", b.radio.connected and not b.radio.ap and not b.resets)

b = brain().start(); b.run(20)
b.nk.hard_reset.__globals__["before_reset"]()          # a hard reset of our own, 20 s after the plug-in
b.start("SOFTWARE")
check("own hard reset before the 3 minutes: the plug-in keeps its hotspot", opened(b))
b.start("SOFTWARE").run(400)
check("... but only one", not b.radio.ap)

b = brain(code="").start(); b.run(400)
check("no setup code: stays closed and says so", not b.radio.ap and any("no setup code" in x for x in b.log))
b = brain().start(); b.radio.ap_fail = 1
check("hotspot start fails once: tried again", opened(b, 260))
b = brain().start(); b.radio.ap_fail = 99; b.run(600)
check("hotspot start keeps failing: gives up, WiFi still tried", 99 - b.radio.ap_fail == 3 and b.radio.kicks[-1][0] > 500,
      (b.radio.ap_fail, b.radio.kicks[-1]))
b = brain().start(); b.radio.err = "Authentication failure"
check("router refused the password: opens without a scan (DEV-136)", opened(b) and not b.radio.scans)
check("... wifi.scan says no list", b.call("wifi.scan").get("available") is False)

b = brain().start(); opened(b); b.rpc._radio_up = lambda: 1 / 0
b.run(5)
check("an error while it is open closes it, the product runs on", not b.open() and b.rpc.dispatcher().authorize is
      sys.modules["noknok_pair"].authorize and any("error, closing" in x for x in b.log))

print("only WiFi")
b = brain().start(); opened(b)
r = b.call("hello")
check("hello: hotspot named with its remaining time", 0 < r["setup"]["wifi_change"]["left_s"] <= 600 and r["ap"], r.get("setup"))
check("hello: state stays provisioned", r["state"] == "provisioned")
check("wifi.scan: the list from before", [n["ssid"] for n in b.call("wifi.scan")["networks"]] == ["NewNet", "Weak"])
refused = [o for o in b.rpc.dispatcher().ops() if b.call(o).get("reason") != "wifi_change_only"]
check("everything else is refused", sorted(refused) == ["hello", "wifi.change", "wifi.scan"], refused)
check("provision too", b.call("provision", ssid="NewNet", password="x").get("reason") == "wifi_change_only")
check("password never in hello", "homepass1" not in json.dumps(b.call("hello")))
b.radio.connected, b.radio.ipv4_address = True, "192.168.1.50"
check("already back on the home WiFi: wifi.change is refused", b.call("wifi.change", ssid="NewNet", password="newpass12").get("reason") == "closing")

print("change, new WiFi works")
b = brain().start(); opened(b)
check("bad requests refused", b.call("wifi.change").get("error") == "bad ssid"
      and b.call("wifi.change", ssid="NewNet", password="short").get("error") == "bad password")
r = b.call("wifi.change", ssid="NewNet", password="newpass12", join_id="app-1")
check("accepted", r.get("accepted") is True and r["join_id"] == "app-1", r)
check("same request again (reply lost): accepted, one job", b.call("wifi.change", ssid="NewNet", password="newpass12", join_id="app-1").get("accepted") is True)
check("another one meanwhile: busy", b.call("wifi.change", ssid="Weak", password="weakpass1").get("error") == "busy")
check("the log filter knows the new password", "newpass12" in b.ns["_log_secrets"]())
b.run(1); n = [s for _, s in b.radio.kicks].count("NewNet")
b.call("hello", ack="app-1"); t = CLK.t
check("no join before the reply is out; after the ack it starts", n == 0 and b.run(15) and CLK.t - t < 12, CLK.t - t)
c = b.saved()
check("saved, product part unchanged", c == dict(CREDS, ssid="NewNet", password="newpass12"), c)
check("Pico: exactly one restart, then online with the new WiFi", len(b.resets) == 1
      and b.start("SOFTWARE").go(900) == 0 and b.radio.connected and b.radio.ssid == "NewNet" and not b.radio.ap)

print("change, new WiFi does not work")
for ssid, pw, force, want in (("NewNet", "wrongpass", False, "auth"), ("Nowhere", "whatever1", True, "not_found"),
                              ("Weak", "wrongpass", False, "timeout")):
    NETS.setdefault("Nowhere", ("x", 0))
    b = brain().start(); opened(b)
    b.call("wifi.change", ssid=ssid, password=pw, force=force, join_id="j")
    b.run(60, until=lambda: b.ns["_last_join"] is not None)
    lj = b.call("hello")["setup"]["last_join"]
    check("%s: reason %s, hotspot still open, old WiFi kept" % (ssid, want), lj and lj["reason"] == want and lj["ok"] is False
          and lj["join_id"] == "j" and b.open() and b.saved() == CREDS and not b.resets, lj)
    b.run(70)
    check("  ... the old WiFi is tried again", b.radio.kicks[-1][1] == "Home")
r = b.call("wifi.change", ssid="Typo", password="whatever1")
check("network not in the list: refused with the list, first time only", r.get("reason") == "network_not_found" and r["networks"]
      and b.call("wifi.change", ssid="Typo", password="whatever1").get("accepted") is True)
NETS["Typo"] = ("x", 0)
b.run(60); r = b.call("wifi.change", ssid="NewNet", password="newpass12")
check("second try with the right one works", r.get("accepted") is True and b.run(30) and b.saved()["ssid"] == "NewNet")

b = brain().start(); opened(b); b.run(595)
b.call("wifi.change", ssid="NewNet", password="newpass12")
check("asked 5 s before the end: tried to the end", b.run(40) and b.saved()["ssid"] == "NewNet")
b = brain().start(); opened(b); b.write_ok = False
b.call("wifi.change", ssid="NewNet", password="newpass12"); b.run(30)
check("saving refused: said as an event", any("could not be saved" in x for x in b.store.d["events"]))
b = brain().start(); opened(b)
b.call("wifi.change", ssid="NewNet", password="newpass12"); b.air.add("Home")
b.radio.job = (CLK.t - 3, "Home", "homepass1")
check("old WiFi comes back before the new one is tried: old one stays", b.run(20) and b.saved() == CREDS)

print("restart (D-052)")
b = brain().start(); opened(b); b.run(100); b.air.add("Home")
t = CLK.t
check("old WiFi back while open: closes, one restart", b.run(90) and not b.open() and len(b.resets) == 1, CLK.t - t)
check("... then online, no loop", b.start("SOFTWARE").go(3600) == 0 and b.radio.connected and len(b.resets) == 1)
b.air.discard("Home"); b.run(600); b.air.add("Home")
check("... WiFi drop after it: no restart", b.go(200) == 0)
b.air.discard("Home"); b.start("POWER_ON"); opened(b); b.air.add("Home")
check("a second hotspot after a new plug-in: one more restart", b.go(3600) == 1 and len(b.resets) == 2)
b = brain().start(); opened(b); b.run(1000); b.air.add("Home")
check("hotspot timed out unused, WiFi back later: one restart", b.go(3600) == 1 and b.radio.connected)
b = brain().start(); opened(b); b.run(50); b.start(fresh=False); b.run(50); b.air.add("Home")
check("product restarted by a soft reload meanwhile: still one restart", b.go(3600) == 1 and b.radio.connected)
b = brain().start(); opened(b); b.start("SOFTWARE"); b.air.add("Home")
check("hard restart meanwhile cures the radio: no further one", b.go(3600) == 0 and b.radio.connected)

for why in ("old WiFi back", "new WiFi", "timed out"):
    b = brain(family="esp32s3").start(); opened(b)
    if why == "new WiFi":
        b.call("wifi.change", ssid="NewNet", password="newpass12")
    elif why == "timed out":
        b.run(1000)
    if why != "new WiFi":
        b.air.add("Home")
    n = b.go(120)
    check("ESP32-S3, %s: no restart, app link and post-join work run" % why, n == 0 and b.radio.connected and not b.open()
          and b.rpc._carrier is not None and b.log.count("AFTER_JOIN") == 1 and b.rpc.link_hook is None)
    check("  ...its address service is not stopped by hand (DEV-453: it would stay off)", not hasattr(b.radio, "dhcp_stops"))
b.start(fresh=False)
check("ESP32-S3 after a soft reload: nothing left to do", b.go(300) == 0)

print("a corrected password")
for family in ("esp32s3", "rp2350"):
    b = brain(family=family).start(); opened(b)
    b.call("wifi.change", ssid="NewNet", password="wrongpass")
    while not b.ns["_last_join"] and CLK.t < 900: b.run(1)       # corrected at once: no try with the old WiFi between
    told, still = b.ns["_last_join"] or {}, b.open()
    b.call("wifi.change", ssid="NewNet", password="newpass12"); b.go(60)
    check("%s: wrong, then right: told, hotspot stays, then joined and saved" % family, told.get("reason") == "auth"
          and still and b.radio.connected and b.ns["load_wifi_credentials"]()["ssid"] == "NewNet")
    check("  ...station restarts: %d" % (family == "esp32s3"), b.radio.restarts == (family == "esp32s3"), b.radio.restarts)
    b = brain(family=family).start(); opened(b)
    b.call("wifi.change", ssid="Home", password="wrongpass", force=True); b.run(45); b.air.add("Home"); b.go(200)
    check("%s: wrong password for the saved WiFi: the saved one still joins when it is back" % family, b.radio.connected)
    b = brain(family=family).start()
    ok = [b.ns["connect_wifi"]("NewNet", p) for p in ("wrongpass", "newpass12")]
    check("%s: first setup, wrong then right password" % family, ok == [False, True], ok)

print("nvm")
b = brain(on=["Home"], nvm=bytearray(4096)).start(); b.run(30)
b2 = brain(on=["Home"]); b2.nvm[27] = 0xD3; b2.start()
check("a plug-in clears the marker of the last one", b2.nvm[27] == 0)
b2.nk.hard_reset.__globals__["before_reset"](); mark = b2.nvm[27]
b2.start("SOFTWARE"); b2.run(30)
check("marker of an early own reset is cleared once online", mark == 0xD1 and b2.nvm[27] == 0)
check("other bytes of the nvm untouched", bytes(b2.nvm[:27] + b2.nvm[28:]) == b"\xff" * 4095)

body = SRC.split("\ndef _main():", 1)[1]
check("_main() looks at the marker before any reload, and restarts right after a join when due",
      body.index("_rewifi_boot(") < body.index("supervisor.reload()")
      and body.index("connect_wifi(creds") < body.index("_restart_after_hotspot()") < body.index("_install_switch("))

print("\n%s (%d failures)" % ("ALL PASS" if not fails else "FAIL", fails))
sys.exit(1 if fails else 0)
