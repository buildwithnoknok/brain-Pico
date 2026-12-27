#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_s3_ctrlc.py - DEV-462: does an ESP32-S3 image crash when several Ctrl-C arrive in a row? Fast and without the
# product: a tiny program runs at the prompt (raw REPL), a burst of Ctrl-C stops it, again and again.
#
#   PICO_PORT=<console> python3 bench_s3_ctrlc.py IMAGE.bin --images DIR --url http://<this host>:8124
#                       [--guest] [--tries 300] [--runs 3] [--logs ctrlc]
#
#   --images  base.bin = the image that must run at the end, plus IMAGE.bin; all of them slot images
#   --guest   IMAGE.bin is an official CircuitPython without our patches: it cannot confirm itself, so it runs ONCE and the
#             next restart, or its crash, brings back the image from before. Installed again for every run.
#   --runs    a run ends at the first crash or after --tries bursts
#
# Needs images that print a crash (CONFIG_ESP_SYSTEM_PANIC_PRINT_REBOOT). Prints the address of every crash.
# Exit 0 = no crash in any run, 1 = crashed, 2 = SETUP. The brain does NOT go back to base.bin by itself: the caller does it.
import argparse
import os
import random
import re
import sys
import time

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import bench_brain_update as b          # noqa: E402
import bench_s3_hardfault as h          # noqa: E402

PROGRAM = b"def f(n):\n if n: return f(n - 1)\n while True: pass\nprint('<' + 'A>')\nf(12)\n\x04"
CRASH = re.compile(rb"Guru Meditation|ESP-ROM")
END = re.compile(rb"\x04>|Guru Meditation|ESP-ROM")
WHERE = re.compile(rb"error address: (0x[0-9a-f]+)[\s\S]*?PC\s+: (0x[0-9a-f]+)")


def prompt(con):
    """The raw REPL, whatever ran before. One Ctrl-C at a time: two in a row are what is tested here."""
    for _ in range(8):
        con.ser.write(b"\x03")
        time.sleep(0.7)
        at = con.mark()
        con.ser.write(b"\r\x01")
        if con.wait(b"raw REPL", 2, at) is not None:
            return
    raise b.Setup("no prompt: %r" % con.buf[-200:])


def official(con):
    """Proof that no patch of ours is in the image: patch 0002 would add dualbank.info()."""
    at = con.mark()
    con.ser.write(b"import os, dualbank\nprint('GUEST', os.uname().version, hasattr(dualbank, 'info'), '.')\n\x04")
    con.wait(b" .", 5, at)
    m = re.search(rb"GUEST (.+) (True|False) \.", con.buf[at:])
    if not m or m.group(2) != b"False":
        raise b.Setup("not an official image: %r" % con.buf[at:][-200:])
    return m.group(1).decode()


def bursts(con, tries, rnd):
    """Returns (number of bursts sent, crashed?)."""
    for n in range(1, tries + 1):
        for again in (True, False):
            at = con.mark()
            con.ser.write(PROGRAM)
            a = con.wait(b"<A>", 5, at)
            if a is not None or CRASH.search(con.buf, at) or not again:
                break
            prompt(con)                                 # a late Ctrl-C can leave the raw REPL
        if a is None:
            if CRASH.search(con.buf, at):
                return n, True
            raise b.Setup("the test program does not start: %r" % con.buf[at:][-200:])
        time.sleep(rnd.uniform(0, 0.01))
        con.ser.write(b"\x03" * rnd.randint(2, 40))
        if con.wait(END, 5, a) is None:
            raise b.Setup("no answer after a burst: %r" % con.buf[a:][-200:])
        time.sleep(0.02)
        if CRASH.search(con.buf, a):
            return n, True
    return tries, False


def main(argv=None):
    ap = argparse.ArgumentParser(description="ESP32-S3: several Ctrl-C in a row")
    ap.add_argument("image")
    ap.add_argument("--images", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--guest", action="store_true")
    ap.add_argument("--tries", type=int, default=300)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--logs", default="ctrlc")
    a = ap.parse_args(argv)
    a.url, a.brain, a.keep_module = a.url.rstrip("/"), "esp32s3", []
    crashes, sent = 0, 0
    try:
        r = b.Rig(a, None, b.Web(a.images, int(a.url.rsplit(":", 1)[1])))
        r.run = h.patient(r.run)
        v = b.image_version(os.path.join(a.images, a.image))
        before = r.look()["me"]
        if not a.guest and before[1] != "noknok-" + v:
            print("installed", r.install(a.image)["me"], flush=True)
        for run in range(1, a.runs + 1):
            if a.guest:
                r.load(a.image)
            con = r.console("%s_run%d" % (v, run))
            try:
                at = con.restart()
                if a.guest:
                    time.sleep(6)
                elif con.wait(b.PRODUCT, 90, at) is None:
                    raise b.Setup("the product does not start")
                time.sleep(2)
                prompt(con)
                if a.guest and run == 1:
                    print("guest:", official(con), flush=True)
                n, bad = bursts(con, a.tries, random.Random(run))
                sent += n
                if bad:
                    crashes += 1
                    con.wait(re.compile(rb"entry 0x"), 10, con.mark() - 1)
                    time.sleep(1)
                    m = WHERE.search(con.buf)
                    print("%s run %d: CRASH at burst %d, address %s, PC %s" % (
                        (v, run, n) + (tuple(x.decode() for x in m.groups()) if m else ("not printed", "?"))), flush=True)
                else:
                    print("%s run %d: no crash in %d bursts" % (v, run, n), flush=True)
                    con.ser.write(b"import microcontroller as m; m.reset()\n\x04")
                    time.sleep(1)
            finally:
                con.close()
            time.sleep(12)
            r.must(h.STATE, "STATE", "no answer after the run")         # sets the crash counter back
            me = r.look()["me"]
            if a.guest and me[1] != before[1]:
                raise b.Setup("after the guest %s runs, not %s" % (me[1], before[1]))
        print("RESULT %s: %d of %d runs crashed, %d bursts" % (v, crashes, a.runs, sent), flush=True)
        return 1 if crashes else 0
    except (b.Setup, OSError, TimeoutError, KeyboardInterrupt) as x:
        print("RESULT SETUP: %s (%d crashes in %d bursts so far)" % (x or "stopped by hand", crashes, sent), flush=True)
        return 2


if __name__ == "__main__":
    sys.exit(main())
