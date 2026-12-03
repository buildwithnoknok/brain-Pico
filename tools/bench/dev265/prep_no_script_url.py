# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# DEV-265 / T-BRAIN-010 - runs ON the brain (pico.py run). Makes the brain look like one provisioned
# WITHOUT a product URL: the saved credentials keep only ssid + password, product.py is removed.
# The original credentials are kept in /data/wifi.dev265.json for restore_creds.py (only the FIRST
# run writes the backup, so a second run never overwrites it with the stripped copy).
# The password is copied from the brain's own file and never printed.
import noknok as nk

W, B = "/data/wifi.json", "/data/wifi.dev265.json"
c = nk.read_json(W) or nk.store().get("wifi")
if not (isinstance(c, dict) and c.get("ssid")):
    print("PREP FAIL: no saved credentials on this brain")
else:
    if nk.read_json(B) is None:
        print("backup written:", nk.write_json_atomic(B, c))
    else:
        print("backup already there (kept)")
    s = {"ssid": c["ssid"], "password": c.get("password") or ""}
    print("stripped: file", nk.write_json_atomic(W, s), "store", nk.store().set("wifi", s))
    nk.remove("/data/product.py", "product.py")
    print("PREP OK: ssid", c["ssid"], "| old product_id", c.get("product_id"), "| script_url now MISSING")
