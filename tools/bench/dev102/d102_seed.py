# SPDX-License-Identifier: MIT
# Copyright (c) noknok
#
# d102_seed.py (DEV-102 bench, runs ON THE PICO via pico.py run). Sets up a brain-driven
# step and hard-resets, so code.py does the work exactly as in the field (DEV-133/298):
#   CFG["apps"]  = {mf_key: [image_path, version]}  -> on-device cache fw_<mf_key>.bin/.json
#   CFG["s1"]    = [image_path, version] or None     -> cache slot fw_stage1_4 (layout 4)
#   CFG["visit"] = [serial, ...]  -> Conductor.usb_schedule_visit(serial, s1 version):
#                  Store record written BEFORE the 0xB0 (same code as the daily pass)
#   CFG["clear"] = True -> forget the Store "usb" record first
# The OTA check is marked NOT due (nvm[1:5] = now), so the boot after the reset takes the
# cache-only path and never replaces the seeded images. Needs an NTP-synced RTC.
CFG = {}
import json
import time
import microcontroller
import noknok as nk
import noknok_usb
from module_flasher import crc32

def seed(slot, path, version, layout=None):
    image = open(path, "rb").read()
    meta = {"version": version, "layout": layout, "size": len(image),
            "crc32": "%08x" % crc32(image)}
    with nk.writable():
        nk.write_atomic(nk.DATA_DIR + "/fw_%s.bin" % slot, image)
        nk.write_atomic(nk.DATA_DIR + "/fw_%s.json" % slot, json.dumps(meta))
    print("cache", slot, meta)

if CFG.get("clear"):
    nk.store().delete("usb")
    print("usb record cleared")
for key, (path, ver) in (CFG.get("apps") or {}).items():
    seed(key, path, ver)
if CFG.get("s1"):
    seed("stage1_4", CFG["s1"][0], CFG["s1"][1], layout=4)
if time.localtime().tm_year < 2026:
    raise SystemExit("RTC not synced - cannot mark the OTA check not due; boot online first")
microcontroller.nvm[1:5] = int(time.time()).to_bytes(4, "little")
print("OTA check marked done now")
if CFG.get("visit"):
    found = noknok_usb.discover()
    kinds = {s: k for s, k, _ in found}
    class _C(nk.Conductor):                      # only the Store/flasher helpers are used:
        def __init__(self):                      # no bus scan, no enumeration
            pass
    c = _C()
    keymap = {"noknokleds": "usb_leds", "noknokleds16": "usb_leds_16x"}
    for serial in CFG["visit"]:
        mf = keymap.get(kinds.get(serial))
        ok, why = c.usb_schedule_visit(serial, CFG["s1"][1], mf)
        print("visit", serial, mf, ok, why)
print("usb record:", nk.store().get("usb"))
if CFG.get("reset", True):
    print("hard reset")
    time.sleep(0.5)
    microcontroller.reset()
