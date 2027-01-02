#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2027 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev348_station.py - DEV-348: the setup-code station (tools/setup_label) on a real Pico 2 W, with
# its fixed public TEST code. Runs on the bench Pi; prints no label, flashes nothing by itself.
#
#   python3 tools/bench/bench_dev348_station.py run /dev/serial/by-id/usb-...-if00 KEEPFILE
#   python3 tools/bench/bench_dev348_station.py kept PORT       after flashing an image: is the code still there?
#   python3 tools/bench/bench_dev348_station.py restore PORT KEEPFILE
#
# run      saves the Store and settings.toml to KEEPFILE, then a full station run with the TEST code:
#          written, confirmed by the brain, hotspot protected.
# kept     flash the normal image in between (tools/image/bench_flash_image.sh): the code must have
#          survived in the Store, and the station's "keep" writes it back into settings.toml.
# restore  puts the brain's own Store and settings back and deletes KEEPFILE. ALWAYS run it.
# On a brain WITH a product "run" also deletes its WiFi file and product, like a factory reset. They are in
#          KEEPFILE too and restore writes them back.
# KEEPFILE HOLDS THE WIFI PASSWORD AND THE BENCH CODE (mode 600): never copy it away from the Pi.
import json
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "setup_label"))
import station as S                                 # noqa: E402

SAVE = '''
import microcontroller, binascii
b = bytes(microcontroller.nvm[0:4096])
for i in range(0, 4096, 1024):
    print("@n%d" % i, b[i:i + 1024].hex())
with open("/settings.toml", "rb") as f:
    print("@toml", f.read().hex())
try:
    import noknok_keep
    print("@keep", noknok_keep.read().hex())
except ImportError:
    pass
import noknok as nk
for p in nk.Conductor._RESET_FILES:
    try:
        with open(p, "rb") as f:
            print("@f" + p, f.read().hex())
    except OSError:
        pass
'''
FILE = '''
import noknok as nk
d = bytes.fromhex(%r)
nk.write_atomic(%r, d)
with open(%r, "rb") as f:
    print("@file", int(f.read() == d))
'''
BACK = '''
import microcontroller, noknok as nk
microcontroller.nvm[0:4096] = bytes.fromhex(%r)
nk.write_atomic("/settings.toml", bytes.fromhex(%r))
try:                                      # DEV-507: without this the next start brings the TEST code back
    import noknok_keep
    noknok_keep.write(bytes.fromhex(%r))
except ImportError:
    pass
with open("/settings.toml", "rb") as f:
    print("@back", int(bytes(microcontroller.nvm[0:4096]).hex() == %r and f.read().hex() == %r))
'''
KEPT = 'import noknok as nk\nprint("@kept", int(nk.store().get("setup_code") == %r))\n' % S.TEST_CODE


def result(ok, text):
    print("RESULT %s %s" % ("PASS" if ok else "FAIL", text), flush=True)
    return 0 if ok else 1


def run(port, keep):
    usb = S.Usb(port)
    a = usb.run(SAVE)
    data = {"keep": a.get("keep", ""), "nvm": "".join(a["n%d" % i] for i in range(0, 4096, 1024)), "toml": a["toml"],
            "files": {k[1:]: v for k, v in a.items() if k.startswith("f")}}
    print("  saved files: %s" % ", ".join(sorted(data["files"])), flush=True)
    if len(data["nvm"]) != 8192 or not data["toml"]:
        return result(False, "backup not complete, nothing changed")
    with os.fdopen(os.open(keep, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(data, f)
    labels, name = [], usb.run(S.ABOUT % {"test": S.TEST_CODE, "wifi": S.WIFI_FILES})["name"]

    def ask(q):
        a = name[-4:] if "type the brain's name" in q else "no" if "own label" in q else "1" if "How many" in q else "yes"
        print("  [%s] -> %s" % (q.strip(), a), flush=True)
        return a
    st = S.Station(usb, None, None, lambda n, c, k: labels.append((n, c)), None, True, ask, skip_flash=True)
    try:
        r = st.board()
    except S.Stop as e:
        return result(False, str(e))
    return result(r == (name, "new label") and labels == [(name, S.TEST_CODE)], "station run on %s" % name)


def kept(port):
    usb = S.Usb(port)
    usb.hotspot(80)
    if usb.run(KEPT).get("kept") != "1":
        return result(False, "the code did not survive the image")
    usb.run(S.WRITE % {"code": None, "clear": False, "wifi": S.WIFI_FILES})
    usb.run(S.RESTART, answer=False)
    usb.gone()
    return result(usb.run(S.MATCH % {"code": S.TEST_CODE}).get("match") == "1", "code kept, in the Store and in settings.toml")


def restore(port, keep):
    with open(keep) as f:
        d = json.load(f)
    usb = S.Usb(port)
    ok = all(usb.run(FILE % (v, p, p)).get("file") == "1" for p, v in d.get("files", {}).items())
    ok = ok and usb.run(BACK % (d["nvm"], d["toml"], d.get("keep", ""), d["nvm"], d["toml"])).get("back") == "1"
    usb.run(S.RESTART, answer=False)
    if ok:
        os.remove(keep)
    return result(ok, "the brain has its own Store and settings again")


if __name__ == "__main__":
    a = sys.argv[1:]
    job = {("run", 3): run, ("kept", 2): kept, ("restore", 3): restore}.get((a[0] if a else "", len(a)))
    sys.exit(job(*a[1:]) if job else "see the top of this file")
