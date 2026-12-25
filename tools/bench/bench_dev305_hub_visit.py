#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev305_hub_visit.py [UID ...] - DEV-305 (and DEV-267) on hardware.
#
# A PicoHub (MOD-0011) in its bootloader has J2 off; the brain's USB host only finds the USB
# modules there again after a hard reset (DEV-45). Since code.py 0.60 every PicoHub bootloader
# visit in the OTA pass asks for that hard reset. This script provokes the visit:
#   1. via pico.py: forget the stored stage-1 version ("bl") of the given UIDs, make the OTA
#      check due (nvm[0..4]) and reset the brain;
#   2. capture the console across the resets (sends nothing) for SECONDS;
#   3. judge the log, then read the Store back (both "bl" values present again).
# PASS = every UID read without "could not read bootloader", the line
# "[usb] hard reset before the product: the PicoHub went into its bootloader", after that reset
# "USB: n module(s)" with n >= 1, a product "up" line, no [CRASH] line, crash counter 0.
#
# Runs on the bench host (Pi4RFID: PicoHub + LEDs 16x on J2 + LED Button on bus B).
# Default UIDs = the Pi4RFID PicoHub and its bus-B LED Button (DEV-267: bus B read, DEV-316).
# Needs: code.py >= 0.60 on the brain, ~/dev/pico/pico.py, pyserial. Reserve the rig first.
#   python3 tools/bench/bench_dev305_hub_visit.py            (log: ~/dev305/boot.log)
import glob, os, re, subprocess, sys, time
import serial
# Which Pico is mine: the shared rule in tools/pico.py (DEV-442). Two Picos and no PICO_SERIAL: stop.
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), d) for d in (".", "..", "../..")] + [
    os.path.expanduser("~/dev/pico")]
import pico as picoport  # noqa: E402
picoport.ports()  # pins the board now, in the main thread

UIDS = sys.argv[1:] or ["cdab03263abc0a8e", "cdabc35528beb8bf"]
SECONDS = float(os.environ.get("SECONDS_CAP", "170"))
PICO = os.path.expanduser(os.environ.get("PICO_PY", "~/dev/pico/pico.py"))
OUT = os.path.expanduser("~/dev305")
os.makedirs(OUT, exist_ok=True)

ARM = """import microcontroller, noknok
st = noknok.store()
s = {k: dict(v) for k, v in st.get("state").items()}   # copy: Store.set ignores an in-place edit
for u in %r:
    print("forgetting bl", u, s[u].pop("bl", None) if u in s else "NOT IN STATE")
st.set("state", s)
microcontroller.nvm[0] = 0xC0          # OTA check due
microcontroller.nvm[1:5] = bytes(4)
print("armed; reset")
microcontroller.reset()
""" % (UIDS,)

CHECK = """import noknok, noknok_main
s = noknok.store().get("state")
for u in %r:
    print("STATE", u, (s.get(u) or {}).get("bl"))
print("CRASHES", noknok_main._crash_count())
import microcontroller; microcontroller.reset()
""" % (UIDS,)


def pico_run(code, name):
    path = os.path.join(OUT, name)
    with open(path, "w") as f:
        f.write(code)
    r = subprocess.run(["python3", PICO, "run", path, "30"], capture_output=True, text=True, timeout=90)
    return r.stdout + r.stderr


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


def main():
    log = os.path.join(OUT, "boot.log")
    print(pico_run(ARM, "arm.py").strip().splitlines()[-3:])
    capture(SECONDS, log)
    text = open(log).read()
    fails = []
    for u in UIDS:
        if ("%s: reading stage-1 version" % u) not in text:
            fails.append("no stage-1 read of %s" % u)
        if re.search(r"%s: could not read bootloader" % u, text):
            fails.append("read failed for %s" % u)
    i = text.find("[usb] hard reset before the product: the PicoHub went into its bootloader")
    if i < 0:
        fails.append("no hard reset asked for the PicoHub visit")
    after = text[text.find("[BOOT] hard reset before the product", i):] if i >= 0 else ""
    usb = [int(n) for n in re.findall(r"USB: (\d+) module", after)]
    if not usb or min(usb) < 1:
        fails.append("USB modules after the reset: %r" % usb)
    if not re.search(r"\] up: ", after):
        fails.append("no product 'up' line after the reset")
    if "[CRASH]" in text:
        fails.append("[CRASH] in the log")
    chk = pico_run(CHECK, "check.py")
    for u in UIDS:
        m = re.search(r"STATE %s (.*)" % u, chk)
        if not m or m.group(1).strip() == "None":
            fails.append("no stored stage-1 version for %s" % u)
    m = re.search(r"CRASHES (\d+)", chk)
    if not m or m.group(1) != "0":
        fails.append("crash counter: %s" % (m.group(1) if m else "unread"))
    print("\n".join(l for l in chk.splitlines() if l.startswith(("STATE", "CRASHES"))))
    print("log:", log)
    print("PASS" if not fails else "FAIL: " + "; ".join(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
