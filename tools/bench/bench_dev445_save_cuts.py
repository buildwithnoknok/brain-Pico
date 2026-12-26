#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev445_save_cuts.py - DEV-445: real power cuts exactly while the brain saves its Store. ESP32-S3 brain, T-BRAIN-195.
# NOT RUN ON A REAL BRAIN YET (25 Dec 2026): only its logic is tested (tools/test_bench_dev445.py).
#
#   PICO_PORT=<console> python3 bench_dev445_save_cuts.py --plug IP --plug-id shellyplugmg3-... [--usb-hub 2] [--cuts 20]
#
# A brain that gets ALL its power and its console from the Pi's USB: PICO_PORT=<by-id name> ... --usb-only 2 (uhubctl -l 2: every
# USB port of the Pi goes dark, tell the others first) --ip <brain>. Its console comes back too late to see the product start, so
# `hello` is asked instead. Proof of a cut: the console went away and the uptime began again. A reset reason other than POWER_ON
# then means the brain restarted itself once more (safe mode). The console dies a few ms before the brain does, so up to two more saves than it reported are accepted.
# --cut-log FILE writes every switch with its time, for others who watch.
#
# The brain's program is stopped and saves one test entry again and again, in turn with a full and with a normal Store.
# It says <B n> before and <E n> after save n: a cut with <B n> as the last word hit the save. Counts only such cuts.
# After every power-on the brain must hold test entry n-1 or n, undamaged, and WiFi, roles, settings and pairing unchanged
# (compared by salted hash, no value is printed). A start through safe mode is a fault too (patch 0007). Stops at the first loss. The test entry is removed at the end.
# On an image with CircuitPython 11.0.0 a loss after a few cuts is what DEV-445 describes. Exit 0 PASS, 1 FAIL, 2 SETUP.
import argparse
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.request

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import bench_brain_update as b          # noqa: E402  (plug, console, proof of the cut)

KEY = "bench445"
SAVE = """
import noknok as nk
st = nk.store()
st.delete(%r)
room = st._cap() - st._build(st._cap()) - 60
size = max(1, room) if %r else min(max(1, room), 300)
print('<ROOM %%d>' %% room)
n = %d
while True:
    n += 1
    v = [n, chr(65 + n %% 26) * size]
    print('<B %%d>' %% n)
    if not st.set(%r, v): raise OSError('save refused')
    print('<E %%d>' %% n)
"""
READ = """
import noknok as nk, sys, time
v = nk.store().get(%r)
good = isinstance(v, list) and len(v) == 2 and v[1] == chr(65 + v[0] %% 26) * len(v[1])
import microcontroller
print('WHY', microcontroller.cpu.reset_reason, int(time.monotonic()))
print('ENTRY', v[0] if good else -1 if v is None else -2, sys.version.split()[2] if ' CircuitPython ' in sys.version else sys.version.split()[0])
"""


class UsbOnly:
    """The Pi's USB hub is the brain's only supply. It is switched on again whatever happens in between."""
    def __init__(self, hub, log):
        self.hub, self.log, self.n = hub, log, 0

    def usb(self, on):
        subprocess.run(["sudo", "-n", "/usr/sbin/uhubctl", "-l", self.hub, "-a", "on" if on else "off"],
                       check=True, stdout=subprocess.DEVNULL, timeout=30)
        if self.log:
            with open(self.log, "a") as f:
                f.write("%.3f %s USB %s cut=195-%d\n" % (time.time(), time.strftime("%F %T"), "ON" if on else "OFF", self.n))

    def off(self):
        self.n += 1
        self.usb(False)

    def on(self):
        self.usb(True)
        self.t_on = time.time()

    def wait_on(self, _con):
        time.sleep(9)
        self.on()


class Rig(b.Rig):
    def __init__(self, a, power):               # no images, no web server
        self.a, self.power, self.salt = a, power, os.urandom(8)
        self.rounds, self.bad = 0, []
        os.makedirs(a.logs, exist_ok=True)

    def product_runs(self, limit=420):
        end = time.time() + limit
        while time.time() < end:
            try:
                q = urllib.request.Request("http://%s/rpc" % self.a.ip, data=b'{"id":1,"op":"hello"}', headers={"Content-Type": "application/json"})
                h = json.load(urllib.request.urlopen(q, timeout=3))
                if h.get("state") == "provisioned" and h.get("uptime", 1e9) < time.time() - self.power.t_on + 5:
                    return True
            except (OSError, ValueError):
                pass
            time.sleep(0.5)
        return False

    def entry(self):
        out = self.must(READ % KEY, "ENTRY", "no answer from the brain")
        w = re.search(r"WHY (\S+) (\d+)", out)
        self.why, self.up = w.group(1), int(w.group(2))
        m = re.search(r"ENTRY (-?\d+) (\S+)", out)
        return int(m.group(1)), m.group(2)


def one(r, n, full, keep):
    """One cut. Returns (last save number, did it hit a save, what is wrong)."""
    con = r.console("save")
    b.stop_program(con)
    at = con.mark()
    con.ser.write((SAVE % (KEY, full, n, KEY)).encode() + b"\x04")
    if con.wait(b"<E %d>" % (n + 1), 30, at) is None:
        text = con.buf[at:][-300:]
        con.close()
        raise b.Setup("the brain does not save: %r" % text)
    time.sleep(random.uniform(0.2, 2.0))
    since = r.cut(con)
    said = re.findall(rb"<([BE]) (\d+)>", con.buf[at:since])
    word, last = said[-1][0], int(said[-1][1])
    ran = r.product_runs() if r.a.usb_only else con.wait(b.PRODUCT, 420, since)
    safe = b"safe mode (" in con.buf[since:]        # said by safemode.py; every round is a cold start
    con.close()
    got, _ = r.entry()
    if r.a.usb_only:
        if r.up > time.time() - r.power.t_on + 5:
            raise b.Setup("no real power loss: the brain is up for %d s" % r.up)
        safe = safe or "POWER_ON" not in r.why          # one more restart after the power came back
    now = r.look()["keep"]
    inside = word == b"B"
    why = ([] if ran else ["the product did not start"]) + (["the start went through safe mode"] if safe else [])
    # the last words may still have been on their way to the console: one more save is allowed
    low, high = (last - 1 if inside else last), last + (2 if r.a.usb_only else 1)
    if got == -1:
        why.append("the test entry is GONE")
    elif got == -2:
        why.append("the test entry is damaged")
    elif not low <= got <= high:
        why.append("the brain holds save %d, not %d to %d" % (got, low, high))
    why += ["Store entry '%s' changed" % k for k in sorted(set(keep) | set(now)) if keep.get(k) != now.get(k)]
    r.rounds += 1
    print("%s cut %-3d %-6s Store, %-14s save %d, holds %d %s" % (time.strftime("%T"), r.rounds, "full" if full else "normal",
          "inside" if inside else "between saves", last, got, " | " + "; ".join(why) if why else "ok"), flush=True)
    return max(last, got) + 1, inside, why


def main(argv=None):
    ap = argparse.ArgumentParser(description="DEV-445: power cuts while the Store is saved")
    ap.add_argument("--plug")
    ap.add_argument("--plug-id")
    ap.add_argument("--usb-only", metavar="HUB", help="the Pi's USB hub is the brain's only supply")
    ap.add_argument("--cut-log")
    ap.add_argument("--ip", help="the brain's address, with --usb-only")
    ap.add_argument("--usb-hub")
    ap.add_argument("--cuts", type=int, default=20, help="cuts that must hit a save (default 20)")
    ap.add_argument("--logs", default="save_cuts")
    a = ap.parse_args(argv)
    a.brain = "pico2w" if a.usb_only else "esp32s3"     # how a cut is proven: port gone, or the ROM's power-on line
    if a.usb_only and not a.ip:
        ap.error("--usb-only needs --ip")
    r = power = None
    inside, bad = 0, []
    try:
        power = UsbOnly(a.usb_only, a.cut_log) if a.usb_only else b.Shelly(a)
        r = Rig(a, power)
        keep = r.look()["keep"]
        print("start: CircuitPython %s, Store entries %s" % (r.entry()[1], json.dumps(sorted(keep))), flush=True)
        n = 0
        while inside < a.cuts and not bad:
            if r.rounds >= 3 * a.cuts:
                raise b.Setup("only %d of %d cuts hit a save, no verdict" % (inside, r.rounds))
            n, hit, bad = one(r, n, r.rounds % 2 == 0, keep)
            inside += hit
        code = 1 if bad else 0
        print("RESULT %s: %d cuts, %d inside a save, %s" % ("FAIL" if bad else "PASS", r.rounds, inside, "; ".join(bad) or "0 losses"))
    except (b.Setup, OSError, TimeoutError) as x:
        code = 2
        print("RESULT SETUP: %s" % (x,))
    finally:
        try:
            if power:
                power.on()
            if r:
                r.must("import noknok as nk\nnk.store().delete(%r)\nnk.store().scrub()\nprint('CLEAN')" % KEY, "CLEAN", "clean-up")
        except Exception as x:
            print("CLEAN-UP NOT COMPLETE, check the brain: %r" % (x,))
    return code


if __name__ == "__main__":
    sys.exit(main())
