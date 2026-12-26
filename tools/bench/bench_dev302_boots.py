#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev302_boots.py - DEV-302: does the product start without MemoryError, boot after boot?
#
# Runs ON THE BENCH HOST (Pi) with the brain Pico on USB (pico.py in ~/dev/pico) and the product
# (e.g. Smart Lamp Maxi, 7 modules) installed. Per round:
#   1. REPL: clear the three-strikes counter; with --forget-state also delete the Store keys
#      "state" (module addresses) so the next boot re-enumerates and re-assigns every module -
#      what happens on the first boot after the module set changed, where Bob saw the crashes
#   2. hard reset (microcontroller.reset(), like a power-on) with the console held open
#   3. capture SECS of console and count: product start, product crashes, Store write failures,
#      any MemoryError
# A round passes when the product started, did not crash and no Store write failed.
# One JSON line per round + "RESULT PASS|FAIL (n/N rounds clean)". Exit 0 = PASS. Logs in OUTDIR.
#
#   python3 bench_dev302_boots.py --rounds 10 --forget-state
#
# Tier M: ~1.5 min per round. Writes the Store once per round (nvm wear: negligible).
import argparse, glob, json, os, subprocess, sys, time
# Which Pico is mine: the shared rule in tools/pico.py (DEV-442). Two Picos and no PICO_SERIAL: stop.
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), d) for d in (".", "..", "../..")] + [
    os.path.expanduser("~/dev/pico")]
import pico as picoport  # noqa: E402
picoport.ports()  # pins the board now, in the main thread

ap = argparse.ArgumentParser()
ap.add_argument("--rounds", type=int, default=10)
ap.add_argument("--secs", type=int, default=75, help="console capture after each hard reset")
ap.add_argument("--forget-state", action="store_true", help="delete the Store module state before each boot")
ap.add_argument("--outdir", default="~/dev/dev302/runs/" + time.strftime("%Y%m%d_%H%M%S"))
a = ap.parse_args()
OUT = os.path.expanduser(a.outdir)
os.makedirs(OUT, exist_ok=True)
PICO = os.path.expanduser("~/dev/pico/pico.py")


def pico(*args, tries=3, timeout=120):
    """pico.py with the REPL-entry-race retry (a run right after a reset can return nothing)."""
    for _ in range(tries):
        r = subprocess.run([sys.executable, PICO] + list(args), capture_output=True, text=True, timeout=timeout)
        if r.stdout.strip():
            return r.stdout + r.stderr
        time.sleep(3)
    return ""


def port():
    return picoport.ports()[0]


def hard_reset_capture(path, secs):
    import serial
    s = serial.Serial(port(), 115200, timeout=0.5)
    s.write(b"\x02\x03\x03"); time.sleep(0.5)
    s.write(b"import microcontroller\r\nmicrocontroller.reset()\r\n"); time.sleep(0.3)
    s.close()
    out, end = b"", time.time() + secs
    while time.time() < end:
        try:
            s = serial.Serial(port(), 115200, timeout=0.2)
        except Exception:
            time.sleep(0.02); continue
        try:
            while time.time() < end:
                out += s.read(4096)
        except Exception:
            pass
        finally:
            try: s.close()
            except Exception: pass
    open(path, "wb").write(out)
    return out.decode("utf-8", "replace")


PREP = """import microcontroller, noknok as nk
microcontroller.nvm[0] = 0xC0
st = nk.store()
FORGET
print('PREP', nk.__version__, 'strikes cleared')
"""

clean = 0
info = pico("exec", "import noknok as nk, noknok_main as m\nprint('VER', nk.__version__, m.CODE_VERSION)")
print(info.strip().splitlines()[-1] if info.strip() else "VER ?", flush=True)
for i in range(1, a.rounds + 1):
    prep = PREP.replace("FORGET", "st.delete('state')" if a.forget_state else "pass")
    p = pico("exec", prep)
    log = hard_reset_capture(os.path.join(OUT, "round%02d.log" % i), a.secs)
    lines = log.splitlines()
    r = {"round": i, "prep_ok": "PREP" in p,
         "product_started": any("product.py present" in l for l in lines),
         "crashes": sum("[crash] product.py" in l for l in lines),
         "store_write_failed": sum("[store] write failed" in l for l in lines),
         "memoryerror": sum(("MemoryError" in l or "memory allocation failed" in l) for l in lines),
         "parked": any("parked" in l.lower() for l in lines)}
    r["pass"] = bool(r["product_started"] and not r["crashes"] and not r["store_write_failed"]
                     and not r["memoryerror"] and not r["parked"])
    clean += r["pass"]
    print(json.dumps(r), flush=True)
pico("exec", "import microcontroller\nmicrocontroller.nvm[0] = 0xC0\nprint('ok')")   # leave no strikes
ok = clean == a.rounds
print("RESULT %s (%d/%d rounds clean)" % ("PASS" if ok else "FAIL", clean, a.rounds))
sys.exit(0 if ok else 1)
