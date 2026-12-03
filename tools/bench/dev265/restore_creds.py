# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# DEV-265 / T-BRAIN-010 - runs ON the brain (pico.py run). Puts back the credentials saved by
# prep_no_script_url.py (file + Store copy) and removes product.py, so the next boot downloads
# the brain's OWN product again from its saved script_url. Deletes the backup afterwards.
import noknok as nk

W, B = "/data/wifi.json", "/data/wifi.dev265.json"
c = nk.read_json(B)
if isinstance(c, dict) and c.get("ssid"):
    print("restored: file", nk.write_json_atomic(W, c), "store", nk.store().set("wifi", c))
    nk.remove("/data/product.py", B)
    print("RESTORE OK: product_id", c.get("product_id"), "| own product downloads on the next boot")
else:
    print("RESTORE FAIL: no backup at", B)
