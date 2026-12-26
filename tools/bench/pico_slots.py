#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# pico_slots.py - DEV-223: test the two-slot Pico 2 W brain image on a bench Pico (NOT RUN YET, 24 Dec 2026).
#
#   PICO_SERIAL=<USB serial number> python3 pico_slots.py IMAGES [steps]
#
# IMAGES = folder with hang.bin (version 9.0.2), crash.bin (9.0.3) and good.bin (9.0.1): the "-app.bin" files of
# the workflow brain-pico-image. The Pico already runs the released two-slot image. The images go over the USB
# console, so no WiFi and no modules are needed; one takes about a minute. No power cuts, no hands.
# steps, default all in this order:
#   write        an image written but not switched to: the old version stays. With picotool on this host (as root:
#                PICOTOOL="sudo picotool") the whole flash is read before and after, and only the other slot
#                may differ. RUN THIS FIRST on a new build: it shows that writes land at the real address.
#   unconfirmed  the new version runs once, a second update is refused, the next restart is the old version
#   hang         a program that hangs: back on the old version within 60 s by itself
#   crash        a program that restarts at once: back on the old version
#   confirm      good.bin: its self-test confirms it, it stays over 5 restarts
# Ends with one RESULT line. After `confirm` the Pico stays on 9.0.1: install the released image again.
import base64
import glob
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import pico                                   # noqa: E402  (tools/pico.py)

SLOT = 1856 * 1024
SLOTS = {"slot_a": 0x002000, "slot_b": 0x1D2000}
STORE, FLASH = 0x3A2000, 4 * 1024 * 1024
STATE = """
import dualbank, hashlib, os, microcontroller, storage, gc
gc.collect()
h = hashlib.new('sha256'); h.update(bytes(microcontroller.nvm[64:])); s = h.digest().hex()[:12]
h = hashlib.new('sha256')
def walk(d):
    for n in sorted(os.listdir(d)):
        p = d + '/' + n
        if os.stat(p)[0] & 0x4000: walk(p)
        elif n != 'boot_out.txt':
            h.update(p.encode())
            with open(p, 'rb') as f:
                while True:
                    b = f.read(2048)
                    if not b: break
                    h.update(b)
walk('')
print('STATE', dualbank.info(), 'store', s, 'drive', h.digest().hex()[:12], 'why', microcontroller.cpu.reset_reason, 'free', gc.mem_free())
"""
bad = []


def check(what, ok, note=""):
    print("%s  %s  %s" % ("PASS" if ok else "FAIL", what, note), flush=True)
    if not ok:
        bad.append(what)


def port():
    direct = os.environ.get("PICO_PORT")
    hits = [direct] if direct and os.path.exists(direct) else [] if direct else glob.glob(pico.PORT_GLOB)
    if len(hits) > 1:
        raise SystemExit("RESULT SETUP more than one Pico: set PICO_SERIAL")
    return hits[0] if hits else None


def wait_port(there, limit):
    t0 = time.time()
    while time.time() - t0 < limit:
        if bool(port()) == there:
            return time.time() - t0
        time.sleep(0.05)
    return None


class Repl:
    """The stopped program's REPL; several run() calls in one stay."""

    def __enter__(self):
        for n in range(4):
            if wait_port(True, 30) is None:
                raise SystemExit("RESULT SETUP the Pico is not on USB")
            try:
                self.p = pico.Pico()
                self.p.enter_raw()
                return self
            except (OSError, TimeoutError) as e:   # it was just restarting
                print("       console: %r" % (e,), flush=True)
                time.sleep(2)
        raise SystemExit("RESULT SETUP no REPL")

    def run(self, code, timeout=60):
        r = self.p.exec_raw(code, echo=False, timeout=timeout)
        return tuple(x.decode("utf-8", "replace") if isinstance(x, bytes) else (x or "") for x in r)

    def __exit__(self, *a):
        try:
            self.p.ser.close()
        except Exception:
            pass


def run(code, timeout=60):
    with Repl() as r:
        return r.run(code, timeout)


def state():
    out, err = run(STATE)
    m = re.search(r"STATE \(\('(\w+)', '?([^']*?)'?, '(\w+)'\), \('(\w+)', '?([^']*?)'?, '(\w+)'\)\) "
                  r"store (\w+) drive (\w+) why (\S+) free (\d+)", out)
    if not m:
        raise SystemExit("RESULT SETUP no state from the Pico: %r %r" % (out[-300:], err[-300:]))
    d = dict(zip(("slot", "version", "state", "oslot", "oversion", "ostate", "store", "drive", "why", "free"),
                 m.groups()))
    print("      ", d, flush=True)
    return d


def restart(code="import microcontroller as m; m.reset()"):
    """Hard restart; returns when the console is on USB again (seconds)."""
    with Repl() as r:
        try:
            r.p.ser.write(code.encode() + b"\x04")
            r.p.ser.flush()
            time.sleep(0.2)
        except OSError:
            pass
    t0 = time.time()
    if wait_port(False, 10) is None or wait_port(True, 40) is None:
        raise SystemExit("RESULT FAIL the Pico did not come back after a restart")
    return time.time() - t0


def load(name, switch=True):
    data = open(os.path.join(sys.argv[1], name), "rb").read()
    t0 = time.time()
    with Repl() as r:
        out, err = r.run("import dualbank, binascii")
        for n in range(0, len(data), 4096):
            out, err = r.run("dualbank.flash(binascii.a2b_base64(%r), offset=%d)"
                             % (base64.b64encode(data[n:n + 4096]), n))
            if err:
                break
        if not err and switch:
            out, err = r.run("dualbank.switch()")
    print("       %s: %d bytes in %.0f s %s" % (name, len(data), time.time() - t0, err.strip()[-160:]), flush=True)
    return not err, data


def dump():
    """The whole flash, read by picotool in BOOTSEL mode; the Pico then starts normally."""
    tool = shlex.split(os.environ.get("PICOTOOL", "picotool"))
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "flash.bin")
        with Repl() as r:
            r.p.ser.write(b"import microcontroller as m\nm.on_next_reset(m.RunMode.UF2)\nm.reset()\n\x04")
            r.p.ser.flush()
            time.sleep(0.2)
        wait_port(False, 10)
        try:
            for _ in range(20):
                time.sleep(1)
                p = subprocess.run(tool + ["save", "-r", "0x10000000", "0x10400000", f], capture_output=True, text=True)
                if p.returncode == 0:
                    break
            else:
                raise SystemExit("RESULT SETUP picotool: %s" % (p.stdout + p.stderr)[-300:])
            data = open(f, "rb").read()
        finally:
            subprocess.run(tool + ["reboot"], capture_output=True)
        wait_port(True, 40)
    if len(data) != FLASH:
        raise SystemExit("RESULT SETUP picotool read %d bytes" % len(data))
    return data


def main():
    steps = (sys.argv[2] if len(sys.argv) > 2 else "write,unconfirmed,hang,crash,confirm").split(",")
    first = state()
    base = first["version"]
    if first["state"] != "confirmed":
        raise SystemExit("RESULT SETUP the running version is not confirmed")
    same = lambda s: (s["store"], s["drive"]) == (first["store"], first["drive"])

    if "write" in steps:
        tool = shutil.which(shlex.split(os.environ.get("PICOTOOL", "picotool"))[-1])
        before = dump() if tool else None
        ok, img = load("hang.bin", switch=False)
        check("image written, not switched", ok)
        restart()
        s = state()
        check("the old version still starts", s["version"] == base and s["slot"] == first["slot"])
        check("the other slot holds the new image", s["ostate"] == "new" and s["oversion"] == "noknok-9.0.2")
        check("Store and drive unchanged", same(s))
        if tool:
            after = dump()
            a, o = SLOTS[first["slot"]], SLOTS[first["oslot"]]
            check("the image is at its real address", after[o:o + len(img)] == img,
                  hashlib.sha256(after[o:o + len(img)]).hexdigest()[:12])
            diff = [n for n in range(0, STORE, 4096) if not o <= n < o + SLOT and before[n:n + 4096] != after[n:n + 4096]]
            check("nothing else in front of the Store changed", not diff, " ".join(hex(n) for n in diff[:8]))
            check("the running slot is intact", before[a:a + SLOT] == after[a:a + SLOT])
        else:
            check("picotool is on this host (the check of the real addresses needs it)", False)

    if "unconfirmed" in steps:
        ok, _ = load("hang.bin")
        check("image 9.0.2 written, switched", ok)
        restart()
        s = state()                       # the Ctrl-C stops the hanging program, the 45 s go on
        check("the new version runs, not confirmed", s["version"] == "noknok-9.0.2" and s["state"] == "pending")
        check("it sees the same Store and drive", same(s))
        out, err = run("import dualbank\ndualbank.flash(bytes(4096))\nprint('WROTE')")
        check("a second update is refused", "WROTE" not in out and "not confirmed" in err, err.strip()[-60:])
        restart()
        s = state()
        check("without confirm the old version is back", s["version"] == base and s["state"] == "confirmed")
        check("Store and drive unchanged", same(s))

    for step, name, limit in (("hang", "hang.bin", 60), ("crash", "crash.bin", 20)):
        if step not in steps:
            continue
        ok, _ = load(name)
        check("%s written, switched" % name, ok)
        # Do not open the console before the limit has passed: Ctrl-C would stop the test program. The restart
        # of the watchdog shows as the port leaving USB.
        up = restart()
        t0, left = time.time(), 0
        while time.time() - t0 < limit + 10:
            if wait_port(False, max(0.1, limit + 10 - (time.time() - t0))) is None:
                break
            left = time.time() - t0 + up
            wait_port(True, 40)
        if step == "hang":
            check("the hanging image was restarted by itself within 60 s", 0 < left < limit, "%.1f s" % left)
        s = state()
        check("%s: old version runs again" % step, s["version"] == base and s["state"] == "confirmed")
        check("%s: Store and drive unchanged" % step, same(s))

    if "confirm" in steps:
        ok, _ = load("good.bin")
        check("image 9.0.1 written, switched", ok)
        restart()
        time.sleep(60)                    # the program's own self-test confirms it, or the 45 s end
        s = state()
        check("the self-test confirmed the new version", s["version"] == "noknok-9.0.1" and s["state"] == "confirmed")
        good = 0
        for _ in range(5):
            restart()
            s = state()
            good += s["version"] == "noknok-9.0.1" and s["state"] == "confirmed"
        check("stays on the new version over 5 restarts", good == 5, "%d of 5" % good)
        time.sleep(50)
        s = state()
        check("no watchdog after confirm", s["version"] == "noknok-9.0.1" and s["slot"] == first["oslot"])
    print("RESULT %s" % ("FAIL: " + "; ".join(bad) if bad else "PASS"))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
