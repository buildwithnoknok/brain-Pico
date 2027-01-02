#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# app_releases.py - DEV-228: test releases for the noknok app and one bench S3 (T-APP-228): writes one signed
# release record + newest.json and serves the folder until Ctrl+C. It touches no brain.
#
#   python3 app_releases.py IMAGES http://<this host>:8099 KEY.pem NUMBER IMAGE [--security] [--notes TEXT]
#                           [--min-app 99.0.0] [--bad-signature] [--no-serve]
#
# IMAGES = folder with good.bin (9.0.1), hang.bin (9.0.2), crash.bin (9.0.3), as for s3_update.py
# KEY    = a TEST key: python tools/signing/nk_sign.py testkey <folder outside every repository>
# The brain needs in settings.toml:  NOKNOK_BENCH_RELEASES = "<the address>"  and NOKNOK_TEST_KEY = "<public key>"
# (images before code.py 0.140 check the signature only with NOKNOK_REQUIRE_SIGNED = 1). The app: "noknok TEST" built with
#   gh workflow run test-apk.yml -R buildwithnoknok/poc-private -f release_key=<public key> -f releases_url=<the address>
import argparse
import functools
import http.server
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "signing")]
import nk_sign                       # noqa: E402
import s3_update                     # noqa: E402

ap = argparse.ArgumentParser()
for name in ("images", "url", "key", "number", "image"):
    ap.add_argument(name)
ap.add_argument("--security", action="store_true")
ap.add_argument("--notes", default="Test release.")
ap.add_argument("--min-app")
ap.add_argument("--bad-signature", action="store_true")
ap.add_argument("--no-serve", action="store_true")
a = ap.parse_args()

s3_update.publish(a.images, a.url, a.number, a.image)
path = os.path.join(a.images, a.number, "release.json")
with open(path) as fh:
    rec = json.load(fh)
rec["notes"] = a.notes
if a.security:
    rec["severity"] = "security"
if a.min_app:
    rec["min_app"] = a.min_app
with open(path, "w", newline="\n") as fh:
    json.dump(rec, fh)
nk_sign.sign(a.key, "release", path, test_key=True)
if a.bad_signature:
    with open(path, "a") as fh:
        fh.write("\n")               # one byte more than was signed
with open(os.path.join(a.images, "newest.json"), "w") as fh:
    json.dump({"format": 1, "newest": [a.number]}, fh)
print("newest: %s with %s%s" % (a.number, a.image, " (WRONG SIGNATURE)" if a.bad_signature else ""))
if not a.no_serve:
    port = int(a.url.rsplit(":", 1)[1].strip("/"))
    print("serving %s on port %d, Ctrl+C ends it" % (a.images, port), flush=True)
    http.server.ThreadingHTTPServer(("", port), functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=a.images)).serve_forever()
