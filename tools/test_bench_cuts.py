#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_bench_cuts.py - host test of bench/bench_dev396_cuts.py with a made-up brain, plug, USB switch and clock.
#   python3 -I tools/test_bench_cuts.py
import contextlib
import io
import os
import random
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "bench"))
sys.modules.setdefault("serial", types.SimpleNamespace(Serial=None))
import bench_dev396_cuts as b                 # noqa: E402

real_time = b.time


class World:
    """Clock + brain. The brain runs while the plug (when its charger is on it) or the USB gives power."""
    def __init__(self, **fault):
        self.now, self.f, self.plug_on, self.usb_on = 1000.0, fault, True, True
        self.product, self.want, self.cuts, self.usb_cuts, self.log = "button-light-v1", None, 0, 0, []
        self.start, self.lines, self.dead, self.orders = 900.0, [], False, 0
        self.install_at = None

    # clock
    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s
        self.tick()

    def strftime(self, f):
        return real_time.strftime("%H%M%S" if "%H%M%S" in f else "%H:%M:%S", real_time.gmtime(self.now))

    # power
    def powered(self):
        return self.usb_on or self.plug_on or bool(self.f.get("other_supply"))

    def supply(self, was):
        if was and not self.powered():
            self.cuts += 1
            self.start, self.lines = None, []
        if not was and self.powered():
            if self.f.get("dead_after") == self.cuts:
                self.dead = True
            self.boot()

    def plug(self, p):
        self.sleep(0.1)
        gap = self.f.get("plug_gap")
        if gap and gap[0] <= self.now < gap[1]:
            raise OSError("no answer")
        if p == "/shelly":
            return {"id": "plug-x"}
        was = self.powered()
        if "Switch.Set" in p:
            self.plug_on = p.endswith("true") or bool(self.f.get("plug_stuck"))
            self.supply(was)
        return {"output": self.plug_on}

    def usb(self, on):
        was = self.powered()
        self.sleep(0.3)
        assert on or not self.plug_on, "the USB was cut before the plug was off"
        self.usb_cuts += not on
        self.usb_on = on
        b.shared(on)
        self.supply(was)

    # brain
    def boot(self):
        t = self.start = self.now
        self.lines = []
        if self.dead:
            return
        if self.want:
            self.lines = [(t + 6, "[install] manifest x"), (t + 9, "[install] get product.py"), (t + 12, "[install] product.py ok"),
                          (t + 14, "!switch")]
        elif self.f.get("no_product_after") is not None and self.cuts >= self.f["no_product_after"]:
            pass
        else:
            self.lines = [(t + self.f.get("line_at", 3), "[boot] product.py present")]

    def tick(self):
        while self.lines and self.lines[0][0] <= self.now and self.lines[0][1] == "!switch":
            self.product, self.want = self.want, None
            self.boot()
        if self.f.get("restarts_itself") and not self.usb_on and self.start and self.now - self.start > 3:
            self.start = self.now

    def rpc(self, op, args=None, timeout=4):
        self.sleep(0.2)
        if self.start is None or self.dead or self.now - self.start < 8:
            self.sleep(timeout)
            raise OSError("no answer")
        return {"uptime": self.now - self.start, "product": {"id": self.product}, "state": "provisioned", "alerts": []}

    def pings(self):
        self.sleep(1.5)
        return self.start is not None and not self.dead

    def console(self, code, restarts):
        self.sleep(1)
        if "switch" in code:
            self.orders += 1
            if self.f.get("gap_in_order") == self.orders:
                self.f["plug_gap"] = (self.now + 2, self.now + 60)
            self.want = next(p for p in b.PRODUCTS if p != self.product)
            self.boot()
            return None
        return "(('slot_a', 'noknok-0.111', '%s'), ('slot_b', 'noknok-0.105', 'confirmed'))" % (
            "new" if self.f.get("unconfirmed") else "confirmed")

    def Serial(self, port, baud, timeout=None):
        w = self
        if not (w.usb_on and w.start is not None and w.now - w.start > 1):
            raise OSError("no port")
        born = w.start

        class S:
            opened = w.now
            stop = False

            def read(s, n):
                w.sleep(0.05)
                if w.start != born or not w.usb_on:
                    raise OSError("port gone")
                out = b""
                if s.stop:
                    s.stop = False
                    return b'  File "/data/p0/product.py", line 4\nKeyboardInterrupt\n'
                while w.lines and w.lines[0][0] <= w.now and w.lines[0][1][0] != "!":
                    t, x = w.lines.pop(0)
                    if t >= s.opened:
                        out += x.encode() + b"\n"
                return out

            def write(s, d):
                s.stop = d == b"\x03" and not (w.f.get("no_product_after") is not None and w.cuts >= w.f["no_product_after"])

            def close(s):
                pass
        return S()


bad = []


def case(name, args, expect, cuts=None, **fault):
    random.seed(7)
    w = World(**fault)
    b.time, b.serial = w, types.SimpleNamespace(Serial=w.Serial)
    for f in ("rpc", "plug", "usb", "pings", "console"):
        setattr(b, f, getattr(w, f))
    b.github = lambda: w.sleep(0.2)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            b.main(["--brain", "x", "--port", "p", "--plug", "q", "--plug-id", "plug-x", "--console"] + args)
        except SystemExit as e:
            print(e)
    text = out.getvalue()
    ok = expect in text and w.usb_on and w.plug_on and (cuts is None or w.cuts == cuts)
    print("ok  " if ok else "FAIL", name, "" if ok else "\n%s\ncuts %d usb %s plug %s" % (text, w.cuts, w.usb_on, w.plug_on))
    if not ok:
        bad.append(name)
    return w, text


os.chdir(tempfile.mkdtemp())
w, t = case("good brain: 2 idle + 6 install cuts", ["--idle", "2", "--rounds", "2", "--repair"], "RESULT PASS: 8 real cuts, 0 bad", 8)
print("    simulated time per cut: %.0f s" % ((w.now - 1000) / 8))
w, t = case("shared log", ["--idle", "2", "--rounds", "0", "--shared-log", "s.log"], "RESULT PASS", 2)
case("shared log, second run", ["--idle", "1", "--rounds", "0", "--shared-log", "s.log"], "RESULT PASS", 1)
rows = [x.split() for x in open("s.log")]
if [x[3:] for x in rows] != [["USB", s, "cut=%d" % n] for n in (1, 2, 3) for s in ("OFF", "ON")]:
    bad.append("shared log")
    print("FAIL", rows)
if not 8 <= float(rows[1][0]) - float(rows[0][0]) < 14:
    bad.append("off time")
    print("FAIL off time", rows[:2])
case("start line over before the port opens: found by stopping the product", ["--idle", "1", "--rounds", "1", "--repair"],
     "RESULT PASS: 4 real cuts, 0 bad", 4, line_at=0.5)
case("another supply keeps the brain alive", ["--idle", "3", "--rounds", "0"], "no real power loss (ping while off: answered", 0, other_supply=1)
case("the same in an install", ["--rounds", "1"], "no real power loss", 0, other_supply=1)
case("alive and restarts by itself while off", ["--idle", "1", "--rounds", "0"], "ping while off: answered", 0, other_supply=1, restarts_itself=1)
w, t = case("plug away for a while: not cut, repeated", ["--rounds", "1"], "RESULT PASS: 3 real cuts, 0 bad", 3, gap_in_order=2)
if "not cut, repeated" not in t or w.usb_cuts != 3:
    bad.append("gap")
    print("FAIL the round was not repeated\n" + t)
case("product does not start after a cut", ["--rounds", "1", "--repair"], "PRODUCT DOES NOT START", None, no_product_after=2)
case("brain does not come back", ["--idle", "3", "--rounds", "0"], "RESULT FAIL: the brain did not come back", 2, dead_after=2)
case("slot no longer confirmed", ["--idle", "1", "--rounds", "0"], "RESULT FAIL: 1 real cuts, 1 bad", 1, unconfirmed=1)
print("RESULT", "FAIL" if bad else "PASS")
sys.exit(bool(bad))
