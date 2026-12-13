# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev282_strike_decay.py - DEV-282, tier S (host Python, no hardware).
#
# A product crash costs a strike (nvm[0]); three strikes park the product. Before DEV-282 the
# count only went back to 0 on a power cycle, so three unrelated transient faults hours apart
# (a USB module dropping out, DEV-303) parked a customer's lamp until a factory reset. Now a
# product that has run CRASH_STABLE_S since it started sets the count back to 0. Proves:
#   arm      - run_product() arms the clear only when there are strikes (no timer, no write at 0)
#   wait     - before CRASH_STABLE_S nothing changes
#   clear    - after CRASH_STABLE_S: count 0, ONE nvm write, ONE [CRASH] event, timer disarmed
#   once     - further service calls write nothing
#   scenario - crash, 10 min stable, crash, 10 min stable, crash: never parks (old code: parks)
#   repeat   - three crashes in a row with no stable run still reach CRASH_MAX (parks)
#   nvm      - nothing else in nvm touched (update time, safe-mode count, Store)
#
# Run from the repo root:   python -I tools/test_dev282_strike_decay.py

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


NVM = bytearray(b"\xff" * 4096)
writes = []


class Nvm:
    def __getitem__(self, k):
        return NVM[k]

    def __setitem__(self, k, v):
        writes.append(k)
        NVM[k] = v

    def __len__(self):
        return len(NVM)


mc = types.ModuleType("microcontroller")
mc.nvm = Nvm()
mc.reset = lambda: None
mc.cpu = types.SimpleNamespace(uid=bytes([0x82, 0x32, 0xA3, 0x24]))
sys.modules["microcontroller"] = mc
sv = types.ModuleType("supervisor")
sv.runtime = types.SimpleNamespace(safe_mode_reason=None)
sv.reload = lambda: None
sys.modules["supervisor"] = sv
for name in ("busio", "board", "digitalio", "socketpool", "ssl", "adafruit_requests",
             "adafruit_connection_manager"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["wifi"] = types.SimpleNamespace(radio=_Any(), AuthMode=_Any())
m = types.ModuleType("adafruit_httpserver")
m.Server, m.Request, m.Response, m.POST = _Any, _Any, _Any, "POST"
sys.modules["adafruit_httpserver"] = m

fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-70s %s %s" % (name, "PASS" if cond else "FAIL", extra if not cond else ""))
    if not cond:
        fails += 1


src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read().rstrip()
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)
events, logs = [], []
ns["event"] = events.append
ns["log"] = logs.append
ns["rpc"] = types.SimpleNamespace(service=lambda: None)
ns["service_tasks"].clear()
t = [1000.0]
ns["time"] = types.SimpleNamespace(monotonic=lambda: t[0], sleep=lambda s: None)
ns["_free_tls_room"] = lambda: None
ns["product_script_path"] = lambda: "/product.py"
ns["_usb_configured"] = lambda: False
ns["_flash_logging_enabled"] = lambda: False
ns["nk"] = types.SimpleNamespace(console_file=None, flush_settings=lambda: None,
                                 hard_reset=lambda: None, _print=lambda *a: None)

STABLE = ns.get("CRASH_STABLE_S")
MAX = ns["CRASH_MAX"]
check("CRASH_STABLE_S exists and is 10 min (same as SM_STABLE_S)",
      STABLE == 600 and STABLE == ns["SM_STABLE_S"], STABLE)


class _Stable(BaseException):
    """Our fake product: raises at once (crash) or 'runs' by calling the service hook."""


def product(crash, run_s=0):
    """Fake _start_product: run for run_s seconds (service hook every 10 s), then crash or
    stop the test with _Stable."""
    def start(path):
        end = t[0] + run_s
        while t[0] < end:
            t[0] += 10
            ns["_service"]()
        if crash:
            raise RuntimeError("USBError transient")
        raise _Stable()
    ns["_start_product"] = start


def boot_and_run(crash, run_s=0):
    """One boot that reaches run_product (the soft reload is a fresh VM: timers reset)."""
    ns["_crash_clear_at"] = None
    ns["_sm_clear_at"] = None
    product(crash, run_s)
    try:
        ns["run_product"](True)
    except _Stable:
        pass
    return ns["_crash_count"]()


print("arm / wait / clear")
NVM[1:7] = bytes([1, 2, 3, 4, 0x00, 0xA0])              # update time, post-OTA, safe-mode count
NVM[64:72] = b"NKS1STOR"
ns["_set_crash_count"](0)
writes.clear()
boot_and_run(crash=False, run_s=STABLE + 60)
check("no strikes: no timer armed and no nvm write during a long run",
      ns["_crash_clear_at"] is None and writes == [], writes)

ns["_set_crash_count"](2)
ns["_crash_clear_at"] = None
product(crash=False, run_s=0)
try:
    ns["run_product"](True)
except _Stable:
    pass
check("strikes 2: run_product arms the clear at start + CRASH_STABLE_S",
      ns["_crash_clear_at"] == t[0] + STABLE, (ns["_crash_clear_at"], t[0]))
writes.clear()
events.clear()
t[0] += STABLE - 1
ns["_service"]()
check("  ...1 s before: count still 2, no write", ns["_crash_count"]() == 2 and writes == [], writes)
t[0] += 1
ns["_service"]()
check("  ...at CRASH_STABLE_S: count 0, one nvm write at index 0",
      ns["_crash_count"]() == 0 and writes == [0], writes)
check("  ...one [CRASH] event naming the old count",
      len(events) == 1 and "[CRASH]" in events[0] and "2 back to 0" in events[0], events)
check("  ...timer disarmed", ns["_crash_clear_at"] is None)
writes.clear()
t[0] += STABLE * 3
ns["_service"]()
ns["_service"]()
check("  ...no further writes or events", writes == [] and len(events) == 1, (writes, events))
check("nothing else in nvm touched (update time, safe-mode, Store)",
      NVM[1:7] == bytes([1, 2, 3, 4, 0x00, 0xA0]) and NVM[64:72] == b"NKS1STOR")

print("\nscenario: transient faults with stable runs in between")
ns["_set_crash_count"](0)
seen = []
for i in range(5):
    seen.append(boot_and_run(crash=True, run_s=STABLE + 30))   # runs 10.5 min, then a USB drop
check("5 crashes, each after 10.5 min of running: never reaches CRASH_MAX",
      max(seen) < MAX and seen == [1, 1, 1, 1, 1], seen)

print("\nrepeat: a fault that comes back within minutes still parks")
ns["_set_crash_count"](0)
seen = [boot_and_run(crash=True, run_s=60) for _ in range(MAX)]
check("3 crashes 1 min apart: count 1, 2, 3 = CRASH_MAX (parks)", seen == [1, 2, 3], seen)
ns["_set_crash_count"](0)
seen = [boot_and_run(crash=True, run_s=STABLE - 20) for _ in range(MAX)]
check("3 crashes 9.7 min apart (just short of stable): still parks", seen == [1, 2, 3], seen)

print("\nsource")
body = src.split("def _service():")[1].split("\ndef ")[0]
check("_service clears the strikes only when the count is not 0",
      "if n:" in body and "_set_crash_count(0)" in body)
check("run_product arms the clear only when there are strikes",
      "if strikes:" in src.split("def run_product(")[1].split("_start_product(")[0])

print("\n%s (%d failure%s)" % ("PASS" if not fails else "FAIL", fails, "" if fails == 1 else "s"))
sys.exit(1 if fails else 0)
