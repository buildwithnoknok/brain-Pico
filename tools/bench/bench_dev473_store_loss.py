#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev473_store_loss.py - DEV-473: a Pico 2 W brain that lost its Store runs its product again without internet.
#
#   PICO_SERIAL=<serial> python3 bench_dev473_store_loss.py STEPS --plug IP --plug-id ID [--n 10] [--other MANIFEST]
#
# Runs on the host that has the brain's console. The brain has ONE supply, the charger on the Shelly plug (its USB cable
# is data only), is set up with a product and runs code.py 0.137 or newer from its image. No WiFi is switched off: for
# "no WiFi" the network name in /data/wifi.json is changed to one that does not exist.
# STEPS, comma separated:
#   install   both products installed once (--other, then --product): an older version wrote no second copy
#   offline   n times: Store emptied, no WiFi, real power cut: the product runs, nothing is downloaded
#   damaged   the same with one damaged product file: not run; WiFi back: downloaded, runs
#   reset     Store emptied, factory reset, same WiFi and product data put back: downloaded, not taken from the folder
#   measure   DEV-512: n cuts --at seconds into an install, Store left alone: is /data whole, does the brain come back
#   switch    DEV-512 (code.py 0.144 or newer): n cuts as in measure, but after each one the product switch must work (it goes on by itself, else ordered again).
#             Nothing is repaired or reformatted in between. --deadline ends the run in time for the next user of the rig
#   cuts      n installs (two products in turn), a real cut at a random moment, every second time the Store is emptied as
#             well: what runs afterwards is complete, every file as in its manifest
# It changes the brain's product and Store: make a flash backup first (pico_flash_backup.py) and restore it at the end.
# Prints no WiFi name or password. Ends with one RESULT line.
import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.request

import serial

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pico                                   # noqa: E402

POC = "https://raw.githubusercontent.com/buildwithnoknok/poc/main/"
RUNS = re.compile(r"product\.py present . running (\S+)")
bad = []
a = None


def say(*text):
    print(time.strftime("%H:%M:%S"), *text, flush=True)


def check(what, ok, note=""):
    say("PASS" if ok else "FAIL", what, note)
    if not ok:
        bad.append(what)
    return ok


def get(url, timeout=6):
    return urllib.request.urlopen(url, timeout=timeout).read()


def plug(on):
    for _ in range(5):
        try:
            get("http://%s/rpc/Switch.Set?id=0&on=%s" % (a.plug, "true" if on else "false"))
            if json.loads(get("http://%s/rpc/Switch.GetStatus?id=0" % a.plug))["output"] is on:
                return
        except OSError:
            pass
        time.sleep(1)
    raise SystemExit("RESULT SETUP the plug does not answer")


def port_there():
    return pico.brain_port() is not None


def power_cut(off=6):
    plug(False)
    end = time.time() + 10
    while port_there():
        if time.time() > end:
            plug(True)
            raise SystemExit("RESULT SETUP the brain keeps running without the plug: it has a second supply")
        time.sleep(0.05)
    time.sleep(off)
    plug(True)


def brain(code, after="", timeout=40):
    """Stop the program, run code, return its output. after: code that ends in a restart."""
    for _ in range(8):
        end = time.time() + 30
        while not port_there() and time.time() < end:
            time.sleep(0.05)
        try:
            p = pico.Pico()
            try:
                p.enter_raw()
                out, err = p.exec_raw(code, echo=False, timeout=timeout)
                if after:
                    p.ser.write(after.encode() + b"\x04")
                    p.ser.flush()
                    time.sleep(0.3)
            finally:
                p.ser.close()
            if err:
                raise SystemExit("RESULT SETUP on the brain: %s" % err.decode("utf-8", "replace")[-300:])
            return out.decode("utf-8", "replace")
        except (OSError, TimeoutError, serial.SerialException):
            time.sleep(2)
    raise SystemExit("RESULT SETUP no console")


RESET = "import microcontroller as m; m.reset()"


def watch(limit, stop=RUNS):
    """Listen to the console over restarts. (text, match or None, seconds)."""
    t0, text, ser = time.time(), "", None
    while time.time() - t0 < limit:
        try:
            if ser is None:
                if not port_there():
                    time.sleep(0.05)
                    continue
                ser = serial.Serial(pico.brain_port(), 115200, timeout=0.2)
            text += ser.read(4096).decode("utf-8", "replace")
        except (OSError, serial.SerialException, TypeError):
            ser = None
            time.sleep(0.1)
            continue
        m = stop.search(text)
        if m:
            ser.close()
            return text, m, time.time() - t0
    if ser:
        ser.close()
    return text, None, time.time() - t0


EMPTY = """
import microcontroller as m
m.nvm[64:4096] = b'\\xff' * 4032
print('EMPTY', bytes(m.nvm[64:80]) == b'\\xff' * 16)
"""
NO_WIFI = """
import noknok as nk, json
d = nk.read_json('/data/wifi.json')
if d['ssid'] != 'bench-no-such-network':
    nk.write_json_atomic('/data/wifi.keep', d)
    nk.write_json_atomic('/data/wifi.json', dict(d, ssid='bench-no-such-network'))
print('NOWIFI')
"""
WIFI_BACK = """
import noknok as nk
d = nk.read_json('/data/wifi.keep')
if d:
    nk.write_json_atomic('/data/wifi.json', d)
    nk.remove('/data/wifi.keep')
print('WIFI', bool(d))
"""
LOOK = """
import noknok as nk, os, json, binascii, hashlib
st = nk.store(); r = st.get('pslot') or {}
out = {'rec': r, 'events': [e for e in st.get('events') or []][-6:], 'files': {}, 'kept': []}
for n in (0, 1):
    d = '/data/p%d' % n
    try: names = os.listdir(d)
    except OSError: names = []
    if 'noknok_slot.json' in names: out['kept'].append(n)
    for f in names:
        h = hashlib.new('sha256')
        try:
            with open(d + '/' + f, 'rb') as fh:
                while True:
                    b = fh.read(1024)
                    if not b: break
                    h.update(b)
        except OSError:
            out.setdefault('bad', []).append(d + '/' + f)    # DEV-512: a damaged directory entry
            continue
        out['files'][d + '/' + f] = binascii.hexlify(h.digest()).decode()
print('LOOK ' + json.dumps(out))
"""


def look():
    out = brain(LOOK)
    return json.loads(out[out.index("LOOK ") + 5:].splitlines()[0])


def whole(path, files):
    """The name of the published product whose files are all in the folder of `path`, or None."""
    folder = path.rsplit("/", 1)[0]
    for name, want in published.items():
        if all(files.get(folder + "/" + d) == h for d, h in want.items()):
            return name
    return None


def offline():
    good, times = 0, []
    for i in range(a.n):
        brain(NO_WIFI + EMPTY)
        power_cut()
        text, m, t = watch(60)
        time.sleep(1)
        s = look()
        ok = bool(m) and "[install] attempt" not in text and whole(m.group(1), s["files"]) is not None
        said = any("restored from the drive" in json.dumps(e) for e in s["events"])
        good += ok and said
        times.append(round(t, 1))
        say("offline", i + 1, "runs" if ok else "DOES NOT RUN", "%.1f s" % t, "event" if said else "NO EVENT")
        if not (ok and said):
            say(text[-1500:])
            break
    check("offline: product runs after the Store was emptied, nothing downloaded", good == a.n, "%d of %d, %s s" % (good, a.n, times))
    brain(WIFI_BACK, RESET)
    watch(60)


def damaged():
    s = look()
    f = "/data/p%d/product.py" % s["rec"]["n"]
    brain(NO_WIFI + "import storage\nwith nk.writable():\n    with open(%r, 'r+b') as fh:\n        fh.seek(600); fh.write(bytes(200))\nprint('DAMAGED')\n" % f + EMPTY)
    power_cut()
    text, m, t = watch(75)
    check("damaged file, no WiFi: the product is not run", m is None, text[-300:] if m else "%d s" % t)
    say("the log names the damaged file:", "product.py is damaged" in text, "(the console opens about 2 s after the start)")
    brain(WIFI_BACK, RESET)
    text, m, t = watch(300)
    s = look()
    check("WiFi back: downloaded and run", bool(m) and "[install] attempt" in text and whole(m.group(1), s["files"]) is not None, "%.0f s" % t)


def reset():
    keep = brain("import noknok as nk\nprint('KEEP ' + repr(nk.read_json('/data/wifi.json')))")
    data = keep[keep.index("KEEP ") + 5:].splitlines()[0]        # the password in it is encrypted; never printed
    brain(EMPTY, "import noknok; noknok.factory_reset()")
    time.sleep(12)
    s = look()
    check("factory reset after an emptied Store: no record, no copy", not s["rec"] and not s["kept"], str(s["kept"]))
    brain("import noknok as nk\nnk.write_json_atomic('/data/wifi.json', %s)\nprint('BACK')" % data, RESET)
    text, m, t = watch(300)
    check("the same product set up again is downloaded", bool(m) and "[install] attempt" in text, "%.0f s" % t)


def order(want):
    """What the app's product switch leaves in the Store, then a restart."""
    m = manifests[want]
    req = {"script_url": [f["url"] for f in m["files"] if f["dest"] == "product.py"][0], "manifest_url": POC + want,
           "module_firmware": m.get("module_firmware"), "product_id": m["id"]}
    brain("import noknok as nk\nprint(nk.store().set('switch', %r))" % req, RESET)


def install():
    for want in (a.other, a.product):
        order(want)
        text, m, t = watch(300)
        time.sleep(1)
        s = look()
        ok = bool(m) and whole(m.group(1), s["files"]) == want and s["rec"].get("n") in s["kept"]
        if not check("installed with its second copy: " + want, ok, "%.0f s" % t):
            say(text[-1500:])


def cuts():
    names = sorted(published)
    good = emptied = during = 0
    for i in range(a.n):
        order(names[i % 2])
        text, hit, _ = watch(120, re.compile(r"\[install\] manifest "))
        wait = random.uniform(0.3, 9)
        if hit:
            time.sleep(wait)
        text2, hit2 = "", None
        power_cut(off=4)
        if i % 2:
            brain(EMPTY, RESET)
            emptied += 1
        text2, hit2, t = watch(400)
        time.sleep(1)
        s = look()
        runs = whole(hit2.group(1), s["files"]) if hit2 else None
        during += bool(hit)
        ok = hit and runs is not None
        good += bool(ok)
        say("cut", i + 1, "%.1f s after the manifest request," % wait, "Store emptied," if i % 2 else "", "runs", runs, "after %.0f s" % t,
            "without a download" if "[install] attempt" not in text2 else "after a download")
        if not ok:
            say(text2[-1500:])
            break
    check("cuts: a complete product runs after each", good == a.n, "%d of %d, %d in an install, %d with the Store emptied" % (good, a.n, during, emptied))


# DEV-512: what is left of /data after a cut, and putting the drive back when it is scrambled.
DATA = """
import os, json, wifi
out = {'names': 0, 'bad': 0, 'wifi_file': False, 'ap': bool(wifi.radio.ap_active)}
try:
    n = os.listdir('/data')
    out['names'] = len(n)
    for f in n:
        try: os.stat('/data/' + f)
        except OSError: out['bad'] += 1
except OSError:
    out['bad'] = -1
try:
    with open('/data/wifi.json') as fh: out['wifi_file'] = bool(json.load(fh).get('ssid'))
except Exception: pass
print('DATA ' + json.dumps(out))
"""
KEEP = """
import os, binascii
for f in ('/settings.toml', '/boot.py', '/data/wifi.json'):
    try:
        with open(f, 'rb') as fh: print('KEEP', f, binascii.b2a_base64(fh.read()).decode().strip())
    except OSError: pass
"""


def data():
    out = brain(DATA)
    return json.loads(out[out.index("DATA ") + 5:].splitlines()[0])


def keep_files():
    """The small files a reformatted drive needs. Held in memory only: one of them has the WiFi password."""
    return dict(line.split()[1:3] for line in brain(KEEP).splitlines() if line.startswith("KEEP "))


def reformat(files):
    brain("", "import storage; storage.erase_filesystem()")
    time.sleep(20)
    code = "import os, binascii\ntry: os.mkdir('/data')\nexcept OSError: pass\n"
    for f, b in files.items():
        code += "with open(%r, 'wb') as fh: fh.write(binascii.a2b_base64(%r))\n" % (f, b)
    brain(code + "print('BACK')", RESET)
    time.sleep(20)


def measure_cuts():
    """a.n cuts about a.at seconds after the manifest request, Store left as the cut leaves it."""
    names = sorted(published)
    files = keep_files()
    count = {"cut": 0, "runs": 0, "damaged": 0, "setup": 0, "no_install": 0}
    for i in range(a.n):
        d = data()
        if d["bad"] or not d["wifi_file"]:
            raise SystemExit("RESULT SETUP /data is not whole before cut %d: %s" % (i + 1, d))
        order(names[i % 2])
        text, hit, _ = watch(120, re.compile(r"\[install\] manifest "))
        if not hit:
            count["no_install"] += 1
            say("cut", i + 1, "no install started, not counted")
            say(text[-600:])
            continue
        wait = random.uniform(a.at - 0.7, a.at + 0.7)
        time.sleep(wait)
        power_cut(off=4)
        count["cut"] += 1
        text2, hit2, t = watch(240)
        time.sleep(2)
        d = data()
        damaged = bool(d["bad"]) or not d["wifi_file"]
        s = {"files": {}} if damaged else look()
        runs = whole(hit2.group(1), s["files"]) if hit2 else None
        if s.get("bad"):
            say("damaged entries in a product folder:", s["bad"])
            damaged = True
        setup = d["ap"] or (not hit2 and "Hotspot started" in text2)
        count["runs"] += runs is not None
        count["damaged"] += damaged
        count["setup"] += setup
        say("cut", i + 1, "%.1f s after the manifest request," % wait, "runs", runs, "after %.0f s," % t,
            "data", "DAMAGED" if damaged else "whole", d, "setup hotspot" if setup else "")
        if damaged or runs is None:
            say(text2[-1500:])
            say("putting the drive back (reformat, settings and WiFi file)")
            reformat(files)
            order(a.product)
            ok = watch(400)[1]
            if not ok:
                raise SystemExit("RESULT SETUP the brain does not come back after the reformat")
    say("MEASURED", json.dumps(count))


LEFT = """
import os
print('LEFT ' + ' '.join(n for n in os.listdir('/data') if n.startswith('bad')))
"""


def switch():
    """DEV-512: a.n cuts in an install; after each, the product switch works, WiFi and /data are kept."""
    names = sorted(published)
    good = done = runs = again = late = renewed = 0
    aside, stop = [], time.time() + a.deadline * 60
    i = -1
    while done - late < a.n:                      # only cuts that hit an install count
        i += 1
        if time.time() > stop:
            say("time is up")
            break
        want = names[i % 2]
        order(want)
        if not watch(120, re.compile(r"\[install\] manifest "))[1]:
            say("no install started, not counted")
            continue
        wait = random.uniform(a.at - 0.7, a.at + 0.7)
        time.sleep(wait)
        power_cut(off=4)
        done += 1
        text, m, t = watch(240)                   # an install that goes on by itself ends here too
        time.sleep(1)
        before = look()
        missed = "[install] manifest" not in text     # no install after the restart: it was over before the cut
        late += missed
        new_drive = "drive made new" in text      # the cut hit more than the folder: the repair of DEV-443
        renewed += new_drive
        runs += bool(m) and whole(m.group(1), before["files"]) is not None
        now = whole("/data/p%d/x" % before["rec"].get("n", 0), before["files"])
        target, text2, text3, m3, t2, t3 = want, "", "", m, 0, 0
        if now != want:                           # the interrupted switch did not end well by itself: order it again
            again += 1
            order(target)
            text2, _, t2 = watch(300, re.compile(r"now runs from|switch FAILED|install FAILED"))
            text3, m3, t3 = watch(120)
            time.sleep(1)
        s, d = look() if text2 else before, data()
        left = brain(LEFT).split("LEFT", 1)[1].split()
        new = left != aside or "put aside" in text + text2
        aside = left
        # d["bad"] looks at /data itself; broken entries inside a folder put aside do not count
        ok = bool(m3) and whole(m3.group(1), s["files"]) == target and not s.get("bad") and d["wifi_file"] and not d["bad"] and not d["ap"]
        good += ok
        say("cut", i + 1, "%.1f s," % wait, "AFTER the install, not counted," if missed else "", "came back" if m else "DID NOT COME BACK", "| damaged:", before.get("bad", "no"),
            "| switch", ("done by itself %.0f s" % t if not text2 else "ordered again %.0f s" % (t2 + t3)) if ok else "FAILS", "| put aside: %s" % left if new else "", "| the brain made the drive new" if new_drive else "")
        if not ok:
            say((text2 + text3)[-2500:])
            say(d, s.get("bad"), s["rec"])
            break
    check("switch: after every cut the next product switch works, WiFi kept", done > 0 and good == done,
          "%d of %d, %d of them in an install (asked for %d), came back by itself %d, ordered again %d, drive made new %d, folders put aside: %s" % (good, done, done - late, a.n, runs, again, renewed, aside))
    if done - late < a.n:
        bad.append("only %d of %d cuts in an install" % (done - late, a.n))


def main():
    global a, manifests, published
    ap = argparse.ArgumentParser()
    ap.add_argument("steps")
    ap.add_argument("--at", type=float, default=7.0, help="measure: seconds after the manifest request")
    ap.add_argument("--deadline", type=float, default=600, help="switch: no new cut after this many minutes")
    ap.add_argument("--plug", required=True)
    ap.add_argument("--plug-id", required=True)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--product", default="manifests/smart-alarm-maxi.json", help="the product installed now (path in poc)")
    ap.add_argument("--other", default="manifests/button-light.json")
    a = ap.parse_args()
    if json.loads(get("http://%s/rpc/Shelly.GetDeviceInfo" % a.plug))["id"] != a.plug_id:
        raise SystemExit("RESULT SETUP this is another plug")
    manifests = {p: json.loads(get(POC + p)) for p in (a.product, a.other)}
    published = {p: {f["dest"]: f["sha256"] for f in m["files"]} for p, m in manifests.items()}
    say(brain("import noknok, noknok_install as ni, sys\nprint('noknok', noknok.__version__, 'install', ni.__version__, sys.implementation.version)").strip())
    for s in a.steps.split(","):
        {"install": install, "offline": offline, "damaged": damaged, "reset": reset, "cuts": cuts, "measure": measure_cuts, "switch": switch}[s]()
    print("RESULT %s" % ("FAIL: " + "; ".join(bad) if bad else "PASS"), flush=True)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
