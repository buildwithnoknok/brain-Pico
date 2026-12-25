#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# boot_time.py - DEV-391 / T-BRAIN-129: time from power-on to "product running", N runs, median.
#   sudo python3 boot_time.py --plug <ip> --plug-id <shellyplugmg3-...>
#        real cold boots on a Pi 4 rig: the Pi's USB power (uhubctl -l 2) AND the carrier's Shelly plug off, then on
#   python3 boot_time.py --manual [--port COM30]
#        ESP32 on a USB-serial adapter: a person pulls the board's power; t0 = the ROM's "ESP-ROM:" line,
#        and only a POWERON reset counts
#   python3 boot_time.py --soft [--port COM30]
#        software hard reset only (modules stay powered): repeatable comparison figure, not a cold boot
# Marker = a line the product prints when it is running (--marker). Times are host clock, so they include
# the USB serial delay (well under 0.1 s). Supplies are switched back on at the end, also after an error.
import argparse, glob, json, os, statistics, subprocess, sys, time, urllib.request
import serial
from serial.tools import list_ports
# Which Pico is mine: the shared rule in tools/pico.py (DEV-442). Two Picos and no PICO_SERIAL: stop.
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), d) for d in (".", "..", "../..")] + [
    os.path.expanduser("~/dev/pico")]
import pico as picoport  # noqa: E402
if not any(x.startswith("--port") for x in sys.argv):
    picoport.ports()  # pins the board now

ap = argparse.ArgumentParser()
ap.add_argument("--runs", type=int, default=10)
ap.add_argument("--off", type=float, default=10)
ap.add_argument("--soft", action="store_true")
ap.add_argument("--manual", action="store_true")
ap.add_argument("--port", help="serial port (default: the Pico by-id path)")
ap.add_argument("--outdir", help="where the run logs go (default: next to this script)")
ap.add_argument("--plug", default="")
ap.add_argument("--plug-id", default="")
ap.add_argument("--marker", default="[maxi] up")
a = ap.parse_args()
HERE = a.outdir or os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, ("soft_" if a.soft else "cold_") + time.strftime("%H%M%S"))
os.makedirs(OUT)
if os.name == "posix":
    os.chmod(OUT, 0o777)


def port():
    """The console port, or None while it is not there."""
    if a.port:
        if a.port.upper().startswith("COM"):
            return a.port if a.port.upper() in [p.device.upper() for p in list_ports.comports()] else None
        return a.port if os.path.exists(a.port) else None
    hits = picoport.ports()
    return hits[0] if hits else None


def open_console(timeout):
    """DTR/RTS released on an adapter (they can hold an ESP32 in reset); a Pico's CDC needs DTR."""
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port(), 115200, timeout
    if a.port:
        s.dtr = False
        s.rts = False
    s.open()
    return s


def manual_off_on():
    """A person cuts the board's power. t0 = the ESP32 ROM's first line ("ESP-ROM:"), so the serial adapter
    may stay plugged in (power from another cable) or be the power itself. Returns (t0, bytes read so far, open port)."""
    print("  -> pull the board's power cable, wait %d s, plug it back in" % a.off, flush=True)
    s, seen = None, b""
    while True:
        try:
            if s is None:
                s = open_console(0.02)
            seen = seen[-16:] + s.read(64)
        except Exception:                    # the port goes away when the adapter is the power
            s, seen = None, b""
            time.sleep(0.02)
            continue
        i = seen.find(b"ESP-ROM")
        if i >= 0:
            t0 = time.monotonic()
            return t0, seen[i:], s         # keep it open: the reset reason follows within milliseconds


def get(path):
    with urllib.request.urlopen("http://%s%s" % (a.plug, path), timeout=5) as r:
        return json.load(r)


def plug(on):
    get("/rpc/Switch.Set?id=0&on=%s" % ("true" if on else "false"))


def usb(on):
    subprocess.run(["/usr/sbin/uhubctl", "-l", "2", "-a", "on" if on else "off"],
                   check=True, capture_output=True)


def power_off_on():
    """Cold start: both supplies off, check the brain is really gone, both on. Returns t0."""
    usb(False)
    plug(False)
    time.sleep(a.off)
    if port():
        sys.exit("SETUP FAIL: the brain is still there with power off - this is not a cold boot")
    t0 = time.monotonic()
    plug(True)
    usb(True)
    return t0



def soft_reset():
    s = open_console(0.3)
    s.write(b"\x02\x03\x03"); time.sleep(0.5)
    s.write(b"\r\n"); time.sleep(0.5)
    s.write(b"import microcontroller\r\n"); time.sleep(0.3)
    t0 = time.monotonic()
    s.write(b"microcontroller.reset()\r\n"); s.flush(); time.sleep(0.3)
    s.close()
    return t0


def capture(t0, path, limit=120, seen=b"", first=None):
    """Print console lines with host time since t0. Returns seconds to the marker, or None."""
    buf, hit, end = seen, None, t0 + limit
    with open(path, "w", encoding="utf-8") as log:
        while time.monotonic() < end and hit is None:
            try:
                s, first = first or open_console(0.05), None
            except Exception:
                time.sleep(0.02)
                continue
            try:
                while time.monotonic() < end and hit is None:
                    buf += s.read(512)
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        text = line.decode("utf-8", "replace").rstrip()
                        t = time.monotonic() - t0
                        log.write("%7.2f %s\n" % (t, text))
                        if a.marker in text and hit is None:
                            hit = t
            except Exception:
                log.write("%7.2f <port gone>\n" % (time.monotonic() - t0))
            finally:
                try: s.close()
                except Exception: pass
    if os.name == "posix":
        os.chmod(path, 0o666)
    return hit


if not (a.soft or a.manual):
    if os.geteuid() != 0:
        sys.exit("run with sudo (needed to switch USB power)")
    if get("/shelly")["id"] != a.plug_id:
        sys.exit("SETUP FAIL: the plug at %s is not %s" % (a.plug, a.plug_id))

times = []
try:
    for n in range(1, a.runs + 1):
        seen, con = b"", None
        if a.manual:
            t0, seen, con = manual_off_on()
        else:
            t0 = soft_reset() if a.soft else power_off_on()
        path = os.path.join(OUT, "run%02d.log" % n)
        t = capture(t0, path, seen=seen, first=con)
        text = open(path, encoding="utf-8").read()
        check = "update check RAN" if ("update check not due" not in text and "[fw]" in text) else "no update check"
        if a.manual and "POWERON" not in text:
            check += ", NOT a power-on reset: not counted"
            t = None
        wifi = "wifi ok" if "[wifi] Connected" in text else "NO wifi"
        print("run %2d: %s  (%s, %s)" % (n, "%.2f s" % t if t else "TIMEOUT", wifi, check), flush=True)
        times.append(t)
        time.sleep(8)
finally:
    if not (a.soft or a.manual):
        plug(True)
        usb(True)
good = [t for t in times if t]
line = "RESULT %s: %d/%d reached product, median %.2f s, min %.2f, max %.2f" % (
    "soft" if a.soft else "cold", len(good), a.runs,
    statistics.median(good) if good else 0, min(good, default=0), max(good, default=0))
print(line)
with open(os.path.join(OUT, "RESULT.txt"), "w") as f:
    f.write(line + "\n" + json.dumps(times) + "\n")
