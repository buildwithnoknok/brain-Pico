# SPDX-License-Identifier: MIT
# Copyright (c) noknok
#
# d102_flash.py (DEV-102 bench, runs ON THE PICO via pico.py run): flash one app image
# onto one USB module directly (UsbModuleFlasher.flash: 0xB0 -> ERASE/WRITE/VERIFY/BOOT),
# no Store record, then watch the bus for WATCH_S seconds (PIDs seen, with timestamps),
# then hard-reset the brain if CFG["reset"]. Used to put a TEST app on a module
# (TEST_HANG_AT_BOOT build) or a new app outside the daily pass.
#   CFG = {"serial": "...", "image": "/x.bin", "watch_s": 40, "reset": True}
CFG = {}
import time
import microcontroller
import usb.core
import noknok_usb
from module_flasher import crc32

data = open(CFG["image"], "rb").read()
print("image", CFG["image"], len(data), "B crc32 %08x" % crc32(data))
fl = noknok_usb.UsbModuleFlasher()
t0 = time.monotonic()
try:
    fl.flash(data, serial=CFG["serial"], confirm_app=False)
    print("flashed + BOOT sent after %.1f s" % (time.monotonic() - t0))
except Exception as e:
    print("FLASH FAILED: %r" % e)
t1 = time.monotonic()
last = None
while time.monotonic() - t1 < CFG.get("watch_s", 40):
    try:
        pids = sorted(d.idProduct for d in usb.core.find(find_all=True) if d.idVendor == 0x1209)
    except Exception as e:
        pids = ["ERR %r" % e]
    if pids != last:
        print("t=%5.1f s PIDs %s" % (time.monotonic() - t1, ["%04X" % p if isinstance(p, int) else p for p in pids]))
        last = pids
    time.sleep(0.2)
if CFG.get("reset", True):
    print("hard reset")
    time.sleep(0.5)
    microcontroller.reset()
