#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# dev418.py - Pi side of bench_dev418_loop.py. PICO_SERIAL picks the board, as for pico.py.
#   dev418.py log FILE          console with time stamps into FILE, follows the board over restarts (run detached)
#   dev418.py sum FILE          counts and times from such a log
import os
import re
import statistics
import sys
import time
# Which Pico is mine: the shared rule in tools/pico.py (DEV-442). Two Picos and no PICO_SERIAL: stop.
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), d) for d in (".", "..", "../..")] + [
    os.path.expanduser("~/dev/pico")]
import pico as picoport  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def log(path):
    import serial
    with open(path, "a", buffering=1) as f:
        while True:
            try:
                s = serial.Serial(picoport.ports(any_device=True)[0], 115200, timeout=1)
                f.write("%.1f == port open\n" % time.time())
                while True:
                    ln = s.readline()
                    if ln:
                        f.write("%.1f %s\n" % (time.time(), ln.decode("utf-8", "replace").strip()))
            except (IndexError, OSError, serial.SerialException):
                time.sleep(0.2)


def summary(path):
    closed, back, ntp, free, gap = None, [], [], [], 0
    count = {}
    for ln in open(path, errors="replace"):
        m = re.match(r"([\d.]+) B418 (\S+)(.*)", ln)
        if not m:
            continue
        t, what, rest = float(m[1]), m[2], m[3]
        if what != "ONLINE":
            count[what] = count.get(what, 0) + 1
            last = rest
        if what == "BACK":
            closed = t
            gap = max(gap, float(re.search(r"gap=([\d.]+)", rest)[1]))
            free.append(int(re.search(r"free=(\d+)", rest)[1]))
        if what == "ONLINE" and "ntp=None" not in rest and closed:
            ntp.append(t - closed)
            closed = None
    print(count)
    if ntp:
        print("WiFi back -> internet time after the restart: n=%d median %.1f s, max %.1f s" % (
            len(ntp), statistics.median(ntp), max(ntp)))
    if free:
        print("hotspot open: least free memory %d, longest product pause %.2f s" % (min(free), gap))
    print("last:", last)


{"log": log, "sum": summary}[sys.argv[1]](sys.argv[2])
