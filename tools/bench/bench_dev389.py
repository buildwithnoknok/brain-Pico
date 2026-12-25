# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev389.py - DEV-389: simulate a missing, replaced, too old or stuck module on a bench brain.
# Runs on the bench Pi, next to tools/pico.py. Each mode prepares the brain, restarts it, logs one
# boot and prints the lines that matter. Nobody has to touch the rig.
#
#   python3 bench_dev389.py MODE SECONDS [--type buzzer] [--min 3.3.1] [--ssid NAME] [--log FILE]
#
#   normal   restart only
#   missing  a Buzzer ID that does not exist is added to the module list
#   replace  the real Buzzer's place and a role (t_alarm) go to an ID that does not exist
#   guess    like replace, but TWO places are empty: the pick must be marked unconfirmed
#   old      the product's floor for --type is raised to 99.0.0
#   floor    ... and set to --min again: ALWAYS run this after `old`
#   stuck    the Buzzer's app is erased and its cached firmware hidden (needs WiFi to repair it)
#   offline  WiFi name set to one that does not exist, update check marked due
#   online   WiFi name set to --ssid again: ALWAYS run this after `offline`
#   clean    remove everything the modes left behind (keeps the real roles of other modules)
import argparse
import glob
import os
import subprocess
import time

import serial
import os, sys
# Which Pico is mine: the shared rule in tools/pico.py (DEV-442). Two Picos and no PICO_SERIAL: stop.
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), d) for d in (".", "..", "../..")] + [
    os.path.expanduser("~/dev/pico")]
import pico as picoport  # noqa: E402
picoport.ports()  # pins the board now, in the main thread

PICO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pico.py")
FAKE, FAKE2 = "cdab000000000001", "cdab000000000002"
SET = "a=dict(s.get('active')); m=dict(a['m']); r=dict(s.get('roles') or {})\n"
REAL = "b=[u for u,v in m.items() if v[0]==1 and u not in ('%s','%s')]\n" % (FAKE, FAKE2)
SAVE = "a['m']=m; s.set('active',a); s.set('roles',r)\n"
WIFI = "import json; w=json.load(open('/data/wifi.json'))\n"
WSAVE = "noknok.write_json_atomic('/data/wifi.json',w); s.set('wifi',w)\n"
KEEP = ("MODULE]", "[fit]", "[boot]", "[maxi] up", "[alert]", "RESCUE]", "[rescue]", "CRASH", "Traceback",
        "Error", "search ended", "[FW] ", "joined (", "[wifi]", "found")


def pico_port():
    """The brain's console (pico.py: never guesses between two boards)."""
    return picoport.ports()[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode")
    ap.add_argument("secs", type=float)
    ap.add_argument("--type", default="buzzer")
    ap.add_argument("--min", default="")
    ap.add_argument("--ssid", default="")
    ap.add_argument("--log", default="")
    o = ap.parse_args()
    if (o.mode == "floor" and not o.min) or (o.mode == "online" and not o.ssid):
        ap.error("floor needs --min, online needs --ssid")
    pico_port()                          # refuse an unnamed brain before anything is written
    pre = {
        "normal": "",
        "missing": SET + "m['%s']=[1,'i2c']\n" % FAKE + SAVE,
        "replace": SET + REAL + "[m.pop(u) for u in b]; m['%s']=[1,'i2c']; r['t_alarm']='%s'\n" % (FAKE, FAKE) + SAVE,
        "guess": SET + REAL + "[m.pop(u) for u in b]; m['%s']=[1,'i2c']; m['%s']=[1,'i2c']; r['t_alarm']='%s'\n"
                 % (FAKE, FAKE2, FAKE2) + SAVE,
        "old": WIFI + "w['module_firmware'][%r]={'min':'99.0.0'}\n" % o.type + WSAVE,
        "floor": WIFI + "w['module_firmware'][%r]={'min':%r}\n" % (o.type, o.min) + WSAVE,
        "offline": WIFI + "w['ssid']='no-such-net'\n" + WSAVE + "s.set('ota_due',1)\n",
        "online": WIFI + "w['ssid']=%r\n" % o.ssid + WSAVE,
        "stuck": "import os\nfrom module_flasher import ModuleFlasher\nc=noknok.Conductor(); c.enumerate(); x=c.buzzer[0]\n"
                 "f=ModuleFlasher(dict(c._buses())[x.i2c_bus])\n"
                 "with noknok.writable():\n"
                 "  for e in ('bin','json'): os.rename('/data/fw_buzzer.'+e,'/data/hid_buzzer.'+e)\n"
                 "f.enter_and_wait(x.address); f.erase(); print('parked',x._uid_hex)\n",
        "clean": SET + "m.pop('%s',None); m.pop('%s',None); r.pop('t_alarm',None)\n" % (FAKE, FAKE2) + SAVE +
                 "[s.delete(k) for k in ('unconfirmed','fit_tried','fit_update') if s.get(k) is not None]\n"
                 "if not r: s.delete('roles'); noknok.remove('/data/noknok_roles.json')\n"
                 "import os\n"
                 "with noknok.writable():\n"
                 "  for e in ('bin','json'):\n"
                 "    if 'hid_buzzer.'+e in os.listdir('/data') and 'fw_buzzer.'+e not in os.listdir('/data'):\n"
                 "      os.rename('/data/hid_buzzer.'+e,'/data/fw_buzzer.'+e)\n"
                 "noknok.remove('/data/hid_buzzer.bin','/data/hid_buzzer.json')\n",
    }[o.mode]
    show = "print('KEYS', {k: s.get(k) for k in ('roles','unconfirmed','fit_tried','fit_update','ota_due')})\n"
    subprocess.run(["python3", PICO, "exec", "import noknok\ns=noknok.store()\n" + pre + show], timeout=60)
    subprocess.run(["python3", PICO, "exec", "import noknok; noknok.hard_reset()"], timeout=30, capture_output=True)
    t, p, out = time.time(), None, b""
    while time.time() - t < o.secs:
        try:
            if p is None:
                p = serial.Serial(pico_port(), 115200, timeout=0.5)
            out += p.read(400)
        except Exception:
            p = None
            time.sleep(0.1)
    if o.log:
        with open(os.path.expanduser(o.log), "wb") as fh:
            fh.write(out)
    for line in out.decode("utf-8", "replace").splitlines():
        if any(k in line for k in KEEP):
            print(line[:190])


main()
