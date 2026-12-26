#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev396_cuts.py - DEV-396 / DEV-437 (T-BRAIN-160 step 5, 183, 188): real power cuts on a Pico brain that has
# two supplies: the USB of a Pi 4 (console) and a PicoHub whose charger is on a Shelly plug. Runs on that Pi 4.
#
#   sudo python3 bench_dev396_cuts.py --brain <ip> --port /dev/serial/by-id/<pico> --plug <ip>
#        --plug-id <shellyplugmg3-...> [--rounds 5] [--idle N] [--repair] [--console]
#
# A cut: the plug goes off first and must confirm it. The brain keeps running from the Pi's USB (its modules are dark,
# an install does not need them). Then uhubctl takes the USB power away: ONE switch gives the exact moment.
# uhubctl -l 2 switches ALL USB ports of the Pi: everything else on it loses its USB power too, at every cut.
# 8 s off, then the plug, 1 s later the USB: the brain starts from the PicoHub, as at a customer.
# A cut counts only when it was a real power loss: the brain did not answer a ping while off, and its clock (hello
# "uptime") started again after that. The first cut that was none stops the test. A plug that does not answer = the USB
# is not cut and the round is repeated.
# PASS = after every cut the brain answers hello with the old or the new product, state "provisioned".
#
# --rounds N   N cuts at each of three places of a product install: during the manifest download, during the file
#              downloads, right after a file was written.
# --idle N     N cuts while the product runs, before the installs (--rounds 0 = only these). The slot must stay confirmed.
# --repair     (two-slot image only) after every cut the product must also START again within 10 minutes without a
#              person. Prints which repairs were needed.
# --console    order the product switch over the USB console (the same Store entry the /rpc op makes) instead of /rpc: for
#              a brain that is paired with a phone, which refuses unsigned requests. The pairing is not touched.
#              Without it the brain needs NOKNOK_APP_CONTROLS = 1 (controls_flag.py).
# The WiFi of the Pi or the plug may drop: a round waits up to 20 minutes for the network.
# The test stops at the first bad cut and leaves the brain as it is, with both supplies on.
# --shared-log FILE  one line per USB switch, for a session that watches another board on the same Pi:
#              "<unix seconds, 3 decimals> <local date time> USB OFF cut=<n>" and "... USB ON cut=<n>" (n counts every cut of
#              the USB, also over several runs of this script).
# Console log of every round in ./cuts/. Host test: tools/test_bench_cuts.py.
import argparse
import json
import os
import random
import subprocess
import sys
import time
import urllib.request

import serial

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

a = None                                # the arguments, set by main()
OFF_S = 8
RUNS = b"product.py present"
REPAIRS = (b"it is downloaded again", b"drive made new", b"nobody is setting up", b"default settings written")
POC = "https://raw.githubusercontent.com/buildwithnoknok/poc/main/"
PRODUCTS = {"button-light-v1": ("manifests/button-light.json", "scripts/button_light.py"),
            "multi-file-test-v1": ("manifests/multi-file-test.json", "scripts/multi_file_test.py")}
WHERE = (("manifest", b"[install] manifest ", 2.5), ("files", b"[install] manifest ", 6.0),
         ("write", b"product.py ok", 0.8))


def say(*text):
    print(time.strftime("%H:%M:%S"), *text, flush=True)


# -- the outside world (the host test replaces these) --------------------------------------------------------------
def rpc(op, args=None, timeout=4):
    req = urllib.request.Request("http://%s/rpc" % a.brain, headers={"Content-Type": "application/json"},
                                 data=json.dumps({"id": 1, "op": op, "args": args or {}}).encode())
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def plug(p):
    return json.load(urllib.request.urlopen("http://%s%s" % (a.plug, p), timeout=4))


def usb(on):
    subprocess.run(["/usr/sbin/uhubctl", "-l", "2", "-a", "on" if on else "off"], check=True, capture_output=True)
    shared(on)


def shared(on):
    """The time is taken when uhubctl has finished. A second ON without an OFF before it is not written."""
    if not a.shared_log:
        return
    try:
        rows = open(a.shared_log).read().splitlines()
    except OSError:
        rows = []
    offs = sum(" USB OFF " in x for x in rows)
    if on and not (rows and " USB OFF " in rows[-1]):
        return
    t = time.time()
    with open(a.shared_log, "a") as f:
        f.write("%.3f %s USB %s cut=%d\n" % (t, time.strftime("%Y-%m-%d %H:%M:%S"), "ON" if on else "OFF", offs + (not on)))
    os.chmod(a.shared_log, 0o644)


def github():
    urllib.request.urlopen(POC + PRODUCTS["button-light-v1"][0], timeout=8).read(10)


def pings():
    """True = the brain answered at least one of three pings."""
    return subprocess.run(["ping", "-c", "3", "-i", "0.5", "-W", "1", a.brain], stdout=subprocess.DEVNULL).returncode == 0


def console(code, restarts):
    """Run code on the brain. restarts = it ends in a restart; else its output comes back and the program starts again."""
    import pico
    p = pico.Pico(port=a.port)
    try:
        p.enter_raw()
        out, _ = p.exec_raw(code, echo=False, timeout=15)
        p.exit_raw()
        p.reset()
        return out.decode("utf-8", "replace")
    except (OSError, TimeoutError):     # the port goes away with the restart
        if not restarts:
            raise
    finally:
        p.ser.close()


# -- power ---------------------------------------------------------------------------------------------------------
def plug_off():
    """True = the plug says that it is off."""
    for _ in range(3):
        try:
            plug("/rpc/Switch.Set?id=0&on=false")
            return not plug("/rpc/Switch.GetStatus?id=0")["output"]
        except OSError:
            time.sleep(1)
    return False


def power_on():
    """Charger first. The USB comes back in any case, also when the plug stays away (20 minutes)."""
    try:
        end = time.time() + 1200
        while True:
            try:
                plug("/rpc/Switch.Set?id=0&on=true")
                break
            except OSError:
                if time.time() > end:
                    raise
                time.sleep(2)
        time.sleep(1)
    finally:
        usb(True)


def network(limit=1200):
    """Wait until the plug and GitHub answer. False = still not after `limit`."""
    end = time.time() + limit
    while time.time() < end:
        try:
            plug("/rpc/Switch.GetStatus?id=0")
            github()
            return True
        except OSError:
            time.sleep(10)
    return False


class Console:
    """The console over restarts: opens the port again whenever it comes back. Everything goes into the log."""
    def __init__(self, log):
        self.log, self.s, self.seen = log, None, b""

    def poll(self):
        try:
            self.s = self.s or serial.Serial(a.port, 115200, timeout=0.05)
            d = self.s.read(4096)
        except Exception:
            self.close()
            time.sleep(0.05)
            return b""
        self.log.write(d)
        self.seen += d
        return d

    def close(self):
        if self.s:
            try:
                self.s.close()
            except Exception:
                pass
        self.s = None

    def wait(self, marker, limit):
        end = time.time() + limit
        while time.time() < end:
            self.poll()
            if marker in self.seen:
                return True
        return False

    def running(self):
        """Stop the program: does the message come from product.py? Then it was running. The program starts again."""
        try:
            self.s.write(b"\x03")
            old, end = len(self.seen), time.time() + 3
            while time.time() < end:
                self.poll()
            self.s.write(b"\x04")
        except Exception:
            return False
        return b"/product.py" in self.seen[old:]


def cut(con, wait):
    """Cut `wait` seconds from now. None = the plug did not go off: nothing was cut. Else (moment, answered while off)."""
    at = time.time() + wait
    if not plug_off():
        return None
    while time.time() < at:
        con.poll()
    usb(False)
    con.poll()
    t = time.time()
    con.log.write(b"\n=== CUT ===\n")
    con.close()
    time.sleep(2)                       # what is left in the capacitors
    alive = pings()
    time.sleep(max(0, t + OFF_S - time.time()))
    return t, alive


def back(con, product):
    """After power_on(): wait for hello and, with `product`, for the start of the product. (hello, seconds, product runs)
    hello gets "_start" = when the brain's clock began."""
    t0, h, took, runs, longer = time.time(), None, 0, False, False
    end, ask, con.seen = t0 + 600, t0 + 5, b""
    quiet = t0
    while True:
        d = con.poll()
        runs = runs or RUNS in con.seen
        if b"[install]" in d:
            quiet = time.time()
        if not h and time.time() >= ask:
            try:
                h = rpc("hello")
                h["_start"], took = time.time() - h["uptime"], time.time() - t0
            except Exception:
                ask = time.time() + 1
        if h and (runs or not product):
            return h, took, runs
        if h and time.time() - max(quiet, t0 + took) > 40:      # the line came before the port was open
            runs, quiet = con.running(), time.time()
        if time.time() > end:
            if h or longer or not network():
                return h, took, runs
            longer, end = True, time.time() + 300               # the Pi's own WiFi was away perhaps


def real(c, h):
    """Was it a power loss? The clock must have started when the power was back, not before."""
    return not c[1] and h["_start"] > c[0] + OFF_S - 2


def order(new):
    m, s = (POC + x for x in PRODUCTS[new])
    if not a.console:
        r = rpc("provision", {"manifest_url": m, "script_url": s, "product_id": new}, 8)
        if not r.get("accepted"):
            sys.exit("SETUP FAIL: %s" % r)
        return
    console("import noknok as nk\nif nk.store().set('switch', %r): nk.hard_reset()" % {
        "script_url": s, "module_firmware": None, "product_id": new, "config_defaults": None, "manifest_url": m}, True)


def one(name, where, marker, spread, product, log):
    """One counted cut. True = good."""
    con = Console(log)
    while True:
        if not network():
            sys.exit("SETUP FAIL: no network for 20 minutes")
        h, _, _ = back(con, False)
        if not h:
            sys.exit("RESULT FAIL: the brain went away before %s" % name)
        old = new = h["product"]["id"]
        if marker:
            new = next(p for p in PRODUCTS if p != old)
            con.close()
            con.seen = b""
            order(new)
            if not con.wait(marker, 90):
                sys.exit("SETUP FAIL: %s: the install did not start" % name)
        wait = random.uniform(0, spread)
        t = time.time()
        c = cut(con, wait)
        if c:
            break
        say("%s: the plug did not answer: not cut, repeated" % name)
        power_on()
        time.sleep(90)                  # the install ends
    last = [x for x in con.seen.decode("utf-8", "replace").splitlines() if x.strip()][-1:] or ["(nothing)"]
    power_on()
    h, took, runs = back(con, product)
    if not h:
        say("%s %-8s +%.1f s: FAIL, no answer | last line: %s" % (name, where, c[0] - t, last[0][:90]))
        sys.exit("RESULT FAIL: the brain did not come back")
    if not real(c, h):
        sys.exit("RESULT FAIL: %s was no real power loss (ping while off: %s, clock started %.0f s after the cut), test stopped"
                 % (name, "answered" if c[1] else "none", h["_start"] - c[0]))
    pid, text = h["product"]["id"], ""
    ok = h["state"] == "provisioned" and pid in (old, new) and (runs or not product)
    if not marker:
        time.sleep(3)
        con.close()
        text = console("import dualbank\nprint(dualbank.info())", False).strip()
        ok = ok and "'confirmed'" in text.split("), (")[0]
    repairs = ", ".join(x.decode() for x in REPAIRS if x in con.seen) or "none seen"
    say("%s %-8s +%.1f s: %s, hello after %.0f s, %s, %s, repairs: %s, alerts %s | last line: %s %s" % (
        name, where, c[0] - t, "OK" if ok else "FAIL", took, "same product" if new == old else "NEW" if pid == new else "OLD",
        "product runs" if runs else "PRODUCT DOES NOT START" if product else "product not checked", repairs,
        h["alerts"], last[0][:90], text))
    end = time.time() + 45              # an interrupted switch goes on after the restart: let it end
    while time.time() < end:
        con.poll()
    con.close()
    return ok


def main(argv=None):
    global a
    ap = argparse.ArgumentParser()
    for k in ("--brain", "--port", "--plug", "--plug-id"):
        ap.add_argument(k, required=True)
    ap.add_argument("--rounds", type=int, default=5, help="cuts per place")
    ap.add_argument("--idle", type=int, default=0, help="cuts while the product runs, before the installs")
    ap.add_argument("--repair", action="store_true", help="the product must start again by itself")
    ap.add_argument("--console", action="store_true", help="order over the console, not over /rpc")
    ap.add_argument("--shared-log", help="one line per USB switch, see above")
    a = ap.parse_args(argv)
    if plug("/shelly")["id"] != a.plug_id:
        sys.exit("SETUP FAIL: another plug answers at %s" % a.plug)
    os.makedirs("cuts", exist_ok=True)
    todo = [("idle", None, 5.0)] * a.idle + [WHERE[n % 3] for n in range(3 * a.rounds)]
    bad = n = 0
    try:
        for n, (where, marker, spread) in enumerate(todo, 1):
            with open("cuts/%s_c%02d_%s.log" % (time.strftime("%H%M%S"), n, where), "wb") as log:
                bad += not one("cut %2d of %d" % (n, len(todo)), where, marker, spread, a.repair or not marker, log)
            if bad:
                say("stopped after the first bad cut: the brain stays as it is, power on")
                break
    finally:
        power_on()
    print("RESULT %s: %d real cuts, %d bad" % ("PASS" if todo and not bad else "FAIL", n, bad), flush=True)
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
