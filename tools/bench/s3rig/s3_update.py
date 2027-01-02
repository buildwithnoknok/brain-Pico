#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# s3_update.py - DEV-226: a real noknok release with new brain software on the bench S3, over WiFi.
#
#   PICO_PORT=<S3 console> python3 s3_update.py IMAGES http://<this host>:8099 [steps]
#
# IMAGES = folder with good.bin (9.0.1), hang.bin (9.0.2), crash.bin (9.0.3), the slot images of the workflow
# brain-s3-image. The S3 runs the released two-slot image with a product and WiFi. This script is the update
# server: it writes the release records, orders them in the Store and reads the console until the product
# runs. settings.toml gets NOKNOK_BENCH_RELEASES for the run; step `clean` takes it out again.
# steps (default all, in this order):
#   sha, unsigned, stall, hang, crash, good, clean       restarts only, no power cuts
#   night (not in the default): an automatic release at 04:35 local time with an older Buzzer (3.5.0, put on with
#   s3_night.py old) and good.bin; the S3 must not run 9.0.1 yet
# (missing module / no WiFi in the trial: tools/test_dev226_image_step.py)
# Ends with one RESULT line. After `good` the S3 stays on 9.0.1.
import functools
import hashlib
import http.server
import json
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE]
from s3_slots import STATE, bad, check, run            # noqa: E402

FIX = os.path.join(HERE, "..", "..", "fixtures", "release", "release.json")
STALL = {"at": None}
WANT = {"hang.bin": "9.0.2", "crash.bin": "9.0.3", "good.bin": "9.0.1"}
RIG = {"led_button": "2.1.0"}      # this rig's LED Button has the old bootloader: no update over the air
PRODUCT = b"product.py present"
ALLOW = "NOKNOK_ALLOW_UNSIGNED = 1  # bench run"      # DEV-59: the test records have no signature
SETTINGS = """
import noknok as nk
t = open('/settings.toml').read()
keep = [l for l in t.split('\\n') if not l.startswith(('NOKNOK_BENCH_RELEASES', 'NOKNOK_REQUIRE_SIGNED = 1',
                                                 'NOKNOK_ALLOW_UNSIGNED = 1  # bench run'))]
new = %r
at = ([i for i, l in enumerate(keep) if l.startswith('[')] + [len(keep)])[0]
nk.write_atomic('/settings.toml', '\\n'.join(keep[:at] + new + keep[at:]))
print('SET', new)
"""
ORDER = """
import noknok as nk
st = nk.store()
for k in ('img', 'orders'): st.delete(k)
if %r: st.set('release', %r)
print('ORDERED', st.set('orders', %r))
"""
NIGHT = """
import noknok as nk, noknok_orders as no
o, now = no.load(), %r
o['release'] = {'to': now[0], 'at': now[1] - 60, 'auto': 1}
o['tz'] = ((4 * 60 + 35) - (now[1] %% 86400) // 60 + 720) %% 1440 - 720
print('NIGHT', no.save(o), o, 'own image', nk.own_image(), 'auto', no.auto_on())
"""
MODULES = """
import noknok
con = noknok.Conductor(); con.enumerate_all()
print('MODULES', [(r['type'], r['installed']) for r in con.firmware_report({})])
"""
TOLD = """
import noknok as nk, noknok_image_step as s
o = nk.store().get('orders') or {}
print('TOLD', __import__('json').dumps({'image': s.report(), 'last': o.get('last'), 'order': o.get('release'), 'release': nk.store().get('release')}))
"""


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def copyfile(self, src, out):
        """`stall`: the line goes dead after STALL["at"] bytes."""
        n = 0
        while True:
            b = src.read(8192)
            if not b:
                return
            if STALL["at"] is not None and self.path.endswith(".bin") and n >= STALL["at"]:
                time.sleep(90)
                return
            out.write(b)
            n += len(b)


def publish(folder, url, number, image, **change):
    rec = json.load(open(FIX))
    data = open(os.path.join(folder, image), "rb").read()
    e = {"version": WANT[image], "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "url": url + "/" + image}
    e.update(change)
    for t in RIG:
        rec["modules"][t]["version"] = RIG[t]
    rec["noknok"], rec["brain"] = number, {"esp32s3": e}
    os.makedirs(os.path.join(folder, number), exist_ok=True)
    with open(os.path.join(folder, number, "release.json"), "w") as fh:
        json.dump(rec, fh)


def watch(limit, first=None):
    """Restart by software and read the console until the product runs (after the text `first`, if given).
    (text, seconds)."""
    import serial
    s = serial.Serial(os.environ["PICO_PORT"], 115200, timeout=0.1)
    s.write(b"\r\x03\x03")
    time.sleep(0.5)
    s.write(b"\r\x03\x02")
    time.sleep(0.5)
    s.reset_input_buffer()
    s.write(b"import microcontroller as m; m.reset()\r")
    t, buf, seen = time.time(), b"", 0
    while time.time() - t < limit:
        buf += s.read(4096)
        if first and not seen and first in buf:
            seen = buf.index(first) + 1
        if PRODUCT in buf[seen:] and (seen or not first):
            break
    s.close()
    text = buf.decode("utf-8", "replace")
    for ln in text.split("\n"):
        if "[upd]" in ln or "[UPD]" in ln or "[FW]" in ln or "crash" in ln.lower():
            print("       ", ln.strip()[:150], flush=True)
    return text, time.time() - t


def slots():
    out, err = run(STATE)
    m = re.search(r"STATE \(\('(\w+)', '?([^']*?)'?, '(\w+)'\), (.*)\) store (\w+) drive (\w+) ro (\w+)", out)
    return m.groups() if m else (None, out[-200:], err[-200:], "", "", "", "")


def told():
    out, err = run(TOLD)
    m = re.search(r"TOLD (\{.*\})", out)
    return json.loads(m.group(1)) if m else {"image": {"last": {}}, "err": err[-300:]}


def order(number, base="1.9.0"):
    o = {"release": {"to": number, "at": 0, "due": 1}}
    out, err = run(ORDER % (base, base, o))
    if "ORDERED True" not in out:
        raise SystemExit("RESULT SETUP order not saved: %r %r" % (out[-200:], err[-200:]))


def main():
    folder, url = sys.argv[1], sys.argv[2].rstrip("/")
    steps = (sys.argv[3] if len(sys.argv) > 3 else "sha,unsigned,stall,hang,crash,good,clean").split(",")
    srv = http.server.ThreadingHTTPServer(("", int(url.rsplit(":", 1)[1])), functools.partial(Handler, directory=folder))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    out, err = run(SETTINGS % (['NOKNOK_BENCH_RELEASES = "%s"' % url, ALLOW],))
    if "SET [" not in out:
        raise SystemExit("RESULT SETUP settings.toml not written: %r" % err[-300:])
    first = slots()
    print("start:", first, flush=True)
    base, n = first[1], int(time.time()) % 9000

    def case(name, image, result, word, limit=240, **change):
        nonlocal n
        n += 1
        number = "1.9.%d" % n
        publish(folder, url, number, image, **change)
        order(number)
        text, s = watch(limit)
        t, now = told(), slots()
        last = t["image"]["last"] or {}
        check("%s: %s (%d s)" % (name, result, s), PRODUCT.decode() in text and last.get("result") == result
              and (not word or word in str(last.get("why"))), t)
        if result == "updated":
            check("  runs %s, confirmed, release number stored" % WANT[image], now[1] == "noknok-" + WANT[image]
                  and now[2] == "confirmed" and t["release"] == number, (now, t))
        else:
            check("  the old version runs", now[1] == base and now[2] != "pending", now)
            check("  release number unchanged", t["release"] == "1.9.0", t)
        return text

    if "sha" in steps:
        case("wrong sha256", "good.bin", "refused", "sha256", sha256="0" * 64)
    if "unsigned" in steps:
        run(SETTINGS % (['NOKNOK_BENCH_RELEASES = "%s"' % url, "NOKNOK_REQUIRE_SIGNED = 1"],))
        n += 1
        publish(folder, url, "1.9.%d" % n, "good.bin")
        order("1.9.%d" % n)
        text, s = watch(120)
        t = told()
        check("record without a signature: refused before the download (%d s)" % s, "[upd] get" not in text
              and "sign" in str(t["last"]) and slots()[1] == base, t)
        run(SETTINGS % (['NOKNOK_BENCH_RELEASES = "%s"' % url, ALLOW],))
    if "stall" in steps:
        STALL["at"] = 400000
        case("the line goes dead during the download", "good.bin", "failed", "download")
        STALL["at"] = None
    for name in ("hang", "crash"):
        if name in steps:
            case("image that %s at the start" % ("hangs" if name == "hang" else "crashes"), name + ".bin", "fell back", "did not finish")
    if "good" in steps:
        case("good image", "good.bin", "updated", "")
    if "night" in steps:
        # an automatic release in the night: nothing but the clock starts it (DEV-225, DEV-409)
        n += 1
        number = "1.9.%d" % n
        publish(folder, url, number, "good.bin")
        order(number)
        out, err = run(NIGHT % ((number, int(time.time())),))
        print("       ", out.strip()[-300:], err[-200:], flush=True)
        text, s = watch(420, b"works and stays")
        t, now = told(), slots()
        out, err = run(MODULES)
        check("night: started by the clock, everything installed (%d s)" % s, "update order is due" in text
              and now[1] == "noknok-" + WANT["good.bin"] and now[2] == "confirmed" and t["release"] == number, (now, t))
        check("night: the older module was updated too", "MODULES" in out and "('buzzer', '3.6.0')" in out, (out, err[-300:]))
        run("import noknok_orders as no\no = no.load(); o['tz'] = 60; no.save(o)")
    if "clean" in steps:
        run(SETTINGS % ([],))
        run("import noknok as nk\nfor k in ('orders', 'img', 'release'): nk.store().delete(k)\nnk.remove('/data/release.json')")
    print("RESULT %s" % ("FAIL: " + "; ".join(bad) if bad else "PASS"))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
