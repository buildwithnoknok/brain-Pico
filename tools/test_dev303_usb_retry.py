# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev303_usb_retry.py - DEV-303, tier S (host Python, no hardware).
#   1. noknok_usb 1.8: a failed write is retried once (transient USBError costs
#      nothing); the module that went gone is re-found for the retry; a second
#      failure never raises into the product (DEV-319 rule kept).
#   2. noknok_main 0.66: a product dying of a USB error restarts with a HARD
#      reset (strikes kept via nvm[24]); other errors / no USB host: soft reload.
#
# Run from the repo root:   python -I tools/test_dev303_usb_retry.py

import os, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

fails = 0
def check(name, cond, extra=""):
    global fails
    print("  %-66s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    if not cond:
        fails += 1

def stub(name, **attrs):
    m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules[name] = m; return m

class USBError(Exception): pass

# ---- part 1: noknok_usb -----------------------------------------------------
usb = stub("usb"); core = stub("usb.core", USBError=USBError, find=lambda **k: [])
usb.core = core
import noknok_usb as nu
nu.time.sleep = lambda s: None
nu._print = lambda *a, **k: None

class Dev:
    def __init__(self, fail_first=0):
        self.fail = fail_first; self.sent = []
    def write(self, ep, data, timeout=0):
        if self.fail > 0:
            self.fail -= 1
            raise USBError("boom")
        self.sent.append(bytes(data))

print("1. write retry")
d = Dev(1); m = nu.NoknokLEDs(d)
check("one transient failure: send returns True", m._send(b"\x03\x80") is True)
check("  ...command reached the module once", d.sent == [b"\x03\x80"])
check("  ...counted as retried, product saw no exception",
      m.usb_stats()["retried"] == 1 and m.usb_stats()["errors"] == 1 and m.present)
check("  ...error run cleared", m._err_run == 0)

d = Dev(2); m = nu.NoknokLEDs(d)
check("two failures: send returns False, never raises", m._send(b"\x03\x80") is False)
check("  ...module still present (2 < 3 failures in a row)", m.present)
check("  ...next write works", m._send(b"\x03\x40") is True)

d = Dev(3); m = nu.NoknokLEDs(d); m._uid_hex = "abc"
new = Dev()
class Found:
    idVendor = nu.NOKNOK_VID; idProduct = nu.APP_PID; serial_number = "ABC"
    def set_configuration(self): pass
    def write(self, ep, data, timeout=0): new.write(ep, data)
    def read(self, ep, buf, timeout=0):
        buf[0:3] = b"\x4e\x4e" + bytes([m.MODULE_TYPE]); return 3
core.find = lambda **k: [Found()]
m._err_run = 2                      # the first failure below is the 3rd in a row: gone, the retry must re-find it
ok = m._send(b"\x03\x10")
check("third failure in a row marks gone, retry re-finds it and sends",
      ok is True and m.present and m.usb_stats()["reconnects"] == 1, str(m.usb_stats()))
check("  ...new device got the command", b"\x03\x10" in new.sent)

core.find = lambda **k: []
d = Dev(9); m = nu.NoknokLEDs(d); m._err_run = 2
check("gone and not found: False, no exception", m._send(b"\x03\x10") is False and not m.present)

# ---- part 2: noknok_main ----------------------------------------------------
class Any_:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return Any_()
    def __getattr__(self, n): return Any_()
class Reloaded(Exception): pass
class HardReset(Exception): pass
def _reload(): raise Reloaded()
nvm = bytearray(4096)
for n in ("busio", "board", "digitalio", "socketpool", "ssl"): stub(n)
stub("adafruit_requests", Session=Any_)
stub("microcontroller", nvm=nvm, cpu=types.SimpleNamespace(uid=bytes([1, 2, 3, 4])))
stub("supervisor", reload=_reload, runtime=Any_())
stub("wifi", radio=Any_())
stub("adafruit_connection_manager", get_radio_socketpool=lambda r: Any_(), get_radio_ssl_context=lambda r: Any_())
stub("adafruit_httpserver", Server=Any_, Request=Any_, Response=Any_, POST="POST")
src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read().rstrip()
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)
ns["log"] = lambda msg: None
ns["event"] = lambda msg: None
ns["_release_conductor"] = lambda: None
ns["time"] = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: 0.0)
ns["nk"] = types.SimpleNamespace(flush_settings=lambda: None, console_file=None,
                                 hard_reset=lambda *a: (_ for _ in ()).throw(HardReset()))
ns["_flash_logging_enabled"] = lambda: False
import traceback; traceback.print_exception = lambda *a, **k: None

def crash_with(exc, usb_host):
    ns["_usb_configured"] = lambda: usb_host
    def start(path): raise exc
    ns["_start_product"] = start
    ns["product_script_path"] = lambda: "/p.py"
    nvm[0] = 0; nvm[24] = 0
    try:
        ns["run_product"](True)
    except HardReset:
        return "hard"
    except Reloaded:
        return "soft"
    return "none"

print("\n2. crash recovery")
check("USBError + USB host: hard reset", crash_with(USBError("x"), True) == "hard")
check("  ...marker set, strike 1 recorded", nvm[24] == ns["USBCRASH_MAGIC"] and ns["_crash_count"]() == 1)
check("  ...next start keeps the strikes and clears the marker",
      ns["_take_usbcrash_marker"]() is True and ns["_crash_count"]() == 1 and nvm[24] == 0)
check("  ...a plain power-on start has no marker", ns["_take_usbcrash_marker"]() is False)
check("'No USB LEDs module found' RuntimeError: hard reset",
      crash_with(RuntimeError("No USB LEDs module found"), True) == "hard")
check("USBError but no USB host: soft reload", crash_with(USBError("x"), False) == "soft")
check("other error with USB host: soft reload", crash_with(ValueError("x"), True) == "soft")
check("subclass of USBError by name", crash_with(type("USBTimeoutError", (Exception,), {})("t"), True) == "hard")


class _NoMro(type):
    """CircuitPython types have no __mro__ (bench 4 Dec): the check must not need it."""
    def __getattribute__(cls, n):
        if n == "__mro__":
            raise AttributeError("no __mro__ in CircuitPython")
        return type.__getattribute__(cls, n)


_SE = _NoMro("SystemExit", (Exception,), {})
check("no __mro__: 'No USB' SystemExit still hard-resets",
      crash_with(_SE("No USB LEDs module found - check wiring."), True) == "hard")
_UE = _NoMro("USBError", (Exception,), {})
check("no __mro__: USBError still hard-resets", crash_with(_UE("x"), True) == "hard")

print("\nFAILED %d" % fails if fails else "\nall passed")
sys.exit(1 if fails else 0)
