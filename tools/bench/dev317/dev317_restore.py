# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# dev317_restore.py - DEV-317 final run, Pico side (pico.py run dev317_restore.py 150).
# Runs AFTER each brain daily pass that installed PicoHub (X035) stage-1 1.1.0:
#   1. finds the PicoHub, prints its app version and the stage-1 version the brain REMEMBERS (Store "bl"),
#   2. puts stage-1 1.0.0 back with the brain's own Conductor.stage1_update() (+ app 0.4.1). That call reads
#      0xB1 BEFORE the install, so its "before" is an independent check that 1.1.0 really was on the chip,
#   3. stage1_update() also sets the remembered "bl" back to 1.0.0, so the next forced daily pass installs
#      1.1.0 again (the brain never downgrades on its own).
# Prints "R17 RESTORE OK" on success. Anything else: the run script stops (no retry, no recovery here).
# Files on the Pico: s1_x035_100.bin (3392 B febe532f), picohub_041.bin (17640 B a04c3d52).
import time
import noknok
from noknok import Conductor

S1_100 = "s1_x035_100.bin"
APP = "picohub_041.bin"
WANT_110 = (1, 1, 1, 0, 3)
WANT_100 = (1, 1, 0, 0, 3)


def ld(n):
    with open(n, "rb") as fh:
        return fh.read()


name, sda, scl, _ = noknok.i2c_bus_pins()[0]
c = Conductor(sda=sda, scl=scl)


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


h = hub()
if h is None:
    print("R17 NOHUB PicoHub not found on bus A - nothing written")
else:
    uid = getattr(h, "_uid_hex", None)
    bl = getattr(h, "bootloader", None)
    bl = tuple(bl) if bl else bl
    print("R17 STATE uid=%s addr=0x%02X app=%s stored_bl=%r" % (uid, h.address, h.firmware_version, bl))
    try:
        print("R17 SUPPLY %r" % (h.status(),))
    except Exception as e:
        print("R17 SUPPLY error %r" % (e,))
    entry = {"bus": "i2c", "address": h.address, "uid": uid, "type": "picohub",
             "i2c_bus": getattr(h, "i2c_bus", "A")}
    t = time.monotonic()
    try:
        res = c.stage1_update(entry, ld(S1_100), ld(APP))
    except Exception as e:
        print("R17 RESTORE FAILED %r (nothing more written)" % (e,))
        res = None
    if res is not None:
        before = tuple(res.get("before") or ())
        after = tuple(res.get("after") or ())
        print("R17 CHIP_BEFORE %r (%s)" % (before, "1.1.0 confirmed" if before == WANT_110 else "NOT 1.1.0"))
        h2 = hub()
        app = h2.firmware_version if h2 else None
        bl2 = getattr(h2, "bootloader", None) if h2 else None
        print("R17 AFTER chip=%r app=%s stored_bl=%r in %.1f s" % (after, app, bl2, time.monotonic() - t))
        if after == WANT_100 and res.get("app_restored") and h2 is not None and before == WANT_110:
            print("R17 RESTORE OK")
        else:
            print("R17 RESTORE MISMATCH")
