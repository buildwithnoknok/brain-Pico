# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# planx_x035.py - DEV-317 test plan X, Pico side (run with: pico.py run planx_x035.py 3000).
# Repeats the gate's failing step on the PicoHub power manager (CH32X035): stage-1 1.0.0 -> 1.1.0 over I2C with
# the SAME code the brain's daily pass uses (ModuleFlasher.flash_stage1), app back, then restore 1.0.0 + app.
# Logs the hub's own supply readings (J1 V/I, 5 V rail) before and after every install.
# On the FIRST failure it STOPS and writes nothing more: no retry, no recovery, so the chip can be read over SWD
# exactly as it failed (planx_forensic.sh on the Pi, BEFORE any minichlink -p).
#
# Files on the Pico (pico.py put): s1_x035_110.bin, s1_x035_100.bin, picohub_041.bin (released app 0.4.1).
# Settings below: RUNS, LABEL (power topology, goes into every line), STAGE1_TARGET (set to "s1_x035_100.bin"
# for the same-version reinstall runs of plan X step 2).
import time, board, busio
import noknok
from noknok import Conductor
from module_flasher import ModuleFlasher, FlashError, BL_ADDR

RUNS = 5
LABEL = "topology?"                 # e.g. "pico-from-hub J1=PD" / "pico-from-pi J1=PD" / "J1=pi-usb"
STAGE1_TARGET = "s1_x035_110.bin"   # "s1_x035_100.bin" = same-version reinstall (step 2)
STAGE1_RESTORE = "s1_x035_100.bin"
APP = "picohub_041.bin"
WANT = {"s1_x035_110.bin": (1, 1, 1, 0, 3), "s1_x035_100.bin": (1, 1, 0, 0, 3)}


def ld(n):
    with open(n, "rb") as fh:
        return fh.read()


name, sda, scl, _ = noknok.i2c_bus_pins()[0]
c = Conductor(sda=sda, scl=scl)
f = ModuleFlasher(c.i2c)
t0 = time.monotonic()


def say(tag, msg):
    print("PX %7.1f %-6s [%s] %s" % (time.monotonic() - t0, tag, LABEL, msg))


def hub():
    for _ in range(30):
        try:
            c.enumerate_all()
        except Exception:
            pass
        if c.picohub is not None:
            return c.picohub
        time.sleep(0.5)
    return None


def supply(h):
    try:
        s = h.status() if hasattr(h, "status") else None
        return "fw %s status %r" % (h.firmware_version, s)
    except Exception as e:
        return "fw %s status error %r" % (getattr(h, "firmware_version", "?"), e)


def probe():
    """Read-only: who answers where. Used after a failure; writes nothing."""
    out = []
    for a in (0x7E, 0x7F, 0x09, 0x0B, 0x0E):
        while not c.i2c.try_lock():
            pass
        try:
            b = bytearray(2)
            c.i2c.readfrom_into(a, b)
            out.append("0x%02X:%s" % (a, bytes(b).hex()))
        except OSError:
            out.append("0x%02X:-" % a)
        finally:
            c.i2c.unlock()
    return " ".join(out)


def install(path, h):
    t = time.monotonic()
    b, a = f.flash_stage1(ld(path), runtime_addr=h.address)
    ok = tuple(a) == WANT[path]
    say("PASS" if ok else "FAIL", "stage-1 %s: %r -> %r in %.1f s" % (path, b, a, time.monotonic() - t))
    if not ok:
        raise FlashError("stage-1 version after install %r, expected %r" % (a, WANT[path]))
    f.flash(ld(APP))
    h2 = hub()
    if h2 is None:
        raise FlashError("app did not come back after %s" % path)
    say("PASS", "app back at 0x%02X, %s" % (h2.address, supply(h2)))
    return h2


passes = 0
h = hub()
if h is None:
    say("SETUP", "no PicoHub found at start - check J1 power and the bus; nothing written")
else:
    say("START", "runs %d, target %s, %s" % (RUNS, STAGE1_TARGET, supply(h)))
    for i in range(1, RUNS + 1):
        try:
            h = install(STAGE1_TARGET, h)
            if STAGE1_TARGET != STAGE1_RESTORE:
                h = install(STAGE1_RESTORE, h)
            passes += 1
            say("RUN", "%d/%d OK" % (i, RUNS))
        except Exception as e:
            say("STOP", "run %d FAILED: %r" % (i, e))
            time.sleep(2)
            say("PROBE", probe())
            say("STOP", "NOTHING more written. Next: planx_forensic.sh on the Pi (no -p before it).")
            break
say("RESULT", "%d/%d installs OK (%s)" % (passes, RUNS, STAGE1_TARGET))
