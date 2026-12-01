# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
import time
import noknok_usb
from noknok import Conductor
c = Conductor(); c.enumerate()
h = c.picohub
h = h[0] if isinstance(h, list) else h
h.cycle_rail("usb", ms=500)
time.sleep(4)
print("usb_device", h.status()["inputs"]["usb_device"])
c.enumerate_usb() if hasattr(c, "enumerate_usb") else None
print("leds", len(c.leds), "leds16", len(c.leds16))
for m in c.leds + c.leds16:
    print("USB %-13s serial %s fw %s" % (type(m).__name__, m._uid_hex, m.firmware_version))
