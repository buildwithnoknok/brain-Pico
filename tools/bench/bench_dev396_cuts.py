#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev396_cuts.py - DEV-396 / T-BRAIN-160 step 5: real power cuts while a product is being installed.
# Runs on a Pi 4 bench host. Each round: order a product switch over /rpc, wait for a console line, wait a
# little longer, cut BOTH supplies (Pi USB with uhubctl -l 2 = all Pi USB ports, and the carrier's Shelly
# plug), 6 s off, power on, wait for hello.
# PASS = after every cut the brain answers hello with the old or the new product, state "provisioned".
#
#   sudo python3 bench_dev396_cuts.py --brain <ip> --port /dev/serial/by-id/<pico> --plug <ip>
#        --plug-id <shellyplugmg3-...> [--rounds 5]
# --repair (DEV-437, two-slot image only): after every cut the product must also START again without a
# person (console line "product.py present"), whatever the cut damaged. Prints which repairs were needed.
# Needs NOKNOK_APP_CONTROLS = 1 (controls_flag.py). `where` cycles: during the manifest download, during the
# file downloads, right after a file was written. Console log of every round in ./cuts/.
import argparse, json, os, random, subprocess, sys, threading, time, urllib.request
import serial

ap = argparse.ArgumentParser()
for k in ("--brain", "--port", "--plug", "--plug-id"):
    ap.add_argument(k, required=True)
ap.add_argument("--rounds", type=int, default=5, help="cuts per place")
ap.add_argument("--repair", action="store_true", help="the product must start again by itself")
a = ap.parse_args()
RUNS = b"product.py present"
REPAIRS = (b"it is downloaded again", b"drive made new", b"nobody is setting up", b"default settings written")
POC = "https://raw.githubusercontent.com/buildwithnoknok/poc/main/"
PRODUCTS = {"button-light-v1": ("manifests/button-light.json", "scripts/button_light.py"),
            "multi-file-test-v1": ("manifests/multi-file-test.json", "scripts/multi_file_test.py")}
WHERE = (("manifest", b"[install] manifest ", 2.5), ("files", b"[install] manifest ", 6.0),
         ("write", b"product.py ok", 0.8))


def rpc(op, args=None, timeout=8):
    req = urllib.request.Request("http://%s/rpc" % a.brain, headers={"Content-Type": "application/json"},
                                 data=json.dumps({"id": 1, "op": op, "args": args or {}}).encode())
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def plug(p, tries=1):
    """The plug's WiFi can drop for a while: cutting OFF may fail (the round is repeated), ON must work."""
    for t in range(tries):
        try:
            return json.load(urllib.request.urlopen("http://%s%s" % (a.plug, p), timeout=4))
        except OSError:
            if t == tries - 1:
                raise
            time.sleep(2)


def power(on):
    plug("/rpc/Switch.Set?id=0&on=" + ("true" if on else "false"), 60 if on else 3)   # carrier first, then USB
    subprocess.run(["/usr/sbin/uhubctl", "-l", "2", "-a", "on" if on else "off"], check=True, capture_output=True)


def cut(log):
    """Cut both supplies at the same moment and keep reading: the last console line shows where it hit."""
    try:
        s = serial.Serial(a.port, 115200, timeout=0.02)
    except Exception:
        s = None
    u = subprocess.Popen(["/usr/sbin/uhubctl", "-l", "2", "-a", "off"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t = threading.Thread(target=plug, args=("/rpc/Switch.Set?id=0&on=false", 3))
    t.start()
    seen, end = b"", time.time() + 4
    while s and time.time() < end:
        try:
            seen += s.read(4096)
        except Exception:
            break
    log.write(seen + b"\n=== CUT ===\n")
    t.join()
    u.wait()
    if json.load(urllib.request.urlopen("http://%s/rpc/Switch.GetStatus?id=0" % a.plug, timeout=5))["output"]:
        raise SystemExit("SETUP FAIL: the plug did not switch off")
    return seen


def wait_hello(limit):
    end = time.time() + limit
    while time.time() < end:
        try:
            return rpc("hello", timeout=4)
        except Exception:
            time.sleep(2)


def wait_line(marker, limit, log):
    """True when the console shows `marker`. Reopens the port: the switch restarts the brain."""
    end, s, seen = time.time() + limit, None, b""
    while time.time() < end:
        try:
            s = s or serial.Serial(a.port, 115200, timeout=0.05)
            d = s.read(4096)
        except Exception:
            s = None
            time.sleep(0.1)
            continue
        log.write(d)
        seen = (seen + d)[-6000:]
        if marker in seen:
            s.close()
            return True
    return False


def started(log):
    """The product starts within 10 minutes. The line may be over before the port was open: one restart to see it."""
    if wait_line(RUNS, 60, log):
        return True
    try:
        rpc("reboot")
    except Exception:
        pass
    return wait_line(RUNS, 540, log)


if plug("/shelly")["id"] != a.plug_id:
    sys.exit("SETUP FAIL: another plug answers at %s" % a.plug)
os.makedirs("cuts", exist_ok=True)
bad = done = 0
try:
    h = wait_hello(60) or sys.exit("SETUP FAIL: the brain does not answer")
    for n in range(a.rounds * len(WHERE)):
        where, marker, spread = WHERE[n % len(WHERE)]
        old = h["product"]["id"]
        new = next(p for p in PRODUCTS if p != old)
        m, s = PRODUCTS[new]
        with open("cuts/r%02d_%s.log" % (n + 1, where), "wb") as log:
            r = rpc("provision", {"manifest_url": POC + m, "script_url": POC + s, "product_id": new})
            if not r.get("accepted") or not wait_line(marker, 60, log):
                sys.exit("SETUP FAIL in round %d: %s" % (n + 1, r))
            wait = random.uniform(0, spread)
            time.sleep(wait)
            last = [x for x in cut(log).decode("utf-8", "replace").splitlines() if x.strip()][-1:]
        time.sleep(3)
        gone = not os.path.exists(a.port)
        time.sleep(3)
        power(True)
        t0 = time.time()
        h = wait_hello(180)
        pid = h and h["product"]["id"]
        ok = bool(h) and gone and h["state"] == "provisioned" and pid in (old, new)
        done, bad = done + 1, bad + (not ok)
        print("%s cut %2d %-8s +%.1f s: %s after %3.0f s, %s, %s, alerts %s" % (
            time.strftime("%T"), n + 1, where, wait, "OK  " if ok else "FAIL", time.time() - t0,
            "no answer" if not h else "NEW" if pid == new else "OLD", "power was off" if gone else
            "POWER WAS NOT OFF", h and h["alerts"]), "| last line:", (last or ["(nothing new)"])[0][:90], flush=True)
        if not h:
            break
        if a.repair:
            with open("cuts/r%02d_%s.after.log" % (n + 1, where), "w+b") as log:
                runs = started(log)
                log.seek(0)
                text = log.read()
            print("         product %s; repairs: %s" % ("runs" if runs else "DOES NOT START: FAIL", ", ".join(
                x.decode() for x in REPAIRS if x in text) or "none seen"), flush=True)
            bad += ok and not runs
        time.sleep(45)                  # an interrupted switch goes on after the restart: let it end
        h = wait_hello(180) or sys.exit("RESULT FAIL: the brain went away after cut %d" % (n + 1))
finally:
    power(True)
print("RESULT %s: %d cuts, %d bad" % ("PASS" if done and not bad else "FAIL", done, bad))
