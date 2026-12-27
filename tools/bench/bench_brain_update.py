#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_brain_update.py - DEV-229: real power cuts and failures while a brain replaces its own software (ADR-009).
# Run on a real ESP32-S3-Zero on 25 Dec 2026: dark nowifi p3 p5 p7 p9 p11 p12 p13. p1, p2 and p4switch aim again since then
# (the S3 lives on for 4.3 s after the plug is off): NOT yet run on a board with that, nor anything on the Pico 2 W.
# Runs on the Linux bench host (Pi). The cases are T-BRAIN-111 to 122 and 178 to 180 in the QA-Testing catalog.
#
#   PICO_PORT=<console> python3 bench_brain_update.py CASES --images DIR --url http://<this host>:8099 --cut WAY [...]
#
#   CASES     comma list of: dark p1 p2 p3 p4 p4switch p4first p5 p7 p9 p11 p11cut p12 p13 nowifi restore-wifi
#   --images  folder with base.bin (the slot image the brain runs NOW) and good.bin (same code, version 9.0.1), both
#             from one run of the workflow brain-s3-image
#   --cut     shelly   --plug IP --plug-id shellyplugmg3-..., and --usb-hub 2 when the brain is also fed by the Pi's
#                      USB: uhubctl switches ALL USB ports of the Pi 4, tell the other users of that Pi first
#             hand     a person pulls the plug when the terminal says so (the ESP32-S3-Zero has no switchable plug)
#   --brain   esp32s3 (default) or pico2w (DEV-223; untested, the console is then the brain's own USB)
#
# Every cut needs PROOF: ESP32-S3 = the ROM's own "rst:0x1 (POWERON" line, so the console adapter must be fed by the
# host and not by the brain. Pico = its USB port was gone and, with a plug, the plug read back OFF. No proof = the
# round does not count (RESULT SETUP), never PASS.
# Judge after every round: the product runs, one of the two images is in charge, WiFi / settings / roles / product
# are unchanged (salted hash by name, values are never printed), the drive is unchanged and read-only.
# One line per round, console logs in ./brain_update/, one RESULT line. Exit 0 PASS, 1 FAIL, 2 SETUP.
import argparse
import functools
import hashlib
import http.server
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "s3rig"), os.path.join(HERE, "..")]
FIX = os.path.join(HERE, "..", "fixtures", "release", "release.json")
PRODUCT = b"product.py present"
TRIAL, CONFIRMED = b"[upd] trial", b"[upd] confirmed"
POWERON = re.compile(rb"rst:0x1 \(POWERON")
# RFC 8032 test vector 1, a PUBLIC key anybody can sign with: for a bench brain only (p7)
TEST_PUB = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"

# -- what runs on the brain (raw REPL) -------------------------------------------------------------------------------
LOOK = """
import dualbank, hashlib, os, storage, noknok as nk, json
def canon(v):
    if isinstance(v, dict): return '{' + ','.join(sorted(canon(k) + ':' + canon(x) for k, x in v.items())) + '}'
    if isinstance(v, (list, tuple)): return '[' + ','.join(canon(x) for x in v) + ']'
    return repr(v)
def dig(b):
    h = hashlib.new('sha256'); h.update(%r + b); return h.digest().hex()[:12]
st = nk.store()
d = {k: dig(canon(st.get(k)).encode()) for k in ('wifi', 'roles', 'settings', 'pslot', 'name', 'pair') if st.get(k) is not None}
h = hashlib.new('sha256')
def walk(p):
    for n in sorted(os.listdir(p or '/')):
        q = p + '/' + n
        if os.stat(q)[0] & 0x4000: walk(q)
        elif q == '/product.py' or q.startswith(('/data/p0', '/data/p1', '/data/product')):
            h.update(q.encode())
            with open(q, 'rb') as f:
                while True:
                    b = f.read(2048)
                    if not b: break
                    h.update(b)
walk('')
me, other = dualbank.info()
print('LOOK', json.dumps({'me': me, 'other': other, 'keep': d, 'drive': h.digest().hex()[:12], 'img': st.get('img'),
      'release': st.get('release'), 'orders': st.get('orders'), 'auto': st.get('auto_update'),
      'ro': storage.getmount('/').readonly}))
"""
SETTINGS = """
import noknok as nk
t = open('/settings.toml').read()
keep = [l for l in t.split('\\n') if not l.startswith(('NOKNOK_BENCH_RELEASES', 'NOKNOK_REQUIRE_SIGNED = 1', 'NOKNOK_TEST_KEY'))]
new = %r
at = ([i for i, l in enumerate(keep) if l.startswith('[')] + [len(keep)])[0]
nk.write_atomic('/settings.toml', '\\n'.join(keep[:at] + new + keep[at:]))
print('SET OK')
"""
GET_SETTING = """
import noknok as nk, json
v = nk.settings().all()
print('SETTING', json.dumps([%r in v, v.get(%r)]))
""".replace("%r", "%(k)r")
SET_SETTING = """
import noknok as nk
s = nk.settings()
print('SAVED', s.set(%r, %r) and s.flush(force=True))
"""
ORDER = """
import noknok as nk
st = nk.store()
for k in ('img', 'orders'): st.delete(k)
st.set('release', %r)
print('ORDERED', st.set('orders', %r))
"""
LOAD = """
import time, wifi, socketpool, adafruit_requests, dualbank, noknok as nk
if %r: nk.store().delete('img')
if not wifi.radio.ipv4_address:
    import noknok_main as m
    c = m.load_wifi_credentials()
    for _ in range(4):
        if m.connect_wifi(c['ssid'], c['password']): break
        time.sleep(4)
r = adafruit_requests.Session(socketpool.SocketPool(wifi.radio)).get(%r, timeout=20)
n = 0
buf = bytearray()
for b in r.iter_content(4096):
    buf.extend(b)
    while len(buf) >= 4096: dualbank.flash(bytes(buf[:4096]), offset=n); n += 4096; buf = buf[4096:]
if buf: dualbank.flash(bytes(buf), offset=n); n += len(buf)
r.close()
%s
print('LOADED', n)
"""
BAD_WIFI = """
import noknok as nk, noknok_main as m
f, b = m.WIFI_CREDENTIALS_FILE, '/data/qa_wifi.json'
if nk.read_json(b) is None: nk.write_json_atomic(b, nk.read_json(f) or nk.store().get(m.WIFI_STORE_KEY))
c = m.load_wifi_credentials()
print('BADWIFI', nk.read_json(b) is not None and m.save_wifi_credentials('noknok-no-such-net', c['password'],
      c.get('script_url'), c.get('module_firmware'), c.get('product_id'), c.get('manifest_url')))
"""
GOOD_WIFI = """
import noknok as nk, noknok_main as m
b = nk.read_json('/data/qa_wifi.json')
if b is None: print('GOODWIFI nothing to do')
else:
    nk.store().set(m.WIFI_STORE_KEY, b); nk.write_json_atomic(m.WIFI_CREDENTIALS_FILE, b)
    if nk.read_json(m.WIFI_CREDENTIALS_FILE) == b: nk.remove('/data/qa_wifi.json'); print('GOODWIFI True')
"""
AUTO = """
import noknok as nk, noknok_orders as no
st = nk.store()
st.delete('img'); st.set('release', %r)
if %r: st.delete(no.AUTO_KEY)
else: st.set(no.AUTO_KEY, 0)
now = %d
print('AUTO', no.save({'release': {'to': %r, 'at': now - 60, 'auto': 1}, 'ok': now,
      'tz': ((4 * 60 + 35) - (now %% 86400) // 60 + 720) %% 1440 - 720}), no.auto_on(), nk.own_image())
"""
CLEAN = """
import noknok as nk
st = nk.store()
for k, v in (('img', None), ('orders', %r), ('release', %r), ('auto_update', %r)):
    if v is None: st.delete(k)
    else: st.set(k, v)
nk.remove('/data/release.json')
print('CLEAN')
"""
# the brain prints A, waits, prints B, does the write under test, prints E, stays there
WINDOW = "import time, dualbank, microcontroller\nprint('<A>')\ntime.sleep(%f)\nprint('<B>')\n%s\nprint('<E>')\nwhile True: time.sleep(1)\n"
TICKS = "import time\nt = time.monotonic()\nprint('<A>')\nwhile True:\n print('%.3f' % (time.monotonic() - t))\n time.sleep(0.004)\n"


class Setup(Exception):
    """The rig is not as needed: no verdict."""


# -- the update server -----------------------------------------------------------------------------------------------
class Web:
    """Serves the images and the release records. `rate` slows the images down; `at` = (fraction, function) calls
    the function once when that part of the image was sent; `drops` = fractions at which the line is closed, one for
    each download; `silent` = this many downloads get no answer; `asked` = the Range of each download, None = all."""
    rate = at = None
    drops, silent, asked = (), 0, ()

    class Handler(http.server.SimpleHTTPRequestHandler):
        web = None

        def log_message(self, *a):
            pass

        def setup(self):
            super().setup()
            import socket                       # a small buffer: "sent" stays close to "received"
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 8192)

        def do_GET(self):
            """An image: silence, or the rest of the file from the asked byte on, like GitHub's server."""
            w, part = self.web, self.headers.get("Range")
            if not self.path.endswith(".bin"):
                return super().do_GET()
            w.asked = [*w.asked, part]
            if w.silent:
                w.silent -= 1
                time.sleep(30)                  # the brain gives up after 20 s
                self.close_connection = True
                return
            path = self.translate_path(self.path)
            if not part or not os.path.isfile(path):
                return super().do_GET()
            n, size = int(re.match(r"bytes=(\d+)-$", part).group(1)), os.path.getsize(path)
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (n, size - 1, size))
            self.send_header("Content-Length", str(size - n))
            self.end_headers()
            with open(path, "rb") as f:
                f.seek(n)
                self.copyfile(f, self.wfile)

        def copyfile(self, src, out):
            w = self.web
            size = os.fstat(src.fileno()).st_size
            image, n = self.path.endswith(".bin"), src.tell()
            while True:
                b = src.read(4096)
                if not b:
                    return
                if image and w.drops and n >= w.drops[0] * size:
                    w.drops = w.drops[1:]
                    self.close_connection = True
                    return
                try:
                    out.write(b)
                except OSError:
                    return                      # the brain lost its power
                n += len(b)
                if image and w.at and n >= w.at[0] * size:
                    f, w.at = w.at[1], None
                    f()
                if image and w.rate:
                    time.sleep(len(b) / w.rate)

    def __init__(self, folder, port):
        h = type("H", (self.Handler,), {"web": self})
        self.srv = http.server.ThreadingHTTPServer(("", port), functools.partial(h, directory=folder))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


def image_version(path):
    """The version text inside a slot image: "9.0.1" from "noknok-9.0.1". ESP32-S3 = esp_app_desc_t at a fixed
    place, Pico = the descriptor somewhere in the first 4 KB (DEV-223)."""
    with open(path, "rb") as f:
        head = f.read(4096)
    m = re.match(rb"noknok-([0-9.]+)\0", head[48:80]) or re.search(rb"noknok-([0-9.]+)\0", head)
    if not m:
        raise Setup("%s is not a noknok slot image" % path)
    return m.group(1).decode()


# -- power -----------------------------------------------------------------------------------------------------------
class Shelly:
    def __init__(self, a):
        self.ip, self.hub = a.plug, a.usb_hub
        if not a.plug or not a.plug_id:
            raise Setup("--cut shelly needs --plug and --plug-id")
        if self.get("/shelly").get("id") != a.plug_id:
            raise Setup("another plug answers at %s" % a.plug)

    def get(self, path, tries=1, wait=0):
        """`wait` = seconds to sit out when the network is gone (25 Dec 2026: the bench WiFi went away for up to 10 min).
        A cut that had to wait is late by that time: `took` shows it, and the cases that trust the clock do not count it."""
        t0, n = time.time(), 0
        while True:
            try:
                d = self.ask(path)
                if n >= tries:
                    print("        plug: back after %.0f s without network" % (time.time() - t0), flush=True)
                return d
            except OSError:
                n += 1
                if n >= tries and time.time() - t0 >= wait:
                    raise
                time.sleep(2)

    def ask(self, path):
        return json.load(urllib.request.urlopen("http://%s%s" % (self.ip, path), timeout=4))

    def usb(self, on):
        if self.hub:
            subprocess.run(["sudo", "-n", "/usr/sbin/uhubctl", "-l", self.hub, "-a", "on" if on else "off"],
                           check=True, stdout=subprocess.DEVNULL)

    def off(self):
        """Both supplies at the same moment. The plug comes back by itself after 60 s if this program dies."""
        t = threading.Thread(target=self.usb, args=(False,))
        t.start()
        try:
            self.switch(False, "/rpc/Switch.Set?id=0&on=false&toggle_after=60", 2)
        finally:
            t.join()

    def on(self):
        self.usb(True)
        self.switch(True, "/rpc/Switch.Set?id=0&on=true", 30)

    def switch(self, on, path, tries):
        """The plug must say itself that it switched: read for 3 s, then one more command, then stop with its own words.
        On 25 Dec 2026 it did not follow 2 of about 45 commands; in 24 tries on their own it always did, within 1.1 s.
        `took` = seconds from the OFF command to the right status: how exactly the moment of a cut is known."""
        t0, word = time.time(), "on" if on else "off"
        for n in (1, 2):
            said = self.get(path, tries, 900)
            end = time.time() + 3
            while True:
                s = self.get("/rpc/Switch.GetStatus?id=0", 5, 900)
                if s.get("output") is on:
                    took = time.time() - t0
                    if not on:                          # r.cut() switches on again before anybody reads it
                        self.took = took
                    if n > 1 or took > 0.5:
                        print("        plug: %s after %.1f s, %d command(s)" % (word, took, n), flush=True)
                    return
                if time.time() > end:
                    break
                time.sleep(0.05)
            print("        plug: NOT %s 3 s after command %d: Switch.Set said %s, status now %s" % (word, n, said, {
                k: s.get(k) for k in ("output", "source", "timer_started_at", "timer_duration", "errors", "voltage")}), flush=True)
        raise Setup("the plug did not switch %s, asked twice" % word)

    def wait_on(self, _con):
        time.sleep(6)
        self.on()


class Hand:
    """A person at the plug. The ROM line proves the cut, nobody has to press a key."""
    def off(self):
        print("\n\a" + "#" * 60 + "\n#####   PULL THE BRAIN'S POWER PLUG NOW\n" + "#" * 60, flush=True)

    def on(self):
        pass

    def wait_on(self, con):
        t = time.time()                             # silence = it is dark
        while time.time() - t < 90 and con.quiet() < 4:
            time.sleep(0.2)
        print("\a#####   wait 5 seconds, then PLUG IT IN AGAIN\n", flush=True)


# -- the console -----------------------------------------------------------------------------------------------------
class Console:
    """Reads the console in the background and survives a port that goes away with the power (Pico)."""
    def __init__(self, port, log):
        self.port, self.log, self.buf, self.last, self.gone = port, open(log, "ab"), b"", time.time(), False
        self.stop, self.ser, self.lock = False, None, threading.Lock()
        self.open()
        self.t = threading.Thread(target=self.loop, daemon=True)
        self.t.start()

    def open(self):
        import serial
        s = serial.Serial(None, 115200, timeout=0.02)
        s.port = self.port
        if "ttyUSB" in os.path.realpath(self.port):
            s.dtr = s.rts = False                   # auto-reset wiring of a USB-UART adapter
        s.open()
        self.ser = s

    def loop(self):
        while not self.stop:
            try:
                if self.ser is None:
                    self.open()
                d = self.ser.read(4096)
            except Exception:
                self.gone, self.ser = True, None
                time.sleep(0.1)
                continue
            if d:
                with self.lock:
                    self.buf, self.last = self.buf + d, time.time()
                self.log.write(d)

    def mark(self):
        return len(self.buf)

    def quiet(self):
        return time.time() - self.last

    def wait(self, what, limit, since=0):
        """Position after `what` (bytes or a compiled pattern), or None."""
        end = time.time() + limit
        pat = what if hasattr(what, "search") else re.compile(re.escape(what))
        while time.time() < end:
            m = pat.search(self.buf, since)
            if m:
                return m.end()
            time.sleep(0.01)

    def restart(self):
        """Stop the program, then a hardware reset by software."""
        for t in (b"\r\x03\x03", b"\r\x03\x02"):
            self.ser.write(t)
            time.sleep(0.5)
        self.ser.write(b"import microcontroller as m; m.reset()\r")
        return self.mark()

    def note(self, text):
        self.log.write(b"\n=== %s ===\n" % text.encode())

    def close(self):
        self.stop = True
        self.t.join(2)
        try:
            self.ser.close()
        except Exception:
            pass
        self.log.close()


# -- the rig ---------------------------------------------------------------------------------------------------------
class Rig:
    def __init__(self, a, power, web):
        self.a, self.power, self.web = a, power, web
        self.salt = os.urandom(8)
        self.rounds, self.bad, self.n = 0, [], int(time.time()) % 9000
        self.base = image_version(os.path.join(a.images, "base.bin"))
        self.good = image_version(os.path.join(a.images, "good.bin"))
        os.makedirs(a.logs, exist_ok=True)

    def run(self, code, timeout=60):
        """Run code on the brain (stops its program): (stdout, stderr)."""
        import pico
        p = pico.Pico(os.environ["PICO_PORT"])
        try:
            p.enter_raw()
            r = p.exec_raw(code, echo=False, timeout=timeout)
            return tuple(x.decode("utf-8", "replace") for x in r)
        finally:
            try:
                p.ser.close()
            except Exception:
                pass

    def must(self, code, word, what, timeout=60):
        out, err = self.run(code, timeout)
        if word not in out:
            raise Setup("%s: %r %r" % (what, out[-200:], err[-300:]))
        return out

    def look(self):
        out = self.must(LOOK % (self.salt,), "LOOK {", "no answer from the brain")
        return json.loads(re.search(r"LOOK (\{.*\})", out).group(1))

    def console(self, name):
        self.con = Console(os.environ["PICO_PORT"], os.path.join(self.a.logs, "%s_%s.log" % (time.strftime("%H%M%S"), name)))
        return self.con

    def publish(self, image="good.bin", sig=None, **change):
        """A new release record with `image` as the brain software. Returns the release number."""
        self.n += 1
        number = "1.9.%d" % self.n
        with open(FIX) as f:
            rec = json.load(f)
        path = os.path.join(self.a.images, image)
        with open(path, "rb") as f:
            data = f.read()
        e = {"version": image_version(path), "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
             "url": self.a.url + "/" + image}
        e.update(change)
        for t in self.a.keep_module:                # "led_button=2.1.0": this module cannot be updated over the air
            rec["modules"][t.split("=")[0]]["version"] = t.split("=")[1]
        rec["noknok"], rec["brain"] = number, {self.a.brain: e}
        os.makedirs(os.path.join(self.a.images, number), exist_ok=True)
        with open(os.path.join(self.a.images, number, "release.json"), "w") as f:
            json.dump(rec, f)
        if sig is not None:
            with open(os.path.join(self.a.images, number, "release.json.sig"), "w") as f:
                json.dump(sig, f)
        return number

    def order(self, number):
        self.must(ORDER % ("1.9.0", {"release": {"to": number, "at": 0, "due": 1}}), "ORDERED True", "order not saved")

    def settings(self, *more):
        self.must(SETTINGS % (['NOKNOK_BENCH_RELEASES = "%s"' % self.a.url] + list(more),), "SET OK", "settings.toml")

    def load(self, image, switch=True, forget=True):
        out = self.must(LOAD % (forget, self.a.url + "/" + image, "dualbank.switch()" if switch else ""), "LOADED",
                        "image %s not loaded" % image, 300)
        return out

    def install(self, image):
        """Put `image` on without a release: write, switch, let it test and confirm itself."""
        v = image_version(os.path.join(self.a.images, image))
        self.load(image)
        con = self.console("install")
        try:
            at = con.wait(CONFIRMED, 90, con.restart())
            ok = at and con.wait(PRODUCT, 90, at)
        finally:
            con.close()
        s = self.look()
        if not ok or s["me"][1:] != ["noknok-" + v, "confirmed"]:
            raise Setup("%s does not install: %s" % (image, s["me"]))
        return s

    def to_base(self, s=None):
        s = s or self.look()
        if s["me"][1] == "noknok-" + self.base and s["me"][2] != "pending":
            return s
        return self.install("base.bin")

    def other(self, s=None):
        """The image that does not run now."""
        return "base.bin" if (s or self.look())["me"][1] == "noknok-" + self.good else "good.bin"

    def dead(self):
        if self.bad and "did not start" in self.bad[-1]:
            print("STOP: a brain that starts nothing ends this test (NO-GO)", flush=True)
            return True
        return False

    # -- one cut
    def cut(self, con):
        """Cut, wait, power on, prove it. Returns the place in the console where the new life starts."""
        con.gone = False
        self.power.off()
        con.note("CUT")
        time.sleep(0.5)
        at = con.mark()
        self.power.wait_on(con)
        if self.a.brain == "esp32s3":
            p = con.wait(POWERON, 120, at)
            if p is None:
                raise Setup("no power-on line from the ESP32-S3: the power was NOT off (adapter or USB feeds it?)")
            return p
        if not con.gone:
            raise Setup("the Pico's USB port never went away: the power was NOT off")
        return at

    def judge(self, name, before, con, since, want, note="", extra=None):
        """Wait for the product, then look. `want` = the versions allowed to run in the end."""
        t = time.time()
        ran = con.wait(PRODUCT, 420, since)
        text = con.buf[since:].decode("utf-8", "replace")
        con.close()
        s = self.look()
        why = []
        if ran is None:
            why.append("the product did not start")
        if s["me"][1] not in ["noknok-" + v for v in want]:
            why.append("%s runs, allowed: %s" % (s["me"][1], "/".join(want)))
        if s["me"][2] == "pending":
            why.append("not confirmed")
        for k in sorted(set(before["keep"]) | set(s["keep"])):
            if before["keep"].get(k) != s["keep"].get(k):
                why.append("Store entry '%s' changed" % k)
        if not s["ro"]:
            why.append("the drive is writable for the program (DEV-421)")
        if before["drive"] != s["drive"]:
            why.append("the drive changed")
        for ok, what in (extra(text, s) if extra else ()):
            if not ok:
                why.append(what)
        self.rounds += 1
        print("%s %-28s %-4s %s %s, product after %.0f s %s%s" % (
            time.strftime("%T"), name, "FAIL" if why else "ok", s["me"][1], s["me"][2], time.time() - t, note,
            (" | " + "; ".join(why)) if why else ""), flush=True)
        if why:
            self.bad.append("%s: %s" % (name, "; ".join(why)))
            for ln in text.splitlines():
                if "[upd]" in ln or "[UPD]" in ln or "[FW]" in ln:
                    print("        ", ln.strip()[:150])
        return s

    def start_release(self, name, **change):
        """Old version on, a release with good.bin ordered, console open, brain restarted."""
        before = self.to_base()
        self.order(self.publish(**change))
        con = self.console(name)
        return before, con, con.restart()


# -- the cases -------------------------------------------------------------------------------------------------------
def dark(r):
    """The check before anything else: is the brain really without power?"""
    before = r.look()
    con = r.console("dark")
    con.restart()
    con.wait(PRODUCT, 120)
    since = r.cut(con)
    r.judge("dark", before, con, since, [before["me"][1][7:]], "real cut proven")


def again(text, s):
    return [("[upd] get" in text, "the download was not started again")]


def cut_in_download(r, name, sent, rate):
    """Start an update and give the cut command when the part `sent` (0 to 1) of the image is out. `rate` bytes/s."""
    hit = []
    r.web.rate = rate
    before, con, start = r.start_release(name)
    r.web.at = (min(1.0, max(0.005, sent)), lambda: hit.append(1))
    end = time.time() + 300
    while not hit and time.time() < end:
        time.sleep(0.01)
    if not hit:
        con.close()
        raise Setup("the download did not reach %d %%" % (sent * 100))
    return before, con, start


def p1(r):
    """The S3's supply keeps it alive for seconds after the plug is off (4.3 s on 25 Dec 2026): the command comes
    earlier by that time. A download that was complete before the power was gone does not count."""
    lat = latency(r)[0] if r.a.cut == "shelly" else 0
    rate = 20000                                             # 85 s for one image: 4.3 s are 5 %
    lead = lat * rate / os.path.getsize(os.path.join(r.a.images, "good.bin"))
    for part in (0.10, 0.50, 0.99) * r.a.rounds:
        for shift in (0, 0.02, 0.04):
            before, con, start = cut_in_download(r, "p1", part - lead - shift, rate)
            since = r.cut(con)
            r.web.rate = None
            if b"[upd] downloaded and checked" not in con.buf[start:since]:
                break
            print("        not counted: the download was complete before the power was gone", flush=True)
            con.close()
            r.to_base()
        else:
            raise Setup("no cut inside the download at %d %%" % (part * 100))
        r.judge("p1 download %d %%" % (part * 100), before, con, since, [r.good], "download repeated", again)


def at_marker(r, name, marker, delays, want, extra=None, proof=None):
    """Cut `delay` seconds after `marker`. `proof` = a line that must NOT be there yet for the cut to count as early."""
    early = 0
    for d in delays:
        before, con, since = r.start_release(name)
        at = con.wait(marker, 420, since)
        if at is None:
            con.close()
            raise Setup("%r never came" % marker)
        time.sleep(d)
        since2 = r.cut(con)
        was = con.buf[at:since2]
        done = bool(proof and proof in was)
        early += not done
        ok = [r.good] if done else want
        r.judge("%s +%.1f s" % (name, d), before, con, since2, ok,
                "cut %s %s" % ("after" if done else "before", proof.decode()) if proof else "", None if done else extra)
    return early


def p2(r):
    """Between "downloaded and checked" and the restart (about 0.6 s). The console proves where the power was gone; the
    aim follows. Counts: 5 cuts inside per --rounds, at least 3."""
    lat = latency(r)[0] if r.a.cut == "shelly" else 0
    rate = 60000
    long = os.path.getsize(os.path.join(r.a.images, "good.bin")) / rate
    offs, bias, tally = [0.05, 0.15, 0.3, 0.4, 0.5] * r.a.rounds, r.a.p2_later, {"early": 0, "inside": 0, "late": 0}
    for _ in range(3 * len(offs)):
        if tally["inside"] == len(offs):
            break
        wait = offs[tally["inside"]] + bias - lat            # after the last byte; mostly negative = before it
        before, con, start = cut_in_download(r, "p2", 1 + min(0, wait) / long, rate)
        time.sleep(max(0, wait))
        since = r.cut(con)
        r.web.rate = None
        was = con.buf[start:since]
        at = was.find(b"[upd] downloaded and checked")
        after = was[at:].replace(b"rst:0x1 (POWERON", b"")
        where = "early" if at < 0 else "late" if b"rst:0x" in after else "inside"
        tally[where] += 1
        bias += {"early": 0.2, "inside": 0, "late": -0.2}[where]
        r.judge("p2 check and switch", before, con, since, [r.base, r.good], "power gone: %s" % where)
        if r.dead():
            return
    print("        p2: %s" % tally, flush=True)
    if tally["inside"] < 3 and not r.bad:
        raise Setup("p2: only %d cuts proven between the check and the restart, no verdict" % tally["inside"])


def p3(r):
    def fell(text, s):
        last = (s["img"] or {}).get("st")
        o = (s["orders"] or {}).get("release")
        return [(s["other"][2] == "aborted", "the new image is not marked as failed: %s" % (s["other"],)),
                (last == "back", "hello.image does not say it fell back: %s" % (s["img"],)),
                (o is not None, "the customer's order is lost")]
    n = at_marker(r, "p3", TRIAL, [0, 0.5, 1, 2, 3] * r.a.rounds, [r.base], fell, CONFIRMED)
    if n < 3:
        raise Setup("only %d cuts hit before the confirm: use smaller delays" % n)


def latency(r):
    """Seconds from the cut command to the brain's last sign of life: (middle, spread)."""
    seen = []
    for _ in range(9):
        if len(seen) == 3:
            break
        con = r.console("latency")
        stop_program(con)
        at = con.mark()
        con.ser.write(TICKS.encode() + b"\x04")
        at = con.wait(b"<A>", 10, at)
        time.sleep(1)
        t = [float(x) for x in re.findall(rb"\n(\d+\.\d{3})", con.buf[at:])][-1]
        since = r.cut(con)
        rows = re.findall(rb"\n(\d+\.\d{3})\r", con.buf[at:since])
        if getattr(r.power, "took", 0) <= 1.5:          # a command that sat out a network gap measures the gap
            seen.append(float(rows[-1]) - t)
        con.wait(PRODUCT, 120, since)
        con.close()
    if len(seen) < 3:
        raise Setup("the plug is too slow to measure the cut")
    seen.sort()
    print("        cut latency %s s" % ["%.2f" % x for x in seen], flush=True)
    return seen[1], max(0.05, seen[-1] - seen[0])


def stop_program(con):
    at = con.mark()                                 # only what comes after the command counts
    for t in (b"\r\x03\x03", b"\r\x03\x02"):
        con.ser.write(t)
        time.sleep(0.4)
    con.ser.write(b"\x01")
    if con.wait(b"raw REPL; CTRL-B to exit", 8, at) is None:
        raise Setup("no REPL")


def sweep(r, name, prepare, action):
    """Aim cuts at one short write: the brain says <B> before it and <E> after it, so the console proves where the
    cut hit. The aim follows the result. At least --sweep cuts and 3 proven inside, at most three times --sweep."""
    lat, spread = latency(r)
    wait, step, inside, tally = lat, spread, 0, {"before": 0, "inside": 0, "after": 0}
    table = []
    for i in range(3 * r.a.sweep):
        if i >= r.a.sweep and inside >= 3:
            break
        before = r.look()
        con = prepare(r.other(before))              # both directions in turn
        d = max(0.02, wait + random.uniform(-step, step))
        at = con.mark()
        con.ser.write((WINDOW % (d, action)).encode() + b"\x04")
        at = con.wait(b"<A>", 10, at)
        if at is None:
            con.close()
            raise Setup("the brain did not take the code")
        since = r.cut(con)
        was = con.buf[at:since]
        where = "after" if b"<E>" in was else "inside" if b"<B>" in was else "before"
        tally[where] += 1
        inside += where == "inside"
        wait += {"before": -0.5, "after": 0.5, "inside": 0}[where] * step
        step = max(0.03, step * 0.93)
        s = r.judge("%s %d" % (name, i + 1), before, con, since, [r.base, r.good], "cut %s the write" % where)
        table.append((round(d, 3), where, s["me"][0], s["me"][1]))
        if r.dead():
            break
    print("        %s: %s, %s" % (name, tally, json.dumps(table)), flush=True)
    if inside < 3 and not r.bad:
        raise Setup("%s: only %d cuts proven inside the write, no verdict" % (name, inside))


def p4(r):
    def pending(new):
        r.load(new)
        con = r.console("p4")
        if con.wait(TRIAL, 60, con.restart()) is None:
            con.close()
            raise Setup("the new image did not start")
        stop_program(con)                           # it runs, not confirmed; 45 s from its start on
        return con
    sweep(r, "p4 confirm", pending, "dualbank.confirm()")


def p4switch(r):
    """switch() checks the whole slot (about 1 s) and then writes the slot record: aim at its end. The brain says <E>
    after it, so "inside" here means inside switch(), not surely inside the write."""
    code = LOAD
    lat, spread = latency(r)
    ahead = lat + 1                                 # the brain waits this long: the cut command needs its time

    def begin(new):
        con = r.console("p4switch")
        stop_program(con)
        at = con.mark()
        con.ser.write((code % (True, r.a.url + "/" + new, "print('<B>')\ntime.sleep(%.2f)\nprint('<S>')\ndualbank.switch()\nprint('<E>')\ntime.sleep(60)" % ahead)).encode()
                      + b"\x04")
        at = con.wait(b"<B>", 300, at)
        if at is None:
            con.close()
            raise Setup("the image did not load")
        return con, at
    new = r.other()
    con, at = begin(new)
    t = time.time()
    end = con.wait(b"<E>", 60, at)
    long = time.time() - t                          # with the wait
    con.close()
    if end is None:
        raise Setup("switch() did not end")
    print("        switch() takes %.2f s" % (long - ahead), flush=True)
    tally = {"before": 0, "inside": 0, "after": 0}
    for i in range(3 * r.a.sweep):                  # at least --sweep cuts and 3 inside, like sweep()
        if i >= r.a.sweep and tally["inside"] >= 3:
            break
        before = r.look()
        con, at = begin(r.other(before))
        time.sleep(max(0, long - lat + random.uniform(-0.3 - spread, 0.1 + spread)))
        since = r.cut(con)
        was = con.buf[at:since]
        where = "after" if b"<E>" in was else "inside" if b"<S>" in was else "before"
        tally[where] += 1
        r.judge("p4 switch %d" % (i + 1), before, con, since, [r.base, r.good], "cut %s switch()" % where)
        if r.dead():
            return
    print("        p4 switch: %s" % tally, flush=True)
    if tally["inside"] < 3 and not r.bad:
        raise Setup("p4switch: only %d cuts proven inside switch(), no verdict" % tally["inside"])


def p4first(r):
    """The bootloader itself notes "started once" in the slot record during the first start of a new image: cuts spread
    over the first 1.5 s after the reset. No line marks that write, so nothing is proven inside, only spread.
    This is the only case that trusts the clock: a cut the plug confirmed after more than 0.5 s does not count."""
    lat, _ = latency(r)
    i = 0
    for _ in range(2 * r.a.sweep):
        if i == r.a.sweep:
            break
        before = r.look()
        r.load(r.other(before))
        con = r.console("p4first")
        stop_program(con)
        d = max(0.0, lat + 0.05 - 1.5 * i / r.a.sweep)          # from "right at the reset" to 1.5 s after it
        at = con.mark()
        con.ser.write(("import time, microcontroller\nprint('<A>')\ntime.sleep(%f)\nmicrocontroller.reset()\n" % d).encode() + b"\x04")
        con.wait(b"<A>", 10, at)
        since = r.cut(con)
        clear = getattr(r.power, "took", 0) <= 0.5
        r.judge("p4 first start %d" % (i + 1), before, con, since, [r.base, r.good],
                "%.2f s after the reset" % (lat - d) if clear else "not counted: moment of the cut unclear")
        i += clear
        if r.dead():
            return
    if i < r.a.sweep and not r.bad:
        raise Setup("p4first: only %d cuts at a known moment, no verdict" % i)


def p5(r):
    """Cut the first three starts after the confirm at 5, 12 and 20 s, then 5 cuts of the running product."""
    def stays(text, s):
        return [("fell back" not in text, "it fell back")]
    before, con, since = r.start_release("p5")
    at = con.wait(CONFIRMED, 420, since)
    if at is None or con.wait(PRODUCT, 300, at) is None:
        con.close()
        raise Setup("the update did not finish")
    since = r.cut(con)
    for d in (5, 12, 20):
        time.sleep(d)
        since = r.cut(con)
    r.judge("p5 first 3 starts cut", before, con, since, [r.good], "new version stays", stays)
    for i in range(5 * r.a.rounds):
        con = r.console("p5")
        con.wait(PRODUCT, 120, con.restart())
        time.sleep(8)
        since = r.cut(con)
        r.judge("p5 product running %d" % (i + 1), before, con, since, [r.good], "new version stays", stays)


def p7(r):
    """Signatures needed: unsigned, a key this brain does not know, a record changed after signing."""
    kid = hashlib.sha256(bytes.fromhex(TEST_PUB)).hexdigest()[:8]
    sig = {"v": 1, "alg": "ed25519", "kind": "release", "kid": kid, "sig": "0" * 128}
    need = "NOKNOK_REQUIRE_SIGNED = 1"
    for name, lines, s, word in (("not signed", [need], None, "not signed"),
                                 ("unknown key", [need], sig, "does not trust"),
                                 ("changed after signing", [need, 'NOKNOK_TEST_KEY = "%s"' % TEST_PUB], sig, "changed after")):
        before = r.to_base()
        r.settings(*lines)
        r.order(r.publish(sig=s))
        con = r.console("p7")
        since = con.restart()
        r.judge("p7 %s" % name, before, con, since, [r.base], "refused", lambda text, st: [
            ("[upd] get" not in text, "the image was downloaded"),
            (word in json.dumps(st["orders"]), "reason missing: %s" % (st["orders"],))])
    r.settings()


def p9(r):
    """A setting saved by the new version is read by the old one. Needs --setting key=value (a key the product has).
    Set over the console with the brain's own Settings class: over /rpc an app signature is needed (DEV-35)."""
    if not r.a.setting:
        raise Setup("p9 needs --setting key=value")
    key, value = r.a.setting.split("=", 1)
    value = json.loads(value)

    def read():
        out = r.must(GET_SETTING % {"k": key}, "SETTING [", "no answer about the setting")
        return json.loads(re.search(r"SETTING (\[.*\])", out).group(1))

    def write(v):
        r.must(SET_SETTING % (key, v), "SAVED True", "setting not saved")
    r.to_base()
    known, old = read()
    if not known or old == value:
        raise Setup("choose another --setting: %s is %r now" % (key, old))
    r.install("good.bin")
    write(value)
    new = r.look()
    try:
        r.load("base.bin", forget=True)
        con = r.console("p9")
        r.judge("p9 way back", new, con, con.restart(), [r.base], "%s %r -> %r" % (key, old, value), lambda text, s: [
            (read() == [True, value], "the old version reads %r" % (read()[1],))])
    finally:
        write(old)


def p11(r):
    """DEV-458, needs noknok_image_step 1.2.0: a download that breaks off goes on in the same start. After three
    broken ones the order waits an hour by design, so the last retry is ordered again."""
    def again(tries):
        return lambda text, s: [
            (text.count("[upd] get") == 1, "%d starts with a download" % text.count("[upd] get")),
            (len(r.web.asked) >= tries, "asked only %d time(s)" % len(r.web.asked))]
    for name, drops, silent, tries in (("line dropped once", [0.4], 0, 2), ("line dropped twice", [0.3, 0.7], 0, 3),
                                       ("no answer once", [], 2, 3)):      # the library itself asks twice per try
        before, con, since = r.start_release("p11")
        r.web.rate, r.web.drops, r.web.silent, r.web.asked = 200000, drops, silent, []
        r.judge("p11 " + name, before, con, since, [r.good], "installed in the same start", again(tries))
        print("         asked for: %s" % (r.web.asked,), flush=True)
    before, con, since = r.start_release("p11")
    r.web.drops, r.web.asked = [0.2, 0.4, 0.6], []
    r.judge("p11 line dropped 3 times", before, con, since, [r.base], "old version, order kept", lambda text, s: [
        ((s["img"] or {}).get("st") == "refused", "no failed download noted: %s" % (s["img"],)),
        ("broke off" in str((s["img"] or {}).get("why")), "the reason is not in words: %s" % (s["img"],)),
        ((s["orders"] or {}).get("release") is not None, "the order is lost")])
    r.web.rate = None
    before, con, since = r.start_release("p11")
    r.judge("p11 retry", before, con, since, [r.good], "installed")


def p11cut(r):
    """Power cuts while a broken download is tried again in the same start (DEV-458): in the pause before the second try,
    while it goes on (soon and later), and in the third try. The spare slot is half written then. The console and the web
    server prove where the power was gone; a cut at another place does not count and the aim follows."""
    lat = latency(r)[0]
    rate = 20000                                             # slow, so that the rest of the image takes 45 s or more
    size = os.path.getsize(os.path.join(r.a.images, "good.bin"))
    points = [("pause before try 2", [0.4], 1.0), ("try 2, soon", [0.4], 7), ("try 2, later", [0.4], 20),
              ("try 3", [0.3, 0.5], 7)]                      # seconds between the broken line and the power loss
    bias, tally = 0, {}
    for name, drops, d in points * r.a.rounds:
        for _ in range(4):
            before, con, start = r.start_release("p11cut")
            hit, wait = [], d + bias - lat
            r.web.asked = []
            if wait < 0:                                     # the command has to come before the line breaks
                r.web.at = (drops[-1] + wait * rate / size, lambda: hit.append(1))
            r.web.rate, r.web.drops = rate, drops
            broken = b"[upd] try %d of " % len(drops)
            end = time.time() + 300
            while not (hit if wait < 0 else broken in con.buf[start:]) and time.time() < end:
                time.sleep(0.01)
            if time.time() >= end:
                con.close()
                raise Setup("p11cut: the download did not break off (does this brain have DEV-458?)")
            time.sleep(max(0, wait))
            since = r.cut(con)
            asked = list(r.web.asked)
            r.web.rate, r.web.at, r.web.drops = None, None, ()
            was = con.buf[start:since]
            if broken not in was:
                where = "too early"
            elif b"[upd] downloaded and checked" in was:
                where = "too late"
            else:
                where = "going on" if len(asked) > len(drops) and asked[-1] else "pause"
            good = where == ("pause" if "pause" in name else "going on")
            r.judge("p11cut " + name, before, con, since, [r.good], "power gone: %s, asked for %s%s" % (
                where, asked, "" if good else " - not counted"), again)
            if r.dead():
                return
            tally[where] = tally.get(where, 0) + 1
            if good:
                break
            bias += 0.7 if where == "too early" or where == "pause" else -0.7
        else:
            raise Setup("p11cut: no cut at the right place (%s): %s" % (name, tally))
    print("        p11cut: %s" % tally, flush=True)


def p12(r):
    """N updates by a real release, and the way back by writing the old image."""
    row = 0
    for i in range(r.a.cycles):
        n = len(r.bad)
        before, con, since = r.start_release("p12")
        r.judge("p12 cycle %d of %d" % (i + 1, r.a.cycles), before, con, since, [r.good], "", lambda text, s: [
            (s["release"] == "1.9.%d" % r.n, "release number not stored"), ("fell back" not in text, "it fell back once")])
        row = row + 1 if len(r.bad) > n else 0
        if row == 3:
            print("STOP: 3 bad cycles in a row", flush=True)
            break


def p13(r):
    """Automatic updates off: nothing installs at night. On: the clock alone starts it."""
    before = r.to_base()
    number = r.publish()
    r.must(AUTO % ("1.9.0", False, int(time.time()), number), "AUTO True False True", "order not saved")
    con = r.console("p13off")
    since = con.restart()
    con.wait(PRODUCT, 120, since)
    time.sleep(300)
    r.judge("p13 switched off, 5 min", before, con, since, [r.base], "nothing installed", lambda text, s: [
        ("update order is due" not in text and "[upd] get" not in text, "it installed although switched off")])
    r.must(AUTO % ("1.9.0", True, int(time.time()), number), "AUTO True True True", "order not saved")
    con = r.console("p13on")
    since = con.restart()
    at = con.wait(CONFIRMED, 600, since)
    r.judge("p13 switched on", before, con, at or since, [r.good], "installed by the clock")


def nowifi(r):
    """The router is off while the new version tests itself: old version back within 60 s, with the reason."""
    before = r.to_base()
    r.load("good.bin")
    try:
        r.must(BAD_WIFI, "BADWIFI True", "WiFi name not changed")
        r.must("import noknok as nk\nprint('ST', nk.store().set('img', {'st': 'test', 'to': %r}))" % r.good, "ST True", "Store")
        con = r.console("nowifi")
        since = con.restart()
        t = con.wait(TRIAL, 60, since)
        t0 = time.time()
        back = t and con.wait(b"noknok boot", 90, t)
        long = time.time() - t0
        time.sleep(10)
        con.close()
    finally:
        r.must(GOOD_WIFI, "GOODWIFI True", "the WiFi data was NOT put back: run the case restore-wifi")
    con = r.console("nowifi")
    r.judge("nowifi", before, con, con.restart(), [r.base], "trial ended after %.0f s" % long, lambda text, s: [
        (bool(back) and long < 60, "back after %.0f s, limit 60" % long),
        ("WiFi" in str((s["img"] or {}).get("why")), "reason is not the WiFi: %s" % (s["img"],))])


def restore_wifi(r):
    print(r.run(GOOD_WIFI)[0].strip())


CASES = {"dark": dark, "p1": p1, "p2": p2, "p3": p3, "p4": p4, "p4switch": p4switch, "p4first": p4first, "p5": p5, "p7": p7,
         "p9": p9, "p11": p11, "p11cut": p11cut, "p12": p12, "p13": p13, "nowifi": nowifi, "restore-wifi": restore_wifi}


def main(argv=None):
    ap = argparse.ArgumentParser(description="DEV-229 brain self-update: power cuts and failures")
    ap.add_argument("cases")
    ap.add_argument("--images", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--brain", default="esp32s3", choices=("esp32s3", "pico2w"))
    ap.add_argument("--cut", choices=("shelly", "hand"))
    ap.add_argument("--plug")
    ap.add_argument("--plug-id")
    ap.add_argument("--usb-hub")
    ap.add_argument("--rounds", type=int, default=1, help="repeat the cut points of p1, p2, p3, p5, p11cut")
    ap.add_argument("--p2-later", type=float, default=0.0, help="p2: start aiming this many seconds later (S3-Zero rig: 2.2)")
    ap.add_argument("--sweep", type=int, default=20, help="cuts per write in the p4 cases")
    ap.add_argument("--cycles", type=int, default=50, help="updates in p12")
    ap.add_argument("--keep-module", action="append", default=[], help="type=version of a module that cannot be updated")
    ap.add_argument("--setting", help="p9: key=value of a setting the product has, e.g. brightness=55")
    ap.add_argument("--logs", default="brain_update")
    a = ap.parse_args(argv)
    a.url = a.url.rstrip("/")
    todo = a.cases.split(",")
    unknown = [c for c in todo if c not in CASES]
    r = power = first = None
    try:
        if unknown:
            raise Setup("unknown case %s" % ", ".join(unknown))
        if a.cut is None and set(todo) & {"dark", "p1", "p2", "p3", "p4", "p4switch", "p4first", "p5", "p11cut"}:
            raise Setup("these cases need --cut shelly or --cut hand")
        if a.cut == "hand" and set(todo) & {"p4", "p4switch", "p4first", "p11cut"}:
            raise Setup("p11cut and the p4 cases aim at a short moment: they need --cut shelly")
        power = Shelly(a) if a.cut == "shelly" else Hand()
        r = Rig(a, power, Web(a.images, int(a.url.rsplit(":", 1)[1])))
        if todo != ["restore-wifi"]:
            s = r.look()
            print("start: %s, release %s" % (s["me"], s["release"]), flush=True)
            if s["me"][1] not in ("noknok-" + r.base, "noknok-" + r.good):
                raise Setup("the brain runs %s, base.bin is %s" % (s["me"][1], r.base))
            first = s
            r.settings()
        for c in todo:
            CASES[c](r)
        code = 1 if r.bad else 0
        print("RESULT %s %s: %d rounds, %d bad%s" % ("FAIL" if r.bad else "PASS", a.cases, r.rounds, len(r.bad),
                                                     "" if not r.bad else " - " + " | ".join(r.bad)[:600]))
    except (Setup, OSError, TimeoutError, subprocess.CalledProcessError, KeyboardInterrupt) as x:
        code = 1 if r and r.bad else 2
        print("RESULT %s %s: %s (%d rounds, %d bad)" % ("FAIL" if code == 1 else "SETUP", a.cases, x or "stopped by hand",
                                                        r.rounds if r else 0, len(r.bad) if r else 0))
    finally:
        try:
            if power and a.cut:
                power.on()
            if r and getattr(r, "con", None):
                r.con.close()                       # a case that stopped halfway still reads the console
            if first:
                r.to_base()
                r.must(CLEAN % (first["orders"], first["release"], first["auto"]), "CLEAN", "Store")
                r.must(SETTINGS % ([],), "SET OK", "settings.toml")
        except Exception as x:
            print("CLEAN-UP NOT COMPLETE, check the brain: %r" % (x,))
    return code


if __name__ == "__main__":
    sys.exit(main())
