# SPDX-License-Identifier: MIT
# Copyright (c) noknok
#
# DEV-319 bench: USB hot-plug of the LEDs 16x on the S3 brain, no hands. Runs ON the S3 brain
# (pico.py run, console on UART0). Continuous traffic to the module; the unplug is simulated on
# the DEVICE side: 0xB0 makes the module reset into its bootloader (app PID 4E4E leaves the bus
# = detach), CMD_BOOT starts the app again (re-attach). The host sees the same transfer errors
# and the same re-enumeration as for an unplug; VBUS stays on (no real cable pull, no hub port
# power: CircuitPython's usb.core does not list hubs, so it cannot switch port power).
# Prints per cycle: seconds until the driver marks the module gone, seconds until it is back
# after CMD_BOOT, and usb_stats(). Run: PICO_PORT=<console> python3 pico.py run <this> 300
import time, noknok_usb as nu
N = 10
l = nu.NoknokLEDs16.find()
print("found", l, getattr(l, "_uid_hex", None))
ser = l._uid_hex
f = nu.UsbModuleFlasher()
l.set_brightness(60); l.set_all(0, 0, 255)
print("stats0", l.usb_stats())
res = []
for c in range(N):
    for _ in range(3):
        l.set_all(0, 0, 255); time.sleep(0.5)
    t0 = time.monotonic()
    f.request_bootloader(ser)
    tg = None
    while time.monotonic() - t0 < 15:
        l.set_all(0, 0, 255)            # continuous traffic
        if not l.present and tg is None:
            tg = time.monotonic() - t0; break
        time.sleep(0.25)
    time.sleep(3)
    bl = f._wait_for(nu.UsbModuleFlasher.PID_BOOTLOADER, ser, 8)
    t1 = time.monotonic()
    if bl is None:
        print("cycle", c, "NO BOOTLOADER"); res.append((c, tg, None)); break
    f.boot(bl)
    tb = None
    while time.monotonic() - t1 < 15:
        l.set_all(0, 0, 255)
        if l.present and tb is None:
            tb = time.monotonic() - t1; break
        time.sleep(0.25)
    print("cycle", c, "gone_after_s", tg, "back_after_boot_s", tb, l.usb_stats())
    res.append((c, tg, tb))
    time.sleep(2)
print("status", l.status())
print("RESULT", res)
