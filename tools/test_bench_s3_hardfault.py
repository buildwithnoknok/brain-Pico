# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_bench_s3_hardfault.py - host test of the bench script tools/bench/bench_s3_hardfault.py against a made-up brain.
# It proves NOTHING about a real brain.   python -I tools/test_bench_s3_hardfault.py
import contextlib
import io
import os
import sys

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench")]
import bench_s3_hardfault as h        # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    fails += not ok
    print("%s  %s %s" % ("ok  " if ok else "FAIL", name, "" if ok else info))


class Clock:
    t = 0.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s

    def strftime(self, _):
        return "00:00:00"


CLOCK = h.time = Clock()


class Fake:
    """Brain, console and rig in one. `bad` = images that crash on every 10th disturbance."""
    def __init__(self, bad, own_supply=True, silent=False):
        self.bad, self.own, self.silent = bad, own_supply, silent
        self.image, self.base, self.good = "base", "base", "good"
        self.count, self.boot, self.hits, self.sent = 0, 0.0, 0, {"base": [], "good": []}
        self.buf, self.ser, self.con, self.starts = b"", self, self, 0

    # console
    def console(self, _name):
        self.buf = b""
        return self

    def close(self):
        pass

    def restart(self):
        self.boot, self.starts = CLOCK.t, self.starts + 1
        at = len(self.buf)
        self.buf += b"" if self.silent else h.b.PRODUCT
        return at

    def wait(self, what, _limit, since=0):
        return len(self.buf) if what in self.buf[since:] else None

    def write(self, x):
        self.sent[self.image].append(x)

    def send_break(self, s):
        self.sent[self.image].append(s)

    def hit(self, visible):
        self.hits += 1
        if self.image in self.bad and self.hits % 10 == 0:
            self.count, self.boot = self.count + 1, CLOCK.t
            if visible:
                self.buf += b"noknok safemode.py: safe mode (HARD_FAULT) - restart 1 of 2"
                self.buf += b"[SAFE] E31 CircuitPython safe mode (HARD_FAULT) - restarted by safemode.py, 1 of 2"

    # rig
    def run(self, _code, _timeout=60):
        return "", ""

    def look(self):
        return {"me": ["ota_0", "noknok-" + self.image, "confirmed"]}

    def must(self, code, word, _what, timeout=60):
        n, self.count = self.count, 0
        return "STATE %d %d POWER_ON" % (n, CLOCK.t - self.boot)

    def install(self, image):
        self.image, self.boot = image[:-4], CLOCK.t

    def to_base(self):
        self.install("base.bin")


def run(mode, *more, **kw):
    f = Fake(**kw)
    h.b.Rig, h.b.Web = (lambda a, power, web: f), (lambda *x: None)
    real = h.Bench.disturb

    def disturb(self, n):
        real(self, n)
        f.hit(mode != "usb")

    def usb(self, on):
        if not on and not f.own:
            f.boot = CLOCK.t + 8
    h.Bench.disturb, h.Bench.usb = disturb, usb
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            code = h.main([mode, "--images", "x", "--url", "http://pi:8124", "--rounds", "50"] + list(more))
    finally:
        h.Bench.disturb = real
    return code, out.getvalue(), f


USB = ("--usb-hub", "2")
for mode, more in (("burst", ()), ("idle", ()), ("usb", USB), ("usb", USB + ("--no-restart",))):
    name = " ".join((mode,) + more[2:])
    c, t, f = run(mode, *more, bad=("base", "good"))
    check(name + ": both crash = OLDER", c == 0 and "OLDER" in t and "base: 10 in 100 rounds, good: 10 in 100" in t, t)
    c, t, f = run(mode, *more, bad=("base",))
    check(name + ": only base crashes = SUSPECT", c == 1 and "SUSPECT" in t, t)
    c, t, f = run(mode, *more, bad=())
    check(name + ": no crash = NOT REPRODUCED", c == 3 and "NOT REPRODUCED" in t, t)
    check(name + ": base runs at the end", f.image == "base")
c, t, f = run("burst", bad=())
check("both images get the same bytes", f.sent["base"] == f.sent["good"] and len(f.sent["base"]) > 500)
c, t, f = run("usb", *USB, bad=(), own_supply=False)
check("a brain without its own supply is no verdict", c == 2 and "own supply" in t, t)
c, t, f = run("burst", bad=(), silent=True)
check("a product that does not start is no verdict", c == 2, t)
asked = []


def shy(_code, _timeout):
    asked.append(1)
    if len(asked) < 3:
        raise TimeoutError("no prompt")
    return "yes", ""


with contextlib.redirect_stdout(io.StringIO()):
    check("a brain that crashes on the check is asked again", h.patient(shy)("x") == ("yes", "") and len(asked) == 3)
check("few crashes on base only: not decided", h.verdict((4, 0), (100, 100), "ab")[1] == 3)
typed = b"".join(x for s in range(300) for k, x in h.burst(s) if k == "send")
check("noise can never type a command", all(c in (0, 3) or c > 127 for c in typed) and 3 in typed)
print("RESULT", "FAIL" if fails else "PASS")
sys.exit(1 if fails else 0)
