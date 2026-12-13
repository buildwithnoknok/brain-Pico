# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev153_display_errors.py - DEV-153, tier S (host Python, no hardware).
#
# Display fw 0.7.1+ (DEV-44) clears its error byte on every status read. NoknokDisplay's
# wait_ready() reads status before every draw (auto_wait), so before noknok.py 1.44 an error
# from an earlier command in a sequence was cleared by the driver itself and d.status() only
# saw the LAST command's error. Proves, against tools/display_sim.py (read-to-clear like fw 0.7.1):
#   acc1     - unknown command 0x7A, two valid draws, d.status() -> error 2 once; next -> 0
#   first    - two errors before a status(): the first one is reported (the cause)
#   clean    - valid draws only: status() -> 0, no false error
#   i2c      - a failed status read returns (False, None) and keeps the pending error
#   noauto   - auto_wait off (no internal polls): status() still sees the module's own byte
#
#   python -I tools/test_dev153_display_errors.py      -> PASS / FAIL, exit 1 on a failure
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from display_sim import FakeI2C, VirtualPanel, _stub_modules

_stub_modules()
import noknok

fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-66s %s %s" % (name, "PASS" if cond else "FAIL", extra if not cond else ""))
    if not cond:
        fails += 1


class FailingI2C(FakeI2C):
    """fail_reads > 0: the next reads raise OSError (an I2C NAK)."""
    fail_reads = 0

    def readfrom_into(self, addr, buf):
        if self.fail_reads > 0:
            self.fail_reads -= 1
            raise OSError(5)
        return FakeI2C.readfrom_into(self, addr, buf)


def make():
    panel = VirtualPanel(160, 80)
    bus = FailingI2C(panel)
    d = noknok.NoknokDisplay(bus)
    d.info()
    return d, panel, bus


print("noknok.py", noknok.__version__)

print("acceptance 1: bad command, two valid draws, status")
d, p, bus = make()
d._send([0x7A])                                   # unknown command -> module error 2
d.fill_rect(0, 0, 10, 10, noknok.RED)             # each draw polls wait_ready() first
d.fill_rect(10, 0, 10, 10, noknok.GREEN)
busy, err = d.status()
check("d.status() after the sequence reports error 2", err == 2, (busy, err))
check("  ...the module really raised exactly one error (2)", p.err_log == [2], p.err_log)
busy, err = d.status()
check("  ...the next d.status() -> 0 (reported once)", err == 0, (busy, err))

print("\nfirst error wins")
d, p, bus = make()
d._send([0x7A])                                   # error 2
d.fill_rect(0, 0, 4, 4, noknok.RED)               # wait_ready reads + keeps 2
d._send([0x10])                                   # known command too short -> error 1 (sim rule)
d.fill_rect(4, 0, 4, 4, noknok.RED)
err = d.status()[1]
check("two errors before status(): the first (2) is reported", err == 2, (err, p.err_log))
check("  ...then 0", d.status()[1] == 0)

print("\nclean sequence")
d, p, bus = make()
for i in range(5):
    d.fill_rect(i * 8, 0, 8, 8, noknok.WHITE)
d.text("ok", x=0, y=20)
check("valid draws only: status() -> 0", d.status()[1] == 0 and p.err_log == [], p.err_log)

print("\nI2C error on the status read")
d, p, bus = make()
d._send([0x7A])
d.fill_rect(0, 0, 4, 4, noknok.RED)
bus.fail_reads = 1
check("failed read -> (False, None)", d.status() == (False, None))
check("  ...pending error kept for the next good read", d.status()[1] == 2)
check("  ...then 0", d.status()[1] == 0)

print("\nauto_wait off")
d, p, bus = make()
d.auto_wait = False
d._send([0x7A])
check("no internal polls: status() reads the module's byte (2)", d.status()[1] == 2)
check("  ...then 0", d.status()[1] == 0)

print("\n%s (%d failure%s)" % ("PASS" if not fails else "FAIL", fails, "" if fails == 1 else "s"))
sys.exit(1 if fails else 0)
