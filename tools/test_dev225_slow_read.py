# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev225_slow_read.py - tier S (host Python): a module update on an ESP32-S3, where one status read
# blocks for 2 s while the module works on its flash (measured 24 Dec 2026: ERASE 2.01 s, VERIFY 2.03 s).
# Run from the repo root:   python -I tools/test_dev225_slow_read.py
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "software"))
CLK = [0.0]
time.monotonic, time.sleep = (lambda: CLK[0]), (lambda s: CLK.__setitem__(0, CLK[0] + s))
import module_flasher as mf          # noqa: E402


class Bus:
    """A module that needs `busy` seconds per command; a read in that time blocks for 2 s, then fails."""
    def __init__(self, dead=False, error=False):
        self.ready, self.dead, self.error, self.sent = 0.0, dead, error, []

    def try_lock(self): return True
    def unlock(self): pass

    def writeto(self, addr, data):
        self.sent.append(data[0])
        self.ready = 1e9 if self.dead and data[0] == mf.CMD_VERIFY else CLK[0] + 0.03

    def readfrom_into(self, addr, buf):
        if CLK[0] < self.ready:
            CLK[0] += 2.02
            raise OSError(116, "ETIMEDOUT")
        CLK[0] += 0.001
        buf[0], buf[1] = (mf.ST_ERROR, 4) if self.error and self.sent[-1:] == [mf.CMD_VERIFY] else (mf.ST_READY, 0)


fails = 0


def check(name, ok, note=""):
    global fails
    print("  %-70s %s %s" % (name, "PASS" if ok else "FAIL", "" if ok else note))
    fails += not ok


def flash(**k):
    b, t = Bus(**k), CLK[0]
    try:
        return mf.ModuleFlasher(b).flash(bytes(300)), b, CLK[0] - t
    except mf.FlashError as e:
        return str(e), b, CLK[0] - t


r, b, t = flash()
check("slow reads: the update goes through and the module is started", r is True and b.sent[-1] == mf.CMD_BOOT, r)
r, b, t = flash(error=True)
check("an error of the module is still reported", "code 4" in str(r) and b.sent[-1] == mf.CMD_VERIFY, r)
r, b, t = flash(dead=True)
check("a dead module still ends in a timeout, within 30 s", "timeout" in str(r) and t < 30, (r, t))
print("RESULT", "FAIL" if fails else "PASS")
sys.exit(fails)
