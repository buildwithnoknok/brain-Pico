#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# dev317_watch.py SECONDS - DEV-317 final run, Pi side. Listens to the brain's console (sends NOTHING) during
# one daily update pass and classifies it. Reopens the port when the brain resets. Only ONE serial reader at a time.
# Exit codes (dev317_run.sh reads them):
#   0 = PicoHub stage-1 install reported OK ("[BL] ... picohub ... OK")
#   1 = PicoHub stage-1 install FAILED ("[BL] ... FAIL" or "[bl] picohub ...: stage-1 update FAILED")
#   2 = no PicoHub stage-1 attempt seen before the timeout
#   3 = the pass did not run ("update check not due")
#   4 = the test channel was not reachable (X035 stage-1 index fetch failed / not listed)
import glob, re, sys, time
import serial

PORT = "/dev/serial/by-id/usb-Raspberry_Pi_Pico*-if00"
N = float(sys.argv[1]) if len(sys.argv) > 1 else 540
s = None
buf = ""


def port():
    global s
    while s is None:
        try:
            s = serial.Serial(glob.glob(PORT)[0], 115200, timeout=0.3)
        except Exception:
            time.sleep(0.2)
    return s


def tail(sec):
    """Keep recording for `sec` seconds (what the brain does right after the event)."""
    global s
    end = time.time() + sec
    while time.time() < end:
        try:
            d = port().read(4096)
        except Exception:
            s = None
            continue
        if d:
            sys.stdout.write(d.decode("utf-8", "replace"))
            sys.stdout.flush()


end = time.time() + N
while time.time() < end:
    try:
        d = port().read(4096)
    except Exception:
        s = None
        continue
    if not d:
        continue
    t = d.decode("utf-8", "replace")
    sys.stdout.write(t)
    sys.stdout.flush()
    buf += t
    lines, buf = buf.split("\n")[:-1], buf.split("\n")[-1]
    for ln in lines:
        if "[BL]" in ln and "picohub" in ln:
            if " OK " in ln:
                tail(30)
                print("\nW17 RESULT OK :: " + ln.strip())
                sys.exit(0)
            tail(20)
            print("\nW17 RESULT FAIL :: " + ln.strip())
            sys.exit(1)
        if re.search(r"\[bl\] picohub .*stage-1 update FAILED", ln):
            tail(20)
            print("\nW17 RESULT FAIL :: " + ln.strip())
            sys.exit(1)
        if "update check not due" in ln:
            print("\nW17 RESULT NOTDUE :: " + ln.strip())
            sys.exit(3)
        if "CH32X035 stage-1 index fetch failed" in ln:
            print("\nW17 RESULT CHANNEL :: " + ln.strip())
            sys.exit(4)
print("\nW17 RESULT NOATTEMPT (no PicoHub stage-1 line in %.0f s)" % N)
sys.exit(2)
