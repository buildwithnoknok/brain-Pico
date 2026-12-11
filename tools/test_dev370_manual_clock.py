# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev370_manual_clock.py - DEV-370, tier S (host Python, no hardware).
# A time set by hand is kept as an OFFSET to internet time (noknok_clock 1.2.0):
#   1. source: "none" before any time, "ntp" when seeded by the boot sync.
#   2. no NTP: set_manual() writes the RTC (source "manual"); out-of-range times raise.
#   3. with NTP: set_manual() / set_local() only change the offset (whole minutes, +-12 h);
#      the RTC keeps internet time; knob back to internet time -> offset 0, source "ntp".
#   4. first NTP after a set by hand (our re-sync OR code.py's own sync after a WiFi join):
#      the shown time does not jump, the gap becomes the offset. Later re-syncs keep it.
#   5. the offset is saved in the Store: a new Clock (power cut with WiFi) shows it again.
#   6. set_local() without NTP: local wall time -> right UTC, winter, summer, US.
#   7. /rpc ops clock.get / clock.set (utc / hm / internet); bad args -> RpcError.
#
# Run from the repo root:   python -I tools/test_dev370_manual_clock.py

import os, sys, types, time, calendar

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))

fails = 0
def check(name, cond, extra=""):
    global fails
    print("  %-70s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    if not cond:
        fails += 1

import noknok_clock as nk

# A fake RTC and monotonic clock: time.time() follows what _set_rtc() wrote.
NEVER = 946684800                        # 2000-01-01, the never-set Pico RTC
_rtc = [NEVER]
_mono = [1000.0]
nk.time = types.SimpleNamespace(time=lambda: _rtc[0], monotonic=lambda: _mono[0],
                                localtime=time.gmtime)
nk._gmtime = time.gmtime
def _fake_set(utc):
    _rtc[0] = utc
nk._set_rtc = _fake_set
def tick(s):                             # time passes: RTC and monotonic move together
    _rtc[0] += s; _mono[0] += s

# A fake Store (the brain's nvm record), reached through sys.modules["noknok"].store().
class Store:
    def __init__(self): self.d = {}; self.writes = 0
    def get(self, k, default=None): return self.d.get(k, default)
    def set(self, k, v): self.d[k] = v; self.writes += 1; return True
    def delete(self, k): self.d.pop(k, None); self.writes += 1; return True
ST = Store()
sys.modules["noknok"] = types.SimpleNamespace(store=lambda: ST)

U = lambda *a: calendar.timegm(a + (0,) * (6 - len(a)))
NOW = U(2026, 12, 11, 6, 38)             # 07:38 cet (winter)

print("1. source")
ck = nk.Clock()
check("no time at power-on -> source none", ck.source == "none" and ck.now() is None)
_rtc[0] = NOW
check("seeded by the boot sync -> source ntp", nk.Clock(synced_at=1.0).source == "ntp")
_rtc[0] = NEVER

print("2. set by hand without NTP")
check("set_manual applies", ck.set_manual(NOW) is True)
check("RTC written, source manual, no offset", _rtc[0] == NOW and ck.source == "manual"
      and ck.user_offset == 0)
check("local cet shows 07:38 (winter, UTC+1)", ck.hm(zone="cet") == (7, 38))
for bad in (0, 1000, nk.Clock.MAX_UTC + 1):
    try:
        ck.set_manual(bad); ok = False
    except ValueError:
        ok = True
    check("out of range raises (%d)" % bad, ok)

print("3. set by hand WITH internet time -> offset")
_rtc[0] = NOW; ST.d.clear()
n = nk.Clock(synced_at=1.0)
check("set 2 min ahead accepted (no more refusal)", n.set_manual(NOW + 120) is True)
check("RTC untouched, offset +120, shows 07:40, source manual",
      _rtc[0] == NOW and n.user_offset == 120 and n.hm(zone="cet") == (7, 40)
      and n.source == "manual")
check("offset saved in the Store", ST.d.get("clock_offset") == 120)
n.set_manual(NOW + 100)
check("offsets are whole minutes (100 s -> 120 s)", n.user_offset == 120)
n.set_local(7, 38, "cet")
check("knob back to internet time -> offset 0, source ntp",
      n.user_offset == 0 and n.source == "ntp" and "clock_offset" not in ST.d)
n.set_local(7, 33, "cet")
check("knob 5 min behind -> offset -300", n.user_offset == -300 and n.hm(zone="cet") == (7, 33))
n.set_local(23, 50, "cet")
check("knob across midnight wraps to +-12 h (-7 h 48)", n.user_offset == -(7 * 60 + 48) * 60,
      str(n.user_offset))
n.set_manual(NOW + 3 * 86400 + 120)
check("phone with a wrong date: only the time of day counts (+2 min)", n.user_offset == 120)
n.set_internet()
check("set_internet -> offset 0, source ntp", n.user_offset == 0 and n.source == "ntp")
_rtc[0] = U(2026, 7, 1, 4, 30)           # 06:30 summer
n.set_local(6, 32, "cet")
check("summer time: knob +2 min -> offset +120", n.user_offset == 120 and n.hm(zone="cet") == (6, 32))
n.set_internet()

print("4. first NTP after a set by hand keeps the shown time")
ST.d.clear(); _rtc[0] = NEVER
m = nk.Clock()
m.set_local(7, 2, "cet")                 # no WiFi: customer sets 07:02 ...
tick(600)                                # ... 10 min later WiFi is back
shown = m.hm(zone="cet")
def ntp_says(utc):
    def fn(timeout):
        _rtc[0] = utc; return True
    return fn
real = U(2023, 11, 15, 6, 0) + 600       # true UTC: 07:00 + 10 min cet, same fixed day
m.set_syncer(ntp_says(real))
check("re-sync ok", m.resync())
check("shown time unchanged (07:12), offset +2 min, RTC = internet time",
      m.hm(zone="cet") == shown == (7, 12) and m.user_offset == 120 and _rtc[0] == real,
      "%r %r" % (m.hm(zone="cet"), m.user_offset))
check("source manual (amber), synced", m.source == "manual" and m.synced)
tick(6 * 3600); _rtc[0] += 40            # RTC drifted 40 s in 6 h
m.set_syncer(ntp_says(_rtc[0] - 40))
m.resync()
check("a later re-sync keeps the offset (drift is not adopted)", m.user_offset == 120)
# code.py's own sync after a WiFi join (DEV-79), seen by _tick()
ST.d.clear(); _rtc[0] = NEVER
sys.modules["noknok_main"] = nm = types.SimpleNamespace(_rtc_synced_at=None, service_tasks=[],
                                                      log=lambda s: None)
nk._clock = None
k = nk.clock()
k.set_local(6, 55, "cet")                # customer sets 06:55 (5 min behind on purpose)
tick(30)
_rtc[0] = U(2023, 11, 15, 6, 0) + 30     # code.py's NTP: true 07:00:30 cet
nm._rtc_synced_at = _mono[0]
nk._tick()
check("code.py's own sync: shown 06:55, offset -5 min", k.hm(zone="cet") == (6, 55)
      and k.user_offset == -300 and k.synced, "%r %r" % (k.hm(zone="cet"), k.user_offset))
# boot without WiFi, NOT set by hand: NTP later just applies the stored offset
ST.d["clock_offset"] = 120; _rtc[0] = NEVER
b = nk.Clock()
b.set_syncer(ntp_says(NOW)); b.resync()
check("not set by hand: stored offset kept, shows 07:40", b.user_offset == 120
      and b.hm(zone="cet") == (7, 40))

print("5. the offset survives a power cut (Store)")
ST.d.clear(); _rtc[0] = NOW
p = nk.Clock(synced_at=1.0); p.set_local(7, 40, "cet")
w = ST.writes
p2 = nk.Clock(synced_at=1.0)             # power cut, boot sync with WiFi
check("new Clock reads the offset: 07:40 again, amber", p2.user_offset == 120
      and p2.hm(zone="cet") == (7, 40) and p2.source == "manual")
check("reading costs no Store write", ST.writes == w)
p2.set_local(7, 40, "cet")
check("setting the same time again: no Store write", ST.writes == w)
ST.d["clock_offset"] = 99999999
check("a corrupt stored offset is ignored", nk.Clock().user_offset == 0)
ST.d.clear()

print("6. set_local without NTP")
_rtc[0] = NEVER
c = nk.Clock()
check("no date known: 07:15 cet", c.set_local(7, 15, "cet") and c.hm(zone="cet") == (7, 15))
_rtc[0] = U(2026, 12, 11, 22, 50)        # 23:50 local on 11 Dec, RTC set by hand earlier
c = nk.Clock(); c.set_local(23, 59, "cet")
t = c.local(zone="cet")
check("keeps today's local date (11 Dec 23:59)", (t.tm_mday, t.tm_hour, t.tm_min) == (11, 23, 59))
_rtc[0] = U(2026, 7, 1, 12, 0)           # summer
c = nk.Clock(); c.set_local(6, 30, "cet")
check("summer: 06:30 cet = 04:30 UTC", _rtc[0] == U(2026, 7, 1, 4, 30))
_rtc[0] = U(2026, 7, 1, 20, 0)           # 13:00 in California
c = nk.Clock(); c.set_local(6, 30, "us_p")
check("us_p summer: 06:30 = 13:30 UTC", c.hm(zone="us_p") == (6, 30) and _rtc[0] == U(2026, 7, 1, 13, 30))

print("7. /rpc ops")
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
_rtc[0] = NEVER; ST.d.clear()
clk = nk.clock()
check("clock() registers clock.get and clock.set", set(D.ops) == {"clock.get", "clock.set"})
check("clock.get before any time", D.ops["clock.get"]({}, {})
      == {"utc": None, "source": "none", "offset": 0, "synced": False})
r = D.ops["clock.set"]({"utc": NOW}, {})
check("clock.set utc without NTP", r == {"utc": NOW, "source": "manual", "offset": 0,
                                         "synced": False, "applied": True}, str(r))
check("logged", len(logs) == 1 and "phone time" in logs[0], str(logs))
clk.synced_at = 1.0
r = D.ops["clock.set"]({"hm": [7, 41]}, {})
check("clock.set hm on internet time -> offset +3 min",
      r["offset"] == 180 and r["source"] == "manual" and _rtc[0] == NOW, str(r))
r = D.ops["clock.set"]({"internet": True}, {})
check("clock.set internet -> offset 0, source ntp", r["offset"] == 0 and r["source"] == "ntp")
for a in ({}, {"utc": "x"}, {"utc": 5}, {"hm": [7]}, {"hm": "x"}):
    try:
        D.ops["clock.set"](a, {}); ok = False
    except RpcError as e:
        ok = e.code == "bad time"
    check("bad args %r -> RpcError" % (a,), ok)

print("\n%s (%d failed)" % ("ALL PASS" if not fails else "FAILED", fails))
sys.exit(1 if fails else 0)
