#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_s3_hardfault.py - does an ESP32-S3 brain crash (CircuitPython safe mode, HARD_FAULT) more often on one image than
# on another? The same disturbance on both, in the order base, good, good, base, equal rounds. Run on a real
# ESP32-S3-Zero: burst, 27 Dec 2026 (DEV-462). idle and usb NOT YET; their logic is tested (tools/test_bench_s3_hardfault.py).
#
#   PICO_PORT=<console> python3 bench_s3_hardfault.py idle|burst|usb --images DIR --url http://<this host>:8124 [--rounds 50]
#
#   --images  base.bin = the image under suspicion (the brain runs it NOW), good.bin = the older one (slot images)
#   idle      no disturbance, one round = one minute of listening. Control: does it crash by itself?
#   burst     Ctrl-C, BREAK and noise on the console line while the product runs. The adapter keeps its power, so the
#             moment of a crash is in the log. The same bytes for both images. Harms nobody else on the Pi.
#   usb       --usb-hub 2: switches the Pi's USB off for 8 s, as in the power-cut runs. The brain needs its OWN supply; its
#             console adapter loses power and sends junk. Switches EVERY USB port of the Pi: reserve the whole Pi first.
#             --no-restart leaves the brain as the junk left it (usually at the REPL), as it was in the night of 26 Dec.
#
# A crash = safemode.py names it on the console, or its counter in nvm[6] went up. The counter is set back after each
# one, otherwise the third crash leaves the brain dark. Console logs in ./hardfault/. At the end base.bin runs again.
# Exit 0 = also on good.bin, 1 = only on base.bin (5 or more), 2 = SETUP, 3 = not decided or not reproduced.
import argparse
import os
import random
import re
import signal
import subprocess
import sys
import time

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import bench_brain_update as b          # noqa: E402

SAFE = re.compile(rb"safemode\.py: safe mode \((\w+)\)")     # once per crash (the E31 line of the next start repeats it)
PANIC = re.compile(rb"Guru Meditation Error")              # images that print a crash: safemode.py can be cut off by our own Ctrl-C
ENOUGH = 5          # all 5 crashes on one image by chance: 1 in 32
STATE = """
import microcontroller as m, time
c = m.nvm[6]
print('STATE', c & 15 if c & 0xF0 == 0xA0 else 0, int(time.monotonic()), m.cpu.reset_reason)
if c != 0xA0: m.nvm[6] = 0xA0
"""


def burst(seed):
    """What goes over the line in one round: ("send", bytes) or ("break", seconds). Never a byte that types a command,
    Ctrl-A, Ctrl-B, Ctrl-D or Enter."""
    rnd, out = random.Random(seed), []
    for _ in range(rnd.randint(3, 12)):
        kind = rnd.choice("ccbn")
        if kind == "c":
            out.append(("send", b"\x03" * rnd.randint(1, 40)))
        elif kind == "b":
            out.append(("break", rnd.uniform(0.001, 0.02)))
        else:
            out.append(("send", bytes(rnd.choice((0, 3, rnd.randint(128, 255))) for _ in range(rnd.randint(1, 60)))))
    return out


def verdict(count, rounds, names):
    """count = crashes on (base, good). Returns (text, exit code)."""
    base, good = count
    text = "%s: %d in %d rounds, %s: %d in %d rounds. " % (names[0], base, rounds[0], names[1], good, rounds[1])
    if good:
        return text + "OLDER: %s crashes too, so the fault did not come with %s" % (names[1], names[0]), 0
    if rounds[0] != rounds[1]:
        return text + "NOT DECIDED: not the same number of rounds", 3
    if base >= ENOUGH:
        return text + "SUSPECT: only %s crashes" % names[0], 1
    if base:
        return text + "NOT DECIDED: fewer than %d crashes, run more rounds" % ENOUGH, 3
    return text + "NOT REPRODUCED: this disturbance is not the cause, or it is rarer than this run can see", 3


def patient(run):
    """A brain that crashes on the Ctrl-C of the check itself does not answer: wait for its restart, ask again. The
    crash is not lost, it is in the counter."""
    def again(code, timeout=60):
        for n in (1, 2, 3):
            try:
                return run(code, timeout)
            except (TimeoutError, OSError) as x:
                print("%s no answer from the brain, try %d: %s" % (time.strftime("%T"), n, str(x)[-120:]), flush=True)
                if n == 3:
                    raise
                time.sleep(10)
    return again


class Bench:
    def __init__(self, a, r):
        self.a, self.r, self.con = a, r, None

    def listen(self, name):
        self.con = self.r.console(name)

    def state(self):
        """(crashes safemode.py counted since the last look, uptime). Stops the program."""
        self.con.close()
        m = re.search(r"STATE (\d+) (\d+)", self.r.must(STATE, "STATE", "no answer from the brain"))
        return int(m.group(1)), int(m.group(2))

    def start(self):
        """Restart and wait for the product. A crash on the way shows up in the log, too."""
        at = self.con.restart()
        if self.con.wait(b.PRODUCT, 120, at) is None:
            raise b.Setup("the product does not start: %r" % self.con.buf[-300:])

    def usb(self, on):
        subprocess.run(["sudo", "-n", "/usr/sbin/uhubctl", "-l", self.a.usb_hub, "-a", "on" if on else "off"],
                       check=True, stdout=subprocess.DEVNULL, timeout=30)

    def disturb(self, n):
        if self.a.mode == "idle":
            time.sleep(60)
            return
        time.sleep(random.Random(n).uniform(0.5, 8))        # also while it still joins the WiFi
        if self.a.mode == "burst":
            for kind, x in burst(n):
                if kind == "send":
                    self.con.ser.write(x)
                else:
                    self.con.ser.send_break(x)
            time.sleep(4)
            return
        try:
            self.usb(False)
            time.sleep(8)
        finally:
            self.usb(True)
        time.sleep(6)

    def round(self, n, label, start):
        """One disturbance, with a fresh start of the product before it or not. Returns the number of crashes in it."""
        self.listen("%s_%d" % (label, n))
        try:
            if start:
                self.start()
            t = time.time()
            self.disturb(n)
            seen = [x.decode() for x in SAFE.findall(self.con.buf)]
            counted, up = self.state()
        finally:
            self.con.close()
        if self.a.mode == "usb" and not counted and not seen and up < time.time() - t - 2:
            raise b.Setup("the brain restarted without a crash (up %d s): has it its own supply?" % up)
        crashes = max(len(seen), counted, len(PANIC.findall(self.con.buf)))
        if crashes:
            print("%s %s round %d: CRASH x%d %s" % (time.strftime("%T"), label, n, crashes, ",".join(seen) or "(counter)"),
                  flush=True)
        return crashes

    def leg(self, label, first):
        """--rounds rounds on the image that runs now."""
        self.listen(label + "_clear")
        self.state()
        got, fresh = 0, self.a.mode == "burst" or (self.a.mode == "usb" and not self.a.no_restart)
        for n in range(first, first + self.a.rounds):
            got += self.round(n, label, n == first or fresh)      # a new image: its product starts at least once
        print("%s %s: %d crashes in %d rounds" % (time.strftime("%T"), label, got, self.a.rounds), flush=True)
        return got


def main(argv=None):
    ap = argparse.ArgumentParser(description="ESP32-S3 brain: HARD_FAULT on two images under the same disturbance")
    ap.add_argument("mode", choices=("idle", "burst", "usb"))
    ap.add_argument("--images", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--rounds", type=int, default=50, help="per leg, four legs (default 50)")
    ap.add_argument("--usb-hub")
    ap.add_argument("--no-restart", action="store_true")
    ap.add_argument("--logs", default="hardfault")
    a = ap.parse_args(argv)
    a.url, a.brain, a.keep_module = a.url.rstrip("/"), "esp32s3", []
    if a.mode == "usb" and not a.usb_hub:
        ap.error("usb needs --usb-hub")
    signal.signal(signal.SIGTERM, signal.default_int_handler)      # stopped from outside: still clean up
    r, code = None, 2
    count, rounds = [0, 0], [0, 0]
    try:
        r = b.Rig(a, None, b.Web(a.images, int(a.url.rsplit(":", 1)[1])))
        r.run = patient(r.run)
        names = (r.base, r.good)
        me = r.look()["me"]
        print("start: %s" % (me,), flush=True)
        if me[1] != "noknok-" + r.base:
            raise b.Setup("the brain runs %s, base.bin is %s" % (me[1], r.base))
        bench = Bench(a, r)
        for leg, which in enumerate((0, 1, 1, 0)):
            if leg in (1, 3):
                r.install(("base.bin", "good.bin")[which])
            # legs 0/1 and 3/2 get the same rounds, so both images get the same bytes
            count[which] += bench.leg("%s_leg%d" % (names[which], leg + 1), 0 if leg in (0, 1) else a.rounds)
            rounds[which] += a.rounds
        text, code = verdict(count, rounds, names)
        print("RESULT " + text)
    except (b.Setup, OSError, TimeoutError, subprocess.CalledProcessError, KeyboardInterrupt) as x:
        print("RESULT SETUP: %s (crashes so far: base %d, good %d)" % (x or "stopped by hand", count[0], count[1]))
    finally:
        try:
            if r:
                r.to_base()
                r.console("end").restart()
                time.sleep(1)
                r.con.close()
        except Exception as x:
            print("CLEAN-UP NOT COMPLETE, check the brain: %r" % (x,))
    return code


if __name__ == "__main__":
    sys.exit(main())
