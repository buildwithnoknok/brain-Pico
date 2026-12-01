# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-190 step 7: power under load behind a hub + USB traffic soak. Read-only on the FS.
import time
from noknok import Conductor
c = Conductor(); c.enumerate()
h = c.picohub; h = h[0] if isinstance(h, list) else h
h.cycle_rail("usb", ms=500); time.sleep(2)
c.enumerate_all()
L = c.leds16[0]; E = c.leds[0] if c.leds else None
def snap(tag):
    s = L.status(); p = h.status()
    print("%-14s 16x vbus %s mV led_ma %s budget %s limited %s vbus_pct %s temp %s | hub iin %.3f A v5v %.3f" % (
        tag, s["vbus_mv"], s["led_ma"], s["budget_ma"], s["limited"], s["vbus_pct"], s["temp_c"], p["iin"], p["vin"] and p["v5v"]))
snap("idle")
L.set_brightness(128); L.white(255); time.sleep(2); snap("16x W mid")
if E: E.set_brightness(128); E.set_all(255, 255, 255); time.sleep(2); snap("+8x white")
L.set_brightness(255); L.set_all(255, 255, 255, 255); time.sleep(3); snap("16x RGBW full")
errs = 0; n = 0; t0 = time.monotonic()
while time.monotonic() - t0 < 180:
    try:
        L.set_all_pixels([((n * 7 + j * 16) & 0xFF, (n * 3) & 0xFF, j * 15, 128) for j in range(16)])
        if E: E.set_all_pixels([((n + j * 30) & 0xFF, 80, 200) for j in range(8)])
        n += 1
        if n % 500 == 0: snap("soak %d" % n)
    except Exception as ex:
        errs += 1; print("ERR at frame", n, repr(ex)); time.sleep(0.5)
        if errs > 5: break
snap("end")
print("frames", n, "errors", errs)
L.off()
if E: E.off()
