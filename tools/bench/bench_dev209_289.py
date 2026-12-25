#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev209_289.py IP MODE [RUNS] [OUTDIR] - acceptance runs for DEV-209 and DEV-289 on a bench brain
# with a PicoHub (MOD-0011). Runs on the bench Pi next to the brain (brain on USB, pico.py next to this
# file or in ~/dev/pico). Python 3 + pyserial. No secrets involved.
#
# Files the brain needs (pico.py put, once): /picohub_030.bin = an OLDER PicoHub app image (any version
# below the published one, layout 3), and for MODE rescue /bl_x035_bench.py (module-I2C-picohub-MOD-0011
# firmware/test/).
#
# MODE ota    (DEV-209 criterion 1, QA T-BRAIN-065): per run the PicoHub is flashed back to the older
#             image with the brain's own I2C flasher, the cached /data/fw_picohub.* is deleted, the daily
#             check is made due, hard reset. PASS = the boot downloads + flashes the published version,
#             NO "[store] write failed" and no MemoryError on the console, the "[FW] picohub ... OK" event
#             is in status.events (paged with `since`), PicoHub on the published version, state
#             provisioned, strikes 0.
# MODE heal   (DEV-289, QA T-BRAIN-067): like ota, but the cache is KEPT and one byte of
#             /data/fw_picohub.bin is flipped (sidecar left intact). PASS = the boot logs
#             "[fw] cached picohub <v> is damaged (...) - fetching it again", caches it again, flashes the
#             PicoHub to the published version, "[FW] picohub ... OK" in status.events, strikes 0; and the
#             cache file matches its sidecar afterwards (crc32 checked on the brain).
# MODE rescue (DEV-209 criterion 2, QA T-BRAIN-066): needs a current cache (run ota first). The daily
#             check is made NOT due (nvm[1:5] = the Pi's clock), the PicoHub power manager is parked in its
#             bootloader with its app erased (stays at 0x7E), hard reset. PASS = "[rescue] using cached
#             picohub" on the console, the "[RESCUE] ... type=picohub" event, no MemoryError, the PicoHub
#             back on its app with the cached version, state provisioned, strikes 0.
# One JSON line per run + "<mode>: n/RUNS PASS". Console logs in OUTDIR/<mode>_run<n>.log.
import glob, json, os, re, socket, subprocess, sys, time
# Which Pico is mine: the shared rule in tools/pico.py (DEV-442). Two Picos and no PICO_SERIAL: stop.
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), d) for d in (".", "..", "../..")] + [
    os.path.expanduser("~/dev/pico")]
import pico as picoport  # noqa: E402
picoport.ports()  # pins the board now, in the main thread

IP = sys.argv[1]
MODE = sys.argv[2]
RUNS = int(sys.argv[3]) if len(sys.argv) > 3 else 3
OUT = os.path.expanduser(sys.argv[4] if len(sys.argv) > 4 else "~/dev209_289")
HERE = os.path.dirname(os.path.abspath(__file__))
PICO = next(p for p in (os.path.join(HERE, "pico.py"), os.path.expanduser("~/dev/pico/pico.py"))
            if os.path.exists(p))
os.makedirs(OUT, exist_ok=True)
assert MODE in ("ota", "heal", "rescue"), "MODE must be ota, heal or rescue"

# PicoHub back to the older image via the brain's own flasher (the path OTA uses). KEEP_CACHE /
# FLIP decide what happens to /data/fw_picohub.*; DUE writes nvm[1:5].
DOWNGRADE = """import noknok as nk, os, time, microcontroller
from module_flasher import ModuleFlasher
c = nk.Conductor()
c.enumerate()
h = c.picohub
if h is None:
    print('DOWN no picohub')
else:
    data = open('/picohub_030.bin', 'rb').read()
    ModuleFlasher(c._bus(getattr(h, 'i2c_bus', 'A'))).flash(data, runtime_addr=h.address)
    del data
    time.sleep(1.5)
    c.enumerate()
    print('DOWN picohub now', c.picohub.firmware_version if c.picohub else None)
with nk.writable():
    if %(flip)s:
        with open('/data/fw_picohub.bin', 'r+b') as f:
            f.seek(100); b = f.read(1); f.seek(100); f.write(bytes([b[0] ^ 0xFF]))
        print('DOWN flipped byte 100 of /data/fw_picohub.bin')
    elif not %(keep)s:
        for f in ('/data/fw_picohub.bin', '/data/fw_picohub.json'):
            try:
                os.remove(f)
            except OSError:
                pass
        print('DOWN cache cleared')
microcontroller.nvm[1:5] = bytes(4)
print('DOWN check due')
"""

PARK = """import microcontroller, time
microcontroller.nvm[1:5] = (%(now)d).to_bytes(4, 'little')
exec(open('/bl_x035_bench.py').read())
hub = find_hub()
print('PARK hub at', hub)
enter_bl(hub)
time.sleep(0.5)
F.erase()
print('PARK X035 parked without an app, check NOT due')
"""

CACHE_OK = """import json, binascii
m = json.load(open('/data/fw_picohub.json'))
c = 0; n = 0
with open('/data/fw_picohub.bin', 'rb') as f:
    while True:
        b = f.read(1024)
        if not b:
            break
        c = binascii.crc32(b, c); n += len(b)
print('CACHE', m.get('version'), m.get('size'), m.get('crc32'), n, '%08x' % (c & 0xFFFFFFFF))
"""


def rpc(op, args=None, timeout=5.0):
    b = json.dumps({"id": 1, "op": op, "args": args or {}}).encode()
    try:
        c = socket.create_connection((IP, 80), timeout=timeout)
        c.sendall(b"POST /rpc HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: %d\r\n\r\n"
                  % len(b) + b)
        d = b""
        while True:
            x = c.recv(4096)
            if not x:
                break
            d += x
        c.close()
        return json.loads(d.split(b"\r\n\r\n", 1)[1])
    except Exception:
        return None


def all_events():
    """Every event, paged with `since` (the compact default status may carry none)."""
    st = rpc("status", {"since": 0}) or {}
    total, ev = st.get("events_total") or 0, list(st.get("events") or [])
    while len(ev) < total:
        page = (rpc("status", {"since": len(ev)}) or {}).get("events") or []
        if not page:
            break
        ev += page
    return [e if isinstance(e, str) else json.dumps(e) for e in ev]


def port():
    return picoport.ports()[0]


def pico_exec(code, timeout=240):
    r = subprocess.run([sys.executable, PICO, "exec", code], capture_output=True, text=True, timeout=timeout)
    return r.stdout + r.stderr


def hard_reset_capture(path, secs):
    import serial
    s = serial.Serial(port(), 115200, timeout=0.5)
    s.write(b"\x02\x03\x03")
    time.sleep(0.5)
    s.write(b"import microcontroller\r\nmicrocontroller.reset()\r\n")
    time.sleep(0.3)
    s.close()
    out, end = b"", time.time() + secs
    while time.time() < end:
        try:
            s = serial.Serial(port(), 115200, timeout=0.2)
        except Exception:
            time.sleep(0.05)
            continue
        try:
            while time.time() < end:
                out += s.read(4096)
        except Exception:
            pass
        finally:
            try:
                s.close()
            except Exception:
                pass
    with open(path, "wb") as f:
        f.write(out)
    return out.decode("utf-8", "replace")


def published():
    """Published PicoHub version from the module's firmware index (the brain fetches the same)."""
    import urllib.request
    u = "https://raw.githubusercontent.com/buildwithnoknok/module-I2C-picohub-MOD-0011/main/firmware/index.json"
    return json.load(urllib.request.urlopen(u, timeout=15))["version"]


PUB = published()
ok = 0
for n in range(1, RUNS + 1):
    t0 = time.time()
    before = set(all_events())            # only events new in this run count (no stale PASS)
    if MODE == "rescue":
        prep = pico_exec(PARK % {"now": int(time.time())})
        prep_lines = [l for l in prep.splitlines() if l.startswith(("PARK", "Traceback")) or "Error" in l]
    else:
        prep = pico_exec(DOWNGRADE % {"keep": MODE == "heal", "flip": MODE == "heal"})
        prep_lines = [l for l in prep.splitlines() if l.startswith(("DOWN", "Traceback")) or "Error" in l]
    log = hard_reset_capture(os.path.join(OUT, "%s_run%d.log" % (MODE, n)), 240)
    st = None
    for _ in range(12):
        st = rpc("status")
        if st:
            break
        time.sleep(5)
    st = st or {}
    ev = [e for e in all_events() if e not in before]
    mods = {m.get("type"): m.get("fw") for m in st.get("modules", [])}
    fw_ok = [e for e in ev if "[FW]" in e and "picohub" in e and "OK (verified" in e]
    res = {"run": n, "mode": MODE, "published": PUB, "prep": prep_lines,
           "store_write_failed": log.count("[store] write failed"),
           "memoryerror": ("MemoryError" in log) or ("memory allocation failed" in log),
           "state": st.get("state"), "strikes": st.get("strikes"), "picohub": mods.get("picohub"),
           "secs": int(time.time() - t0)}
    if MODE in ("ota", "heal"):
        res["cached"] = ("[fw] cached picohub %s:" % PUB) in log
        res["fw_ok_event"] = fw_ok[-1] if fw_ok else None
        passed = (res["cached"] and res["fw_ok_event"] and res["store_write_failed"] == 0
                  and not res["memoryerror"] and res["picohub"] == PUB)
        if MODE == "heal":
            res["damaged_logged"] = bool(re.search(r"\[fw\] cached picohub \S+ is damaged \(", log))
            ch = pico_exec(CACHE_OK, timeout=60)
            m = re.search(r"CACHE (\S+) (\d+) (\S+) (\d+) ([0-9a-f]{8})", ch)
            res["cache_after"] = m.groups() if m else ch.strip()[-200:]
            res["cache_intact"] = bool(m and m.group(2) == m.group(4) and m.group(3).lower() == m.group(5))
            passed = passed and res["damaged_logged"] and res["cache_intact"]
            hard_reset_capture(os.path.join(OUT, "%s_run%d_after.log" % (MODE, n)), 60)  # leave it running
    else:
        res["rescue_log"] = "[rescue] using cached picohub" in log
        resc = [e for e in ev if "[RESCUE]" in e and "picohub" in e]
        res["rescue_event"] = resc[-1] if resc else None
        passed = (res["rescue_log"] and res["rescue_event"] and not res["memoryerror"]
                  and res["picohub"] == PUB)
    passed = bool(passed and res["state"] == "provisioned" and res["strikes"] == 0)
    res["pass"] = passed
    ok += passed
    print(json.dumps(res), flush=True)
print("bench_dev209_289 %s: %d/%d PASS" % (MODE, ok, RUNS))
sys.exit(0 if ok == RUNS else 1)
