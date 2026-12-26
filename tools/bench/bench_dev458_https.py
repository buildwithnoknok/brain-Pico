#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev458_https.py - DEV-458: the image download over HTTPS from GitHub. The bench web server is plain http and
# cannot show a fault of the HTTPS part (memory for the handshake on the Pico, redirect, going on after a dropout).
# Runs on the bench Pi, no power cuts, nothing is installed:
#   PICO_PORT=<console> python3 bench_dev458_https.py --images DIR --url http://<this host>:8124 [--brain pico2w|esp32s3]
#   --images = base.bin (the image the brain runs) and good.bin (9.0.1), as for bench_brain_update.py
# 1. Three real update starts whose image is an old public release file: the first block comes over HTTPS, then the file
#    is refused because it is no slot image. Fails when the handshake does not work in a real update.
# 2. fetch() with the whole file (3.4 MB) into a made-up slot: once undisturbed, twice with the WiFi switched off on the
#    way (joins again, goes on, checksum of the whole file is right).
import argparse
import os
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")]
import bench_brain_update as b      # noqa: E402

FILE = {"url": "https://github.com/buildwithnoknok/brain-Pico/releases/download/brain-0.78-cp11.0.0/noknok-brain-recovery.uf2",
        "size": 3510272, "sha256": "161b82c3c689c042d2bea0a656cc015df0cbc227a640b73fd293787f69e79b78"}
WHOLE = """
import noknok_main as m, noknok_image_step as s, wifi, time
if not wifi.radio.ipv4_address:
    c = m.load_wifi_credentials()
    for _ in range(4):
        if m.connect_wifi(c['ssid'], c['password']): break
        time.sleep(4)
class Bank:
    n = 0; cut = %d
    def flash(self, x, offset=0):
        if offset != self.n: raise ValueError('gap')
        self.n += len(x)
        if self.cut and self.n > self.cut:
            self.cut = 0; print('WIFI OFF'); wifi.radio.stop_station()
s._same = lambda *a: True
k = Bank()
try:
    s.fetch(k, {n: getattr(m, n) for n in ('log', '_session', 'load_wifi_credentials', 'connect_wifi')}, %r)
    print('WHOLE', k.n)
except Exception as x: print('END', repr(x), k.n)
"""

ap = argparse.ArgumentParser()
ap.add_argument("--images", required=True)
ap.add_argument("--url", required=True)
ap.add_argument("--brain", default="pico2w", choices=("esp32s3", "pico2w"))
ap.add_argument("--keep-module", action="append", default=[])
ap.add_argument("--logs", default="brain_update")
ap.set_defaults(cut=None, rounds=1, usb_hub=None)
a = ap.parse_args()
r = b.Rig(a, None, b.Web(a.images, int(a.url.rsplit(":", 1)[1])))
first = r.look()
if first["me"][1] != "noknok-" + r.base:
    raise SystemExit("RESULT SETUP the brain runs %s, base.bin is %s" % (first["me"][1], r.base))
try:
    r.settings()
    for i in range(3):
        before, con, since = r.start_release("https", **FILE)
        r.judge("https start %d" % (i + 1), before, con, since, [r.base], "refused after the first block", lambda text, s: [
            ("refused: the file is" in str((s["img"] or {}).get("why")), "not refused by its content: %s" % (s["img"],))])
finally:
    r.must(b.CLEAN % (first["orders"], first["release"], first["auto"]), "CLEAN", "Store")
    r.must(b.SETTINGS % ([],), "SET OK", "settings.toml")
for cut in (0, 1400000, 1400000):
    out, err = r.run(WHOLE % (cut, dict(FILE, version="9.0.1")), 480)
    ok = "WHOLE %d" % FILE["size"] in out and ("WIFI OFF" in out) == bool(cut)
    print("%-4s whole file, WiFi off at %d" % ("ok" if ok else "FAIL", cut), flush=True)
    print("\n".join("     " + x.strip()[:170] for x in out.splitlines() if "[upd]" in x and (" try " in x or "checked" in x)), err[-300:])
    if not ok:
        r.bad.append("whole file %d: %s" % (cut, out[-200:]))
con = r.console("end")
con.wait(b.PRODUCT, 120, con.restart())
con.close()
print("RESULT %s" % ("FAIL " + " | ".join(r.bad) if r.bad else "PASS"), flush=True)
os._exit(bool(r.bad))
