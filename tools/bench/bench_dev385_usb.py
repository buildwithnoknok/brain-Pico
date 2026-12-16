# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev385_usb.py - DEV-385: do the USB LEDs modules survive a second enumeration and a GC?
# Runs ON the brain:   python3 tools/pico.py run tools/bench/bench_dev385_usb.py
# Needs at least one LEDs 8x or 16x on the USB port. Enumerates twice (what the brain
# start + a product do), drops the first driver, then 20 x (query, light, gc.collect()).
# PASS = every query answered and no error / gone / retry in usb_stats(). Run it several
# times in a row (and after `pico.py reset`) to cover the soft-reload path.
# Old driver (noknok_usb 1.9) on CircuitPython 11: "no endpoint 0x02", FAIL.

import gc, os
import noknok, noknok_usb as nu

c = noknok.Conductor()
c.enumerate_usb()
first = list(c.leds16) + list(c.leds)
c.enumerate_usb()
lamps = list(c.leds16) + list(c.leds)
first = None
gc.collect()

ok = 0
for i in range(20):
    good = bool(lamps)
    for m in lamps:
        good = m.version() is not None and good
        m.fill(0x002000)
        m.show()
    gc.collect()
    ok += good

stats = [m.usb_stats() for m in lamps]
for m in lamps:
    m.off()
clean = all(s["errors"] == 0 and s["gone"] == 0 for s in stats)
print("CircuitPython", os.uname().version.split()[0], "noknok_usb", nu.__version__,
      "lamps", len(lamps), "ok", ok, "/ 20", stats)
print("RESULT", "PASS" if lamps and ok == 20 and clean else "FAIL")
