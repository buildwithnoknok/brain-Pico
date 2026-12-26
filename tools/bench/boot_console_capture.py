#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# boot_console_capture.py - DEV-344 bench helper: soft-reboot the brain (Ctrl-C, Ctrl-D) and print its console
# for SECS seconds, so the "[mem] product start" line of a normal product boot can be read.
#   PICO_SERIAL=<serial> python3 tools/bench/boot_console_capture.py [secs] [grep...]
#   e.g. PICO_SERIAL=308F05591B251092 python3 tools/bench/boot_console_capture.py 100 "[mem]" "[CRASH]"
import glob, os, sys, time, serial
# Which Pico is mine: the shared rule in tools/pico.py (DEV-442). Two Picos and no PICO_SERIAL: stop.
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), d) for d in (".", "..", "../..")] + [
    os.path.expanduser("~/dev/pico")]
import pico as picoport  # noqa: E402
secs = float(sys.argv[1]) if len(sys.argv) > 1 else 60
pats = sys.argv[2:]
port = picoport.ports()[0]
s = serial.Serial(port, 115200, timeout=0.2)
s.write(b'\x03'); time.sleep(0.3); s.write(b'\x03'); time.sleep(0.3); s.write(b'\x04')
end, buf = time.time() + secs, b''
while time.time() < end:
    buf += s.read(4096)
    while b'\n' in buf:
        line, buf = buf.split(b'\n', 1)
        t = line.decode('utf-8', 'replace').rstrip()
        if not pats or any(p in t for p in pats):
            print(t, flush=True)
s.close()
