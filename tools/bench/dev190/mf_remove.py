# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-190: add (ADD=1) or remove (ADD=0) usb_leds in the bench product module_firmware. Never prints the password.
ADD = 0
import json, noknok as nk
p = nk.DATA_DIR + "/wifi.json"
w = json.load(open(p))
mf = w.get("module_firmware") or {}
if ADD: mf["usb_leds"] = {"min": "1.8.0"}
else: mf.pop("usb_leds", None)
w["module_firmware"] = mf
with nk.writable():
    nk.write_atomic(p, json.dumps(w))
print("module_firmware now", json.load(open(p))["module_firmware"])
