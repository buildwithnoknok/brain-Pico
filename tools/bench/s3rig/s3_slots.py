#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# s3_slots.py - DEV-224 / DEV-225 / DEV-421: test the two-slot ESP32-S3 brain image on the bench S3.
#
#   PICO_PORT=<S3 console> python3 s3_slots.py IMAGES http://<this host>:8099 [steps]
#
# IMAGES = folder with good.bin (version 9.0.1) and hang.bin (9.0.2), the slot images of the workflow
# brain-s3-image. The S3 runs the released image, has a product and WiFi; it loads the images itself.
# steps: any of frozen,readonly,unconfirmed,hang,confirm (default all, in this order). Restarts only,
# no power cuts. Ends with one RESULT line. The S3 stays on 9.0.1 after `confirm`: flash it back.
import functools
import http.server
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..")]
import pico                                   # noqa: E402  (tools/pico.py)

bad = []

STATE = """
import dualbank, hashlib, os, microcontroller, noknok_image, storage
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
print('STATE', dualbank.info(), 'store', s, 'drive', h.digest().hex()[:12], 'ro', storage.getmount('/').readonly)
"""
LOAD = """
import time, wifi, socketpool, adafruit_requests, dualbank
if not wifi.radio.ipv4_address:
    import noknok_main as m
    c = m.load_wifi_credentials()
    for _ in range(4):
        if m.connect_wifi(c['ssid'], c['password']): break
        time.sleep(4)                     # a join cut off by our Ctrl-C has to end first
r = adafruit_requests.Session(socketpool.SocketPool(wifi.radio)).get('%s', timeout=20)
n = 0; t = time.monotonic()
buf = bytearray()                     # the first packet is often shorter than the image header
for b in r.iter_content(4096):
    buf.extend(b)
    if len(buf) >= 4096: dualbank.flash(bytes(buf), offset=n); n += len(buf); buf = bytearray()
if buf: dualbank.flash(bytes(buf), offset=n); n += len(buf)
r.close(); dualbank.switch()
print('LOADED', n, 'bytes in %%.1f s' %% (time.monotonic() - t))
"""


def check(what, ok, note=""):
    print("%s  %s  %s" % ("PASS" if ok else "FAIL", what, note), flush=True)
    if not ok:
        bad.append(what)


def run(code, timeout=60):
    """Run code on the S3 (stops its program). (stdout, stderr)."""
    p = pico.Pico(os.environ["PICO_PORT"])
    try:
        p.enter_raw()
        r = p.exec_raw(code, echo=False, timeout=timeout)
        r = r if isinstance(r, tuple) else (r, "")
        return tuple(x.decode("utf-8", "replace") if isinstance(x, bytes) else (x or "") for x in r)
    finally:
        try:
            p.ser.close()
        except Exception:
            pass


def state():
    out, err = run(STATE)
    m = re.search(r"STATE \(\('(\w+)', '?([^']*?)'?, '(\w+)'\), (.*)\) store (\w+) drive (\w+) ro (\w+)", out)
    if not m:
        raise SystemExit("RESULT SETUP no state from the S3: %r %r" % (out[-300:], err[-300:]))
    d = dict(zip(("slot", "version", "state", "other", "store", "drive", "ro"), m.groups()))
    print("      ", d, flush=True)
    return d


def reset(wait=20, until=None, times=1):
    """Hard restart, then listen. (console text, seconds until `until` came `times` times or None)."""
    import serial
    s = serial.Serial(os.environ["PICO_PORT"], 115200, timeout=0.1)
    s.write(b"\r\x03\x03")
    time.sleep(0.5)
    s.write(b"\r\x03\x02")
    time.sleep(0.5)
    s.reset_input_buffer()
    s.write(b"import microcontroller as m; m.reset()\r")
    t0, buf, at = time.time(), b"", None
    while time.time() - t0 < wait:
        buf += s.read(4096)
        if until and buf.count(until) >= times:
            at = time.time() - t0
            break
    s.close()
    return buf.decode("utf-8", "replace"), at


def load(url, name):
    out, err = run(LOAD % (url + "/" + name), timeout=240)
    print("      ", out.strip()[-120:], err.strip()[-160:], flush=True)
    return "LOADED" in out, err


def main():
    folder, url = sys.argv[1], sys.argv[2].rstrip("/")
    steps = (sys.argv[3] if len(sys.argv) > 3 else "frozen,readonly,unconfirmed,hang,confirm").split(",")
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=folder)
    h.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("", int(url.rsplit(":", 1)[1])), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    first = state()
    base = first["version"]
    if "frozen" in steps:
        out, err = run("import sys\nfor m in ('noknok','noknok_main','noknok_rpc','adafruit_requests'):\n"
                       " x=__import__(m); print('FROM', m, getattr(x,'__file__','?'))\nprint('PATH', sys.path)")
        check("the program comes from the image", "'.frozen'" in out and out.find(".frozen") < out.find("''"), out[-160:].strip())
    if "readonly" in steps:
        good = 0
        for _ in range(5):
            reset(12)
            out, err = run("import storage\nprint('RO', storage.getmount('/').readonly)\n"
                           "try:\n open('/data/x','w').close(); print('WROTE')\nexcept OSError as e: print('REFUSED', e)")
            good += "RO True" in out and "REFUSED" in out
        check("DEV-421 read-only after 5 hard restarts", good == 5, "%d of 5" % good)
        out, err = run("import noknok as nk\nwith nk.writable():\n open('/data/x','w').close()\nnk.remove('/data/x')\n"
                       "import storage\nprint('RO', storage.getmount('/').readonly)")
        check("DEV-421 a write window still works", "RO True" in out, err[-120:])
    if "unconfirmed" in steps:
        ok, err = load(url, "good.bin")
        check("image 9.0.1 written, switched", ok)
        if not ok:
            raise SystemExit("RESULT SETUP the image did not load")
        reset(8, b"[upd] trial")       # stop it before its self-test confirms it (code.py 0.99+)
        s = state()
        check("the new version runs, not confirmed", s["version"] == "noknok-9.0.1" and s["state"] == "pending")
        out, err = run("import dualbank\ndualbank.flash(bytes(4096))\nprint('WROTE')")
        check("a second update is refused", "WROTE" not in out and "not confirmed" in err, err.strip()[-60:])
        reset(8)
        s = state()
        check("without confirm the old version is back", s["version"] == base and "aborted" in s["other"])
        check("Store and drive unchanged", (s["store"], s["drive"]) == (first["store"], first["drive"]))
    if "hang" in steps:
        ok, err = load(url, "hang.bin")
        check("image 9.0.2 (hangs) written, switched", ok)
        out, at = reset(100, b"noknok boot: CIRCUITPY drive hidden", times=2)   # its own start, then the old one's
        check("the hanging image was started", "hangs now" in out)
        check("back on the old version within 60 s", at is not None and at < 60, "%s s after the restart" % (at and round(at, 1)))
        time.sleep(6)
        s = state()
        check("old version runs", s["version"] == base)
    if "confirm" in steps:
        ok, err = load(url, "good.bin")
        if not ok:
            raise SystemExit("RESULT SETUP the image did not load")
        reset(8)
        out, err = run("import dualbank\ndualbank.confirm()\nprint(dualbank.info())")
        check("confirmed", "'confirmed'" in out, err[-100:])
        good = 0
        for _ in range(5):
            reset(8)
            s = state()
            good += s["version"] == "noknok-9.0.1" and s["state"] == "confirmed"
        check("stays on the new version over 5 restarts", good == 5, "%d of 5" % good)
        time.sleep(50)
        check("no watchdog after confirm", state()["version"] == "noknok-9.0.1")
    print("RESULT %s" % ("FAIL: " + "; ".join(bad) if bad else "PASS"))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
