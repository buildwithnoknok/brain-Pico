#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# pico_lost_settings.py - T-BRAIN-199 steps 1 to 7 and 10 in one run without a person (DEV-210, DEV-217, DEV-457).
# NOT RUN ON A BOARD YET (27 Dec 2026): only tools/test_pico_lost_settings.py, against the real brain code on a PC.
#
#   sudo env PICO_PORT=/dev/serial/by-id/... PICO_SERIAL=... python3 -u pico_lost_settings.py --brain-ip IP --plug IP
#        --plug-id shellyplugmg3-... [--bench-phone] [--bench-file ~/BENCH_IN_USE --who NAME] [--shared-log FILE] [--then CMD]
#
# For a Pico 2 W with two supplies: a charger on a Shelly plug and the USB of a Pi 4 (console). CUTS ALL USB PORTS OF THE PI.
# After another night test: `test1 && ... pico_lost_settings.py ...`, so it starts only when that one passed.
#
# What it does
#   before    the whole flash goes into a file (BOOTSEL by software, picotool), then a product with settings is installed
#             (--manifest, default Button Light). It stays on the image that runs: nothing is updated in this test.
#   3 rounds  1 change two settings: "stored"   2 cut the power while the brain saves, until a cut empties the Store: "lost",
#             never the old epoch, default values, the product runs   3 restart: still lost   4 change A, wait, restart: still
#             lost, A as chosen (round 2: by the app, else on the brain)   5 the app puts old values back: A stays, B comes back,
#             "stored", also after a restart   6 (first round) the whole hello reply arrives, 20 of 20
#   1 more    7 lost again: change every setting, wait 60 s, restart: values there, still lost. Event lines left are counted.
#   after every loss   10 still paired, unsigned settings.get refused, the signed one works, "[PAIR] ... restored" in the events
#   after every cut    a real cut, WiFi data and pairing there, the same confirmed image, the product runs. Else it stops at once.
#   after     the flash file goes back, the brain is compared with its state at the start, the file is deleted. Then END.
#
# Signed requests need a key. Nobody's phone key is read. Either this machine is paired already (tools/rpc_call.py pair), or
# --bench-phone adds a temporary phone "bench-night" beside the paired ones; its key stays in this program's memory and the
# flash file takes it off the brain again. Without both, steps 5 and 10 say NOT TESTED and the result is PARTIAL.
# THE FLASH FILE HOLDS THE WIFI PASSWORD: it lies in LOGS/private (only root) and is deleted when the board is back.
#
# One line per step at the end. Exit 0 PASS (all steps, all rounds), 1 FAIL, 2 SETUP (no verdict, or the board is not back), 3 PARTIAL.
import argparse
import contextlib
import http.client
import json
import os
import random
import re
import signal
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..")]
import bench_brain_update as b          # noqa: E402
import pico_update_cuts as u            # noqa: E402
import rpc_call                         # noqa: E402

MANIFEST = "https://raw.githubusercontent.com/buildwithnoknok/poc/main/manifests/button-light.json"
PHONE = "bench-night"
PAIR_LINE = "[PAIR] the saved phones were lost - restored from wifi.json"
STEPS = (("1", "a change is stored"), ("2", "a cut in a save: lost, new epoch, defaults"), ("3", "still lost after a restart"),
         ("4", "a new choice stays, still lost"), ("5", "restore: the choice stays, the rest comes back"), ("6", "hello complete, 20 of 20"),
         ("7", "every setting changed while lost"), ("10", "pairing survives the loss"))
say = u.say

# -- what runs on the brain (raw REPL) -------------------------------------------------------------------------------
INSTALL = """
import noknok as nk, noknok_main as m
c = m.load_wifi_credentials()
ok = m.save_wifi_credentials(c['ssid'], c['password'], %r, %r, %r, %r)
print('INSTALL', ok and nk.install_defaults(nk.product_tag(), %r))
"""
# the brain's own pairing code, told that it is in setup mode
ADD_PHONE = """
import noknok as nk, noknok_pair as p
class D:
    def register(self, *a): pass
p.install(D(), nk.store(), lambda: True, logfn=lambda *a: None)
print('PHONE', p._h_pair({'phone': %r, 'name': 'night test'}, None)['key'], 'END')
"""
CHANGE = """
import noknok as nk
s = nk.settings()
if %r: s.reset()
for k, v in %r.items(): s.set(k, v)
print('CHANGED', s.flush(force=True))
"""
# no event text is printed, only how many lines there are
RECORD = """
import noknok as nk, json
st = nk.store()
r, ev = st.get('settings') or {}, st.get('events') or []
print('RECORD', json.dumps({'values': r.get('values'), 'o': r.get('o'), 'epoch': r.get('epoch'), 'gen': r.get('gen'), 't': r.get('t') or [],
      'bytes': len(json.dumps(r)), 'events': len(ev), 'pair_line': any(%r in str(x) for x in ev)}))
"""
# Every save writes the whole Store: the 4 KB are erased, then written. The settings themselves are not changed here.
SAVES = """
import noknok as nk
st = nk.store()
print('<S>')
n = 0
while True:
    n += 1
    if not st.set('qa_cut', n): raise OSError('save refused')
"""


def options(e):
    """Values of one manifest setting that differ from its default."""
    d, t = e.get("default"), e["type"]
    if t == "toggle":
        return [not d]
    if t == "slider":
        lo, hi, step = e.get("min", 0), e.get("max", 100), e.get("step") or 1
        return [v for v in (lo + i * step for i in range(int((hi - lo) / step) + 1)) if v != d]
    if t == "select":
        return [v for v in (o["value"] if isinstance(o, dict) else o for o in e["options"]) if v != d]
    if t == "color":
        return ["#%06X" % (0x203040 + i * 0x0B0D11) for i in range(8)]
    if t == "time":
        return ["0%d:17" % i for i in range(1, 9)]
    return ["test %d" % i for i in range(8)]


class Rig(b.Rig):
    def __init__(self, a):                          # no images, no web server
        self.a, self.salt = a, os.urandom(8)
        os.makedirs(a.logs, exist_ok=True)


class Board:
    """The whole flash in a file, and back."""
    def __init__(self, a, rig):
        self.r, self.dir = rig, os.path.abspath(os.path.join(a.logs, "private"))
        self.file = os.path.join(self.dir, "before_%s.bin" % time.strftime("%d%b_%H%M%S"))
        self.saved = False

    def in_boot(self):
        out = subprocess.run(["lsusb", "-d", "2e8a:000f"], stdout=subprocess.PIPE).stdout
        return len(out.splitlines())

    def bootsel(self):
        if not self.in_boot():
            try:
                self.r.run("import microcontroller as m\nm.on_next_reset(m.RunMode.UF2)\nm.reset()", 5)
            except Exception:
                pass                                # the port goes away with the restart
            for _ in range(20):
                if self.in_boot():
                    break
                time.sleep(1)
        if self.in_boot() != 1:
            raise b.Setup("not exactly one Pico in BOOTSEL")
        time.sleep(2)

    def tool(self, *args):
        p = subprocess.run([sys.executable, os.path.join(HERE, "pico_flash_backup.py"), *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if p.returncode or b"RESULT PASS" not in p.stdout:
            raise b.Setup("flash %s: %s" % (args[0], p.stdout.decode("utf-8", "replace")[-200:]))

    def save(self):
        if self.in_boot():
            raise b.Setup("another Pico on this Pi is in BOOTSEL")
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.bootsel()
        try:
            self.tool("save", self.file)
            self.saved = True
        finally:
            self.leave()

    def leave(self):
        subprocess.run(["picotool", "reboot"], stdout=subprocess.DEVNULL)

    def restore(self):
        self.bootsel()
        self.tool("restore", self.file)

    def forget(self):
        for f in (self.file, self.file + ".sha256"):
            if os.path.exists(f):
                os.remove(f)


class Night(u.Test):
    def __init__(self, a, power, rig, manifest):
        super().__init__(a, power, rig)
        self.m = manifest
        self.schema = [e for e in manifest["config_schema"] if e["type"] != "info"]
        self.defaults = {e["id"]: e["default"] for e in self.schema}
        self.many = [e for e in self.schema if len(options(e)) > 1]
        if len(self.many) < 2:
            raise b.Setup("the product needs two settings with three or more values")
        self.good, self.bad, self.why_not = {s: set() for s, _ in STEPS}, {s: [] for s, _ in STEPS}, {}
        self.stopped, self.paired, self.can_sign, self.key, self.label = False, False, False, None, "-"
        self.cuts, self.losses, self.epochs, self.end = 0, 0, [], time.time() + a.hours * 3600

    # -- small tools -------------------------------------------------------------------------------------------------
    def shut(self):
        """Only one program may read the console."""
        if self.con:
            self.con.close()
            self.con = None

    def must(self, code, word, what, timeout=60):
        self.shut()
        self.stopped = True
        return self.r.must(code, word, what, timeout)

    def record(self):
        return json.loads(re.search(r"RECORD (\{.*\})", self.must(RECORD % PAIR_LINE, "RECORD {", "settings record")).group(1))

    def look(self):
        self.shut()
        self.stopped = True
        return self.r.look()

    def wifi(self):
        self.shut()
        self.stopped = True
        return self.wifi_file()

    def up(self, since, cut=None, settings=True, limit=900):
        """hello of the start after `since`, once the product is there and has its settings."""
        end, first, h, longer = time.time() + limit, True, None, False
        while True:
            try:
                h = self.hello()
                if cut and first and (cut[1] or h["_start"] < cut[0] + u.OFF_S - 2):
                    raise b.Setup("NO REAL CUT: ping while off %s, clock began %.0f s after the cut" % (
                        "answered" if cut[1] else "none", h["_start"] - cut[0]))
                if h["_start"] > since - 3:
                    first = False
                    s = h["settings"]
                    if s["origin"] != "none":
                        self.epochs.append(s["epoch"])
                    if h["state"] == "provisioned" and (s["origin"] != "none" or not settings):
                        self.stopped = False
                        return h
            except (OSError, ValueError, KeyError, http.client.HTTPException):
                pass
            if time.time() > end:
                if not longer and self.con and self.offline(0) or not self.network():
                    raise b.Setup("the WiFi is away")
                if longer:
                    raise u.Bad("%d minutes after the start: no product with settings, last answer: %s" % (
                        limit // 60 + 5, {k: h.get(k) for k in ("state", "settings", "image")} if h else None))
                longer, end = True, time.time() + 300
            time.sleep(1)

    def restart(self, name, settings=True):
        self.shut()
        self.epochs, self.con = [], self.r.console(name)
        t = time.time()
        self.con.restart()
        return self.up(t, settings=settings)

    def running(self):
        """The product runs (a look into the Store stops it)."""
        return self.restart("run") if self.stopped else self.hello()

    def epoch(self):
        """A lost record gets its new epoch with the first save, some seconds after the product started."""
        end = time.time() + 120
        while True:
            h = self.hello()
            self.epochs.append(h["settings"]["epoch"])
            if h["settings"]["epoch"] or time.time() > end:
                return h
            time.sleep(1)

    def signed(self, op, args):
        return rpc_call.call(self.a.brain_ip, op, args)

    def unsigned(self, op):
        return rpc_call._post(self.a.brain_ip, {"id": 2, "op": op, "args": {}})

    def saved(self):
        """The brain writes a change 5 s after the last one, but never twice within 30 s."""
        end = time.time() + 100
        while time.time() < end:
            r = self.signed("settings.get", {})
            if r.get("ok") and not r["dirty"]:
                return True
            time.sleep(3)
        return False

    @contextlib.contextmanager
    def step(self, s):
        self.now, n = s, len(self.bad[s])
        yield
        if len(self.bad[s]) == n:
            self.good[s].add(self.label)

    def check(self, ok, what, got=""):
        if not ok:
            self.bad[self.now].append("%s: %s" % (self.label, what))
            say("   FAIL step %s, %s: %s %s" % (self.now, self.label, what, got))
        return ok

    def compare(self, want, have, what):
        """Setting by setting, so the line names the wrong one."""
        for k in sorted(set(want) | set(have or {})):
            self.check(k in want and k in (have or {}) and have[k] == want[k] and type(have[k]) is type(want[k]), "%s: '%s'" % (what, k),
                       "is %r, not %r" % ((have or {}).get(k), want.get(k)))

    # -- before ------------------------------------------------------------------------------------------------------
    def prepare(self):
        s = self.look()
        self.image = s["me"]
        if s["me"][2] != "confirmed":
            raise b.Setup("the image that runs is not confirmed: %s" % (s["me"],))
        self.data = self.wifi()[0]
        if self.data == "LOST":
            raise b.Setup("no WiFi data on this brain")
        self.paired = "pair" in s["keep"]
        if self.paired and self.a.bench_phone:
            key = re.search(r"PHONE ([0-9a-f]{64}) END", self.must(ADD_PHONE % PHONE, "PHONE ", "temporary phone"))
            if not key:
                raise b.Setup("the brain gave no key")
            self.key = PHONE, bytes.fromhex(key.group(1))
            rpc_call.load_key = lambda _device: self.key
            say("temporary phone %s added" % PHONE)
        files = {f["dest"]: f["url"] for f in self.m["files"]}
        self.must(INSTALL % (files["product.py"], self.m.get("module_firmware"), self.m["id"], self.a.manifest, self.defaults),
                  "INSTALL True", "product not set")
        h = self.restart("install")
        if h["product"]["id"] != self.m["id"]:
            raise b.Setup("product %s, not %s" % (h["product"]["id"], self.m["id"]))
        r = self.signed("settings.get", {})
        self.can_sign = bool(r.get("ok"))
        if self.can_sign and sorted(r["defaults"]) != sorted(self.defaults):
            raise b.Setup("the product's settings are not those of the manifest: %s" % sorted(r["defaults"]))
        if not self.can_sign:
            self.why_not["5"] = self.why_not["10"] = "no key for this brain (%s)" % r.get("reason")
        elif not self.paired:
            self.why_not["10"] = "this brain is not paired"
        self.keep = self.look()["keep"].get("pair")
        self.copy = "same" if self.paired else "none"
        if self.wifi()[1:3] != (self.copy, "ok"):
            raise b.Setup("wifi.json and the Store do not hold the same phones and WiFi data")
        say("ready: %s, %s, %s, requests %s" % (self.image[1], self.m["id"], "paired" if self.paired else "not paired",
                                                "signed" if self.paired and self.can_sign else "open" if self.can_sign else "NOT possible"))

    # -- the cut -----------------------------------------------------------------------------------------------------
    def one_cut(self, stored):
        """One real cut while the brain saves without a break. The record afterwards, or None = the Store survived."""
        if time.time() > self.end:
            raise b.Setup("TIME: the %g hours are over" % self.a.hours)
        self.must(u.NORMAL % time.time(), "NORMAL None None 1", "normal state")      # with a marker in the Store
        before = self.look()["keep"]
        self.con = con = self.r.console("cut")
        b.stop_program(con)
        since = con.mark()
        con.ser.write(SAVES.encode() + b"\x04")
        self.need(b"<S>", 20, since)
        self.p.arm()                                # nothing runs that needs the charger: no self-test, no product
        time.sleep(random.uniform(0.2, 1.5))
        self.epochs = []
        c = self.p.cut(con)
        if self.seen(b"Traceback", since, c[2]):
            raise b.Setup("the save loop stopped before the cut")
        h = self.up(c[0] + u.OFF_S, cut=c)
        ready = time.time() - c[0] - u.OFF_S
        h = self.epoch()
        wire = self.wire(h) if h["settings"]["origin"] == "lost" else None
        runs = self.product_runs()
        failed = b"self-test failed" in con.buf[c[2]:]
        s, (data, phones, store, mark), rec = self.look(), self.wifi(), self.record()
        self.cuts += 1
        empty = mark == "EMPTIED"
        why = []
        if s["me"] != self.image or failed:
            why.append("%s runs, not %s%s" % (s["me"], self.image, ", a self-test failed" if failed else ""))
        if data != self.data or store != "ok":
            why.append("the WiFi data is lost or changed")
        if s["keep"].get("pair") != self.keep or phones != self.copy or h["auth"]["paired"] is not self.paired:
            why.append("the pairing is lost or changed (copy: %s)" % phones)
        if not runs:
            why.append("the product does not run")
        if not s["ro"]:
            why.append("the drive is writable for the program")
        if not empty:
            why += ["Store entry '%s' changed although the Store survived" % k for k in sorted(set(before) | set(s["keep"])) if before.get(k) != s["keep"].get(k)]
            if h["settings"]["origin"] != stored["origin"] or h["settings"]["epoch"] != stored["epoch"]:
                why.append("the Store survived, but hello says %s" % h["settings"])
        say("cut %-2d %s, product with settings after %.0f s%s" % (self.cuts, "STORE EMPTIED" if empty else "Store survived", ready,
                                                                    " | FAIL " + "; ".join(why) if why else ""))
        if why:
            raise u.Bad("cut %d (%s): %s" % (self.cuts, self.label, "; ".join(why)))
        return (h, rec, wire) if empty else None

    def wire(self, h):
        """Step 10 over the network, while the product runs."""
        if "10" in self.why_not:
            return None
        return h["auth"]["paired"], self.unsigned("settings.get"), self.signed("settings.get", {})

    def lose(self, stored):
        """Steps 2 and 10: cut until the Store is empty."""
        for _ in range(self.a.tries):
            got = self.one_cut(stored)
            if got:
                break
        else:
            raise b.Setup("TRIES: none of %d cuts emptied the Store" % self.a.tries)
        self.losses += 1
        h, rec, wire = got
        with self.step("2"):
            s = h["settings"]
            self.check(s["origin"] == "lost", "hello does not say lost", s)
            self.check(stored["epoch"] not in self.epochs, "the old epoch was reported after the loss")
            self.check(bool(s["epoch"]) and s["epoch"] != stored["epoch"], "no new epoch within 2 minutes", s)
            self.check(rec["o"] == "lost" and rec["epoch"] == s["epoch"], "the record in the Store says something else", rec)
            self.compare(self.defaults, rec["values"], "default value")
            say("   lost: epoch %s -> %s, null seen first: %s" % (stored["epoch"], s["epoch"], "yes" if None in self.epochs else "no (missed)"))
        if "10" not in self.why_not:
            with self.step("10"):
                if self.check(wire is not None, "not looked at: hello did not say lost"):
                    paired, no, yes = wire
                    self.check(paired is True, "hello says not paired")
                    self.check((no.get("ok"), no.get("error"), no.get("reason")) == (False, "unauthorized", "not_signed"), "an unsigned request was not refused", {
                        k: no.get(k) for k in ("ok", "error", "reason")})
                    self.check(yes.get("ok") is True, "the signed request does not work", {k: yes.get(k) for k in ("ok", "error", "reason")})
                self.check(rec["pair_line"], "no '[PAIR] ... restored' line in the events")
        return h["settings"], rec

    # -- the steps ---------------------------------------------------------------------------------------------------
    def change(self, values, app, reset=False):
        """By the app (over the network) or on the brain (its own settings code), saved in the end."""
        if app:
            self.running()
            for k, v in values.items():
                r = self.signed("settings.set", {"scope": "product", "values": {k: v}})
                self.check(r.get("ok") is True and r["values"].get(k) == v, "settings.set '%s' refused" % k, {x: r.get(x) for x in ("ok", "error", "rejected")})
            time.sleep(self.a.wait)
            self.check(self.saved(), "the change was not saved")
        else:
            self.must(CHANGE % (reset, values), "CHANGED True", "change not saved")

    def set_up(self, a, bb):
        """Step 1. Whatever an earlier round left: a reset first."""
        with self.step("1"):
            self.change({}, False, reset=True)
            self.change({a[0]: a[1], bb[0]: bb[1]}, self.can_sign)
            h = self.restart("stored")
            self.check(h["settings"]["origin"] == "stored", "hello does not say stored", h["settings"])
            self.compare({**self.defaults, a[0]: a[1], bb[0]: bb[1]}, self.record()["values"], "value")
        return h["settings"]

    def round(self, n):
        ea, eb = self.many[0], self.many[1]
        oa, ob = options(ea), options(eb)
        A, B = ea["id"], eb["id"]
        old, new, back = oa[2 * n % len(oa)], oa[(2 * n + 1) % len(oa)], ob[n % len(ob)]
        stored = self.set_up((A, old), (B, back))
        say("round %d: stored, epoch %s, gen %s" % (n + 1, stored["epoch"], stored["gen"]))
        lost, _ = self.lose(stored)
        with self.step("3"):
            s = self.restart("still")["settings"]
            self.check(s["origin"] == "lost" and s["epoch"] == lost["epoch"], "after a restart hello says something else", s)
            if n == 0:
                self.hello20()
                self.now = "3"
            self.compare(self.defaults, self.record()["values"], "default value")
        with self.step("4"):
            app = self.can_sign and n % 2 == 1
            self.change({A: new}, app)
            if not app:
                self.running()
                time.sleep(self.a.wait)
            s = self.restart("chosen")["settings"]
            self.check(s["origin"] == "lost", "hello does not say lost any more", s)
            rec = self.record()
            self.compare({**self.defaults, A: new}, rec["values"], "value")
            self.check(rec["t"] == [A], "the brain does not remember what was chosen", rec["t"])
        if "5" in self.why_not:
            return
        with self.step("5"):
            self.running()
            r = self.signed("settings.set", {"scope": "product", "values": {A: old, B: back}, "restore": True})
            want = {**self.defaults, A: new, B: back}
            self.check(r.get("ok") is True and r.get("kept") == [A], "the reply does not say kept = ['%s']" % A, {k: r.get(k) for k in ("ok", "error", "kept")})
            self.compare(want, r.get("values"), "value in the reply")
            self.check(r.get("origin") == "stored", "the reply does not say stored", r.get("origin"))
            time.sleep(self.a.wait)
            self.check(self.saved(), "the restored values were not saved")
            self.check(self.hello()["settings"]["origin"] == "stored", "not stored any more after %d s" % self.a.wait)
            s = self.restart("restored")["settings"]
            self.check(s["origin"] == "stored", "not stored after a restart", s)
            rec = self.record()
            self.compare(want, rec["values"], "value after a restart")
            self.check(not rec["t"], "the list of chosen settings is still there", rec["t"])

    def hello20(self):
        with self.step("6"):
            sizes = set()
            for i in range(20):
                c = http.client.HTTPConnection(self.a.brain_ip, timeout=10)
                try:
                    size = self.hello_bytes(c)
                    sizes.add(size)
                except (OSError, ValueError, http.client.HTTPException) as x:
                    self.check(False, "reply %d of 20 is not complete" % (i + 1), repr(x)[:120])
                finally:
                    c.close()
                time.sleep(0.5)
            say("   hello: %s bytes" % " / ".join(map(str, sorted(sizes))))

    def hello_bytes(self, c):
        c.request("POST", "/rpc", b'{"id":1,"op":"hello"}', {"Content-Type": "application/json"})
        r = c.getresponse()
        body = r.read()                             # raises when fewer bytes come than announced
        if "settings" not in json.loads(body):
            raise ValueError("no settings in the reply")
        return len(body)

    def all_changed(self):
        a, c = self.many[0], self.many[1]
        stored = self.set_up((a["id"], options(a)[-1]), (c["id"], options(c)[-1]))
        _, before = self.lose(stored)
        with self.step("7"):
            values = {e["id"]: options(e)[0] for e in self.schema}
            self.change(values, self.can_sign)
            if self.can_sign:
                time.sleep(max(0, 60 - self.a.wait))
            s = self.restart("all")["settings"]
            self.check(s["origin"] == "lost", "hello does not say lost any more", s)
            rec = self.record()
            self.compare(values, rec["values"], "value")
            self.check(rec["t"] == sorted(values), "the brain does not remember every change", rec["t"])
            say("   %d settings changed: record %d -> %d bytes, event lines %d -> %d" % (
                len(values), before["bytes"], rec["bytes"], before["events"], rec["events"]))

    def night(self):
        self.prepare()
        for n in range(self.a.rounds + 1):
            self.label = "round %d" % (n + 1)
            for left in (2, 1, 0):
                try:
                    self.round(n) if n < self.a.rounds else self.all_changed()
                    break
                except (b.Setup, OSError, TimeoutError, http.client.HTTPException) as x:
                    if not left or re.match("NO REAL CUT|TIME:|TRIES:", str(x)):
                        raise
                    say("   not counted, %s again: %s" % (self.label, x))
                    self.shut()
                    self.p.on()
                    if not self.network():
                        raise b.Setup("no network for 20 minutes")
                    time.sleep(45)
                    self.stopped = True

    # -- the verdict -------------------------------------------------------------------------------------------------
    def verdict(self):
        """One line per step: (all lines, exit code)."""
        lines, codes, r = [], set(), self.a.rounds
        need = {"1": r + 1, "2": r + 1, "3": r, "4": r, "5": r, "6": 1, "7": 1, "10": r + 1}
        for s, text in STEPS:
            n = len(self.good[s])
            if self.bad[s]:
                word, code, more = "FAIL", 1, "; ".join(self.bad[s])
            elif s in self.why_not:
                word, code, more = "NOT TESTED", 3, self.why_not[s]
            elif n < need[s]:
                word, code, more = "NOT COMPLETE", 2, "%d of %d" % (n, need[s])
            else:
                word, code, more = "PASS", 0, "%d of %d" % (n, need[s])
            codes.add(code)
            lines.append("STEP %-3s %-12s %s: %s" % (s, word, text, more))
        return lines, next(c for c in (1, 2, 3, 0) if c in codes)


def put_back(t, power, board, first, keep):
    """The flash file goes back, up to 3 times. True = the brain is as it was."""
    for i in range(3):
        try:
            power.on()
            time.sleep(8)
            t.shut()
            t0 = time.time()
            board.restore()
            t.up(t0, settings=False)
            s = t.look()
            h = t.restart("end", settings=False)
            same = s["keep"] == keep["keep"] and s["me"] == keep["me"] and s["drive"] == keep["drive"] and \
                h["product"]["id"] == first["product"]["id"] and h["auth"]["paired"] is first["auth"]["paired"]
            if not same:
                raise b.Setup("the brain is not as it was before")
            runs = t.con.wait(b.PRODUCT, 120, 0)
            t.shut()
            board.forget()
            say("board as before: %s, %s, product %s" % (s["me"][1], "paired" if h["auth"]["paired"] else "not paired", "runs" if runs else "DOES NOT START"))
            return bool(runs)
        except Exception as x:
            say("way back, try %d: %s" % (i + 1, x or repr(x)))
    say("BOARD NOT PUT BACK. The flash file is kept: %s (it holds the WiFi password)" % board.file)
    return False


def main(argv=None):
    ap = argparse.ArgumentParser(description="T-BRAIN-199 steps 1 to 7 and 10 without a person")
    for k in ("--brain-ip", "--plug", "--plug-id"):
        ap.add_argument(k, required=True)
    ap.add_argument("--manifest", default=MANIFEST, help="a product with at least two settings, for the modules on the board")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--tries", type=int, default=15, help="cuts until one empties the Store")
    ap.add_argument("--hours", type=float, default=4)
    ap.add_argument("--wait", type=int, default=30, help="seconds after a change")
    ap.add_argument("--bench-phone", action="store_true", help="add a temporary phone for the signed requests")
    ap.add_argument("--bench-file", help="the bench's reservation file: MINE and END are written there")
    ap.add_argument("--who", default="night test")
    ap.add_argument("--then", metavar="CMD", help="run this before END (restart another board, for example)")
    ap.add_argument("--shared-log")
    ap.add_argument("--logs", default="lost_settings")
    a = ap.parse_args(argv)
    a.brain = "pico2w"

    def note(text):
        if a.bench_file:
            with open(a.bench_file, "a") as f:
                f.write("%s %s: %s\n" % (a.who, time.strftime("%d %b %H:%M"), text))

    def stop(*_):
        raise KeyboardInterrupt
    for s in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, s):
            signal.signal(getattr(signal, s), stop)
    t = power = board = first = keep = None
    ended, back = "", True
    try:
        power = u.Power(a)
        manifest = json.load(urllib.request.urlopen(a.manifest, timeout=20))
        rig = Rig(a)
        t = Night(a, power, rig, manifest)
        first = t.up(0, settings=False)             # another test may have ended a moment ago
        note("T-BRAIN-199 runs by itself, up to %g h: Pico %s MINE, REAL USB CUTS on this Pi. END comes by itself." % (a.hours, a.brain_ip))
        say("start: %s, code %s, product %s" % (first["image"]["version"], first["versions"]["code"], first["product"]["id"]))
        keep = t.look()
        board = Board(a, rig)
        t0 = time.time()
        board.save()
        t.up(t0, settings=False)
        say("flash saved")
        t.night()
    except u.Bad as x:
        ended = "FAIL %s" % x
    except (b.Setup, OSError, ValueError, KeyError, TimeoutError, http.client.HTTPException, subprocess.CalledProcessError, KeyboardInterrupt) as x:
        ended = "SETUP %s" % (str(x) or "stopped by hand")
    finally:
        for s in ("SIGTERM", "SIGHUP", "SIGINT"):
            if hasattr(signal, s):
                signal.signal(getattr(signal, s), signal.SIG_IGN)       # nothing interrupts the way back
        if t:
            t.shut()
        if power:
            try:
                power.on()
            except Exception as x:
                back = False
                say("POWER: the plug or the USB did not come back: %r" % (x,))
        if board and board.saved:
            back = put_back(t, power, board, first, keep) and back
        if a.then:
            say("then: exit %d" % subprocess.run(a.then, shell=True).returncode)
    lines, code = t.verdict() if t else ([], 2)
    if ended:
        code = 1 if ended.startswith("FAIL") or code == 1 else 2
        lines.append("STOPPED " + ended)
    if not back and code != 1:
        code = 2
    word = {0: "PASS", 1: "FAIL", 2: "SETUP", 3: "PARTIAL"}[code]
    lines.append("RESULT %s: %d real cuts, %d emptied the Store; board %s" % (word, t.cuts if t else 0, t.losses if t else 0,
                 "as before" if back else "NOT AS BEFORE, look at it"))
    for x in lines:
        say(x)
    note("END. T-BRAIN-199: %s USB cuts are over." % lines[-1])
    return code


if __name__ == "__main__":
    sys.exit(main())
