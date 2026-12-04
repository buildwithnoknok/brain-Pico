#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""bench_dev120_multifile.py - DEV-120 multi-file products on a real brain (bench host, Pi 4).

Talks to the brain over its home-WiFi /rpc (the same "product switch" the app and poc
tools/dev_install.py send), so it needs a brain that is set up and online, code.py 0.65+.
Every mode ends with a verdict line "RESULT PASS ..." or "RESULT FAIL ..." and exit 0 / 1.

  install   switch to multi-file-test-v1 (product.py + helper mf_colors.py + data file),
            wait for the restart; PASS = hello product.id is multi-file-test-v1, manifest_url
            is the poc manifest, state "provisioned", capabilities contain "files".
  switch    multi-file-test -> button-light -> multi-file-test; PASS = each switch lands and
            hello.product.manifest_url follows it.
  foreign   provision with a manifest_url outside poc main; PASS = accepted:false,
            reason "source_not_allowed", and hello still shows the product it had.
  yank N    N times: switch to the other product (multi-file <-> button-light), cut the brain's
            power at a random moment of the restart + download, restore it, wait; PASS = every
            time the brain runs EITHER the old OR the new product (state "provisioned", not
            parked, not unprovisioned). The power cut is the command in --cut (default: the
            Pi 4 USB 3 hub, tools/bench/power/usb_powercycle.sh). A brain fed from J1 needs
            the Shelly plug instead: --cut "python3 brain-Pico/tools/bench/rig/shelly.py cycle 3".
  check     after an app install: PASS = hello product.manifest_url equals --expect (use
            --expect none for an app before 1.16, which sends no manifest_url) and state
            "provisioned". Read-only, changes nothing on the brain.

  python3 brain-Pico/tools/bench/bench_dev120_multifile.py install --brain 192.168.1.50
  python3 brain-Pico/tools/bench/bench_dev120_multifile.py yank 10 --brain 192.168.1.50

Standard library only. Run from the folder that holds the brain-Pico clone. Logs to stdout;
redirect it into the run folder. No credentials needed (the brain is already on WiFi).
"""

import argparse
import json
import random
import subprocess
import sys
import time
import urllib.request

POC = "https://raw.githubusercontent.com/buildwithnoknok/poc/main/manifests/"
MULTI = POC + "multi-file-test.json"
SINGLE = POC + "button-light.json"
FOREIGN = "https://example.com/noknok/manifests/multi-file-test.json"
DEFAULT_CUT = "sh brain-Pico/tools/bench/power/usb_powercycle.sh 3"


def log(msg):
    print("%s %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def rpc(brain, op, args=None, timeout=10):
    body = json.dumps({"id": 1, "op": op, "args": args or {}}).encode()
    req = urllib.request.Request("http://%s/rpc" % brain, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def hello(brain, timeout=6):
    try:
        return rpc(brain, "hello", timeout=timeout)
    except Exception:
        return None


def manifest(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def provision_args(murl):
    """The product-switch fields the app sends, built from the published manifest."""
    m = manifest(murl)
    script = next(f["url"] for f in m["files"] if f.get("dest") == "product.py")
    req = m.get("requires")
    if not isinstance(req, list):
        req = (["files"] if len(m["files"]) > 1 else [])
    defaults = {f["id"]: f.get("default") for f in m.get("config_schema", [])
                if isinstance(f, dict) and f.get("id") and f.get("type") != "info"}
    return m["id"], {"script_url": script, "manifest_url": murl, "product_id": m["id"],
                     "module_firmware": m.get("module_firmware", {}),
                     "config_defaults": defaults, "requires": sorted(req)}


def wait_back(brain, limit_s=240):
    """Wait for the brain to answer hello again (restart + downloads take ~1-2 min)."""
    t0 = time.time()
    time.sleep(8)                       # it is going down now; do not catch the old instance
    while time.time() - t0 < limit_s:
        h = hello(brain)
        if h:
            return h, time.time() - t0
        time.sleep(3)
    return None, time.time() - t0


def summary(h):
    if not h:
        return "no answer"
    p = h.get("product") or {}
    return "state=%s product=%s manifest_url=%s code=%s caps=%s" % (
        h.get("state"), p.get("id"), p.get("manifest_url"),
        (h.get("versions") or {}).get("code"), ",".join(h.get("capabilities") or []))


def switch_to(brain, murl):
    pid, args = provision_args(murl)
    log("switch -> %s (%s)" % (pid, murl))
    r = rpc(brain, "provision", args, timeout=25)
    if not r.get("accepted"):
        log("refused: %s" % json.dumps(r))
        return False, None
    h, dt = wait_back(brain)
    log("back after %.0f s: %s" % (dt, summary(h)))
    p = (h or {}).get("product") or {}
    ok = bool(h) and p.get("id") == pid and p.get("manifest_url") == murl \
        and h.get("state") == "provisioned"
    return ok, h


def precheck(brain):
    h = hello(brain, timeout=8)
    log("brain %s: %s" % (brain, summary(h)))
    if not h:
        return None, "brain does not answer hello on /rpc"
    if h.get("ap"):
        return None, "brain is in setup mode: set it up with the app first"
    if "files" not in (h.get("capabilities") or []):
        return None, "brain has no 'files' capability: flash code.py 0.65+ first"
    return h, None


def mode_install(a):
    _, err = precheck(a.brain)
    if err:
        return False, err
    ok, h = switch_to(a.brain, MULTI)
    return ok, "multi-file-test installed and running" if ok else "did not land: " + summary(h)


def mode_switch(a):
    _, err = precheck(a.brain)
    if err:
        return False, err
    for murl in (MULTI, SINGLE, MULTI):
        ok, h = switch_to(a.brain, murl)
        if not ok:
            return False, "switch to %s did not land: %s" % (murl, summary(h))
    return True, "3 switches landed, manifest_url followed each"


def mode_foreign(a):
    h0, err = precheck(a.brain)
    if err:
        return False, err
    _, args = provision_args(MULTI)
    args["manifest_url"] = FOREIGN
    r = rpc(a.brain, "provision", args, timeout=25)
    log("reply: %s" % json.dumps(r))
    time.sleep(10)
    h1 = hello(a.brain)
    same = h1 and (h1.get("product") or {}).get("id") == (h0.get("product") or {}).get("id")
    ok = r.get("accepted") is False and r.get("reason") == "source_not_allowed" and bool(same)
    return ok, "refused with source_not_allowed, product unchanged" if ok else \
        "unexpected: reply=%s after=%s" % (json.dumps(r), summary(h1))


def mode_check(a):
    h = hello(a.brain, timeout=8)
    log("brain %s: %s" % (a.brain, summary(h)))
    if not h:
        return False, "brain does not answer hello on /rpc"
    want = None if a.expect in (None, "none") else a.expect
    got = (h.get("product") or {}).get("manifest_url")
    ok = got == want and h.get("state") == "provisioned"
    return ok, "manifest_url=%s state=%s (expected %s)" % (got, h.get("state"), want)


def mode_yank(a):
    h, err = precheck(a.brain)
    if err:
        return False, err
    ids = {}
    for murl in (MULTI, SINGLE):
        ids[murl] = provision_args(murl)[0]
    fails = 0
    for i in range(1, a.n + 1):
        cur = (h.get("product") or {}).get("id")
        target = SINGLE if cur == ids[MULTI] else MULTI
        old_id, new_id = cur, ids[target]
        _, args = provision_args(target)
        r = rpc(a.brain, "provision", args, timeout=25)
        if not r.get("accepted"):
            log("yank %d: switch refused %s" % (i, json.dumps(r)))
            return False, "switch refused before the cut"
        delay = random.uniform(a.min_s, a.max_s)
        log("yank %d/%d: %s -> %s, cut in %.1f s" % (i, a.n, old_id, new_id, delay))
        time.sleep(delay)
        rc = subprocess.call(a.cut, shell=True)
        log("yank %d: cut command exit %d" % (i, rc))
        h, dt = wait_back(a.brain, limit_s=300)
        p = (h or {}).get("product") or {}
        verdict = "old" if p.get("id") == old_id else "new" if p.get("id") == new_id else "NEITHER"
        good = bool(h) and h.get("state") == "provisioned" and verdict != "NEITHER"
        log("yank %d: %s after %.0f s -> %s (%s)" % (i, "OK" if good else "FAIL", dt, verdict,
                                                    summary(h)))
        if not good:
            fails += 1
            if not h:
                return False, "brain did not come back after yank %d" % i
        # let a pending install finish so the next round starts from a settled product
        time.sleep(a.settle)
        h = hello(a.brain) or h
    return fails == 0, "%d/%d yanks old-or-new, %d failures" % (a.n - fails, a.n, fails)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["install", "switch", "foreign", "yank", "check"])
    ap.add_argument("n", nargs="?", type=int, default=10, help="yank: number of cuts")
    ap.add_argument("--brain", required=True, help="brain IP or noknok-XXXX.local")
    ap.add_argument("--cut", default=DEFAULT_CUT, help="shell command that cuts + restores power")
    ap.add_argument("--min-s", type=float, default=4.0, help="yank: earliest cut after the switch")
    ap.add_argument("--max-s", type=float, default=40.0, help="yank: latest cut after the switch")
    ap.add_argument("--settle", type=float, default=90.0, help="yank: wait after the brain is back")
    ap.add_argument("--expect", help="check: the manifest_url the app should have sent, or none")
    a = ap.parse_args(argv)
    ok, why = {"install": mode_install, "switch": mode_switch,
               "foreign": mode_foreign, "yank": mode_yank,
               "check": mode_check}[a.mode](a)
    print("RESULT %s %s: %s" % ("PASS" if ok else "FAIL", a.mode, why), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
