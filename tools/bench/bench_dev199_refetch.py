#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev199_refetch.py same|changed - DEV-199 on hardware: the parked brain's product.py check.
#
# Up to code.py 0.63 a parked brain (3 crash strikes) saved the published product.py to flash on
# every parked boot and then failed with MemoryError comparing it (Smart Lamp Maxi, 37 KB).
# Since 0.64 it streams the published script against /data/product.py and writes only if they differ.
#   same     the published script = the one on the brain. Park (nvm[0] = 0xC3 + soft reboot),
#            capture the console until the check ran. PASS = "identical - staying parked",
#            /data/product.py size and mtime unchanged, no "[download]" line, no MemoryError.
#            Then a hard reset (strikes cleared) puts the brain back to normal.
#   changed  a bench comment line is appended to /data/product.py first (it now differs from the
#            published one), then parked as above. PASS = "a different product.py was published",
#            the file is the published one again (bench line gone), strikes back to 0, the product
#            starts, no MemoryError. The brain ends up normal on its own.
# Runs on the bench host (Pi4RFID) with the brain on USB and online. Needs ~/dev/pico/pico.py and
# pyserial. Reserve the rig first. Logs: ~/dev199/<mode>.log
import glob, os, re, subprocess, sys, threading, time
import serial
# Which Pico is mine: the shared rule in tools/pico.py (DEV-442). Two Picos and no PICO_SERIAL: stop.
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), d) for d in (".", "..", "../..")] + [
    os.path.expanduser("~/dev/pico")]
import pico as picoport  # noqa: E402
picoport.ports()  # pins the board now, in the main thread

MODE = sys.argv[1] if len(sys.argv) > 1 else "same"
LIMIT = float(os.environ.get("SECONDS_CAP", "180"))
PICO = os.path.expanduser(os.environ.get("PICO_PY", "~/dev/pico/pico.py"))
OUT = os.path.expanduser("~/dev199")
os.makedirs(OUT, exist_ok=True)
BENCH_LINE = "# dev199 bench: this copy differs from the published one"


def pico(code, tmo=60):
    r = subprocess.run([sys.executable, PICO, "exec", code], capture_output=True, text=True, timeout=tmo)
    return r.stdout + r.stderr


def info():
    out = pico("import os, microcontroller\n"
               "st = os.stat('/data/product.py')\n"
               "print('INFO', st[6], st[8], hex(microcontroller.nvm[0]),"
               " open('/data/product.py').read().count('dev199 bench'))\n")
    m = re.search(r"INFO (\d+) (\d+) (0x[0-9a-f]+) (\d+)", out)
    if not m:
        sys.exit("pico.py read failed: " + out[-300:])
    return {"size": int(m.group(1)), "mtime": int(m.group(2)), "nvm0": m.group(3),
            "bench_line": int(m.group(4))}


if MODE == "changed":
    pico("import storage\nstorage.remount('/', readonly=False)\n"
         "f = open('/data/product.py', 'a'); f.write('\\n" + BENCH_LINE + "\\n'); f.close()\n"
         "storage.remount('/', readonly=True)\n")
before = info()
if MODE == "changed" and not before["bench_line"]:
    sys.exit("could not append the bench line")
# 0xBB = script crash, self-heal pending (code.py 0.84, DEV-212): the check runs on this restart
pico("import microcontroller as m; m.nvm[0] = 0xC3; m.nvm[23] = 0xBB")

log_path = os.path.join(OUT, MODE + ".log")
s = serial.Serial(picoport.ports()[0], 115200, timeout=0.5)
s.write(b"\x02\x03\x03")
time.sleep(0.3)
s.write(b"\x04")                         # soft reboot: keeps the strikes -> parked
buf = b""
done = re.compile(rb"staying parked|trying it|re-fetch skipped|parked OFFLINE")
t0 = time.monotonic()
tail = None
while time.monotonic() - t0 < LIMIT:
    buf += s.read(4096)
    if tail is None and done.search(buf):
        tail = time.monotonic() + (60 if MODE == "changed" else 3)   # changed: watch the product start
    if tail is not None and time.monotonic() > tail:
        break
s.close()
open(log_path, "wb").write(buf)
log = buf.decode("utf-8", "replace")

after = info()
res = {"mode": MODE, "check_s": round(time.monotonic() - t0, 1), "before": before, "after": after,
       "memory_error": "MemoryError" in log, "log": log_path}
if MODE == "same":
    res["identical"] = "identical" in log
    res["no_download"] = "[download]" not in log
    res["file_untouched"] = (before["size"], before["mtime"]) == (after["size"], after["mtime"])
    res["pass"] = (res["identical"] and res["no_download"] and res["file_untouched"]
                   and not res["memory_error"])
    pico("import microcontroller; microcontroller.reset()", tmo=20)     # leave park
else:
    res["unparked"] = "a different product.py was published" in log
    res["file_restored"] = after["bench_line"] == 0
    res["strikes_cleared"] = after["nvm0"] == "0xc0" and "[crash] product.py" not in log
    res["product_ran"] = "running /data/product.py" in log
    res["pass"] = (res["unparked"] and res["file_restored"] and res["strikes_cleared"]
                   and res["product_ran"] and not res["memory_error"])
print(res, flush=True)
print("bench_dev199_refetch %s: %s" % (MODE, "PASS" if res["pass"] else "FAIL"))
sys.exit(0 if res["pass"] else 1)
