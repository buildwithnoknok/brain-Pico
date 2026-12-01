# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-190 read-only probe: library versions, USB modules + fw, I2C modules
import time, os
import noknok, noknok_usb
from noknok import Conductor
print("CP", os.uname().version)
print("noknok", noknok.__version__, "/ noknok_usb", noknok_usb.__version__)
c = Conductor()
t0 = time.monotonic()
n = c.enumerate_all()
print("enumerate_all: %d in %.1f s" % (n, time.monotonic() - t0))
for m in c.leds + c.leds16:
    print("USB %-13s serial %s fw %s" % (type(m).__name__, m._uid_hex, m.firmware_version))
for r in c.firmware_report({}):
    print("REP", r)
if c.leds16:
    print("STATUS16", c.leds16[0].status())
