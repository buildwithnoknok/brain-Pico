#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev331_ota_registry.py [BOOTS] - DEV-331 on hardware (T-BRAIN-083).
#
# On code.py 0.61/0.62 a Pico 2 W brain skipped the whole daily module OTA pass with
# "[fw] module registry unavailable (MemoryError())" on every boot: no free block big enough
# for TLS. This script, per boot:
#   1. via pico.py: make the OTA check due (nvm[0..4]) and reset the brain;
#   2. capture the console across the pass, the reload and the product start (sends nothing);
#   3. judge the log.
# PASS per boot = no "registry unavailable", no "nothing resolved", "[fw] all modules up to date"
# (or a firmware line of the pass), a product "up" line, no [CRASH] line, no "MemoryError".
# A boot whose console stays silent after the reset (Pico USB host wedge, DEV-45) is reported
# as WEDGED, not as a pass: power-cycle the rig and run again.
#
# Runs on the bench host (Pi4RFID, Smart Lamp Maxi setup: PicoHub + LEDs 16x on J2 + I2C modules).
# Needs: ~/dev/pico/pico.py, pyserial. Reserve the rig first.
#   python3 tools/bench/bench_dev331_ota_registry.py 3     (logs: ~/dev331/boot_N.log)
import glob, os, re, subprocess, sys, time
import serial
# Which Pico is mine: the shared rule in tools/pico.py (DEV-442). Two Picos and no PICO_SERIAL: stop.
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), d) for d in (".", "..", "../..")] + [
    os.path.expanduser("~/dev/pico")]
import pico as picoport  # noqa: E402
picoport.ports()  # pins the board now, in the main thread

BOOTS = int(sys.argv[1]) if len(sys.argv) > 1 else 3
SECONDS = float(os.environ.get("SECONDS_CAP", "120"))
PICO = os.path.expanduser(os.environ.get("PICO_PY", "~/dev/pico/pico.py"))
OUT = os.path.expanduser("~/dev331")
os.makedirs(OUT, exist_ok=True)

ARM = """import microcontroller
microcontroller.nvm[0] = 0xC0          # OTA check due
microcontroller.nvm[1:5] = bytes(4)
print("armed; reset")
microcontroller.reset()
"""


def arm():
    path = os.path.join(OUT, "arm.py")
    with open(path, "w") as f:
        f.write(ARM)
    subprocess.run(["python3", PICO, "run", path, "20"], capture_output=True, text=True, timeout=60)


def capture(seconds, logpath):
    end, p, buf = time.time() + seconds, None, b""
    with open(logpath, "w", buffering=1) as out:
        while time.time() < end:
            try:
                if p is None:
                    p = serial.Serial(picoport.ports()[0], 115200, timeout=0.2)
                    out.write(time.strftime("%T") + " == port open\n")
                buf += p.read(512)
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    out.write(time.strftime("%T ") + line.decode("utf-8", "replace").rstrip() + "\n")
            except Exception:
                if p is not None:
                    out.write(time.strftime("%T") + " == port lost\n")
                    try:
                        p.close()
                    except Exception:
                        pass
                p = None
                time.sleep(0.2)


def judge(text):
    if "[boot] noknok Pico W" not in text:
        return "WEDGED (no console after the reset, DEV-45: power-cycle the rig)"
    fails = []
    if "registry unavailable" in text:
        fails.append("registry unavailable")
    if "nothing resolved" in text:
        fails.append("nothing resolved")
    if "update check not due" in text:
        fails.append("pass not due (arming failed)")
    if not re.search(r"\[fw\] (all modules up to date|\w+: current is)", text):
        fails.append("no OTA pass result")
    if not re.search(r"\] up: ", text):
        fails.append("no product 'up' line")
    if "[CRASH]" in text or "MemoryError" in text:
        fails.append("[CRASH] / MemoryError in the log")
    return "PASS" if not fails else "FAIL: " + "; ".join(fails)


def main():
    results = []
    for n in range(1, BOOTS + 1):
        log = os.path.join(OUT, "boot_%d.log" % n)
        arm()
        capture(SECONDS, log)
        r = judge(open(log).read())
        results.append(r)
        print("boot %d: %s  (%s)" % (n, r, log))
    ok = sum(1 for r in results if r == "PASS")
    print("%d of %d boots PASS" % (ok, BOOTS))
    print("PASS" if ok == BOOTS else "FAIL")
    return 0 if ok == BOOTS else 1


if __name__ == "__main__":
    sys.exit(main())
