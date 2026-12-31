#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""bench_dev490_link.py - DEV-490: does a WiFi join hold when it is made right after a soft restart? Pico 2 W, console only.

  PICO_SERIAL=<serial> python3 bench_dev490_link.py SSID [RUNS] [PAUSE,PAUSE,...]      an OPEN network, about 5 s per run

Each run: join, soft restart (the radio stays on), wait PAUSE seconds, join again, watch the link for 1.2 s, and join once more
when it was lost. Bench 31 Dec 2026, 0.133: pause 0.4 s = lost in 5 of 9 runs; 0, 0.2, 0.6 and 1.0 s = none.
noknok_main._join_holding() waits and looks for that reason. No change on the brain; restart it afterwards.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pico                                   # noqa: E402  (tools/pico.py)

ssid = sys.argv[1]
runs = int(sys.argv[2]) if len(sys.argv) > 2 else 9
pauses = sys.argv[3].split(",") if len(sys.argv) > 3 else ["0", "0.2", "0.4", "0.6", "1.0"]
HEAD = "import wifi, time\nr = wifi.radio\nS = %r\n" % ssid
FIRST = HEAD + "r.connect(S, '', timeout=15); time.sleep(0.3)\n"
SECOND = HEAD + """time.sleep(%s)
e = ''
try: r.connect(S, '', timeout=15)
except Exception as x: e = repr(x)
t = time.monotonic(); lost = None
while time.monotonic() - t < 1.2:
    if lost is None and not r.connected: lost = time.monotonic() - t
    time.sleep(0.005)
if lost is None: print('HELD')
else:
    try: r.connect(S, '', timeout=15); time.sleep(1.2)
    except Exception as x: e += ' / ' + repr(x)
    print('LOST after %%.3f s %%s, joined again: %%s' %% (lost, e, r.connected))
"""
b = pico.Pico()
b.enter_raw()
for p in pauses:
    lost = 0
    for _ in range(runs):
        b.exec_raw(FIRST, echo=False)
        b.ser.write(b"\x04")
        b._read_until(b"raw REPL; CTRL-B to exit\r\n>", timeout=8)
        out, err = b.exec_raw(SECOND % float(p), echo=False)
        txt = (out + err).decode("utf-8", "replace").strip()
        if txt != "HELD":
            lost += 1
            print("  ", txt[-200:], flush=True)
    print("pause %s s: lost %d of %d" % (p, lost, runs), flush=True)
b.exit_raw()
