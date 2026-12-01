# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-190: Maxi-like write rhythm (brightness + set_all every PERIOD s) behind the hub; log USB errors.
import time
from noknok import Conductor
PERIOD = 10; DUR = 300
c = Conductor(); c.enumerate()
h = c.picohub; h = h[0] if isinstance(h, list) else h
h.cycle_rail("usb", ms=500); time.sleep(2)
c.enumerate_all()
lamps = list(c.leds16) + list(c.leds)
print("lamps", [type(l).__name__ for l in lamps])
t0 = time.monotonic(); n = 0; errs = []
while time.monotonic() - t0 < DUR:
    for l in lamps:
        try:
            l.set_brightness(60 + (n % 3) * 20); l.set_all(255, 120, 40)
        except Exception as ex:
            errs.append((round(time.monotonic() - t0, 1), type(l).__name__, repr(ex)))
            print("ERR", errs[-1])
    n += 1
    time.sleep(PERIOD)
print("pushes", n, "errors", len(errs))
for l in lamps:
    try: l.off()
    except Exception as ex: print("off ERR", type(l).__name__, repr(ex))
