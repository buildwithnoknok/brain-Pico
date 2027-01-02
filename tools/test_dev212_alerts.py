# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev212_alerts.py - DEV-212, tier S (host Python, no hardware): alert codes, crash event
# with file:line, park reason in one nvm write, self-heal once per park, the shared report.
# Runs the REAL noknok_main.py with stubs.  Run:   python -I tools/test_dev212_alerts.py

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostfs                     # noqa: E402
hostfs.sandbox()                  # the brain's /data is a temporary folder, never the PC's own
sys.path.insert(0, SW)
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


class Reloaded(BaseException):          # CircuitPython: ReloadException is a BaseException
    pass


class HardReset(BaseException):
    pass


def _reload():
    raise Reloaded()


class Nvm(bytearray):
    writes = 0

    def __setitem__(self, k, v):
        Nvm.writes += 1
        bytearray.__setitem__(self, k, v)


nvm = Nvm(4096)
for name in ("busio", "board", "digitalio", "socketpool", "ssl"):
    stub(name)
stub("adafruit_requests", Session=_Any)
RR = types.SimpleNamespace(POWER_ON="ResetReason.POWER_ON", SOFTWARE="ResetReason.SOFTWARE", RESET_PIN="ResetReason.RESET_PIN",
                           WATCHDOG="ResetReason.WATCHDOG", BROWNOUT="ResetReason.BROWNOUT")
CPU = types.SimpleNamespace(uid=bytes([0x82, 0x32, 0xA3, 0x24]), reset_reason=RR.POWER_ON)
stub("microcontroller", nvm=nvm, cpu=CPU, ResetReason=RR)
RT = types.SimpleNamespace(run_reason="STARTUP")
stub("supervisor", reload=_reload, runtime=RT, RunReason=types.SimpleNamespace(STARTUP="STARTUP"))
stub("wifi", radio=_Any())
stub("adafruit_connection_manager", get_radio_socketpool=lambda r: _Any(),
     get_radio_ssl_context=lambda r: _Any())
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")

src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read().rstrip()
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)
nk = ns["nk"]

fails = 0


def check(name, cond, extra=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + (("  " + extra) if extra and not cond else ""))
    if not cond:
        fails += 1


import json          # noqa: E402
import tempfile      # noqa: E402
import noknok_alerts as al   # noqa: E402

rpc = ns["rpc"]
ns["gc"] = types.SimpleNamespace(collect=lambda: None, mem_free=lambda: 90000, mem_alloc=lambda: 1)
evs = []
clock = [1000.0]
ns["event"] = lambda m: evs.append("[ 1.00] " + m)
ns["events"] = lambda: list(evs)
ns["log"] = lambda *a, **k: None
ns["set_signal"] = lambda *a: None
ns["_release_conductor"] = lambda: None
ns["time"] = types.SimpleNamespace(sleep=lambda s: clock.__setitem__(0, clock[0] + max(s, 1)),
                                   monotonic=lambda: clock[0], time=lambda: 0)
al.time = types.SimpleNamespace(monotonic=lambda: clock[0], time=lambda: 1766300000)
nk.flush_settings = lambda: None
nk.hard_reset = lambda *a, **k: (_ for _ in ()).throw(HardReset())
kv = {}
st = types.SimpleNamespace(get=lambda k, d=None: kv.get(k, d), stage=lambda k, v: kv.__setitem__(k, v),
                           set=lambda k, v: kv.__setitem__(k, v), delete=lambda k: kv.pop(k, None),
                           backend="nvm")
nk.store = lambda: st
CREDS = {"ssid": "MyHome", "password": "s3cretpw", "product_id": "lamp", "script_url": "u"}
ns["load_wifi_credentials"] = lambda: CREDS
ns["product_script_exists"] = lambda: True
ns["_usb_configured"] = lambda: False
ns["_config_status"] = lambda: {"problems": []}
ns["_capabilities"] = ns["_setup_routes"] = lambda: []
ns["_board_info"] = lambda: {"id": "pico"}
CI, PI, UI = ns["CRASH_NVM_INDEX"], ns["PARK_NVM_INDEX"], ns["USBCRASH_NVM_INDEX"]


def outcome(fn, *a):
    try:
        fn(*a)
        return "returned"
    except HardReset:
        return "hard"
    except Reloaded:
        return "reload"


print("-- codes")
check("code read from an event line", al.code_of("[  1.00 10:00:00] [FW] E12 led x") == "E12")
check("old lines have no code", al.code_of("[ 1.00] [FW]    led uid=1 1.0 -> 1.1  OK") is None
      and al.code_of("[ 1.00] [CFG] Error x") is None)
check("join reasons", [al.join_code(r) for r in ("not_found", "auth", "timeout", "other", "not_saved")]
      == ["E1", "E2", "E7", "E7", "E5"])
f = ["[1] [FW] E12 led uid=aa 1 -> 2  FAIL", "[1] [FW] E11 knob uid=bb refused: x",
     "[1] [CFG] E3 product switch FAILED", "[2] [FW]    led uid=aa 1 -> 2  OK (verified 2)"]
check("a later success removes the alert", [c for c, _ in al.from_events(f)] == ["E11", "E3"])
check("... also for a product switch", al.from_events(["[1] [CFG] E4 product switch FAILED",
                                                       "[2] [CFG] product switched -> x"]) == [])

print("-- WiFi")
for r in (-80, -80, -70, -80, -80):
    al.link_check(0, r)
check("weak only after 3 checks in a row", al.codes() == [])
al.link_check(0, -80)
check("E40 after the third", al.codes() == ["E40"] and al.rssi() == -80)
for r in (-60, -60, -60):
    al.link_check(0, r)
check("gone after 3 good checks", al.codes() == [])
al.link_check(3, None)
check("3 drops: nothing", al.codes() == [])
al.link_check(4, None)
check("4 drops in an hour: E41, and no E40 without rssi", al.codes() == ["E41"])
clock[0] += 3700
al.link_check(4, None)
check("gone an hour later", al.codes() == [])

print("-- crash, strikes, park reason")
d = tempfile.mkdtemp()
nk.console_file = open(os.devnull, "w")
open(os.path.join(d, "product.py"), "w").write("def go():\n    return {}['lamp']\n\n\ngo()\n")
ns["product_script_path"] = lambda: d.replace(os.sep, "/") + "/product.py"
nvm[1:5] = b"\x01\x02\x03\x04"
for n in (1, 2, 3):
    ns["_fit"].clear()
    if n == 3:
        ns["_fit"]["missing"] = {"buzzer": 1}
    Nvm.writes = 0
    r = outcome(ns["run_product"], False)
    check("crash %d: restart, one strike write" % n, r == "reload" and Nvm.writes == 1, "%s %d" % (r, Nvm.writes))
check("event has file:line and E32", "[CRASH] E32 product.py:2 KeyError: 'lamp'  strike 3/3" in evs[-1], evs[-1])
check("record for the app", kv["crash"]["at"] == "product.py:2" and kv["crash"]["missing"] == ["buzzer"]
      and kv["crash"]["count"] == 3, str(kv.get("crash")))
# DEV-452: every missing part, third-party boards too, a type once per missing piece
B1, B2 = {"type": "msa311", "address": "0x62"}, {"type": "veml7700", "address": "0x10"}
for what, fit_res, want in (
        ("one noknok module", {"missing": {"knob": 1}}, ["knob"]),
        ("two of the same type", {"missing": {"led_button": 2}, "boards": []}, ["led_button", "led_button"]),
        ("one third-party board", {"missing": {}, "boards": [B1]}, ["msa311"]),
        ("a mix", {"missing": {"led_button": 2, "buzzer": 1}, "boards": [B2, B1]},
         ["buzzer", "led_button", "led_button", "msa311", "veml7700"]),
        ("nothing", {}, [])):
    ns["_fit"].clear()
    ns["_fit"].update(fit_res)
    ns["_crash_event"]("product", ValueError("x"), 3, d)
    check("missing at the crash: %s" % what, kv["crash"]["missing"] == want, kv["crash"]["missing"])
ns["_fit"].clear()
ns["_fit"]["missing"] = {"buzzer": 1}
ns["_crash_event"]("product", KeyError("lamp"), 3, d)
check("parked, reason module_missing", ns["_device_state"]() == "parked" and ns["_park_reason"]() == "module_missing")
check("other nvm bytes untouched", bytes(nvm[1:5]) == b"\x01\x02\x03\x04")
check("hello.alerts E6 + E10", [r["code"] for r in ns["_alert_rows"]()] == ["E6", "E10"])
check("event line has a real code", al.code_of(evs[-1]) == "E32")

print("-- software restarts keep the strikes")


def start(reason, creds=CREDS):
    """The start-up bookkeeping of _main(), up to the first thing after it."""
    CPU.reset_reason, RT.run_reason = reason, "STARTUP"
    ns["_fast_boot_wanted"] = lambda: False
    ns["_boot_hold_reset_check"] = lambda *a: None
    return outcome(ns["_main"])


start(RR.SOFTWARE)
check("own hard reset keeps 3", ns["_crash_count"]() == 3 and ns["_park_byte"]())
check("boot reason reset", ns["_boot_reason"]() == "reset")
start(RR.POWER_ON)
check("unplugging clears count and reason", ns["_crash_count"]() == 0 and nvm[PI] == 0)
check("boot reason power_on", ns["_boot_reason"]() == "power_on")
RT.run_reason = "RELOAD"
check("boot reason reload", ns["_boot_reason"]() == "reload")
Nvm.writes = 0
ns["_set_crash_count"](0)
check("clearing nothing writes nothing", Nvm.writes == 0)
# DEV-466: a watchdog restart = the product froze = one more strike. Without a product nothing can have frozen.
has_product = ns["product_script_exists"]
for reason, product, want in ((RR.RESET_PIN, True, 0), (RR.WATCHDOG, True, 3), (RR.WATCHDOG, False, 2)):
    nvm[CI] = 0xC2
    ns["product_script_exists"] = lambda product=product: product
    start(reason)
    check("%s, product %s -> %d" % (reason, product, want), ns["_crash_count"]() == want)
ns["product_script_exists"] = has_product

print("-- parked: silence and self-heal")
served = []
rpc.last_request = lambda: served[-1] if served else 0.0
ns["start_app_channel"] = ns["signal_tick"] = lambda: None
ns["get_conductor"] = lambda *a, **k: None


def park(limit, app_every=None):
    """safe_idle until it restarts or `limit` s pass. Returns (outcome, seconds)."""
    t0 = clock[0]

    def pump(network):
        t = clock[0] - t0
        if app_every and t % app_every < 1:
            served.append(clock[0])
        if t > limit:
            raise HardReset()
        return network
    ns["_park_pump"] = pump
    return outcome(ns["safe_idle"], True), clock[0] - t0


ns["_add_strike"](3, 3, False)
del evs[:]
r, t = park(3000)
check("self-heal restart after 10 min", r == "reload" and 600 <= t < 610, "%s %d" % (r, t))
check("strikes kept, still parked", ns["_device_state"]() == "parked" and ns["_park_reason"]() == "script")
check("the next start sees it once", ns["_take_heal"]() and not ns["_take_heal"]())
r, t = park(3000)
check("never a second time in the same park", r == "hard" and t > 3000)
check("one E6 event per park", len([e for e in evs if "E6 parked" in e]) == 1, str(evs))
ns["_add_strike"](3, 2, False)
check("still used up after three more strikes", ns["_park_byte"]() & ns["PARK_HEALED"] and ns["_park_reason"]() == "module_missing")
ns["_set_crash_count"](0)
ns["_add_strike"](3, 3, False)
r, t = park(3000, app_every=300)
check("app requests postpone it", r == "hard")

print("-- pending work goes before parked")
calls = []
ns["connect_wifi"] = lambda *a: True
ns["safe_idle"] = lambda c: (calls.append("park"), (_ for _ in ()).throw(HardReset()))
ns["_park_refetch"] = lambda c: calls.append("refetch")
ns["sync_time_ntp"] = lambda *a, **k: calls.append("work")
ns["check_and_flash_modules"] = lambda m: calls.append("modules")
sys.modules["socketpool"].SocketPool = _Any
ns["_hold_tls_room"] = lambda: None
for n in ("clean_tmp", "ensure_dir"):
    setattr(nk, n, lambda *a: None)
nk.usb_drive_visible = lambda: False
RT.run_reason = "RELOAD"
CPU.reset_reason = RR.SOFTWARE


def boot(heal=False, **store):
    del calls[:]
    kv.clear()
    kv.update(store)
    ns["_set_crash_count"](0)
    ns["_add_strike"](3, 3, False)
    if heal:
        nvm[PI] |= ns["PARK_PENDING"] | ns["PARK_HEALED"]
    outcome(ns["_main"])
    return list(calls)


check("nothing pending: parked at once", boot() == ["park"], str(calls))
check("self-heal pending: look for a changed product, then park", boot(True) == ["refetch", "park"], str(calls))
check("module update due: runs, then parks", boot(ota_due=1) == ["work", "modules", "park"], str(calls))
ns["connect_wifi"] = lambda *a: False
check("offline: parked, no download", boot(True, ota_due=1) == ["park"], str(calls))

print("-- report without secrets")
al._now.clear()
ns["_controls_on"] = lambda: True
ns["_log_secrets"] = lambda: ["s3cretpw", "12345678"]
ns["_log_ring"][:] = ["wifi MyHome ip 192.168.8.134 ok", "code 12345678", "led cdab6afcb8bdef65 fw 2.1.0",
                      "AP AA:BB:CC:DD:EE:FF ch 6"] * 8
evs[:] = ["[ 1.0] [FW] E12 led uid=cdab6afcb8bdef65 2.1.0 -> 2.2.0  FAIL"] * 9
kv["crash"] = {"type": "ValueError", "message": "no route to 10.0.0.7 on MyHome with s3cretpw", "at": "product.py:2"}
rep = ns["_h_report"]({}, {})
text = json.dumps(rep)
for s in ("MyHome", "s3cretpw", "12345678", "192.168", "10.0.0.7", "cdab6afcb8bdef65", "AA:BB"):
    check("not in the report: %s..." % s[:4], s not in text)
check("versions stay readable", "2.1.0 -> 2.2.0" in text and "product.py:2" in text)
check("fits one reply", len(text) <= ns["STATUS_BUDGET"] and rep["events"] and rep["log"], str(len(text)))
ns["_controls_on"] = lambda: False
check("no log lines with the app controls off", ns["_h_report"]({}, {})["log"] == [])

print("-- report, part hardware (DEV-484)")


class NoknokKnob:
    def __init__(self, a, bus): self.address, self.i2c_bus, self.firmware_version = a, bus, "2.4.0"


class NoknokLeds16:
    present, serial, firmware_version = True, "cdabd8f333bcd85b39e339e3", "2.3.0"


HUB = {"format": 1, "pd_state": "contract", "contract_v": 9.0, "contract_a": 2.22, "vin": 8.833, "iin": 0.168, "v5v": 5.115,
       "temp_c": 20.5, "rails": {"bus_a": True, "bus_b": True, "usb": True, "mezz": False, "buck": True},
       "inputs": {"usb_device": True, "mezz_present": False, "mezz_fault": False, "min_set": False, "min_suspended": False,
                  "fixed_set": False}, "faults": [], "warnings": [], "reset_cause": "power_on"}
RING = {"vid": "1209", "pid": "4e4e", "serial": "cdabd8f333bcd85b39e339e3"}
regs = {"a": NoknokKnob(0x0E, "B"), "b": NoknokKnob(0x0F, "B"), "c": NoknokLeds16()}
hub = types.SimpleNamespace(status=lambda: dict(HUB))
cond = types.SimpleNamespace(_registry=regs, picohub=hub, _buses=lambda: [("B", None)], _scan=lambda bus: [0x0E],
                             _FW_GROUPS=(("knob", "knob"),), _USB_FW_GROUPS=(("leds16", "usb_leds_16x"),),
                             _TYPE_TO_MF_KEY={}, knob=[regs["a"]], leds16=[regs["c"]],
                             bootloader_state=lambda m: "old" if m is regs.get("a") else "new")
nk.active_set = lambda: {}
keep = nk.conductor, ns["load_wifi_credentials"]
nk.conductor = lambda: cond
ns["load_wifi_credentials"] = lambda: {"ssid": "MyHome", "password": "s3cretpw",
                                       "module_firmware": {"usb_leds_16x": {}, "knob": {}, "picohub": {}, "display": {}}}
kv["pslot"] = {"opt": ["display"]}
usb = stub("noknok_usb", raw_devices=lambda limit: [RING])
hw = lambda: ns["_h_report"]({"part": "hardware"}, {})
r = hw()
check("power like in status", r["power"] == HUB)
check("USB: powered, detected, device answers", r["usb"] == {"powered": True, "detected": True, "devices": [RING],
                                                            "bootloader": []}, str(r["usb"]))
check("a silent module is marked", r["silent"] == [{"type": "knob", "count": 1}], str(r["silent"]))
check("expected without optional modules and the PicoHub", r["expected"] == ["knob", "usb_leds_16x"], str(r["expected"]))
check("nothing secret", not [s for s in ("MyHome", "s3cretpw") if s in json.dumps(r)])
CPU.reset_reason = RR.WATCHDOG
check("chip restart named", ns["_h_report"]({}, {})["boot"]["reset"] == hw()["boot"]["reset"] == "watchdog")
usb.raw_devices = lambda limit: [dict(RING, pid="4e42")]
check("bootloader of each module (DEV-505)", [m["bl"] for m in ns["_h_report"]({}, {})["modules"]] == ["old", "new", "new"])
check("module in its bootloader", hw()["usb"]["bootloader"] == [RING["serial"]])
check("nothing missing, optional display is not named", hw()["missing"] == [], str(hw()["missing"]))
cond.leds16 = []                                    # parked: noknok_fit did not run at this start, _fit is empty
ns["_fit"].clear()
usb.raw_devices = lambda limit: [dict(RING, serial="f" * 24)] * limit
regs.update({str(i): NoknokKnob(0x0F, "B") for i in range(6)})
check("missing named", hw()["missing"] == [{"type": "usb_leds_16x", "count": 1}])
check("worst case stays in one TCP segment", len(json.dumps(hw())) <= ns["STATUS_BUDGET"] and hw()["usb"]["more"], str(len(json.dumps(hw()))))


def boom(*a): raise OSError("bus")


hub.status = usb.raw_devices = boom
r = hw()
check("hub and USB list do not answer: still a reply", r["power"] == {"error": "bus"} and r["usb"] == {
    "powered": None, "detected": None, "devices": None, "bootloader": []}, str(r["usb"]))
nk.conductor = lambda: None
ns["load_wifi_credentials"] = lambda: None
del sys.modules["noknok_usb"]
r = hw()
check("in setup before the search: expected unknown", r["expected"] is None and r["power"] is None and r["silent"] == [])
check("without part: the reply as before", "versions" in ns["_h_report"]({}, {}) and "power" not in ns["_h_report"]({}, {}))
nk.conductor, ns["load_wifi_credentials"] = keep

print("\n%s" % ("%d FAILED" % fails if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
