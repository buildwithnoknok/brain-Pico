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
# --plug-only: the console cable is data-only (5 V contact covered), so the plug alone switches the brain off.
# uhubctl is never called. Two Picos on one Pi: the port name (by-id) picks the brain, the other one keeps running.
# --idle N: N cuts while the product runs, before the installs (--rounds 0 = only these). Each one must be a real
# power loss: the console port goes away, the brain's clock starts again and the slot is still confirmed.
# The first cut that is not a real power loss stops the test.
# --console: order the product switch over the USB console (the same Store entry the /rpc op makes) instead of /rpc:
# for a brain that is paired with a phone, which refuses unsigned requests. The pairing is not touched.
# The WiFi of the Pi or the plug may drop: a round waits up to 20 minutes for the network before it counts.
# Without --console it needs NOKNOK_APP_CONTROLS = 1 (controls_flag.py). `where` cycles: during the manifest download, during the
# file downloads, right after a file was written. Console log of every round in ./cuts/.
import argparse, json, os, random, subprocess, sys, threading, time, urllib.request
import serial

ap = argparse.ArgumentParser()
for k in ("--brain", "--port", "--plug", "--plug-id"):
    ap.add_argument(k, required=True)
ap.add_argument("--rounds", type=int, default=5, help="cuts per place")
ap.add_argument("--repair", action="store_true", help="the product must start again by itself")
ap.add_argument("--plug-only", action="store_true", help="data-only console cable: no uhubctl")
ap.add_argument("--console", action="store_true", help="order over the console, not over /rpc")
ap.add_argument("--idle", type=int, default=0, help="cuts while the product runs, before the installs")
a = ap.parse_args()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
USB = ["true"] if a.plug_only else ["/usr/sbin/uhubctl", "-l", "2", "-a"]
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
    subprocess.run(USB + ["on" if on else "off"], check=True, capture_output=True)


def cut(log):
    """Cut both supplies at the same moment and keep reading: the last console line shows where it hit."""
    try:
        s = serial.Serial(a.port, 115200, timeout=0.02)
    except Exception:
        s = None
    u = subprocess.Popen(USB + ["off"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t = threading.Thread(target=plug_off)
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
    return seen


def plug_off():
    try:
        plug("/rpc/Switch.Set?id=0&on=false", 3)
    except OSError:
        pass                            # plug_is_off() tells


def plug_is_off():
    """False = the plug was not reached: no cut, the round does not count."""
    try:
        return not plug("/rpc/Switch.GetStatus?id=0", 3)["output"]
    except OSError:
        return False


def network(limit=1200):
    """Wait until the plug and GitHub answer. False = still not after `limit`."""
    end = time.time() + limit
    while time.time() < end:
        try:
            plug("/rpc/Switch.GetStatus?id=0")
            urllib.request.urlopen(POC + PRODUCTS["button-light-v1"][0], timeout=8).read(10)
            return True
        except OSError:
            time.sleep(10)
    return False


def hello_after_cut():
    """(hello, seconds). The Pi's own network gaps do not count against the brain."""
    t0 = time.time()
    h = wait_hello(180)
    if not h and network():
        h = wait_hello(420)
    return h, time.time() - t0


def look():
    """Read clock, last reset and slots over the console. Stops the program: a soft restart follows."""
    import pico
    p = pico.Pico(port=a.port)
    try:
        p.enter_raw()
        out, _ = p.exec_raw("import time, microcontroller, dualbank\nprint('LOOK', time.monotonic(), "
                         "microcontroller.cpu.reset_reason, dualbank.info())", echo=False)
        p.exit_raw()
        p.reset()
    finally:
        p.ser.close()
    line = next(x for x in out.decode("utf-8", "replace").splitlines() if "LOOK" in x)
    line = line[line.index("LOOK") + 5:]
    return float(line.split()[0]), line


def console(code):
    """Run code that ends in a restart of the brain."""
    import pico
    p = pico.Pico(port=a.port)
    try:
        p.enter_raw()
        p.exec_raw(code, echo=False, timeout=15)
    except (OSError, TimeoutError):     # the port goes away with the restart
        pass
    finally:
        p.ser.close()


def order(manifest, script, pid):
    if not a.console:
        return rpc("provision", {"manifest_url": manifest, "script_url": script, "product_id": pid})
    console("import noknok as nk\nif nk.store().set('switch', %r): nk.hard_reset()" % {
        "script_url": script, "module_firmware": None, "product_id": pid, "config_defaults": None, "manifest_url": manifest})
    return {"accepted": True}           # the console line of the install proves it


def reboot():
    if a.console:
        console("import noknok as nk\nnk.hard_reset()")
    else:
        rpc("reboot")


def idle_cuts(n):
    """Cuts while the product runs. Returns the number of bad ones; stops at the first that is no real power loss."""
    bad = i = 0
    while i < n:
        if not network():
            sys.exit("SETUP FAIL: no network for 20 minutes")
        before, _ = look()
        t0 = time.time()
        wait_hello(120)
        time.sleep(random.uniform(2, 10))
        with open("cuts/idle%02d.log" % (i + 1), "wb") as log:
            cut(log)
        if not plug_is_off():
            power(True)
            print("the plug did not answer: cut repeated, not counted", flush=True)
            continue
        time.sleep(6)
        gone = not os.path.exists(a.port)
        power(True)
        h, took = hello_after_cut()
        at = time.time()
        up, line = look()
        real = gone and up < before + (at - t0) - 5
        ok = bool(h) and real and h["state"] == "provisioned" and "'confirmed'" in line.split("), (")[0]
        i, bad = i + 1, bad + (not ok)
        print("%s idle cut %d: %s, hello after %.0f s, console port %s, clock %.0f s before, %.0f s after | %s" % (
            time.strftime("%T"), i, "OK" if ok else "FAIL", took, "went away" if gone else "STAYED", before, up, line), flush=True)
        if not real:
            sys.exit("RESULT FAIL: this was no real power loss, test stopped")
        wait_hello(120)
    return bad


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
        reboot()
    except Exception:
        pass
    return wait_line(RUNS, 540, log)


if plug("/shelly")["id"] != a.plug_id:
    sys.exit("SETUP FAIL: another plug answers at %s" % a.plug)
os.makedirs("cuts", exist_ok=True)
bad = done = 0
try:
    h = wait_hello(60) or sys.exit("SETUP FAIL: the brain does not answer")
    if a.idle:
        bad += idle_cuts(a.idle)
        done += a.idle
        h = wait_hello(120) or sys.exit("RESULT FAIL: the brain went away")
    n = -1
    while n + 1 < a.rounds * len(WHERE):
        n += 1
        if not network():
            sys.exit("SETUP FAIL: no network for 20 minutes")
        where, marker, spread = WHERE[n % len(WHERE)]
        old = h["product"]["id"]
        new = next(p for p in PRODUCTS if p != old)
        m, s = PRODUCTS[new]
        with open("cuts/r%02d_%s.log" % (n + 1, where), "wb") as log:
            r = order(POC + m, POC + s, new)
            if not r.get("accepted") or not wait_line(marker, 60, log):
                sys.exit("SETUP FAIL in round %d: %s" % (n + 1, r))
            wait = random.uniform(0, spread)
            time.sleep(wait)
            last = [x for x in cut(log).decode("utf-8", "replace").splitlines() if x.strip()][-1:]
        if not plug_is_off():
            power(True)
            print("%s round %d: the plug did not answer: repeated, not counted" % (time.strftime("%T"), n + 1), flush=True)
            time.sleep(120)             # the install may finish
            h = hello_after_cut()[0] or sys.exit("RESULT FAIL: the brain went away without a cut")
            n -= 1
            continue
        time.sleep(3)
        gone = not os.path.exists(a.port)
        time.sleep(3)
        power(True)
        h, took = hello_after_cut()
        pid = h and h["product"]["id"]
        ok = bool(h) and gone and h["state"] == "provisioned" and pid in (old, new)
        done, bad = done + 1, bad + (not ok)
        print("%s cut %2d %-8s +%.1f s: %s after %3.0f s, %s, %s, alerts %s" % (
            time.strftime("%T"), n + 1, where, wait, "OK  " if ok else "FAIL", took,
            "no answer" if not h else "NEW" if pid == new else "OLD", "power was off" if gone else
            "POWER WAS NOT OFF", h and h["alerts"]), "| last line:", (last or ["(nothing new)"])[0][:90], flush=True)
        if not h or not gone:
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
        h = hello_after_cut()[0] or sys.exit("RESULT FAIL: the brain went away after cut %d" % (n + 1))
finally:
    power(True)
print("RESULT %s: %d cuts, %d bad" % ("PASS" if done and not bad else "FAIL", done, bad))
