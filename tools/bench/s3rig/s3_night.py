#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# s3_night.py - DEV-225: the automatic night update of product and modules on an S3 brain whose drive was wiped.
#
#   PICO_PORT=<S3 console> python3 s3_night.py old|foreign|wipe|night
#
#   old BUZZER.bin URL   put an older Buzzer firmware on the module (URL = http://<this host>:8099)
#   foreign   files of an old brain on the drive (boot.py, code.py, noknok.py ...) that would break the start:
#             the program from the image must win
#   wipe      delete every file on the drive, restart: the product must come back by itself
#   night     an automatic product order, local time moved to 04:35: the brain has to install it by itself. The time
#             zone is put back afterwards. (All modules + brain software at night: s3_update.py step night)
import http.server
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE]
from s3_slots import check, bad, run          # noqa: E402

OLD = """
import noknok_main as m, wifi, socketpool, adafruit_requests, time
c = m.load_wifi_credentials()
for _ in range(4):
    if wifi.radio.ipv4_address or m.connect_wifi(c['ssid'], c['password']): break
    time.sleep(4)
img = adafruit_requests.Session(socketpool.SocketPool(wifi.radio)).get('%s').content
import noknok, module_flasher as mf
con = noknok.Conductor()
f = mf.ModuleFlasher(dict(con._buses())['A'])
if f.get_version() is None:                       # not in its bootloader yet
    con.enumerate_all()
    f.enter_bootloader([m for m in con._registry.values() if type(m).__name__ == 'NoknokBuzzer'][0].address)
v = f.get_version()
print('BOOTLOADER', v)
if not v or v[4] != 2: raise RuntimeError('flash layout is not 2: this image must not go on it')
f.flash(img); print('FLASHED', len(img))
"""
NOW = """
import noknok
con = noknok.Conductor(); con.enumerate_all()
print('NOW', [r['installed'] for r in con.firmware_report({}) if r['type'] == 'buzzer'])
"""
FOREIGN = """
import noknok as nk
for f in ('boot.py', 'code.py', 'safemode.py', 'noknok.py', 'noknok_main.py', 'noknok_rpc.py', 'adafruit_requests.py'):
    nk.write_atomic('/' + f, "print('OLD FILE RAN: %s')\\nraise SystemExit\\n" % f)
import os
print('LIST', os.listdir('/'))
"""
WIPE = """
import noknok as nk, os
def rm(d):
    for n in os.listdir(d or '/'):
        p = d + '/' + n
        if os.stat(p)[0] & 0x4000:
            rm(p); os.rmdir(p)
        else: os.remove(p)
with nk.writable():
    rm('')
print('LEFT', os.listdir('/'))
"""
NIGHT = """
import noknok as nk, noknok_orders as no, noknok_install as ni, time
st = nk.store()
rec = dict(st.get(ni.SLOT_KEY)); rec['fp'] = 'older'          # looks like an older version of the product
print('REC', st.set(ni.SLOT_KEY, rec))
o = no.load()
now = %d
o['tz'] = ((4 * 60 + 35) - (now %% 86400) // 60 + 720) %% 1440 - 720
o['product'] = {'to': None, 'at': now - 60, 'auto': 1}
o.pop('last', None); o.pop('try', None)
print('ORDER', no.save(o), o, 'own image', nk.own_image(), 'auto', no.auto_on())
"""
AFTER = """
import noknok as nk, noknok_orders as no, noknok_install as ni, noknok
con = noknok.Conductor(); con.enumerate_all()
print('AFTER', nk.store().get('orders'), 'fp ok', nk.store().get(ni.SLOT_KEY)['fp'] != 'older',
      'buzzer', [r['installed'] for r in con.firmware_report({}) if r['type'] == 'buzzer'])
o = no.load(); o['tz'] = 60; no.save(o)
"""


def listen(limit, until, times=1, restart=True):
    import serial
    s = serial.Serial(os.environ["PICO_PORT"], 115200, timeout=0.1)
    s.write(b"\r\x03\x03")
    time.sleep(0.5)
    s.write(b"\r\x03\x02")
    time.sleep(0.5)
    s.reset_input_buffer()
    s.write(b"import microcontroller as m; m.reset()\r")
    t, buf = time.time(), b""
    while time.time() - t < limit and buf.count(until) < times:
        buf += s.read(4096)
    time.sleep(1)
    buf += s.read(8192)
    s.close()
    return buf.decode("utf-8", "replace"), time.time() - t


def show(text, words):
    for ln in text.split("\n"):
        if any(w in ln for w in words):
            print("       ", ln.strip()[:160], flush=True)


def main():
    step = sys.argv[1]
    if step == "old":
        folder, name = os.path.split(os.path.abspath(sys.argv[2]))
        os.chdir(folder)
        srv = http.server.ThreadingHTTPServer(("", int(sys.argv[3].rsplit(":", 1)[1])), http.server.SimpleHTTPRequestHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        out, err = run(OLD % (sys.argv[3] + "/" + name), timeout=90)
        print(out[-300:], err[-300:])
        time.sleep(1)
        out, err = run(NOW)
        check("older Buzzer firmware is on the module", "NOW ['3.5.0']" in out)
    elif step == "foreign":
        out, err = run(FOREIGN)
        print(out[-300:], err[-200:])
        text, s = listen(60, b"product.py present")
        check("old files on the drive did not run", "OLD FILE RAN" not in text)
        check("the product runs (%d s)" % s, "product.py present" in text, text[-300:])
    elif step == "wipe":
        out, err = run(WIPE)
        print(out[-300:], err[-200:])
        text, s = listen(120, b"product.py present")
        show(text, ("[install]", "settings", "wifi.json", "product.py"))
        check("empty drive: product back by itself (%d s)" % s, "LEFT []" in out and "product.py present" in text, text[-300:])
    elif step == "night":
        out, err = run(NIGHT % int(time.time()))
        print(out[-400:], err[-300:])
        text, s = listen(300, b"product.py present", times=2)
        show(text, ("[fw]", "[FW]", "[install]", "[CFG]", "product.py present"))
        out, err = run(AFTER)
        print(out[-600:], err[-300:])
        check("the order ran by itself (%d s)" % s, "update order is due" in text)
        check("product installed again", "'installed'" in out and "fp ok True" in out)
        check("the product's modules were checked", "all modules up to date" in text)
    print("RESULT %s" % ("FAIL: " + "; ".join(bad) if bad else "PASS"))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
