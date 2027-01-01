# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev409_orders.py - DEV-409, tier S (host Python, simulated clock): when an update is installed,
# and what a factory reset clears.
#   timed    - now, later, missed while unplugged, no date, no network, 3 attempts, power cut
#   auto     - 6-month check, night window with a random start, in use, switch off, old brain (D-050)
#   rpc      - updates.get / updates.set: values checked, nothing half saved
#   boot     - a due order takes the full start, installs the product, keeps WiFi and settings
#   reset    - every saved item against the "Saved items" table (architecture lifecycle-target.md)
#   switch   - a product switch as factory reset, only with NOKNOK_SWITCH_RESETS = 1
# Run from the repo root:   python -I tools/test_dev409_orders.py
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
import types
import zlib

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m


for name in ("busio", "digitalio", "socketpool", "ssl", "adafruit_requests"):
    stub(name)
stub("board", board_id="raspberry_pi_pico2_w")
stub("microcontroller", nvm=bytearray(4096), cpu=types.SimpleNamespace(uid=bytes(range(8)), temperature=25.0))
stub("supervisor", reload=lambda: None, runtime=_Any())
radio = types.SimpleNamespace(ap_active=False, connected=True)
stub("wifi", radio=radio)
stub("adafruit_connection_manager")
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")

# DEV-439: the test's own data folder (hostfs, above, blocks the PC's own).
root = tempfile.mkdtemp().replace("\\", "/")
import noknok as nk               # noqa: E402  (real file)

nk.DATA_DIR = root + "/data"
os.makedirs(nk.DATA_DIR)
nk.Conductor.ROLES_FILE = nk.DATA_DIR + "/noknok_roles.json"
nk.Conductor._RESET_FILES = (nk.DATA_DIR + "/wifi.json", nk.DATA_DIR + "/product.py", nk.Conductor.ROLES_FILE)

import noknok_main as nm          # noqa: E402  (real file)
import noknok_install as ni       # noqa: E402

nm._LEGACY_WIFI_FILE = root + "/wifi.json"      # the old place in the root of the drive
import noknok_orders as no        # noqa: E402
ENV, events, restarts, resets = {}, [], [], []
nk.env = lambda k, d=None: ENV.get(k, d)
nk._print = nm.log = lambda *a, **k: None
nm.event = events.append
CLK = types.SimpleNamespace(now=0, mono=1000.0)
nm.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: CLK.mono, time=lambda: CLK.now)
nk.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: CLK.mono)
nm._free_tls_room = lambda: None
nm.supervisor.reload = lambda: restarts.append(1)
nm._release_conductor = lambda: None
nk.flush_settings = lambda: None
nk.hard_reset = lambda *a: None
nm.rpc.defer = lambda fn: fn()


class _W:
    def __enter__(self): return self
    def __exit__(self, *a): return False


nk.writable = _W
nk.ensure_dir = lambda p: os.makedirs(p.rsplit("/", 1)[0], exist_ok=True)
ni.SLOTS = (root + "/p0", root + "/p1")
nk.write_json_atomic = lambda p, v: True
st = nk.store()
fails = 0
DAY = 86400
T0 = 1800000000 // DAY * DAY + 12 * 3600          # noon UTC
YEAR = 365 * DAY


def check(name, cond, extra=""):
    global fails
    print("  %-78s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    fails += not cond


def image(on):
    sys.modules.pop("noknok_image", None)
    if on:
        stub("noknok_image", FROZEN=True)


def orders(**kw):
    st.set("orders", kw)


def get(what="product"):
    return (st.get("orders") or {}).get(what)


print("timed orders")
orders(product={"to": "1.2.0", "at": T0 + 100}, ok=T0)
check("not yet: waits exactly until its time", no.tick(T0, False, 0) == (False, 100))
check("the date is unknown: nothing happens", no.tick(None, False, 0) == (False, 60) and not get().get("due"))
check("its time: due, restart", no.tick(T0 + 100, False, 0)[0] and get()["due"] == 1)
check("  ...also while the product is in use (the customer chose the time)",
      orders(product={"to": "1.2.0", "at": T0}, ok=T0) is None and no.tick(T0, True, 0)[0])
orders(product={"to": "1.2.0", "at": T0}, ok=T0)
check("missed while unplugged: due as soon as the date is known", no.tick(T0 + 9 * DAY, False, 0)[0])
no.later()
check("no network at the start: waits, loses no attempt", not get().get("due") and "n" not in get() and not no.due())
r = no.tick(T0 + 9 * DAY, False, 0)
check("  ...tries again an hour later, not at once", r[0] is False and get()["at"] == T0 + 9 * DAY + 3600)
check("  ...then it is due", no.tick(T0 + 9 * DAY + 3600, False, 0)[0])
t = T0 + 10 * DAY
res = []
for i in range(3):
    no.tick(t, False, 0)
    o = no.begin("product", t)
    res.append((o["n"], no.end("product", False, "no internet", t)))
    t += 3600
check("three failed attempts, an hour apart, then dropped", res == [(1, "retry"), (2, "retry"), (3, "dropped")] and get() is None, res)
check("  ...the app can read why", no.report()["last"] == ["product", "dropped", "no internet"])
orders(product={"to": "1.2.0", "at": 0, "due": 1}, ok=T0)
cuts = [no.begin("product", T0) is not None for _ in range(4)]
orders(product={"to": "1.2.0", "at": 0, "due": 1}, ok=T0)
no.begin("product", T0)
nk._store = None                                 # read the saved copy, as after a power cut
check("the attempt is saved before the work starts", nk.store().get("orders")["product"]["n"] == 1)
nk._store = st
orders()
check("power cut during the attempt, three times: the fourth start drops it", cuts == [True] * 3 + [False] and get() is None, cuts)
orders(product={"to": "1.2.0", "at": T0}, release={"to": "2.1.0", "at": T0}, ok=T0)
no.tick(T0, False, 0)
check("both due: the release first", no.due() == ["release", "product"])
real_save, no.save = no.save, lambda rec: False
orders(product={"to": "1.2.0", "at": T0}, ok=T0)
check("cannot save: no restart loop", no.tick(T0, False, 0)[0] is False)
no.save = real_save

print("automatic updates (D-050)")
NIGHT = T0 // DAY * DAY + 200 * DAY + 2 * 3600    # 02:00 UTC, more than 6 months later


def auto(now, in_use=False, pick=0, tz=0, img=True, switch=True, **more):
    image(img)
    st.delete("auto_update") if switch else st.set("auto_update", 0)
    rec = dict({"ok": T0}, **more)
    if tz is not None:
        rec["tz"] = tz
    st.set("orders", rec)
    return no.tick(now, in_use, pick)


check("6 months without a check, at night: due", auto(NIGHT)[0] and get() == {"to": None, "at": NIGHT, "auto": 1, "due": 1}, get())
check("6 months not over: nothing", not auto(T0 + 181 * DAY)[0] and get() is None)
r = auto(NIGHT - 14 * 3600)
check("at noon: waits, looks again after 6 hours at most", r == (False, 6 * 3600) and not get().get("due"), r)
check("  ...at 01:59 it waits one minute", auto(NIGHT - 60) == (False, 60))
check("05:00 is too late", not auto(NIGHT + 3 * 3600)[0] and auto(NIGHT + 3 * 3600 - 1)[0])
starts = [no.night_start(p) for p in range(256)]
check("random start between 02:00 and 04:30", (min(starts), max(starts)) == (7200, 16200) and len(set(starts)) == 256)
check("  ...a brain with a later start waits for it", auto(NIGHT, pick=255) == (False, 9000) and auto(NIGHT + 9000, pick=255)[0])
check("local time counts: UTC+2 starts at 00:00 UTC", auto(NIGHT - 7200, tz=120)[0] and not auto(NIGHT + 3 * 3600 - 1, tz=120)[0])
check("  ...and UTC-5 at 07:00 UTC", auto(NIGHT + 5 * 3600, tz=-300)[0] and not auto(NIGHT, tz=-300)[0])
check("in use: asks again in 10 minutes", auto(NIGHT, in_use=True) == (False, 600))
check("local time unknown: never", not auto(NIGHT, tz=None)[0] and get() is None)
check("brain software on the drive (every brain today): never", not auto(NIGHT, img=False)[0] and get() is None)
check("switch off: never", not auto(NIGHT, switch=False)[0] and get() is None)
A = {"to": "1.2.0", "at": T0, "auto": 1}
check("an automatic order of the app waits for the night too", not auto(T0, product=dict(A))[0] and auto(NIGHT, product=dict(A))[0])
auto(NIGHT, product=dict(A, due=1), switch=False)
check("switched off after it became due: dropped at the start", no.begin("product", NIGHT) is None and get() is None)
auto(NIGHT, product=dict(A, due=1), img=False)
check("  ...the same on a brain without the new image", no.begin("product", NIGHT) is None)
auto(NIGHT)
no.begin("product", NIGHT)
check("a failed automatic try is not repeated", no.end("product", False, "x", NIGHT) == "dropped" and not no.tick(NIGHT + DAY, False, 0)[0] and get() is None)
check("  ...the next one comes after 7 days", no.tick(NIGHT + 7 * DAY, False, 0)[0])
no.begin("product", NIGHT)
no.end("product", True, "", NIGHT)
check("a good one starts the 6 months again", not no.tick(NIGHT + 181 * DAY, False, 0)[0] and st.get("orders")["ok"] == NIGHT)
st.delete("orders")
no.tick(NIGHT, False, 0)
check("a new brain counts from its first date, no update on day one", st.get("orders")["ok"] == NIGHT and get() is None)
print("times saved while the clock was wrong (DEV-471)")
FAR = T0 + 35 * YEAR                              # 2062
check("last automatic try in the future: counts as none, due", auto(NIGHT, **{"try": FAR})[0] and "try" not in st.get("orders"))
check("  ...a try two days ago still counts", not auto(NIGHT, **{"try": NIGHT - 2 * DAY})[0] and get() is None)
check("automatic order the brain made in the future: due now", auto(NIGHT, product={"to": None, "at": FAR, "auto": 1})[0])
check("next attempt set in the future: due now", auto(NIGHT, product={"to": "1.2.0", "at": FAR, "n": 1})[0])
check("  ...a normal one keeps its hour", auto(NIGHT, product={"to": "1.2.0", "at": NIGHT + 3600, "n": 1}) == (False, 3600))
check("the customer's own date stays", not auto(NIGHT, product={"to": "1.2.0", "at": FAR})[0] and get()["at"] == FAR)
check("  ...also with auto", not auto(NIGHT, product=dict(A, at=FAR))[0] and get()["at"] == FAR)
nm._rtc_synced = True
CLK.now = FAR
nm._mark_ota_checked()
check("daily module check marked in 2062: not due there", nm._last_ota_check() == FAR and not nm._ota_check_due())
due = []
for days in (0, 1, 30, 3650):
    CLK.now = T0 + days * DAY
    due.append(nm._ota_check_due())
check("  ...with the right clock due at once, and later", due == [True] * 4, due)
CLK.now = T0
nm._mark_ota_checked()
check("  ...after that check: quiet for a day", not nm._ota_check_due())
CLK.now = T0 + DAY - 1
check("  ...still at 23:59:59", not nm._ota_check_due())
CLK.now = T0 + DAY
check("  ...due after 24 h", nm._ota_check_due())
st.set("auto_update", 0)
CLK.now = T0 - DAY
check("switched off: a time in the future does not switch it on", not nm._ota_check_due())
nm._rtc_synced = False
nm.microcontroller.nvm[1:5] = bytes(4)
image(False)
st.delete("auto_update")

print("updates.get / updates.set")
ENV["NOKNOK_APP_CONTROLS"] = "1"
nm.register_ops()
disp = nm.rpc.dispatcher()


def call(op, **args):
    return disp.dispatch({"id": 1, "op": op, "args": args})


st.delete("orders")
r = call("updates.get")
check("fresh brain: automatic on, but not possible here", (r["auto"], r["auto_possible"], r["product"]) == (True, False, None), r)
r = call("updates.set", product={"to": "1.2.0", "at": T0 + DAY}, utc_offset=60, checked=T0)
check("order for tomorrow: stored, no restart", r["ok"] and get() == {"to": "1.2.0", "at": T0 + DAY} and not restarts, r)
before = json.dumps(st.get("orders"))
for bad in ({"product": {"to": "newest"}}, {"product": {"at": 5}}, {"product": {"to": "1.2.0", "at": -1}}, {"product": "1.2.0"},
            {"product": {"to": "1.2.0", "at": True}}, {"auto": 1}, {"utc_offset": 5000}, {"checked": 5},
            {"release": {"to": "newest"}}, {"product": {"to": "1.2.0", "auto": True}},
            {"utc_offset": 0, "product": {"to": "x"}}):
    r = call("updates.set", **bad)
    check("refused, nothing changed: %s" % json.dumps(bad)[:44], r["ok"] is False and json.dumps(st.get("orders")) == before, r)
check("cancel", call("updates.set", product=None)["product"] is None and get() is None)
r = call("updates.set", product={"to": "1.2.0"})
check("now: due at once, restart", r.get("rebooting") and restarts == [1] and nm._orders_due(), r)
st.delete("orders")
r = call("updates.set", auto=False)
check("switch off is stored", r["auto"] is False and st.get("auto_update") == 0)
nm._rtc_synced = True
nm.microcontroller.nvm[1:5] = T0.to_bytes(4, "little")
CLK.now = T0 + 3 * DAY
check("  ...and stops the daily module update", nm._ota_check_due() is False)
nm._rtc_synced = False
check("  ...also without a date", nm._ota_check_due() is False)
nm.microcontroller.nvm[1:5] = bytes(4)
check("  ...but not the one after setup or asked for by the customer", nm._ota_check_due() is True)
nm._rtc_synced = True
nm.nk.set_time_source("ntp")       # DEV-399: orders look at nk.time_valid()
nm.microcontroller.nvm[1:5] = T0.to_bytes(4, "little")
check("switch on: the daily module update is back", call("updates.set", auto=True)["auto"] is True and nm._ota_check_due())
del ENV["NOKNOK_APP_CONTROLS"]

print("running brain")
nm._orders_pick = 0
restarts.clear()


def service(after=0):
    CLK.mono += after
    nm._orders_tick()
    return len(restarts)


nm._orders_next = 0
orders(ok=T0)
service()
check("nothing ordered, old brain: looks again after 6 hours, code not kept", nm._orders_next - CLK.mono > 21000 and "noknok_orders" not in sys.modules)
sys.modules["noknok_orders"] = no
orders(product={"to": "1.2.0", "at": CLK.now + 500}, ok=T0)
nm._orders_next = 0
check("timed order: no restart before its time", service() == 0)
CLK.now += 500
check("  ...restart at its time", service(500) == 1 and nm._orders_due())
sys.modules["noknok_orders"] = no
nk._used_until = 0.0
check("nobody uses the product", nk.in_use() is False)
knob = nk.NoknokKnob.__new__(nk.NoknokKnob)
knob._read_raw = lambda n: bytes([0, 5, 0, 0])
knob.read()
check("a knob that is only read is not in use", nk.in_use() is False)
knob._read_raw = lambda n: bytes([0, 5, 1, 0])
knob.read()
check("a turned knob is, for 30 minutes", nk.in_use() and CLK.mono + 1799 < nk._used_until <= CLK.mono + 1800)
nk._used_until = 0.0
nk.in_use(3600)
nk.in_use(60)
check("a product can say it is in use; the longer time counts", nk._used_until == CLK.mono + 3600)

print("boot")
SRC, FILE = ni.POC_MAIN + "manifests/lamp.json", ni.POC_MAIN + "scripts/lamp.py"
WEB = {}


class Web:
    def get(self, url, timeout=0):
        data = WEB.get(url)
        return types.SimpleNamespace(status_code=404 if data is None else 200, headers={}, close=lambda: None,
                                     iter_content=lambda chunk_size=1: (data[i:i + chunk_size] for i in range(0, len(data), chunk_size)))


nm._session = lambda: (Web(), None)
nm._need_tls_run = lambda why: None


def publish(version, floors=None, pid="lamp-v1"):
    body = ("print('lamp %s')\n" % version).encode()
    WEB[FILE] = body
    WEB[SRC] = json.dumps({"id": pid, "version": version, "module_firmware": floors or {"knob": {"min": "2.0.0"}}, "files": [
        {"dest": "product.py", "url": FILE, "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}]}).encode()


CREDS = {"ssid": "Home", "password": "test-only", "script_url": FILE, "module_firmware": {"knob": {"min": "2.0.0"}},
         "product_id": "lamp-v1", "manifest_url": SRC}
publish("1.1.0")
nm.install_product(SRC)
st.set("wifi", dict(CREDS))
st.set("settings", {"color": 7})
nm.product_script_exists = lambda: True
nm._crash_count = lambda: 0
orders(ok=T0)
check("nothing due: fast start", nm._fast_boot_wanted())
orders(product={"to": "1.2.0", "at": 0, "due": 1}, ok=T0)
check("order due: full start", not nm._fast_boot_wanted())
slot = dict(st.get("pslot"))
nm._run_orders(dict(CREDS))
check("ordered version not published yet: old product stays, tried again later",
      st.get("pslot") == slot and get()["at"] == CLK.now + 3600 and "not published yet" in events[-1], events[-1])
publish("1.2.0", {"knob": {"min": "2.4.0"}})
orders(product={"to": "1.2.0", "at": 0, "due": 1}, ok=T0)
creds = nm._run_orders(dict(CREDS))
check("installs the ordered version", st.get("pslot")["ver"] == "1.2.0" and get() is None and "installed" in events[-1], events[-1])
check("  ...WiFi and settings stay", st.get("wifi")["ssid"] == "Home" and st.get("settings") == {"color": 7})
check("  ...the new module versions count at once", creds["module_firmware"] == {"knob": {"min": "2.4.0"}} and nm._ota_check_due())
publish("1.3.0", pid="other-v1")
orders(product={"to": "1.3.0", "at": 0, "due": 1}, ok=T0)
nm._run_orders(creds)
check("a manifest of another product is refused", st.get("pslot")["ver"] == "1.2.0" and "another product" in events[-1], events[-1])
WEB.clear()
orders(product={"to": "1.3.0", "at": 0, "due": 1}, ok=T0)
nm._run_orders(creds)
check("server away: old product stays", st.get("pslot")["ver"] == "1.2.0" and get()["n"] == 1)
orders(release={"to": "2.1.0", "at": 0, "due": 1}, ok=T0)
nm._run_orders(creds)
check("release order, server away: fails cleanly", "release record" in events[-1] and get("release")["n"] == 1, events[-1])
import noknok_update as nu        # noqa: E402
real_get, nu.get = nu.get, lambda env, to: (True, "release " + to)
orders(release={"to": "2.1.0", "at": 0, "due": 1}, ok=T0)
nm._run_orders(creds)
check("  ...all parts here: installed after a restart (test_dev396_update.py)", get("release")["got"] and nm._release_got() and restarts, get("release"))
nu.get = real_get

print("product switch")
nm._pair_paired = lambda: True
nk.factory_reset = (lambda real: (setattr(nk, "_real_reset", real), lambda delay=0: resets.append(1))[1])(nk.factory_reset)
S = dict(script_url=FILE, module_firmware=None, product_id="next-v1", manifest_url=SRC)
r = nm._do_provision(None, None, **S)
check("default: WiFi stays, hello.switch_resets false", r["mode"] == "switch" and not resets and nm._h_hello({}, {})["switch_resets"] is False, r)
st.delete("switch")
ENV["NOKNOK_SWITCH_RESETS"] = "1"
r = nm._do_provision(None, None, **S)
check("NOKNOK_SWITCH_RESETS = 1: factory reset, hello says so", r["mode"] == "reset" and resets == [1]
      and not st.get("switch") and nm._h_hello({}, {})["switch_resets"] is True, r)
nm._pair_paired = lambda: False
r = nm._do_provision(None, None, **S)
check("  ...not for a phone that is not paired", r.get("error") == "controls off" and resets == [1], r)
nk.factory_reset = nk._real_reset

print("factory reset, item by item")
GONE = ("wifi", "roles", "settings", "device_settings", "pslot", "active", "unsigned_ok", "orders", "auto_update", "switch",
        "crash", "ota_due", "pair", "thirdparty", "unconfirmed", "fit_tried", "fit_update", "clock_offset", "inst")
KEPT = ("state", "release", "sigkeys", "events", "usb", "pins")
for k in GONE + KEPT:
    st.set(k, {"x": 1})
nvm = nm.microcontroller.nvm
nvm[0:5], nvm[6], nvm[23] = bytes([0xC3]) + T0.to_bytes(4, "little"), 0x55, 0xA3
nk.remove = lambda *f: len(f)
nk.hard_reset = lambda *a: None
nk.conductor = lambda: None
nk.factory_reset()
for k in GONE:
    check("deleted: %s" % k, st.get(k) is None)
for k in KEPT:
    check("kept: %s" % k, st.get(k) == {"x": 1})
check("crash count, last update check and park reason are back to zero", bytes(nvm[0:5]) == bytes(5) and nvm[23] == 0)
check("other bytes are untouched", nvm[6] == 0x55)
check("automatic updates are on again", no.auto_on())
check("nothing was opened or written in the PC's own /data", not hostfs.hits, "%d times" % len(hostfs.hits))
shutil.rmtree(root, ignore_errors=True)
print("\n%s (%d failures)" % ("FAIL" if fails else "ALL PASS", fails))
sys.exit(1 if fails else 0)
