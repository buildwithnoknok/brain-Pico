#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# listen.py - passively read the Pico's serial console for N seconds (default 10), sending nothing.
import glob, sys, time, serial
import os, sys
# Which Pico is mine: the shared rule in tools/pico.py (DEV-442). Two Picos and no PICO_SERIAL: stop.
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), d) for d in (".", "..", "../..")] + [
    os.path.expanduser("~/dev/pico")]
import pico as picoport  # noqa: E402
picoport.ports()  # pins the board now, in the main thread
p = picoport.ports()[0]
s = serial.Serial(p, 115200, timeout=0.5)
end = time.time() + (float(sys.argv[1]) if len(sys.argv) > 1 else 10)
buf = b""
while time.time() < end:
    buf += s.read(512)
print("bytes:", len(buf))
print(buf[-1500:].decode("utf-8", "replace"))
