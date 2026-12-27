#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# pico_update_cuts.py - DEV-229: real power cuts while a Pico 2 W with two slots replaces its own brain software.
# For a Pico with two supplies: the PicoHub's charger on a Shelly plug and the USB of a Pi 4 (console).
#
#   sudo env PICO_PORT=/dev/serial/by-id/... python3 pico_update_cuts.py proof|run --images DIR --url http://<Pi>:8099
#        --brain-ip IP --plug IP --plug-id shellyplugmg3-... [--each 5] [--shared-log FILE]
#   DIR = base.bin (the image the brain runs NOW) and good.bin (same code, version 9.0.1), from one run of brain-pico-image
#
# proof    one cut while the product runs; read its result before `run`.
# run      --each cuts per phase:
#   download    during a real update at full speed: nearly all of that time goes into erasing and writing the spare slot
#   write       the spare slot is written without a break (no network in between)
#   switch      while switch() checks the slot, before the restart
#   first start 0 to 2 s after that restart: boot ROM and start of the new image
#   trial       the new image tests itself, not confirmed yet
#   confirm     aimed at confirm() itself. The console goes silent before the brain dies, so the aim follows the result:
#               the new version came back = confirm() was done, cut earlier; the old one = cut later. Ends when both came
#               and --each more cuts were made around that edge.
#               Proven inside = the slot being confirmed has no readable version afterwards: the boot ROM erases and rewrites
#               its first 4 KB. Its next start then takes the old version.
# --only first     T-BRAIN-199 step 9 (DEV-457), only when named: a PAIRED brain, base.bin = a version without the second copy of
#                  the phones (0.124 or older), good.bin = one with it (0.125). Cuts 0 to 20 s after the restart of a real
#                  update; before each round the copy is taken out of wifi.json. Still paired and the WiFi data whole, every time.
#                  The brain gets a customer's normal state first: no bench release number, today's update check done (else that
#                  check stays due and every start takes the long way). Each line names the stage of the start the cut came in; 2 long starts = stop.
# --only confirm   (or other phases) makes just the missing ones.
# --aim 1.76       starts the confirm cuts there instead of searching (26 Dec 2026: the edge was at 1.76 s on that rig).
# --inside 2       at least 2 confirm cuts have to be proven inside the write: goes on, up to twice --each, else no verdict.
# --into b         the new version goes into slot B (or a). Images change slots at every update, so base and good keep
#                  theirs for ever; a third one, DIR/shift.bin (any other version), moves them once: shift, good, base.
#
# A cut: the plug goes off first and must say so (the brain lives on from the USB), then uhubctl switches ALL USB ports
# of the Pi off: that is the moment. 8 s off, plug on, 1 s later USB on. It counts only when the brain does not answer a
# ping while off AND its clock started after the cut. The console says what the brain had done until the cut.
# Judge: a complete, confirmed image runs, only the version that is right for the phase; the product runs; WiFi, pairing,
# roles, settings, product unchanged (salted hash, values are never printed); a test file written before is still there.
# Stops at the first bad cut: both supplies on, nothing else is changed, the evidence stays on the brain.
import argparse
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..")]
import bench_brain_update as b          # noqa: E402

OFF_S = 8
PHASES = ("download", "retry", "write", "switch", "start", "trial", "confirm")
# The order of a release (bench_brain_update) leaves release 1.9.0, which nobody published: the daily check never succeeds.
NORMAL = """
import noknok as nk, microcontroller, time
st = nk.store()
for k in ('release', 'ota_due'): st.delete(k)
st.set('qa_mark', 1)          # gone after the cut = the cut emptied the Store
microcontroller.nvm[1:5] = int(%d).to_bytes(4, 'little')
print('NORMAL', st.get('release'), st.get('ota_due'), int.from_bytes(bytes(microcontroller.nvm[1:5]), 'little'))
"""
STAGES = ((b"[upd] trial", "self-test"), (b"[upd] confirmed", "confirmed"), (b"works and stays", "second run"),
          (b"release update installed", "last restart"), (b"fast path", "fast start"), (b"into a TLS run", "LONG START"), (b.PRODUCT, "product"))
# wifi.json: a salted hash of name + password, and its copy of the phones: none, same as in the Store, or OTHER. No value is printed.
WIFI_FILE = """
import noknok as nk, noknok_secret as sec, hashlib, json
F = '/data/wifi.json'
w = nk.read_json(F) or {}
p = w.pop('phones', None)
st = nk.store()
s = dict(st.get('wifi') or {})
q = s.pop('phones', None)
if %r:
    if p is not None: print('TAKEN OUT', nk.write_json_atomic(F, w)); p = None
    if q is not None: print('TAKEN OUT', st.set('wifi', s)); q = None
c = sec.opened(dict(w)) if w.get('ssid') else None
h = hashlib.new('sha256')
h.update(%r + json.dumps([c.get('ssid'), c.get('password')]).encode() if c else b'')
try: same = p and json.loads(sec.unseal(p)) == nk.store().get('pair')
except Exception: same = False
# The old software knows no phones field: back after a cut it copies the whole file into the Store, phones included (seen 27 Dec 2026).
# Harmless, but nothing else may differ between the two, and the phones only as the same bytes.
print('WIFI', h.digest().hex()[:12] if c else 'LOST', 'none' if p is None else 'same' if same else 'OTHER',
      'ok' if sorted(s.items(), key=str) == sorted(w.items(), key=str) and q in (None, p) else 'DIFFERS',
      'kept' if st.get('qa_mark') else 'EMPTIED', 'END')
"""
SWITCH, INSTALLED, CHECKED = b"[upd] switch", b"restarting to test it", b"[upd] downloaded and checked"
SLOT_FILE = "/data/qa_slot.txt"
PUT = "import noknok as nk\nprint('PUT', nk.write_atomic(%r, %r))\n"
# the first 16 blocks of the image go into the RAM, then they are written again and again
WRITE = """
import gc, wifi, socketpool, adafruit_requests, dualbank, noknok_main as m
if not wifi.radio.ipv4_address:
    c = m.load_wifi_credentials()
    for _ in range(4):
        if m.connect_wifi(c['ssid'], c['password']): break
r = adafruit_requests.Session(socketpool.SocketPool(wifi.radio)).get(%r, timeout=20)
k, buf = [], bytearray()
for x in r.iter_content(4096):
    buf.extend(x)
    while len(buf) >= 4096 and len(k) < 16: k.append(bytes(buf[:4096])); buf = buf[4096:]
    if len(k) == 16: break
r.close()
gc.collect()
print('<W>')
while True:
    for i, x in enumerate(k): dualbank.flash(x, offset=i * 4096)
"""
CONFIRM = "import time, dualbank\nprint('<A>')\ntime.sleep(%f)\nprint('<B>')\ntime.sleep(0.01)\nt = time.monotonic_ns()\ndualbank.confirm()\nprint('<E>', (time.monotonic_ns() - t) // 1000000, 'ms')\nwhile True: time.sleep(1)\n"


def say(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)


class Bad(Exception):
    """The brain did something wrong: the test ends."""


class Power:
    def __init__(self, a):
        self.a, self.armed = a, False
        if self.plug("/shelly").get("id") != a.plug_id:
            raise b.Setup("another plug answers at %s" % a.plug)

    def plug(self, path):
        return json.load(urllib.request.urlopen("http://%s%s" % (self.a.plug, path), timeout=4))

    def usb(self, on):
        subprocess.run(["/usr/sbin/uhubctl", "-l", "2", "-a", "on" if on else "off"], check=True, capture_output=True)
        if self.a.shared_log:
            try:
                rows = open(self.a.shared_log).read().splitlines()
            except OSError:
                rows = []
            n = sum(" USB OFF " in x for x in rows)
            if not on or (rows and " USB OFF " in rows[-1]):
                with open(self.a.shared_log, "a") as f:
                    f.write("%.3f %s USB %s cut=%d\n" % (time.time(), time.strftime("%Y-%m-%d %H:%M:%S"), "ON" if on else "OFF", n + (not on)))

    def arm(self):
        """The charger goes off, the USB still feeds the brain. By itself it comes back after 15 minutes."""
        for _ in range(3):
            try:
                self.plug("/rpc/Switch.Set?id=0&on=false&toggle_after=900")
                if not self.plug("/rpc/Switch.GetStatus?id=0")["output"]:
                    self.armed = True
                    return
            except OSError:
                time.sleep(1)
        raise b.Setup("the plug did not go off")

    def pings(self):
        return subprocess.run(["ping", "-c", "3", "-i", "0.5", "-W", "1", self.a.brain_ip], stdout=subprocess.DEVNULL).returncode == 0

    def cut(self, con):
        """(moment, answered while off, console position). The brain is on again afterwards."""
        if not self.armed:
            self.arm()
        self.usb(False)
        t = time.time()
        time.sleep(0.3)
        at = con.mark()
        con.note("CUT")
        time.sleep(1.7)                     # what is left in the capacitors
        alive = self.pings()
        time.sleep(max(0, t + OFF_S - time.time()))
        self.on()
        return t, alive, at

    def on(self):
        """The charger first. The USB comes back in any case."""
        try:
            end = time.time() + 1200
            while True:
                try:
                    self.plug("/rpc/Switch.Set?id=0&on=true")
                    break
                except OSError:
                    if time.time() > end:
                        raise
                    time.sleep(2)
            time.sleep(1)
        finally:
            self.armed = False
            self.usb(True)


class Test:
    def __init__(self, a, power, rig):
        self.a, self.p, self.r, self.count, self.con = a, power, rig, 0, None
        self.near_end = self.normal = False
        self.long = self.wiped = 0
        self.lost = []                      # cuts after which the WiFi, not the cut, ended the new try

    def hello(self):
        req = urllib.request.Request("http://%s/rpc" % self.a.brain_ip, b'{"id":1,"op":"hello"}', {"Content-Type": "application/json"})
        h = json.load(urllib.request.urlopen(req, timeout=4))
        h["_start"] = time.time() - h["uptime"]
        return h

    def network(self, limit=1200):
        end = time.time() + limit
        while time.time() < end:
            try:
                self.p.plug("/shelly")
                return True
            except OSError:
                time.sleep(10)
        return False

    # -- up to the cut -----------------------------------------------------------------------------------------------
    def update(self, name):
        """The old version runs, a release is ordered, the brain starts it."""
        self.before = self.r.to_base()
        self.r.order(self.r.publish())
        if self.normal:
            self.r.must(NORMAL % time.time(), "NORMAL None None 1", "normal state")
        self.con = self.r.console(name)
        return self.con.restart()

    def quiet_base(self):
        """The old version runs and no order of an earlier round is left."""
        self.before = self.r.to_base()
        self.r.must("import noknok as nk\nfor k in ('orders', 'img'): nk.store().delete(k)\nprint('NO ORDER')", "NO ORDER", "Store")

    def need(self, marker, limit, since):
        at = self.con.wait(marker, limit, since)
        if at is None:
            raise b.Setup("%r never came" % (marker,))
        return at

    def sent(self, part):
        """A flag that is set when `part` of the image went out."""
        hit = []
        self.r.web.at = (part, lambda: hit.append(1))
        return hit

    def until(self, hit, limit=300):
        end = time.time() + limit
        while not hit:
            if time.time() > end:
                raise b.Setup("the download did not get that far")
            time.sleep(0.01)

    def seen(self, marker, since, at):
        return marker in self.con.buf[since:at]

    def download(self, i, n):
        part = 0.12 + 0.86 * (i + random.random()) / n
        since = self.update("download")
        self.need(b"[upd] get", 300, since)
        hit = self.sent(part)
        self.p.arm()
        self.until(hit)
        c = self.p.cut(self.con)
        late, self.near_end = self.seen(CHECKED, since, c[2]), part > 0.88
        return c, "at %.0f %%%s" % (part * 100, ", download was complete" if late else ""), self.both if late else [self.r.good]

    def retry(self, i, n):
        """DEV-458: the line breaks once, the cut comes in the pause or while the download goes on."""
        since = self.update("retry")
        self.r.web.drops = [random.uniform(0.2, 0.5)]
        self.need(b"[upd] get", 300, since)
        self.p.arm()
        self.need(b"[upd] try 1 of", 60, since)
        d = 9.0 * i / max(1, n - 1)
        time.sleep(d)
        c = self.p.cut(self.con)
        return c, "%.1f s after the broken line" % d, [self.r.good]

    def write(self, i, n):
        self.quiet_base()
        self.con = self.r.console("write")
        b.stop_program(self.con)
        since = self.con.mark()
        self.con.ser.write((WRITE % (self.a.url + "/good.bin")).encode() + b"\x04")
        self.need(b"<W>", 120, since)
        self.p.arm()
        time.sleep(random.uniform(0.2, 2))
        c = self.p.cut(self.con)
        if self.seen(b"Traceback", since, c[2]):
            raise b.Setup("the write loop stopped before the cut")
        return c, "in the write loop", [self.r.base]

    def switch(self, i, n):
        since = self.update("switch")
        hit = self.sent(0.8)
        self.until(hit)
        self.p.arm()
        self.need(SWITCH, 60, since)
        time.sleep(0.8 * i / n)
        c = self.p.cut(self.con)
        return c, "after switch()" if self.seen(INSTALLED, since, c[2]) else "inside switch()", self.both

    def wifi_file(self, take_out=False):
        out = self.r.must(WIFI_FILE % (take_out, self.r.salt), " END", "wifi.json")
        return re.search(r"WIFI (\w+) (\w+) (\w+) (\w+) END", out).groups()

    def first(self, i, n):
        self.r.to_base()
        self.file = self.wifi_file(True)
        if "pair" not in self.r.look()["keep"] or self.file[0] == "LOST" or self.wifi_file()[1:3] != ("none", "ok"):
            raise b.Setup("not paired, no WiFi data, or the copy of the phones is still there: this round would test nothing")
        self.normal = True
        try:
            c, note, _ = self.start(i, n, 19.5)
        finally:
            self.normal = False
        text = self.con.buf[self.went:c[2]]
        if b"self-test failed" in text:
            raise b.Setup("the new version failed its self-test before the cut: this is not its first start any more")
        last = sorted((text.rfind(m), name) for m, name in STAGES if m in text)
        long = " (long start)" if b"into a TLS run" in text and last[-1][1] != "LONG START" else ""
        return c, "%s, %s%s" % (note, last[-1][1] if last else "before the self-test", long), \
            self.both if not last or last[-1][1] == "self-test" else [self.r.good]     # confirmed = it has to stay

    def start(self, i, n, span=2.0):
        since = self.update("start")
        hit = self.sent(0.8)
        self.until(hit)
        if span <= 2:                       # else the modules are dark in the self-test and the new version rightly goes back
            self.p.arm()                    # (27 Dec 2026): then cut() switches the charger off just before the USB
        self.need(INSTALLED, 60, since)
        self.con.gone = False
        self.went = self.con.mark()
        end = time.time() + 10
        while not self.con.gone:
            if time.time() > end:
                raise b.Setup("the brain did not restart")
            time.sleep(0.01)
        d, t = span * i / max(1, n - 1), time.time()
        time.sleep(d)
        c = self.p.cut(self.con)
        return c, "%.1f s after the restart" % (c[0] - t), [self.r.base]

    def trial(self, i, n):
        since = self.update("trial")
        at = self.need(b.TRIAL, 420, since)
        d = 4.5 * i / max(1, n - 1)
        time.sleep(d)
        c = self.p.cut(self.con)
        done = self.seen(b.CONFIRMED, at, c[2])
        return c, "+%.1f s, %s" % (d, "confirmed already" if done else "not confirmed"), [self.r.good] if done else [self.r.base]

    def latency(self):
        """Seconds from the USB command to the brain's last sign of life."""
        seen = []
        for _ in range(3):
            self.quiet_base()
            self.con = con = self.r.console("latency")
            b.stop_program(con)
            self.p.arm()
            at = con.mark()
            con.ser.write(b.TICKS.encode() + b"\x04")
            at = self.need(b"<A>", 10, at)
            time.sleep(1)
            t = [float(x) for x in re.findall(rb"\n(\d+\.\d{3})", con.buf[at:])][-1]
            c = self.p.cut(con)
            seen.append(float(re.findall(rb"\n(\d+\.\d{3})\r", con.buf[at:c[2]])[-1]) - t)
            self.judge("latency", c, "%.2f s" % seen[-1], [self.r.base])
        seen.sort()
        return seen[1], max(0.05, seen[2] - seen[0])

    def confirming(self, wait):
        """The new version runs, not confirmed, and calls confirm() `wait` seconds after <A>. (console, position of <A>)"""
        self.quiet_base()
        if self.before["other"][0] != self.into:
            raise b.Setup("WRONG SLOT: the old version runs in %s, so %s would not be confirmed" % (self.before["me"][0], self.into))
        self.r.load("good.bin")
        self.con = con = self.r.console("confirm")
        self.need(b.TRIAL, 60, con.restart())
        b.stop_program(con)                 # it runs, not confirmed; 45 s from its start on
        if wait:
            self.p.arm()
        at = con.mark()
        con.ser.write((CONFIRM % max(0.02, wait)).encode() + b"\x04")
        return con, self.need(b"<A>", 10, at)

    def confirm_time(self):
        """How long confirm() takes, without a cut (ms)."""
        con, at = self.confirming(0)
        self.need(b" ms", 10, self.need(b"<E>", 10, at))
        ms = int(re.search(rb"<E> (\d+) ms", con.buf[at:]).group(1))
        con.close()
        return ms

    def confirm(self, wait):
        con, at = self.confirming(wait)
        c = self.p.cut(con)
        begun, done = self.seen(b"<B>", at, c[2]), self.seen(b"<E>", at, c[2])
        self.judge("confirm", c, "%s, %.3f s, console: %s" % (self.into, wait, "done" if done else "begun" if begun else "not yet"),
                   [self.r.good] if done else self.both)
        new = self.came == "noknok-" + self.r.good
        # the old version is back and the slot that ran a moment ago is not readable: the power went inside the write
        if not new and self.torn:
            say("   proven inside the confirm write: %s has no readable version" % self.into)
        return new, not new and self.torn

    def move(self):
        """base has to run in the slot that good shall NOT use."""
        s = self.r.look()
        if self.a.into and s["me"][0] == "slot_" + self.a.into:
            say("moving: shift.bin, good.bin, base.bin")
            for image in ("shift.bin", "good.bin", "base.bin"):
                s = self.r.install(image)
            if s["me"][0] == "slot_" + self.a.into or s["me"][1] != "noknok-" + self.r.base or s["me"][2] != "confirmed":
                raise b.Setup("the images did not change slots: %s" % (s["me"],))
            say("moved: %s, other %s" % (s["me"], s["other"]))
        self.into = s["other"][0]

    # -- after the cut -----------------------------------------------------------------------------------------------
    @property
    def both(self):
        return [self.r.base, self.r.good]

    def settle(self, c, want):
        """Wait until the right image is confirmed and the brain has been up for 45 s. (hello, seconds since power on)"""
        t0, end, longer, first, h = time.time(), time.time() + 900, False, None, None
        while True:
            try:
                h = self.hello()
                if first is None:
                    first = h
                    if c[1] or h["_start"] < c[0] + OFF_S - 2:
                        raise b.Setup("NO REAL CUT: ping while off %s, clock began %.0f s after the cut" % (
                            "answered" if c[1] else "none", h["_start"] - c[0]))
                m = h.get("image") or {}
                if m.get("confirmed") and m.get("version") in ["noknok-" + v for v in want] and h["uptime"] > 45:
                    return h, time.time() - t0
                # The WiFi failed in the new try: the brain keeps its complete old version and tries again after an hour
                # (noknok_orders.RETRY_S). Safe, so the cut counts; the note says that the update did not get through.
                last = m.get("last") or {}
                if m.get("confirmed") and m.get("version") == "noknok-" + self.r.base and h["uptime"] > 45 \
                        and last.get("result") == "failed" and str(last.get("why")).startswith("download: "):
                    self.lost.append(last["why"])
                    return h, time.time() - t0
                # The USB console dies a little before the brain does (capacitors). A cut close to the end can so hit the
                # switch without a console line. Then the old version comes back, and no start of the new one may be seen.
                if self.near_end and m.get("confirmed") and m.get("version") == "noknok-" + self.r.base and h["uptime"] > 45 \
                        and last.get("result") == "fell back" and b"[upd] trial" not in self.con.buf[c[2]:]:
                    self.fell = True
                    return h, time.time() - t0
            except (OSError, ValueError, KeyError):
                pass
            if time.time() > end:
                if self.offline(c[2]) and time.time() < t0 + 3 * 3600:
                    end = time.time() + 120                 # its product runs, only the router refuses it
                    continue
                if longer or not self.network():
                    return None, h
                longer, end = True, time.time() + 300       # the Pi's own WiFi was away perhaps
            time.sleep(3)

    def offline(self, since):
        """Does the brain itself say that it cannot join the WiFi (rejoin lines, none of them a success)?"""
        text = self.con.buf[since:]
        return text.rfind(b"[wifi] rejoin attempt") > max(text.rfind(b"[wifi] joined"), text.rfind(b"[wifi] rejoined"), text.rfind(b"[wifi] Connected"))

    def product_runs(self):
        """Stop the program: does the message come from product.py?"""
        at = self.con.mark()
        for _ in range(2):
            try:
                self.con.ser.write(b"\x03")
            except Exception:
                pass
            if self.con.wait(b"/product.py", 4, at):
                return True
        return False

    def judge(self, name, c, note, want):
        self.near_end = self.near_end and name == "download"
        lost, self.fell = len(self.lost), False
        h, took = self.settle(c, want)
        if len(self.lost) > lost:
            want, note = want + [self.r.base], note + ", new try lost its WiFi"
        if self.fell:
            want, note = want + [self.r.base], note + ", hit the switch"
        if h is None:
            m = (took or {}).get("image")
            raise Bad("%s (%s): 15 minutes after the cut no confirmed %s, last answer: %s" % (name, note, "/".join(want), m))
        why = [] if h["state"] == "provisioned" else ["state %s" % h["state"]]
        if not self.product_runs():
            why.append("the product does not run")
        self.con.close()
        s, old = self.r.look(), self.before
        self.came, self.torn = s["me"][1], s["other"][1] is None
        if s["me"][1] not in ["noknok-" + v for v in want] or s["me"][2] != "confirmed":
            why.append("%s runs, allowed %s" % (s["me"], want))
        # A cut inside any save empties the whole Store of a Pico (known, DEV-445). DEV-457 is about that: the phones and the WiFi
        # data have to come back. Settings are then lost, and the product is fetched again.
        # The console misses the first second after a cut, so its "[PAIR] ... restored" line is no measure (Bob, 27 Dec 2026).
        data, phones, store, mark = self.wifi_file() if name == "first" else (None,) * 4
        wiped = mark == "EMPTIED"
        if wiped:
            self.wiped += 1
            note += ", STORE EMPTIED"
        for k in sorted(set(old["keep"]) | set(s["keep"])):
            if old["keep"].get(k) != s["keep"].get(k) and (name, k) != ("first", "wifi") and not (wiped and k != "pair"):   # compared field by field below
                why.append("Store entry '%s' changed" % k)
        if old["drive"] != s["drive"] and not wiped:
            why.append("the product files changed")
        if not s["ro"]:
            why.append("the drive is writable for the program")
        if "SLOT %s" % self.word not in self.r.run("print('SLOT', open(%r).read())" % SLOT_FILE)[0]:
            why.append("the test file is gone or changed")
        if name == "first":
            if store != "ok":
                why.append("the Store copy of the WiFi data differs from the file")
            note += ", copy: " + phones
            if data != self.file[0]:
                why.append("the WiFi data in wifi.json is lost or changed")
            if phones == "OTHER" or (phones == "none" and s["me"][1] == "noknok-" + self.r.good):
                why.append("the copy of the phones in wifi.json is wrong or missing")
            if not (h.get("auth") or {}).get("paired"):
                why.append("hello says not paired")
        self.count += 1
        say("%2d %-11s %-34s %-4s %s in %s, other %s, settled after %.0f s%s" % (self.count, name, note, "FAIL" if why else "ok",
            s["me"][1], s["me"][0], s["other"], took, " | " + "; ".join(why) if why else ""))
        if why:
            self.count -= 1                 # the result line says how many were good
            raise Bad("%s (%s): %s" % (name, note, "; ".join(why)))

    # -- the runs ----------------------------------------------------------------------------------------------------
    def again(self, do, tries=4):
        """A round that did not get to its cut is made again. A cut that was not real ends the test."""
        n, end = 0, time.time() + 3 * 3600
        while True:
            n += 1
            try:
                return do()
            except (b.Setup, OSError, TimeoutError) as x:
                if "NO REAL CUT" in str(x) or "WRONG SLOT" in str(x) or n >= tries:
                    raise
                if "never came" in str(x) and self.con and self.offline(0) and time.time() < end:
                    n -= 1                          # the router refuses the brain: wait for it
                    x = "%s (no WiFi)" % x
                say("   not counted, again: %s" % (x,))
                if self.con:
                    self.con.close()
                self.r.web.at, self.r.web.drops = None, ()
                self.p.on()
                if not self.network():
                    raise b.Setup("no network for 20 minutes")
                time.sleep(45)

    def proof(self):
        self.before = self.r.look()
        self.con = self.r.console("proof")
        at = self.con.restart()
        self.need(b.PRODUCT, 120, at)
        time.sleep(5)
        c = self.p.cut(self.con)
        self.judge("proof", c, "product runs", [self.before["me"][1][7:]])

    def run(self):
        n = self.a.each
        for name in ("first",) + PHASES[:-1]:
            if name not in self.a.only:
                continue
            if name == "retry" and not hasattr(b.Web, "drops"):
                continue                    # a tools/bench without DEV-458
            for i in range(self.a.skip, n):
                def do():
                    c, note, want = getattr(self, name)(i, n)
                    self.judge(name, c, note, want)
                    self.long += "long start" in note.lower()
                self.again(do)
                if self.long > 1:
                    raise b.Setup("2 long starts: the normal state does not hold, find out why first (the cuts were good)")
        if "first" in self.a.only:
            say("cuts that emptied the Store: %d, phones back every time" % self.wiped)
        if "confirm" not in self.a.only:
            return
        wait, _ = self.again(self.latency)
        say("confirm() takes %d ms" % self.again(self.confirm_time))
        step, got, inside, near = 0.1, [], 0, 0
        if self.a.aim:
            wait, step = self.a.aim, 0.05
        while near < n or (inside < self.a.inside and near < 2 * n):
            if len(got) >= 4 * n:
                raise b.Setup("the edge of confirm() was not found (%s), no verdict on that phase; the others are good" % got)
            new, proven = self.again(lambda: self.confirm(wait))
            near += len(set(got)) == 2                  # both results known before this cut: it is one around the edge
            got.append("new" if new else "old")
            inside += proven
            if len(set(got)) == 2:
                step = max(0.01, step / 2)
            wait = max(0.02, wait + (step if new else -step))
        say("confirm of %s: %s, last aim %.3f s, step %.3f s, %d proven inside; new tries that lost their WiFi: %d %s" % (
            self.into, " ".join(got), wait, step, inside, len(self.lost), sorted(set(self.lost))))
        if inside < self.a.inside:
            raise b.Setup("only %d of the %d cuts wanted inside the write, no verdict on that; all cuts were good" % (inside, self.a.inside))

    word = "written-before-the-first-cut"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("proof", "run"))
    for k in ("--images", "--url", "--brain-ip", "--plug", "--plug-id"):
        ap.add_argument(k, required=True)
    ap.add_argument("--each", type=int, default=5)
    ap.add_argument("--only", nargs="+", choices=PHASES + ("first",), default=PHASES)
    ap.add_argument("--aim", type=float)
    ap.add_argument("--skip", type=int, default=0)          # the first N cuts of a phase were made before
    ap.add_argument("--inside", type=int, default=0)
    ap.add_argument("--into", choices=("a", "b"))
    ap.add_argument("--shared-log")
    ap.add_argument("--logs", default="update_cuts")
    a = ap.parse_args(argv)
    a.url, a.brain, a.keep_module = a.url.rstrip("/"), "pico2w", []
    power = t = first = None
    code = 2
    try:
        power = Power(a)
        r = b.Rig(a, None, b.Web(a.images, int(a.url.rsplit(":", 1)[1])))
        t = Test(a, power, r)
        s = r.look()
        say("start: %s, other %s" % (s["me"], s["other"]))
        if s["me"][1] != "noknok-" + r.base or s["me"][2] != "confirmed":
            raise b.Setup("the brain runs %s, base.bin is %s" % (s["me"], r.base))
        if a.into and s["me"][0] == "slot_" + a.into:
            v = b.image_version(os.path.join(a.images, "shift.bin"))
            if v in (r.base, r.good):
                raise b.Setup("shift.bin needs a version of its own, not %s" % v)
        r.must(PUT % (SLOT_FILE, t.word), "PUT", "test file")
        first = s
        r.settings()
        t.move()
        getattr(t, a.what)()
        code = 0
        say("RESULT PASS %s: %d real cuts, 0 bad" % (a.what, t.count))
    except Bad as x:
        code = 1
        say("RESULT FAIL %s after %d good cuts: %s | test stopped, power on, nothing cleaned up" % (a.what, t.count, x))
    except (b.Setup, OSError, TimeoutError, subprocess.CalledProcessError, KeyboardInterrupt) as x:
        say("RESULT SETUP %s after %d good cuts: %s" % (a.what, t.count if t else 0, x or "stopped by hand"))
    finally:
        if power:
            power.on()
        if t and t.con:
            t.con.close()
        if first and code != 1:
            try:
                time.sleep(20)
                r.to_base()
                if str(first["release"]).startswith("1.9."):        # left there by an earlier bench run
                    first["release"] = None
                r.must(b.CLEAN % (first["orders"], first["release"], first["auto"]), "CLEAN", "Store")
                r.must(b.SETTINGS % ([],), "SET OK", "settings.toml")
                r.must("import noknok as nk\nnk.remove(%r)\nnk.store().delete('qa_mark')\nprint('GONE')" % SLOT_FILE, "GONE", "test file")
                con = r.console("end")
                say("clean again, product %s" % ("runs" if con.wait(b.PRODUCT, 120, con.restart()) else "DOES NOT START"))
                con.close()
            except Exception as x:
                say("CLEAN-UP NOT COMPLETE, check the brain: %r" % (x,))
    return code


if __name__ == "__main__":
    sys.exit(main())
