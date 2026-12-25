# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev335_cap.py - DEV-335: passive brain console capture (sends nothing), used by bench_dev335_power_cycles.sh.
# Passive console capture for N seconds (sends nothing). usage: cap.py <seconds> <logfile>
import glob, sys, time, serial
import os, sys
# Which Pico is mine: the shared rule in tools/pico.py (DEV-442). Two Picos and no PICO_SERIAL: stop.
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), d) for d in (".", "..", "../..")] + [
    os.path.expanduser("~/dev/pico")]
import pico as picoport  # noqa: E402
picoport.ports()  # pins the board now, in the main thread
end = time.time() + float(sys.argv[1]); p = None; buf = b""
with open(sys.argv[2], "w", buffering=1) as out:
    while time.time() < end:
        try:
            if p is None:
                p = serial.Serial(picoport.ports()[0], 115200, timeout=0.2)
                out.write("%.1f == port open\n" % time.time())
            buf += p.read(512)
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                out.write("%.1f %s\n" % (time.time(), line.decode("utf-8", "replace").rstrip()))
        except Exception:
            if p is not None:
                out.write("%.1f == port lost\n" % time.time())
                try: p.close()
                except Exception: pass
            p = None
            time.sleep(0.2)
