# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev370_manual_clock.py - DEV-370, tier S (host Python, no hardware).
# Manual time FALLBACK in noknok_clock 1.1.0:
#   1. source: "none" before any time, "ntp" when seeded by the boot sync.
#   2. set_manual(): sets the RTC and source "manual" without NTP; refused while the source is
#      "ntp"; out-of-range times raise.
#   3. the next good NTP re-sync replaces a manual time (source back to "ntp").
#   4. set_local(): a local wall time (knob menu) lands on the right UTC, winter and summer.
#   5. /rpc ops clock.get / clock.set registered by clock() in a (fake) brain; bad utc -> RpcError.
#
# Run from the repo root:   python -I tools/test_dev370_manual_clock.py

import os, sys, types, time, calendar

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))

fails = 0
def check(name, cond, extra=""):
    global fails
    print("  %-66s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    if not cond:
        fails += 1

import noknok_clock as nk

# A fake RTC: time.time() follows what _set_rtc() wrote.
_rtc = [946684800]                       # 2000-01-01, the never-set Pico RTC
nk.time = types.SimpleNamespace(time=lambda: _rtc[0], monotonic=time.monotonic,
                                localtime=time.gmtime)
nk._gmtime = time.gmtime
def _fake_set(utc):
    _rtc[0] = utc
nk._set_rtc = _fake_set

U = lambda *a: calendar.timegm(a + (0,) * (6 - len(a)))
NOW = U(2026, 12, 11, 6, 38)

print("1. source")
ck = nk.Clock()
check("no time at power-on -> source none", ck.source == "none" and ck.now() is None)
check("seeded by the boot sync -> source ntp", nk.Clock(synced_at=1.0).source == "ntp")

print("2. set_manual")
check("set_manual without NTP applies", ck.set_manual(NOW) is True)
check("RTC written, source manual", _rtc[0] == NOW and ck.source == "manual")
check("local cet shows 07:38 (winter, UTC+1)", ck.hm(zone="cet") == (7, 38))
check("a second manual set is allowed", ck.set_manual(NOW + 60) and _rtc[0] == NOW + 60)
for bad in (0, 1000, nk.Clock.MAX_UTC + 1):
    try:
        ck.set_manual(bad); ok = False
    except ValueError:
        ok = True
    check("out of range raises (%d)" % bad, ok)
ntp = nk.Clock(synced_at=1.0)
_rtc[0] = NOW
check("refused while source is ntp (fallback, not override)",
      ntp.set_manual(NOW + 3600) is False and _rtc[0] == NOW and ntp.source == "ntp")

print("3. NTP replaces a manual time")
ck.set_syncer(lambda timeout: True)
check("good re-sync -> source ntp", ck.resync() and ck.source == "ntp")
check("after that a manual set is refused", ck.set_manual(NOW) is False)
bad = nk.Clock(); bad.set_manual(NOW); bad.set_syncer(lambda t: False)
check("a failed re-sync keeps the manual time", not bad.resync() and bad.source == "manual")

print("4. set_local (knob menu)")
c = nk.Clock(); _rtc[0] = 946684800
check("no date known: 07:15 cet", c.set_local(7, 15, "cet") and c.hm(zone="cet") == (7, 15))
_rtc[0] = U(2026, 12, 11, 22, 50)        # 23:50 local on 11 Dec
c = nk.Clock(); c.set_local(23, 59, "cet")
t = c.local(zone="cet")
check("keeps today's local date (11 Dec 23:59)", (t.tm_mday, t.tm_hour, t.tm_min) == (11, 23, 59))
_rtc[0] = U(2026, 7, 1, 12, 0)           # summer
c = nk.Clock(); c.set_local(6, 30, "cet")
check("summer: 06:30 cet = 04:30 UTC", _rtc[0] == U(2026, 7, 1, 4, 30))
_rtc[0] = U(2026, 7, 1, 20, 0)          # 13:00 in California
c = nk.Clock(); c.set_local(6, 30, "us_p")
check("us_p summer: 06:30 = 13:30 UTC", c.hm(zone="us_p") == (6, 30) and _rtc[0] == U(2026, 7, 1, 13, 30))

print("5. /rpc ops")
class RpcError(Exception):
    def __init__(self, code, detail=None):
        super().__init__(code); self.code = code
class Disp:
    def __init__(self): self.ops = {}
    def register(self, op, fn): self.ops[op] = fn
D = Disp()
sys.modules["noknok_rpc"] = types.SimpleNamespace(dispatcher=lambda: D, RpcError=RpcError, defer=lambda f: None)
logs = []
sys.modules["noknok_main"] = types.SimpleNamespace(_rtc_synced_at=None, service_tasks=[], log=logs.append)
nk._clock = None
_rtc[0] = 946684800
clk = nk.clock()
check("clock() registers clock.get and clock.set", set(D.ops) == {"clock.get", "clock.set"})
check("clock.get before any time", D.ops["clock.get"]({}, {}) == {"utc": None, "source": "none"})
r = D.ops["clock.set"]({"utc": NOW}, {})
check("clock.set applies", r == {"utc": NOW, "source": "manual", "applied": True}, str(r))
check("logged once", len(logs) == 1)
for a in ({}, {"utc": "x"}, {"utc": 5}):
    try:
        D.ops["clock.set"](a, {}); ok = False
    except RpcError as e:
        ok = e.code == "bad utc"
    check("bad utc %r -> RpcError" % (a,), ok)
clk.source = "ntp"
r = D.ops["clock.set"]({"utc": NOW + 999}, {})
check("clock.set on NTP time: not applied, time kept", r["applied"] is False and _rtc[0] == NOW)

print("\n%s (%d failed)" % ("ALL PASS" if not fails else "FAILED", fails))
sys.exit(1 if fails else 0)
