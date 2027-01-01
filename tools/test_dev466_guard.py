# SPDX-FileCopyrightText: 2027 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev466_guard.py - DEV-466, tier S (host Python, no hardware).
#
# A product that froze restarts by itself. Real noknok_guard, noknok, noknok_rpc and noknok_main on a simulated clock
# and watchdog: the clock raises Reset when the watchdog runs out, as the chip would restart.
#   1 a hang: restart after 8 s, not in the first minute, a strike + event + record, one Store write
#   2 scripts that wait on purpose: never guarded, or given up after two restarts, until the product changes
#   3 the brain's own long steps (job, join, search, save, fetch): no restart, guarded again afterwards
#   4 what is no hang: new brain software on trial, a plug-in, the setting "off", no product
#   5 the third strike by a hang parks with reason "hang"; a factory reset forgets everything
#
# Run from the repo root:   python -I tools/test_dev466_guard.py

import contextlib
import io
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, HERE)
import hostfs                   # DEV-441: never the PC's own /data or /wifi.json
hostfs.sandbox()
sys.path.insert(0, SW)
sys.dont_write_bytecode = True
import gc
gc.mem_free = lambda: 100000
gc.mem_alloc = lambda: 50000
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-92s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    fails += not cond


class Reset(BaseException):
    pass


class Wdt:
    """timeout refused while armed, as on the ESP32-S3."""
    def __init__(self): self._mode, self._t, self.fed = None, 0, 0.0
    @property
    def mode(self): return self._mode
    @mode.setter
    def mode(self, m): self._mode, self.fed = m, CLK.t
    @property
    def timeout(self): return self._t
    @timeout.setter
    def timeout(self, t):
        assert self._mode is None and t <= 8
        self._t = t
    def feed(self): self.fed = CLK.t


class Clock:
    t = 0.0
    def sleep(self, s):
        end = CLK.t + s
        if WDT.mode is not None and end > WDT.fed + WDT.timeout:
            CLK.t = WDT.fed + WDT.timeout
            raise Reset()
        CLK.t = end
    def monotonic(self): return CLK.t
    def monotonic_ns(self): return int(CLK.t * 1e9)


class Nvm(bytearray):
    writes = 0
    def __setitem__(self, i, v):
        Nvm.writes += 1
        bytearray.__setitem__(self, i, v)


CLK, WDT, NVM = Clock(), None, Nvm(b"\xff" * 4096)
WDT = Wdt()
ENV, EVENTS, REASON = {}, [], ["POWER_ON"]


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m


SRC = compile(open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read(), "noknok_main.py", "exec")
RR = types.SimpleNamespace(SOFTWARE="R.SOFTWARE", WATCHDOG="R.WATCHDOG", POWER_ON="R.POWER_ON")
SLEEP = bytearray(16)
STEP = types.SimpleNamespace(on_trial=lambda: False)


def start(reason="POWER_ON", product="0:a"):
    """A start of the chip up to the product. Returns (main's names, noknok, guard)."""
    for m in [m for m in sys.modules if m.startswith("noknok")]:
        del sys.modules[m]
    for name in ("busio", "board", "digitalio", "socketpool", "ssl", "adafruit_requests",
                 "adafruit_connection_manager", "mdns"):
        stub(name)
    WDT._mode, CLK.t = None, 5.0
    stub("alarm", sleep_memory=SLEEP)
    stub("watchdog", WatchDogMode=types.SimpleNamespace(RESET="RESET"))
    stub("microcontroller", nvm=NVM, reset=lambda: None, watchdog=WDT, ResetReason=RR,
         cpu=types.SimpleNamespace(uid=b"\x01\x02\x03\x04", reset_reason="R." + reason))
    stub("supervisor", reload=lambda: None, runtime=_Any())
    stub("wifi", radio=types.SimpleNamespace(ap_active=False, connected=False, connect=lambda *a, **k: CLK.sleep(13)))
    stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")
    ns = {"__name__": "code_under_test"}
    with contextlib.redirect_stdout(io.StringIO()):
        exec(SRC, ns)
    nk, rpc = ns["nk"], ns["rpc"]
    import noknok_guard as guard
    nk.env = lambda k, d=None: ENV.get(k, d)
    nk.time = rpc.time = guard.time = ns["time"] = CLK
    ns["log"], ns["event"] = lambda *a: None, EVENTS.append
    ns["_image_step"], ns["product_script_exists"] = lambda: STEP, lambda: True
    nk.store().stage("pslot", {"n": int(product[0]), "fp": product[2:], "src": "x"})
    plugged = reason == "POWER_ON"
    if plugged:
        ns["_set_crash_count"](0)
    ns["_hang_check"](plugged)
    ns["_guard_on"]()
    nk.set_service_hook(rpc.service)
    return ns, nk, guard


def loop(nk, secs, every=0.5):
    end = CLK.t + secs
    while CLK.t < end:
        nk._service()
        CLK.sleep(every)


def hangs(fn):
    """Seconds until the chip restarts, None = it did not."""
    t = CLK.t
    try:
        fn()
    except Reset:
        return CLK.t - t
    return None


print("1 a hang")
ns, nk, guard = start()
check("first minute: not guarded", hangs(lambda: (loop(nk, 50), CLK.sleep(100))) is None)
loop(nk, 70)
w0 = Nvm.writes
check("running: guarded, nothing saved", guard.report()["state"] == "on" and Nvm.writes == w0, guard.report())
check("a day of normal running: no restart, nothing saved", hangs(lambda: loop(nk, 90000, 1.5)) is None and Nvm.writes == w0)
check("longest break is reported", 1.4 < guard.report()["max_s"] < 1.7, guard.report())
t = hangs(lambda: CLK.sleep(1000))
check("a hang restarts after 8 s at most", t is not None and t <= 8, t)
ns, nk, guard = start("WATCHDOG")
crash = nk.store().get("crash")
check("one strike, event E30, record Hang", ns["_crash_count"]() == 1 and "E30" in EVENTS[-1] and crash["type"] == "Hang", (EVENTS, crash))
loop(nk, 70)
check("guarded again", guard.report() == {"state": "on", "max_s": guard.report()["max_s"], "hangs": 1}, guard.report())
loop(nk, 86500)
check("a day later the restart is forgotten", guard.report()["hangs"] == 0 and nk.store().get("hang") is None)

print("2 waiting on purpose")
ns, nk, guard = start()
check("time.sleep(30) in the loop: never guarded", hangs(lambda: loop(nk, 4000, 30)) is None and guard.report()["state"] == "warm_up")
runs = []
start("POWER_ON")
reason = "POWER_ON"
for i in range(4):                                  # a script that waits 20 s once an hour
    ns, nk, guard = start(reason)
    runs.append(hangs(lambda: (loop(nk, 3600), CLK.sleep(20), loop(nk, 3600))))
    reason = "WATCHDOG"
    if runs[-1] is None:
        break
check("20 s once an hour: two restarts, then given up", [r is None for r in runs] == [False, False, True], runs)
check("  the strikes are forgotten, the customer is told once", ns["_crash_count"]() == 0 and sum("on purpose" in e for e in EVENTS) == 1)
for why in ("POWER_ON", "SOFTWARE"):
    ns, nk, guard = start(why)
    loop(nk, 100)
    check("  still off after a %s start" % why.lower(), guard.report()["state"] == "off" and WDT.mode is None)
ns, nk, guard = start("SOFTWARE", "1:b")
loop(nk, 70)
check("  an update of the product is guarded again", guard.report()["state"] == "on")
with nk.long_step():
    CLK.sleep(60)
check("  long_step() in a script: no restart", hangs(lambda: loop(nk, 20)) is None)
check("  and a hang after it restarts", hangs(lambda: CLK.sleep(100)) is not None)
reason = "WATCHDOG"
for i in range(2):
    ns, nk, guard = start(reason, "1:b")
    loop(nk, 100)
check("two hangs: only watching", guard.report()["state"] == "watching" and WDT.mode is None, guard.report())
loop(nk, 86500)
check("  a day without one: guarded again", guard.report()["state"] == "on" and WDT.mode is not None)
ns, nk, guard = start("POWER_ON", "1:b")
check("  a plug-in forgets the restarts", nk.store().get("hang") is None)

print("3 the brain's own long steps")
loop(nk, 70)
rpc = ns["rpc"]
rpc.defer(lambda: CLK.sleep(40))
check("a job of 40 s", hangs(lambda: loop(nk, 5)) is None and WDT.mode is not None)
def bad():
    CLK.sleep(20)
    raise ValueError("x")
rpc.defer(bad)
check("a job that fails", hangs(lambda: loop(nk, 5)) is None and WDT.mode is not None)
rpc.link_hook = lambda: CLK.sleep(20)
check("the link hook", hangs(lambda: loop(nk, 5)) is None and WDT.mode is not None and rpc.link_hook is None)
check("a WiFi join of 13 s", hangs(lambda: rpc.kick("n", "p")) is None and WDT.mode is not None)
c = object.__new__(nk.Conductor)
c._enumerate = c._enumerate_usb = lambda *a: CLK.sleep(15) or 3
check("a module search", hangs(lambda: (c.enumerate(), c.enumerate_usb())) is None and c.enumerate() == 3)
with nk.writable():
    with nk.writable():
        pass
    off = WDT.mode is None
check("a save: off inside, on afterwards", off and WDT.mode is not None)
import noknok_feeds
noknok_feeds.time = CLK
f = noknok_feeds.Feeds()
f.feeds = {"a": types.SimpleNamespace(next_at=0, provider=lambda: CLK.sleep(20), params={}, every=60, name="a", fails=0)}
f._order, f._rr, f._clock = ["a"], 0, CLK.monotonic
check("a fetch of 20 s", hangs(f.poll) is None and WDT.mode is not None)
check("a hang still restarts", hangs(lambda: CLK.sleep(100)) is not None)
ns, nk, guard = start("SOFTWARE", "1:b")
loop(nk, 70)
ns["_guard_off"]()
check("the product ended: off, and no feeding of a dead guard", WDT.mode is None and nk.long_hook is None and hangs(lambda: loop(nk, 30)) is None)

print("4 no hang")
ns, nk, guard = start("SOFTWARE", "1:b")
loop(nk, 70)
sys.modules["microcontroller"].cpu.reset_reason = "R.WATCHDOG"      # what a Pico says once the watchdog was switched on
check("the report still says how the chip really started", ns["_reset_name"]() == "reset", ns["_reset_name"]())
n = len(EVENTS)
STEP.on_trial = lambda: True
ns, nk, guard = start("WATCHDOG")
check("new brain software on trial", ns["_crash_count"]() == 0 and len(EVENTS) == n)
STEP.on_trial = lambda: False
ENV["NOKNOK_WATCHDOG"] = "off"
ns, nk, guard = start("WATCHDOG")
loop(nk, 100)
check('NOKNOK_WATCHDOG = "off"', guard.report() is None and ns["_crash_count"]() == 0 and WDT.mode is None)
ENV["NOKNOK_WATCHDOG"] = "0"
ns, nk, guard = start("SOFTWARE")
loop(nk, 100)
check('NOKNOK_WATCHDOG = "0", the old default: on', guard.report()["state"] == "on")

print("5 parked")
ns, nk, guard = start("POWER_ON", "0:c")
for strikes in (1, 2):
    ns["_add_strike"](strikes, 3, False)
ns, nk, guard = start("WATCHDOG", "0:c")
check("the third strike is a hang", ns["_crash_count"]() == 3 and ns["_park_reason"]() == "hang", ns["_park_reason"]())
check("a factory reset forgets it", "hang" in nk.Conductor._RESET_KEYS)

print("\n%s" % ("ALL PASS" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
