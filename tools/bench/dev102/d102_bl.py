# SPDX-License-Identifier: MIT
# Copyright (c) noknok
#
# d102_bl.py (DEV-102 bench, runs ON THE PICO via pico.py run, right after a brain hard reset
# so a fresh PIO-USB host sees the module in its bootloader, DEV-45):
#   CFG = {"serial": "...", "enter": False, "s1": None, "boot": False, "reset": True}
#   enter: send 0xB0 to the running app (then reset; read it on the next run)
#   otherwise: print 0xB1 / 0xB2 diag / 0x03 status of the module in its bootloader,
#   optionally install a stage-1 image (flash_stage1), write an app ("app": path) or BOOT it, then hard-reset the brain.
CFG = {}
import time
import microcontroller
import noknok_usb
S = CFG["serial"]
found = noknok_usb.discover()
print("apps", [(s, k) for s, k, _ in found], "bootloaders", list(getattr(noknok_usb, "last_bootloaders", None) or []))
fl = noknok_usb.UsbModuleFlasher()
def raw(dev, cmd, n):
    fl._drain(dev)
    fl._send(dev, [cmd])
    buf = bytearray(n)
    try:
        k = dev.read(fl._EP_IN, buf, timeout=500)
    except Exception:
        k = 0
    return list(buf[:k])
if CFG.get("enter"):
    print("0xB0 sent:", fl.request_bootloader(S))
elif fl.present(S):
    print("0xB1", fl.get_version(S))
    bl = fl._bootloader(S)
    print("0xB2 diag", raw(bl, 0xB2, 5))
    print("0x03 status", raw(bl, 0x03, 2))
    if CFG.get("s1"):
        data = open(CFG["s1"], "rb").read()
        print("flash_stage1", CFG["s1"], len(data), fl.flash_stage1(data, serial=S))
    elif CFG.get("app"):
        from module_flasher import crc32
        data = open(CFG["app"], "rb").read()
        fl.erase(bl)
        for o in range(0, len(data), fl.CHUNK):
            fl.write_chunk(bl, data[o:o + fl.CHUNK])
        fl.verify(bl, crc32(data))
        fl.boot(bl)
        print("app", CFG["app"], len(data), "crc32 %08x" % crc32(data), "written, verified, BOOT sent")
    elif CFG.get("boot"):
        print("BOOT", fl.boot_only(S))
else:
    print("serial", S, "NOT in its bootloader")
if CFG.get("reset", True):
    print("hard reset")
    time.sleep(0.5)
    microcontroller.reset()
