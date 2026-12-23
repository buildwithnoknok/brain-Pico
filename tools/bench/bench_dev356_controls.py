#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""bench_dev356_controls.py - the app controls on a real, set-up brain (DEV-356).

Runs on any PC / Pi in the brain's network, standard library only. Exit 0 = PASS.

  bench_dev356_controls.py off    <brain>   controls off (shipped setting): ops missing, a product
                                            switch is refused, the brain keeps running
  bench_dev356_controls.py on     <brain>   controls on: whole console log in pages, then
                                            modules.search: restart, same product, same modules
  bench_dev356_controls.py reset  <brain>   DESTRUCTIVE: factory reset; the brain leaves the network
                                            and must open its noknok-setup-xxxx hotspot (check by eye)

Switch the setting with tools/bench/controls_flag.py. The password check: put the network's
password in the environment variable BRAIN_WIFI_PW (from the bench's own file, never typed or
printed); without it that check is SKIPPED.
"""
import json
import os
import sys
import time
import urllib.request

fails = 0


def check(name, ok, extra=""):
    global fails
    print("  %-62s %s %s" % (name, "PASS" if ok else "FAIL", "" if ok else extra), flush=True)
    fails += 0 if ok else 1


def rpc(host, op, timeout=10, **args):
    """(reply, bytes of the reply)"""
    req = urllib.request.Request("http://%s/rpc" % host,
                                 data=json.dumps({"id": 1, "op": op, "args": args}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw.decode()), len(raw)


def wait_restart(host, before, limit=120):
    """hello after a restart (its uptime is below the old one), or None."""
    end = time.monotonic() + limit
    while time.monotonic() < end:
        try:
            h = rpc(host, "hello", timeout=3)[0]
            if h["uptime"] < before:
                return h
        except Exception:
            pass
        time.sleep(1)
    return None


def modules(host):
    return sorted((m["type"], m["uid"] or "") for m in rpc(host, "status")[0]["modules"])


def read_log(host):
    lines, biggest, since = [], 0, 0
    while True:
        r, size = rpc(host, "log.get", since=since)
        if not r["ok"]:
            raise SystemExit("log.get: %r" % r)
        biggest = max(biggest, size)
        lines += r["lines"]
        if r["next"] >= r["total"] or not r["lines"]:
            return lines, biggest
        since = r["next"]


def mode_off(host):
    h = rpc(host, "hello")[0]
    if h.get("controls") is not False:       # an older brain, or controls on, would obey the reset
        raise SystemExit("STOP: hello.controls is %r (code.py %s), not false - nothing sent. Needs code.py "
                         "0.81+ with the controls off." % (h.get("controls"), h["versions"]["code"]))
    check("hello.controls is false", True)
    for op in ("factory_reset", "modules.search", "log.get"):
        check("%s does not exist" % op, op not in h["ops"] and
              rpc(host, op)[0].get("error") == "unknown op: " + op)
    r = rpc(host, "provision", product_id="bench-controls-off", manifest_url="https://raw."
            "githubusercontent.com/buildwithnoknok/poc/main/manifests/bench_does_not_exist.json")[0]
    check("product switch refused", r["ok"] is False and r.get("error") == "controls off", r)
    time.sleep(5)
    h2 = rpc(host, "hello")[0]
    check("the brain kept running, same product",
          h2["uptime"] > h["uptime"] and h2["product"] == h["product"], h2)


def mode_on(host):
    h = rpc(host, "hello")[0]
    check("hello.controls is true", h.get("controls") is True, h.get("controls"))
    lines, biggest = read_log(host)
    check("console log read (%d lines)" % len(lines), len(lines) > 5)
    check("every page fits one TCP segment (max %d B)" % biggest, biggest <= 1100)
    pw = os.environ.get("BRAIN_WIFI_PW")
    if pw:
        check("WiFi password not in the log", not any(pw in ln for ln in lines))
    else:
        print("  WiFi password not in the log: SKIPPED (BRAIN_WIFI_PW not set)")
    mods = modules(host)
    t0 = time.monotonic()
    r = rpc(host, "modules.search")[0]
    check("modules.search answered before the restart", r["ok"] and r.get("rebooting"), r)
    h2 = wait_restart(host, h["uptime"] + 1)
    check("brain back after %d s, same product" % (time.monotonic() - t0),
          h2 is not None and h2["product"] == h["product"] and h2["state"] == h["state"], h2)
    if h2:
        time.sleep(10)
        now = modules(host)
        check("same modules found again (%d)" % len(mods), now == mods, (mods, now))
        text = "\n".join(read_log(host)[0])
        print("  log shows '[active] learned': %s"        # INFO: the 80 kept lines may have moved on
              % ("yes" if "[active] learned" in text else "no (may be older than the kept lines)"))


def mode_reset(host):
    r = rpc(host, "factory_reset")[0]
    check("factory_reset answered before the wipe", r["ok"] and r.get("resetting"), r)
    time.sleep(60)
    try:
        rpc(host, "hello", timeout=5)
        gone = False
    except Exception:
        gone = True
    check("brain left the home network", gone)
    print("  NOW CHECK: the brain's noknok-setup-xxxx hotspot is visible")


if __name__ == "__main__":
    MODES = {"off": mode_off, "on": mode_on, "reset": mode_reset}
    if len(sys.argv) != 3 or sys.argv[1] not in MODES:
        raise SystemExit(__doc__)
    MODES[sys.argv[1]](sys.argv[2])
    print("RESULT %s" % ("PASS" if not fails else "FAIL (%d)" % fails))
    sys.exit(1 if fails else 0)
