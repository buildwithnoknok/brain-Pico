# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev338_boot_guard.py - DEV-338, host Python, no hardware.
#
# A product switch on the ESP32-S3 brain (code.py 0.68) hit an exception in the installer
# (DEV-336) and code.py ENDED: no WiFi, no /rpc, until a power cut. code.py 0.72 wraps the
# boot path: main() -> _main(), and an exception escaping it becomes a strike + hard reset.
# This test runs the REAL noknok_main.py and checks:
#   - an Exception in the boot path: strike counted, DEV-303 marker set, hard reset (no return)
#   - strikes grow per crash and survive our own hard reset (marker), up to CRASH_MAX
#   - past CRASH_MAX: no more nvm writes, a slow soft reload instead
#   - KeyboardInterrupt, SystemExit and the reload exception pass through untouched
#   - code.py still calls noknok_main.main(); the body is _main() right after main()
#
# Run from the repo root:   python -I tools/test_dev338_boot_guard.py

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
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


nvm = bytearray(4096)
for name in ("busio", "board", "digitalio", "socketpool", "ssl"):
    stub(name)
stub("adafruit_requests", Session=_Any)
stub("microcontroller", nvm=nvm, cpu=types.SimpleNamespace(uid=bytes([0x82, 0x32, 0xA3, 0x24])))
stub("supervisor", reload=_reload, runtime=_Any())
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


logs, sleeps = [], []
ns["log"] = lambda m, *a, **k: logs.append(m)
ns["event"] = lambda m, *a, **k: logs.append(m)
ns["_release_conductor"] = lambda: None
ns["time"] = types.SimpleNamespace(sleep=lambda s: sleeps.append(s), monotonic=lambda: 0.0)
nk.flush_settings = lambda: None
nk.hard_reset = lambda *a, **k: (_ for _ in ()).throw(HardReset())

CIDX, CMAX = ns["CRASH_NVM_INDEX"], ns["CRASH_MAX"]
UIDX, UMAGIC = ns["USBCRASH_NVM_INDEX"], ns["USBCRASH_MAGIC"]


def run_main(exc):
    """main() with a _main that raises exc; returns 'hard', 'reload', 'returned' or the exception type."""
    def boom():
        raise exc
    ns["_main"] = boom
    try:
        ns["main"]()
        return "returned"
    except HardReset:
        return "hard"
    except Reloaded:
        return "reload"
    except BaseException as e:
        return type(e).__name__


nvm[CIDX] = 0
nvm[UIDX] = 0
r = run_main(AttributeError("'module' object has no attribute 'sha256'"))
check("boot-path exception -> hard reset (code.py never ends)", r == "hard", r)
check("... strike 1 counted", ns["_crash_count"]() == 1, str(ns["_crash_count"]()))
check("... DEV-303 marker set, so the strike survives our own hard reset", nvm[UIDX] == UMAGIC)
check("... logged with the exception", any("AttributeError" in m and "boot path" in m for m in logs))
check("... marker is consumed by the next fresh start", ns["_take_usbcrash_marker"]() is True and nvm[UIDX] == 0)


class _NoStream:                         # the S3 console_file: OSError('stream operation not supported')
    def write(self, *a):
        raise OSError("stream operation not supported")


nk.console_file, logs[:] = _NoStream(), []
nvm[CIDX] = 0
r = run_main(ValueError("x"))
check("console that refuses the traceback: still a hard reset", r == "hard", r)
check("... and the [CRASH] event is still recorded (app sees it)", any(m.startswith("[CRASH] boot path") for m in logs))
nvm[CIDX] = 0
nvm[UIDX] = 0
r = run_main(AttributeError("again"))   # strike 1 again for the sequence below

for n in range(2, CMAX + 1):
    r = run_main(RuntimeError("again"))
    check("crash %d -> hard reset, strike %d" % (n, n), r == "hard" and ns["_crash_count"]() == n,
          "%s %d" % (r, ns["_crash_count"]()))
check("back-off grows with the strikes", sleeps[-1] == 2 * CMAX, str(sleeps[-1:]))

before = bytes(nvm[:64])
nvm_writes = []
r = run_main(RuntimeError("still"))
check("past CRASH_MAX: soft reload, not a hard reset", r == "reload", r)
check("... after the slow retry delay", sleeps[-1] == ns["BOOT_CRASH_RETRY_S"], str(sleeps[-1:]))
check("... no nvm write (no flash wear in a permanent fault)", bytes(nvm[:64]) == before)

nvm[CIDX] = 0
for exc, name in ((KeyboardInterrupt(), "KeyboardInterrupt"), (SystemExit(), "SystemExit"),
                  (Reloaded(), "reload")):
    r = run_main(exc)
    check("%s passes through untouched" % name, r == name, r)
check("... and counts no strike", ns["_crash_count"]() == 0)

ns["_main"] = lambda: None
try:
    ns["main"]()
    check("a clean _main() return is not a crash", ns["_crash_count"]() == 0)
except BaseException as e:
    check("a clean _main() return is not a crash", False, repr(e))

code_py = open(os.path.join(SW, "code.py"), encoding="utf-8").read()
check("code.py still calls noknok_main.main()", "noknok_main.main()" in code_py)
i_main, i_body = src.find("\ndef main():"), src.find("\ndef _main():")
check("the body _main() follows main() (source-order tests read from 'def main():')",
      0 < i_main < i_body and src.count("\ndef main():") == 1)

print("\n%s - %d failure(s)" % ("FAIL" if fails else "PASS", fails))
sys.exit(1 if fails else 0)
