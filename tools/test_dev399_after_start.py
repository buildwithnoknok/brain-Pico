# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev399_after_start.py - DEV-399 (T10), tier S (host Python, simulated clock): after the product starts.
#   date       - not valid at power-on; valid after NTP or the app's time.set; internet time wins;
#                invalid again after a power cut; update orders wait for a valid date (also the app's)
#   newcomers  - a module that is not part of the product is reported exactly once, also over
#                three more starts; not on the learning boot; replacements and role holders are not new
#   join       - a brain that was never online tries again after 5, 10, 20, 40, then 60 s (was 30 s)
#   hello      - carries time and newcomers
# The S3 join pause (CircuitPython connect() ignores its timeout) is a bench item, not covered here.
# Run from the repo root:   python -I tools/test_dev399_after_start.py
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
RTC_SET = []


class _RTC:
    def __setattr__(self, k, v):
        RTC_SET.append(v)


stub("rtc", RTC=_RTC)

import noknok_main as nm          # noqa: E402  (real file)
import noknok as nk               # noqa: E402
import noknok_install as ni       # noqa: E402
import noknok_orders as no        # noqa: E402
ENV, events, restarts, resets = {}, [], [], []
nk.env = lambda k, d=None: ENV.get(k, d)
nk._print = nm.log = lambda *a, **k: None
nm.event = events.append
CLK = types.SimpleNamespace(now=0, mono=1000.0)
nm.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: CLK.mono, time=lambda: CLK.now,
                                localtime=lambda t=None: t)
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
root = tempfile.mkdtemp().replace("\\", "/")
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
    print("  %-72s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    fails += not cond


ENV["NOKNOK_APP_CONTROLS"] = "1"
nm.register_ops()
disp = nm.rpc.dispatcher()


def call(op, **args):
    return disp.dispatch({"id": 1, "op": op, "args": args})


def power_cut():
    """A new VM: RAM state gone, the Store (nvm) kept."""
    global st
    nk.set_time_source(None)
    nm._rtc_synced = False
    nk._store = None
    st = nk.store()


print("date on every brain")
power_cut()
CLK.now = 946684800                                   # the RTC after power-on: year 2000
r = call("hello")
check("power-on: date not valid", r["time"] == {"valid": False, "source": None, "utc": None}, r.get("time"))
check("time.set is a core op (also without app controls)", "time.set" in disp.ops())
check("bad time refused", call("time.set", utc="noon").get("error") == "bad time")
check("year 2000 refused", call("time.set", utc=946684800).get("error") == "bad time")
CLK.now = T0                                          # what the RTC holds after the set
r = call("time.set", utc=T0)
check("app time: applied, valid, source app", r.get("applied") is True and r["time"]["valid"]
      and r["time"]["source"] == "app" and RTC_SET[-1] == T0, r)
nm._rtc_synced = True
nk.set_time_source("ntp")                             # what sync_time_ntp() does after a join
n = len(RTC_SET)
r = call("time.set", utc=T0 + 999)
check("internet time wins: the app's time is not applied", r.get("applied") is False
      and len(RTC_SET) == n and r["time"]["source"] == "ntp", r)
check("bad utc_offset refused (nothing applied)", call("time.set", utc=T0, utc_offset=900).get("error") == "bad utc_offset")
st.delete("orders")
r = call("time.set", utc=T0, utc_offset=60)
check("utc_offset saved for the night window (also when internet time wins)", (st.get("orders") or {}).get("tz") == 60, st.get("orders"))
writes = []
_set = st.set
st.set = lambda k, v, *a, **kw: (writes.append(k), _set(k, v, *a, **kw))[1]
call("time.set", utc=T0, utc_offset=60)
st.set = _set
check("same utc_offset again: no Store write", "orders" not in writes, writes)
st.delete("orders")
power_cut()
check("after a power cut: not valid until internet or app", not nk.time_valid() and call("hello")["time"]["valid"] is False)

src = open(os.path.join(HERE, "..", "software", "noknok_main.py"), encoding="utf-8").read()
fn = src.split("def _ntp_result", 1)[1].split("\ndef ", 1)[0]
check("_ntp_result marks the date valid (source ntp)", 'nk.set_time_source("ntp")' in fn)

print("update orders wait for a valid date")
restarts.clear()
st.set("orders", {"product": {"to": "1.2.0", "at": T0 - 60}, "ok": T0})
CLK.now = T0
nm._orders_next = 0
nm._orders_tick()
check("no valid date: an order whose time has come does not restart", not restarts)
call("time.set", utc=T0)
nm._orders_tick()                                     # time.set looked again at once (_orders_next = 0)
check("date from the app (no internet): the order restarts the brain", restarts == [1], restarts)
st.delete("orders")
power_cut()

print("newcomers (H6)")


class FakeC:
    def __init__(self, uids, unknown=None, roles=None):
        self._registry = {u: object() for u in uids}
        self._unknown = dict(unknown or {})
        self._roles = roles or {}

    def _roles_map(self):
        return dict(self._roles)

    def _state_map(self):
        return st.get("state") or {}


st.delete(nk.ACTIVE_KEY)
st.delete(nk.NEWCOMERS_KEY)
st.set("state", {"k1": {"type": 2}, "b1": {"type": 1}, "n1": {"type": 3}, "r1": {"type": 3}})
c = FakeC(["k1", "b1"])
check("learning boot (no active set yet): nobody is new", nk.report_newcomers(c) == [])
st.set(nk.ACTIVE_KEY, {"m": {"k1": [2, "i2c"], "b1": [1, "i2c"]}, "i2c": 1})
check("only product modules: nobody is new", nk.report_newcomers(FakeC(["k1", "b1"])) == [])
ev0 = len(events)
seen = []
for start in range(4):
    nk._store = None
    st = nk.store()
    nm._h6_done = False
    CLK.mono = 1000.0
    nm.nk.conductor = lambda: FakeC(["k1", "b1", "n1"], unknown={"x9": {"type": 0x42}})
    nm._service = nm._service                         # the real servicing slot runs H6 once
    nm.rpc.service = lambda *a, **k: None
    nm._link_alerts = lambda: None
    nm._service()
    nm._service()
    seen.append(len(events) - ev0)
check("a newcomer (and an unknown type) reported once, also over 3 more starts",
      seen == [2, 2, 2, 2] and all("not part of your product" in e for e in events[ev0:]), seen)
r = call("hello")
check("hello.newcomers lists them", sorted(x["uid"] for x in r["newcomers"]) == ["n1", "x9"], r["newcomers"])
st.set("unconfirmed", {"r1": ["k9", 3]})
check("a replacement (DEV-389) is not new", ("r1", 3) not in nk.newcomers(FakeC(["k1", "b1", "r1"])))
check("a role holder is not new", nk.newcomers(FakeC(["k1", "b1", "q1"], roles={"knob": "q1"})) == [])
check("factory reset forgets them", nk.NEWCOMERS_KEY in nk.Conductor._RESET_KEYS)

print("WiFi join: first retries sooner on a brain that was never online")
rpc = nm.rpc
radio.connected = False
tries = []
radio.ipv4_address = None
radio.connect = lambda *a, **k: (tries.append(k.get("timeout")), (_ for _ in ()).throw(TimeoutError()))
rpc._link.update(rejoins=0, backoff=rpc.LINK_CHECK_S, retry_at=0.0, next=0.0)
rpc.set_wifi_credentials("Home", "test-only", 80)
pauses, t = [], 0.0
for _ in range(400):
    before = rpc._link["retry_at"]
    rpc._watch_link(t)
    if rpc._link["retry_at"] != before:
        pauses.append(round(rpc._link["retry_at"] - t))
    t += 0.5
check("pauses 5, 10, 20, 40, then 60 s", pauses[:6] == [5, 10, 20, 40, 60, 60], pauses[:6])
check("every try is a kick (0.5 s budget)", tries and set(tries) == {rpc.LINK_KICK_S}, set(tries))
check("second try within 6 s of the first (app link well within 20 s)", pauses[0] <= 6)
rpc._link.update(rejoins=0, backoff=rpc.LINK_CHECK_S, was_up=True)
radio.connected = True
rpc.set_wifi_credentials("Home", "test-only", 80)
check("a brain that is online keeps the 30 s rhythm for later drops", rpc._link["backoff"] == rpc.LINK_CHECK_S)
radio.connected = True; radio.ipv4_address = "0.0.0.0"
check("ESP32-S3: connected but no DHCP address yet (0.0.0.0) is not up", rpc._radio_up() is False)
radio.ipv4_address = "192.168.8.134"
check("connected with an address is up", rpc._radio_up() is True)

print("After the join: an NTP timeout does not mark the update check due")
nm.ntp_start = lambda done, force=False: done(nm._rtc_synced)     # DEV-465: the lookup ends at once, here
nm._mdns_wanted = lambda: False
class _Pool:
    def SocketPool(self, *a): return None
nm.socketpool = _Pool()
st = nk.store()
st.set(nm.OTA_DUE_KEY, None)
nm._rtc_synced = False
nm._after_join()
check("no NTP: the next boot stays on the fast path", not st.get(nm.OTA_DUE_KEY), st.get(nm.OTA_DUE_KEY))
nm._rtc_synced = True
_orig_due = nm._ota_check_due
nm._ota_check_due = lambda: True
nm._after_join()
check("NTP and check due: the next boot takes the full path", st.get(nm.OTA_DUE_KEY) == 1, st.get(nm.OTA_DUE_KEY))
nm._ota_check_due = _orig_due
st.set(nm.OTA_DUE_KEY, None)

print("\n%s" % ("ALL PASS (0 failures)" if not fails else "FAIL (%d failures)" % fails))
sys.exit(1 if fails else 0)
