# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev365_legacy.py - DEV-365: make a bench brain look like one that was set up by an app
# before 1.16.0 (credentials with a script_url only, product in /data/product.py). Runs ON the
# brain (tools/pico.py run); hard-reset the brain afterwards. Set MODE first, e.g.
#   sed 's/^MODE = .*/MODE = "restore"/' bench_dev365_legacy.py > /tmp/x.py
#
#   legacy   old credentials + /data/product.py: the product must start, also after a power cut
#   lost     like legacy, but without product.py: the brain must offer setup, with the event
#            "[CFG] install REFUSED - no manifest_url", and must not download anything
#   restore  the brain's own credentials back: ALWAYS run this at the end
#
# Use a product with ONE file (e.g. Button Light): only product.py is copied. The slot is not
# touched. The original credentials wait in /data/wifi.dev365.json; the first run writes that
# file, later runs keep it. Passwords are never printed.
import os
import noknok as nk

MODE = "legacy"
WIFI, BACKUP, LEGACY = "/data/wifi.json", "/data/wifi.dev365.json", "/data/product.py"


def save(c):
    print("credentials saved: file", nk.write_json_atomic(WIFI, c), "store", nk.store().set("wifi", c))


own = nk.read_json(BACKUP)
if MODE == "restore":
    if own is None:
        print("FAIL: no backup on this brain")
    else:
        save(own)
        nk.remove(LEGACY, BACKUP)
        print("RESTORE OK")
else:
    c = own or nk.read_json(WIFI)
    rec = nk.store().get("pslot")
    if not (c and c.get("manifest_url") and rec and rec.get("src") == c["manifest_url"]):
        print("FAIL: needs a brain with a product installed from a manifest")
    else:
        if own is None:
            print("backup:", nk.write_json_atomic(BACKUP, c))
        if MODE == "legacy":
            with open("/data/p%d/product.py" % rec["n"], "rb") as src, nk.writable():
                with open(LEGACY, "wb") as dst:
                    while True:
                        b = src.read(1024)
                        if not b:
                            break
                        dst.write(b)
                os.sync()
        else:
            nk.remove(LEGACY)
        old = {k: v for k, v in c.items() if k != "manifest_url"}
        save(old)
        print("PREP OK:", MODE, "| product", c.get("product_id"), "| keys", sorted(old))
