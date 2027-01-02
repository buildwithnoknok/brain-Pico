#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2027 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev507_keep.py - DEV-507: the setup code in its own flash sector, on a real Pico 2 W with the two-slot image.
# Only the two public TEST codes below, never a real one. Runs on the bench Pi. TAKE A FULL FLASH COPY FIRST and
# write it back at the end (pico_flash_backup.py or the Debug Probe): these tests delete WiFi, product and settings.
#
#   PICO_PORT=/dev/serial/by-id/usb-Raspberry_Pi_Pico_2_W_...-if00 python3 bench_dev507_keep.py STEP
#
#   state              where is which code (settings.toml, Store, sector), software version and slot
#   hotspot            waits until the brain says how its hotspot is open. First restarts it, except with "hotspot now"
#   set A|B|none|line  writes the line in settings.toml (none = the line with "", line = no line), then restarts
#   empty              empties the Store, like a power cut in a save, then restarts
#   load FILE          an "-app.bin" into the other slot and switch to it; its own self-test confirms it
#   limit              an image over 1852 KB is refused; the last allowed 4 KB can be written and the code stays
#   cuts N [PLUG]      N power cuts (default plug Test2, tools/bench/rig/shelly.py) while the code is written again and again:
#                      then the hotspot must be protected and the code A or B, the same in the Store and in the sector
#   join               this Pi's WiFi joins the hotspot with code A, asks `hello`, and goes back. Run it detached:
#                      every ssh over that WiFi is away for a minute. HOME_CON = its normal connection, BENCH_SUDO_PW
# Each step ends with a RESULT line.
import base64
import json
import os
import random
import re
import subprocess
import sys
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "setup_label"), os.path.join(HERE, "rig")]
import station as S                             # noqa: E402

CODES = {"A": S.TEST_CODE, "B": "TESTTEST33"}
usb = S.Usb(os.environ["PICO_PORT"])

STATE = '''
import noknok as nk, noknok_secret as sec
def n(c):
    return "none" if c is None else "empty" if not c else {%(A)r: "A", %(B)r: "B"}.get(c, "OTHER")
print("@toml", n(nk.env("NOKNOK_SETUP_CODE")))
print("@store", n(nk.store().get(sec.CODE_KEY)))
try:
    import noknok_keep
    print("@sector", n(sec.kept_code()), "blank" if set(noknok_keep.read()) == {255} else "written")
except ImportError:
    print("@sector", "missing")
print("@wifi", int(bool(nk.store().get("wifi") or nk.read_json("/data/wifi.json"))))
print("@phones", int(bool(nk.store().get("pair"))))
print("@settings", int(bool(nk.store().get("settings"))))
print("@lost", sum("setup code was lost" in str(e) for e in nk.store().get("events") or ()))
import dualbank
print("@slots", dualbank.info())
''' % CODES
SET = '''
import noknok as nk
with open("/settings.toml") as f:
    x = [l for l in f.read().rstrip("\\n").split("\\n") if l.split("=")[0].strip() != "NOKNOK_SETUP_CODE"]
nk.write_atomic("/settings.toml", "\\n".join(x + %r) + "\\n")
print("@set 1")
'''
WRITER = '''
import noknok as nk, noknok_secret as sec
st = nk.store()
n = 0
while True:
    n += 1
    c = (%(A)r, %(B)r)[n & 1]
    sec.setup_code(lambda k: c, st, print)
''' % CODES


def result(ok, text):
    print("RESULT %s %s" % ("PASS" if ok else "FAIL", text), flush=True)
    return 0 if ok else 1


def state():
    a = usb.run(STATE)
    print("  ", a, flush=True)
    return a


def restart():
    usb.run(S.RESTART, answer=False)
    usb.gone()


def hotspot(now=False):
    if not now:
        restart()
    spot = usb.hotspot(100)
    return result(bool(spot), "hotspot %s: %s" % (spot[0], "protected" if spot[1] else "OPEN") if spot else "no hotspot seen")


def put(what):
    line = {"none": ['NOKNOK_SETUP_CODE = ""'], "line": []}.get(what) or (
        ['NOKNOK_SETUP_CODE = "%s"' % CODES[what]] if what in CODES else [])
    ok = usb.run(SET % line).get("set") == "1"
    restart()
    return result(ok, "settings.toml: %s" % what)


def empty():
    a = usb.run("import microcontroller as m\nm.nvm[0:4096] = bytes([255]) * 4096\nprint('@blank', int(set(m.nvm[0:4096]) == {255}))\n")
    restart()
    return result(a.get("blank") == "1", "Store emptied")


def flash(data, at, more=""):
    import pico
    p = pico.Pico(os.environ["PICO_PORT"])
    try:
        p.enter_raw()
        p.exec_raw("import dualbank, binascii", echo=False, timeout=20)
        for n in range(0, len(data), 4096):
            _, err = p.exec_raw("dualbank.flash(binascii.a2b_base64(%r), offset=%d)"
                                % (base64.b64encode(data[n:n + 4096]), at + n), echo=False, timeout=20)
            if err:
                return err.decode("utf-8", "replace").strip().split("\n")[-1]
        _, err = p.exec_raw(more or "pass", echo=False, timeout=30)
        return err.decode("utf-8", "replace").strip().split("\n")[-1]
    finally:
        p.ser.close()


def load(path):
    with open(path, "rb") as f:
        err = flash(f.read(), 0, "dualbank.switch()")
    if err:
        return result(False, err)
    restart()
    usb.hotspot(75)                             # do not interrupt its first minute, it has to prove itself
    time.sleep(8)
    a = state()
    return result("confirmed" in a.get("slots", "").split("),")[0], "new software runs")


def limit():
    before = usb.run(STATE)
    over = flash(b"\x55" * 4096, 1852 * 1024)
    last = flash(b"\x55" * 4096, 1848 * 1024)
    a = state()
    print("   at 1852 KB: %r, at 1848 KB: %r" % (over, last))
    return result("too big" in over and not last and a["sector"] == before["sector"] and a["sector"].split()[0] in CODES,
                  "over 1852 KB refused, the code is untouched")


def cuts(runs, plug="Test2"):
    import pico
    import shelly
    bad, lost, rnd = 0, 0, random.Random(507)
    for i in range(1, runs + 1):
        p = pico.Pico(os.environ["PICO_PORT"])
        p.enter_raw()
        p.ser.write(WRITER.encode() + b"\x04")
        p.ser.flush()
        time.sleep(1.5 + rnd.random())
        shelly.cycle(plug, 4, wait=False)        # the plug switches itself on again
        gone = usb.gone(10)
        try:
            p.ser.close()
        except OSError:
            pass
        t0 = time.time()
        while not usb.consoles() and time.time() - t0 < 40:
            time.sleep(0.2)
        spot = usb.hotspot(90)
        a = usb.run(STATE) if usb.consoles() else {}
        ok = gone and bool(spot and spot[1]) and a.get("store") in CODES and a.get("sector") == a.get("store") + " written"
        lost += a.get("lost") not in (None, "0")
        bad += not ok
        print("cut %d/%d %s power gone %s, hotspot %s, %s" % (i, runs, "ok  " if ok else "FAIL", gone, spot, a), flush=True)
        if not usb.consoles():
            return result(False, "the brain is away after cut %d: look with the probe before another power cut (DEV-487)" % i)
        usb.run("import noknok as nk\nnk.store().set('events', [])\n")
    return result(not bad, "%d cuts, %d not ok; %d times the cut had emptied the Store" % (runs, bad, lost))


def join():
    import rpc_call
    home = os.environ["HOME_CON"]

    def sudo(*cmd):
        return subprocess.run(("sudo", "-S", "-p", "") + cmd, input=os.environ["BENCH_SUDO_PW"] + "\n",
                              capture_output=True, text=True, timeout=60)
    spot = usb.hotspot(100) if "now" in sys.argv else (restart(), usb.hotspot(100))[1]
    if not spot:
        return result(False, "no hotspot seen")
    sudo("systemd-run", "--on-active=150", "nmcli", "con", "up", home)          # the way back, also if this script dies
    got, con = {}, "bench507"
    try:
        for pw in ("WRONGCODE9", CODES["A"]):
            sudo("nmcli", "con", "delete", con)
            sudo("nmcli", "con", "add", "type", "wifi", "ifname", "wlan0", "con-name", con, "ssid", spot[0], "autoconnect", "no",
                 "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", pw, "ipv4.never-default", "yes")
            sudo("nmcli", "dev", "wifi", "rescan", "ssid", spot[0])
            time.sleep(3)
            r = sudo("nmcli", "-w", "30", "con", "up", con)
            print("  ", "right code" if pw == CODES["A"] else "wrong code", "joined" if r.returncode == 0 else "not joined", flush=True)
            got[pw] = r.returncode == 0
        h = rpc_call.call("192.168.4.1", "hello", {}) if got[CODES["A"]] else {}
        h = h.get("result", h)
        print("  ", json.dumps({k: h.get(k) for k in ("name", "state", "setup")}), flush=True)
    finally:
        sudo("nmcli", "con", "delete", con)
        sudo("nmcli", "con", "up", home)
    return result(got.get(CODES["A"]) and not got.get("WRONGCODE9") and h.get("state") == "unprovisioned"
                  and h.get("setup", {}).get("protected"), "only the code of the label opens the hotspot")


if __name__ == "__main__":
    a = sys.argv[1:] or [""]
    if a[0] == "state":
        sys.exit(result(bool(state()), "read"))
    job = {"hotspot": lambda: hotspot("now" in a), "set": lambda: put(a[1]), "empty": empty, "load": lambda: load(a[1]),
           "limit": limit, "cuts": lambda: cuts(int(a[1]), *a[2:3]), "join": join}.get(a[0])
    sys.exit(job() if job else "see the top of this file")
