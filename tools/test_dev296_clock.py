# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev296_clock.py - DEV-296, tier S (host Python, no hardware).
#   0. DEV-337 guard: noknok.py has no clock and never imports noknok_clock (product VM size).
#   1. noknok_clock Clock: zones + EU / US summer time at the exact switch instants,
#      local() / hm() / None before NTP.
#   2. Re-sync scheduling: due() every RESYNC_S, retry RETRY_S, never within QUIET_S
#      of a feeds fetch, claims its slot; resync() never raises, gives the slot back
#      when a fetch just started.
#      Seeded from the boot sync; without one the first try waits RETRY_S (no NTP at product start).
#   2b. Wiring into a (fake) noknok_main: service_tasks tick, rpc.defer job, c.clock attached.
#   3. noknok_feeds 0.3.0: utc_offset / local_hm / clock_ok delegate to the clock and
#      give the same answers as the old code (whole 2026-2030 range, hourly).
#   4. noknok_main.py compiles (the re-sync wiring itself is checked on the bench).
#
# Run from the repo root:   python -I tools/test_dev296_clock.py

import os, sys, types, time, calendar, py_compile

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)

fails = 0
def check(name, cond, extra=""):
    global fails
    print("  %-66s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    if not cond:
        fails += 1

def stub(name, **attrs):
    m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules[name] = m; return m

stub("busio"); stub("board")
import noknok
_loaded_by_noknok = "noknok_clock" in sys.modules
import noknok_clock as nk
import noknok_feeds as nf

print("0. noknok.py stays clock-free (DEV-337)")
src = open(os.path.join(SW, "noknok.py"), encoding="utf-8").read()
check("noknok.py: no Clock class, no noknok_clock import",
      "class Clock" not in src and "noknok_clock" not in src and not hasattr(noknok, "Clock"))
check("importing noknok does not load noknok_clock", not _loaded_by_noknok)
mn = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
check("noknok_main.py never imports noknok_clock", "import noknok_clock" not in mn)

U = lambda *a: calendar.timegm(a + (0,) * (6 - len(a)))   # UTC epoch of (y, m, d, h, mi)
ck = nk.Clock()

print("1. zones and summer time")
check("_days == calendar for 1970..2100", all(
    nk._days(y, m, 1) * 86400 == U(y, m, 1) for y in range(1970, 2101) for m in range(1, 13)))
check("_year at new-year edges", all(
    nk._year(U(y, 1, 1)) == y and nk._year(U(y, 1, 1) - 1) == y - 1 for y in range(1971, 2100)))
eu_on, eu_off = U(2026, 3, 29, 1), U(2026, 10, 25, 1)
check("cet: 1 s before EU switch = +1 h", ck.offset(eu_on - 1, "cet") == 3600)
check("cet: at EU switch = +2 h", ck.offset(eu_on, "cet") == 7200)
check("cet: autumn switch back", ck.offset(eu_off - 1, "cet") == 7200 and ck.offset(eu_off, "cet") == 3600)
check("uk / eet", ck.offset(eu_on, "uk") == 3600 and ck.offset(eu_on, "eet") == 3 * 3600)
us_on, us_off = U(2026, 3, 8, 7), U(2026, 11, 1, 6)      # 02:00 EST / 02:00 EDT
check("us_e: spring forward at 02:00 local", ck.offset(us_on - 1, "us_e") == -5 * 3600
      and ck.offset(us_on, "us_e") == -4 * 3600)
check("us_e: fall back at 02:00 local", ck.offset(us_off - 1, "us_e") == -4 * 3600
      and ck.offset(us_off, "us_e") == -5 * 3600)
check("us_p spring 2027 (Mar 14, 10:00 UTC)", ck.offset(U(2027, 3, 14, 10), "us_p") == -7 * 3600
      and ck.offset(U(2027, 3, 14, 10) - 1, "us_p") == -8 * 3600)
check("jp / utc fixed", ck.offset(eu_on, "jp") == 9 * 3600 and ck.offset(eu_on, "utc") == 0)
check("unknown zone -> cet", ck.offset(eu_on, "mars") == 7200)
check("tuple zone (std, rule)", ck.offset(eu_on, (1, "eu")) == 7200)
ck.zone = "cet"
check("hm: 2026-07-01 12:30 UTC = 14:30 cet", ck.hm(U(2026, 7, 1, 12, 30)) == (14, 30))
check("local().tm_wday (Mon 2026-12-07 23:30 UTC = Tue local)",
      ck.local(U(2026, 12, 7, 23, 30)).tm_wday == 1)
real_time = nk.time.time
nk.time.time = lambda: 946684800.0                         # RTC never set: year 2000
check("before NTP: ok False, now/local/hm None",
      not ck.ok and ck.now() is None and ck.local() is None and ck.hm() is None)
nk.time.time = lambda: float(U(2026, 12, 5, 6, 0))
check("after NTP: ok, hm() == 07:00 cet", ck.ok and ck.hm() == (7, 0))

print("2. re-sync scheduling")
T = [1000.0]
nk.time.monotonic = lambda: T[0]
c0 = nk.Clock()
c0.set_syncer(lambda t: True)
check("no boot sync: first try waits RETRY_S", not c0.due())
T[0] += c0.RETRY_S + 1
check("no boot sync: tried after RETRY_S", c0.due())
T[0] = 1000.0
cs = nk.Clock(synced_at=990.0)
cs.set_syncer(lambda t: True)
check("seeded from boot sync: not due at product start", not cs.due())
T[0] = 990.0 + cs.RESYNC_S + 1
check("seeded: due RESYNC_S after the boot sync", cs.due())
T[0] = 1000.0
c2 = nk.Clock(synced_at=None, now=1000.0 - nk.Clock.RETRY_S - 1)
check("no syncer -> never due", not c2.due())
calls = []
def syncer(timeout):
    calls.append(timeout)
    return R[0]
R = [True]
c2.set_syncer(syncer)
check("set clock, never synced by us -> due", c2.due())
check("slot claimed: not due again at once", not c2.due())
check("resync() calls syncer with 2 s", c2.resync() and calls == [2] and c2.syncs == 1)
T[0] += c2.RETRY_S + 1
check("good sync: not due before RESYNC_S", not c2.due())
T[0] = 1000.0 + c2.RESYNC_S + 1
check("due after RESYNC_S", c2.due())
R[0] = False
check("failed sync counted", not c2.resync() and c2.fails == 1)
T[0] += c2.RETRY_S - 1
check("failed: not before RETRY_S", not c2.due())
T[0] += 2
check("failed: retried after RETRY_S", c2.due())
T[0] += c2.RETRY_S + 1
c2.note_net()
check("feeds fetch: not due within QUIET_S", not c2.due())
T[0] += c2.QUIET_S + 1
check("due again after QUIET_S", c2.due())
n = len(calls)
c2.note_net()
check("queued resync meets a starting fetch: skipped, slot given back",
      not c2.resync() and len(calls) == n and c2._tried_at is None)
def boom(t):
    raise OSError("dns")
c2.set_syncer(boom)
check("syncer raising -> resync() False, no raise", T.__setitem__(0, T[0] + 99) or not c2.resync())

print("2b. wiring into the running brain (fake noknok_main / noknok_rpc / conductor)")
deferred, logs, ntp_calls = [], [], []
class _Radio:
    connected = True
fm = stub("noknok_main", service_tasks=[], _rtc_synced_at=T[0] - 60,
          log=logs.append, wifi=types.SimpleNamespace(radio=_Radio()),
          socketpool=types.SimpleNamespace(SocketPool=lambda r: "pool"))
fm.ntp_start = lambda done, force=False: ntp_calls.append((done, force))     # DEV-465: ends later
stub("noknok_rpc", defer=deferred.append)
class _C:
    pass
cond = _C()
noknok._last_conductor = cond
nk._clock = None
shared = nk.clock()
check("clock() shared, seeded from _rtc_synced_at", shared is nk.clock() and shared.synced_at == T[0] - 60)
check("tick registered in service_tasks, c.clock attached",
      fm.service_tasks == [nk._tick] and cond.clock is shared)
fm.service_tasks[0]()
check("tick right after start: nothing queued", deferred == [])
T[0] += shared.RESYNC_S
fm.service_tasks[0]()
check("tick after RESYNC_S: one job queued", len(deferred) == 1)
fm.service_tasks[0]()
check("slot claimed: no second job", len(deferred) == 1)
deferred.pop()()
check("job: forced lookup in the background, nothing counted yet",
      len(ntp_calls) == 1 and ntp_calls[0][1] is True and shared.syncs == shared.fails == 0 and not logs)
ntp_calls[0][0](True)
check("its end: counted and logged",
       shared.syncs == 1 and logs and "re-sync done" in logs[-1])
_Radio.connected = False
T[0] += shared.RESYNC_S + 1
fm.service_tasks[0]()
deferred.pop()()
check("offline: no NTP call, counted as failed", len(ntp_calls) == 1 and shared.fails == 1)
_Radio.connected = True

print("3. noknok_feeds delegates, same answers as before")
real_clk = nf._clk
mism = 0
for t in range(U(2026, 1, 1), U(2031, 1, 1), 3600):
    new = (nf.utc_offset(t), nf.local_hm(t), nf.utc_offset(t, 0))
    nf._clk = lambda: None
    old = (nf.utc_offset(t), nf.local_hm(t), nf.utc_offset(t, 0))
    nf._clk = real_clk
    mism += new != old
check("hourly 2026-2030: new == old (std 1 and 0)", mism == 0, "(%d mismatches)" % mism)
check("zone= id works", nf.utc_offset(us_on, zone="us_e") == -4 * 3600)
check("clock_ok follows c.clock.ok", nf.clock_ok() == nk.clock().ok)
seen = []
nk.clock().note_net = lambda: seen.append(1)
nf._http[0] = lambda url, timeout, mb: b'{"a": 1}'
check("get_json notes network use before and after", nf.get_json("x") == {"a": 1} and len(seen) == 2)

print("4. noknok_main compiles")
try:
    with open(os.path.join(SW, "noknok_main.py"), encoding="utf-8") as f:
        compile(f.read(), "noknok_main.py", "exec")
    check("compile noknok_main.py", True)
except SyntaxError as e:
    check("compile noknok_main.py", False, str(e))

print("\n%s (%d failed)" % ("ALL PASS" if not fails else "FAILED", fails))
sys.exit(1 if fails else 0)
