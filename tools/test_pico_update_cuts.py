# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_pico_update_cuts.py - DEV-229: tools/bench/pico_update_cuts.py against a made-up brain with its own clock.
# Shows that the script accepts a good brain in every phase, finds every kind of bad one, stops at the first bad cut and
# always leaves both supplies on. Host only:  python -I tools/test_pico_update_cuts.py
import contextlib
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "bench"), HERE]
import bench_brain_update as b          # noqa: E402
import pico_update_cuts as u            # noqa: E402

A, B = "0.112", "9.0.1"
OTHER = {"slot_a": "slot_b", "slot_b": "slot_a"}


class World:
    """One brain: which image is confirmed, what it is doing, and the time."""
    def __init__(self, **fault):
        self.f, self.now, self.plug, self.usb, self.born = fault, 1000.0, True, True, 1000.0
        self.run, self.new, self.plan, self.buf, self.gone, self.cuts, self.order = A, None, [], b"", False, 0, False
        self.last, self.mute, self.slot, self.torn, self.writing, self.moves = None, False, "slot_b", False, False, []
        self.normal = 0
        self.phones, self.pair, self.taken = "same", True, 0    # the copy in wifi.json; paired
        self.keep, self.net, self.trial_from, self.prod = "k", True, None, True

    def tick(self, s):
        end = self.now + s
        while self.plan and self.plan[0][0] <= end:
            self.now, what = self.plan.pop(0)
            what()
        self.now = max(self.now, end)

    def at(self, s, what):
        self.plan.append((self.now + s, what))
        self.plan.sort(key=lambda x: x[0])

    def text(self, s):
        return lambda: None if self.mute else setattr(self, "buf", self.buf + s)

    def boot(self):
        self.born, self.gone, self.plan = self.now, True, []
        if self.run in (None, "broken"):
            return
        if self.new and self.new[1] == "go":            # the trial start
            self.new = (self.new[0], "trial")
            self.at(3.6, self.text(b"[upd] trial"))
            self.at(4.5, lambda: setattr(self, "phones", self.f.get("copy", "same")))

            def ok():
                self.run, self.new, self.order = self.new[0], None, False
                self.text(b"[upd] confirmed")()
                self.at(2, self.text(b"into a TLS run" if self.f.get("long") else b""))
                self.at(4, self.text(b.PRODUCT))
            def dark():                                 # no charger, no modules: back to the old version
                if not self.plug:
                    self.text(b"self-test failed: 3 module(s) not found")()
                    self.plan, self.new, self.order = [], None, False
                    self.at(4, self.text(b.PRODUCT))
            self.at(9.8, ok)
            self.at(6, dark)
            return
        if self.new and self.new[1] == "trial":         # not confirmed: the old one is back, the order is over
            self.new, self.order = None, False
        self.last = None
        if self.order and self.f.get("fell_at") == self.cuts:
            self.order, self.last, self.f["fell_at"] = False, {"result": "fell back", "why": "x"}, None
            self.at(3, self.text((b"[upd] trial" if self.f.get("seen") else b"") + b.PRODUCT))
        elif self.order and self.f.get("wifi_lost_at") == self.cuts:
            self.order, self.last = False, {"result": "failed", "why": "download: x"}
            self.f["wifi_lost_at"] = None
            self.at(33, self.text(b.PRODUCT))
        elif self.order:
            self.at(8, self.download)
        else:
            self.at(3, self.text(b.PRODUCT))

    def download(self):
        self.text(b"[upd] get")()
        w, self.new = self.web, (B, "part")
        if w.drops:
            t, w.drops = 26 * w.drops[0], ()
            self.at(t, self.text(b"[upd] try 1 of 3"))
        for k in range(1, 101):
            def part(k=k):
                if w.at and k / 100 >= w.at[0]:
                    f, w.at = w.at[1], None
                    f()
            self.at(0.26 * k, part)
        self.at(26.2, self.text(b"[upd] downloaded and checked"))
        self.at(26.4, self.text(b"[upd] switch"))

        def done():
            self.new = (B, "go")
            self.text(b"[UPD] installed, restarting to test it")()
        self.at(27.3, done)
        self.at(27.9, self.boot)

    def power(self):
        if self.plug or self.usb or self.f.get("third_supply"):
            return
        self.cuts, phase = self.cuts + 1, self.new and self.new[1]
        self.plan = []
        if self.f.get("bad_at") == self.cuts:
            what = self.f["bad"]
            if what == "part starts":
                self.run = "broken"
            elif what == "lost store":
                self.keep = "other"
            elif what == "no product":
                self.prod = False
            elif what == "dead":
                self.run = None
        if self.writing:                                # inside confirm(): the first block of the new slot is gone
            self.torn, self.writing, self.new = True, False, None
            if self.f.get("torn_starts"):
                self.run = "broken"
        elif phase == "go":
            self.new = (B, "trial")                     # the special restart is lost with the power
        elif phase == "trial" and self.f.get("keeps_trial"):
            self.run, self.new = B, None
        elif phase == "part":
            self.new = None

    def wipe(self):                                     # the cut emptied the Store; the phones come back from wifi.json, or not
        self.keep, self.pair = "wiped", self.f["wiped"]
        if self.pair:
            self.text(b"[PAIR] the saved phones were lost - restored from wifi.json (1)")()

    def back(self):
        if self.cuts and self.run is not None and not self.f.get("third_supply"):
            self.boot()
            if self.f.get("wiped_at") == self.cuts:
                self.wipe()


class Con:
    def __init__(self, w):
        self.w, self.ser = w, self
        w.buf, w.gone = b"", False

    buf = property(lambda s: s.w.buf)
    gone = property(lambda s: s.w.gone, lambda s, v: setattr(s.w, "gone", v))

    def mark(self):
        return len(self.w.buf)

    def note(self, _t):
        pass

    def close(self):
        pass

    def restart(self):
        at = self.mark()
        self.w.boot()
        return at

    def wait(self, what, limit, since=0):
        end = self.w.now + limit
        while True:
            i = self.w.buf.find(what, since)
            if i >= 0:
                return i + len(what)
            if self.w.now >= end:
                return None
            self.w.tick(0.05)

    def write(self, d):
        w = self.w
        if d == b"\x03":
            if w.prod and w.run:
                w.buf += b'File "/data/p0/product.py"'
        elif b"<W>" in d:
            w.plan, w.new = [], (B, "part")
            w.at(2, w.text(b"<W>"))
        elif b"dualbank.confirm()" in d:
            w.plan = []
            s = float(d.split(b"time.sleep(")[1].split(b")")[0])
            w.at(0, w.text(b"<A>"))
            w.at(s, w.text(b"<B>"))

            def ok():
                w.run, w.new, w.writing = w.new[0], None, False
            w.at(s + 0.01, lambda: setattr(w, "writing", True))
            w.at(s + 0.05, ok)
            w.at(s + 0.08, w.text(b"<E> 40 ms"))
        elif b"monotonic() - t" in d:
            w.plan = []
            w.buf += b"<A>"
            for k in range(1, 900):
                w.at(k * 0.01, w.text(b"\n%.3f\r" % (k * 0.01)))


class Rig:
    base, good, salt = A, B, b"s"

    def __init__(self, _a, _p, web):
        self.w, self.web = W, web

    def look(self):
        w = self.w
        w.plan = []                                     # the program is stopped
        pair = {"pair": "p"} if w.pair else {}
        me = w.slot if w.run != B else OTHER[w.slot]    # base and good keep their slots
        if w.f.get("copied") and w.cuts:
            w.keep = "k%d" % w.cuts                     # the old software copied the phones into the Store too
        return {"me": [me, "noknok-%s" % w.run, "confirmed"], "other": [OTHER[me], None if w.torn else "noknok-x", "new"], "keep": {"wifi": w.keep, **pair},
                "drive": "d", "ro": True, "orders": None, "release": None, "auto": None}

    def to_base(self):
        self.w.tick(5)
        self.w.run, self.w.new, self.w.plan = A, None, []
        if self.w.f.get("wrong_at") == self.w.cuts:
            self.w.slot, self.w.f["wrong_at"] = OTHER[self.w.slot], None
        return self.look()

    def install(self, image):
        w = self.w
        w.tick(40)
        w.moves.append(image)
        w.run, w.new, w.plan = {"base.bin": A, "good.bin": B, "shift.bin": "0.111"}[image], None, []
        if w.moves[-3:] == ["shift.bin", "good.bin", "base.bin"] and not w.f.get("stuck"):
            w.slot = OTHER[w.slot]
        return self.look()

    def order(self, _n):
        self.w.order = True

    def publish(self):
        return "1.9.1"

    def settings(self):
        pass

    def console(self, _n):
        return Con(self.w)

    def load(self, _i):
        self.w.new, self.w.torn = (B, "go"), False

    def must(self, code, *_a):
        if "F = '/data/wifi.json'" in code:
            if "if True:" in code and not self.w.f.get("stays"):
                self.w.phones, self.w.taken = "none", self.w.taken + 1
            return "WIFI %s %s %s END" % ("LOST" if self.w.f.get("file_lost") == self.w.cuts else "abc", self.w.phones,
                                         "DIFFERS" if self.w.f.get("store_differs") == self.w.cuts else "ok")
        if "'ota_due'" in code:
            self.w.normal += 1
            return "NORMAL None None 1"
        if "'orders'" in code:
            self.w.order = False
        return ""

    def run(self, _c):
        return "SLOT " + u.Test.word, ""


class Power(u.Power):
    def plug(self, path):
        W.tick(0.1)
        if W.f.get("plug_gap") and W.f["plug_gap"] == W.cuts + 1 and "on=false" in path:
            W.f["plug_gap"] = 0
            W.f["gap"] = 3
        if W.f.get("gap") and "on=false" in path:
            W.f["gap"] -= 1
            raise OSError("no network")
        if "on=" in path:
            W.plug = "on=true" in path
        return {"id": "p", "output": W.plug}

    def usb(self, on):
        W.tick(0.1)
        was, W.usb = W.usb, on
        if not on:
            if W.f.get("tail"):                         # the console goes first, the brain lives on for a moment
                W.mute = True
                W.tick(W.f["tail"])
            W.power()
            W.mute = False
        elif not was:
            W.back()

    def pings(self):
        W.tick(1.5)
        return bool(W.f.get("third_supply"))


def hello(self):
    W.tick(0.2)
    if W.run is None or not W.usb or W.now - W.born < 5 or (W.new and W.new[1] in ("part", "go", "trial")):
        raise OSError("no answer")
    return {"uptime": W.now - W.born, "_start": W.born, "state": "provisioned", "auth": {"paired": W.f.get("unpaired_at") != W.cuts},
            "image": {"confirmed": W.run != "broken", "version": "noknok-%s" % W.run, "last": W.last}}


class Clock:
    sleep = staticmethod(lambda s: W.tick(s))
    time = staticmethod(lambda: W.now)
    strftime = staticmethod(lambda f: "")


class Web:
    at = rate = None
    drops = ()

    def __init__(self, *_a):
        W.web = self


u.time = b.time = Clock
u.Power, u.Test.hello, b.Rig, b.Web = Power, hello, Rig, Web
b.stop_program = lambda con: W.plan.clear()
fails = 0


def case(name, what, want, cuts=None, only=(), more=(), **fault):
    global W, fails
    W = World(**fault)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        u.main([what, "--images", ".", "--url", "http://x:1", "--brain-ip", "i", "--plug", "p", "--plug-id", "p"]
               + (["--only", *only] if only else []) + list(more))
    t = out.getvalue()
    ok = want in t and W.plug and W.usb and (cuts is None or W.cuts == cuts)
    fails += not ok
    print("%-52s %s" % (name, "ok" if ok else "FAIL (%d cuts)\n%s" % (W.cuts, t)))
    return t


case("proof, good brain", "proof", "RESULT PASS proof: 1 real cuts", 1)
t = case("all phases, good brain", "run", "RESULT PASS run")
for word in ("download", "retry", "write", "switch", "start", "trial"):
    if sum(" %s " % word in x and " ok " in x for x in t.splitlines()) != 5:
        fails += 1
        print("FAIL: not 5 good cuts in", word, "\n", t)
for word in ("inside switch()", "not confirmed", "confirm of slot_a: ", "confirm() takes 40 ms"):
    if word not in t:
        fails += 1
        print("FAIL: never", word, "\n", t)
case("another supply keeps the brain alive", "proof", "NO REAL CUT", third_supply=True)
case("an incomplete image starts", "run", "RESULT FAIL run after 3 good cuts", 4, bad_at=4, bad="part starts")
case("nothing starts any more", "run", "RESULT FAIL run after 6 good cuts", 7, bad_at=7, bad="dead")
case("a Store entry changed", "run", "Store entry 'wifi' changed", 9, bad_at=9, bad="lost store")
case("the product does not run", "run", "the product does not run", 12, bad_at=12, bad="no product")
case("a new image stays without its confirm", "run", "RESULT FAIL run after 20 good cuts", 21, keeps_trial=True)
case("the plug does not answer: round repeated", "run", "RESULT PASS run", plug_gap=8)
case("the new try loses its WiFi: safe, counted", "run", "new tries that lost their WiFi: 1", wifi_lost_at=2)
t = case("the console dies 0.3 s before the brain", "run", "RESULT PASS run", only=["confirm"], tail=0.3)
if "console: not yet" not in t or " old" not in t or " new" not in t or " download " in t:
    fails += 1
    print("FAIL: --only confirm\n", t)
if not W.moves == []:
    fails += 1
    print("FAIL: images moved without --into")
versions = {"shift.bin": "0.111"}
b.image_version = lambda p: versions[os.path.basename(p)]
AIM = ("--aim", "0.45", "--each", "6")                  # the made-up edge is near 0.4 s
t = case("confirm of slot A, aimed", "run", "RESULT PASS run", only=["confirm"], more=AIM, tail=0.3)
if "confirm of slot_a" not in t or W.moves or t.count("proven inside the confirm write: slot_a") < 1:
    fails += 1
    print("FAIL: slot A\n", t)
t = case("confirm of slot B: images moved once, aimed", "run", "RESULT PASS run", only=["confirm"], more=(*AIM, "--into", "b"), tail=0.3)
if "confirm of slot_b" not in t or W.moves != ["shift.bin", "good.bin", "base.bin"] or t.count("proven inside the confirm write: slot_b") < 1:
    fails += 1
    print("FAIL: slot B\n", W.moves, t)
t = case("good goes into slot A already: nothing moved", "run", "RESULT PASS run", only=["confirm"], more=(*AIM, "--into", "a"), tail=0.3)
if W.moves:
    fails += 1
    print("FAIL: moved without need")
case("the images do not change slots: no cut", "run", "RESULT SETUP run after 0 good cuts", 0, only=["confirm"], more=("--into", "b"), stuck=1)
case("the brain is in the other slot later: stop, no cut there", "run", "WRONG SLOT", 5, only=["confirm"], more=(*AIM, "--into", "b"), tail=0.3, wrong_at=5)
t = case("at least 2 proven inside", "run", "RESULT PASS run", only=["confirm"], more=(*AIM, "--into", "b", "--inside", "2"), tail=0.3)
if t.count("proven inside the confirm write: slot_b") < 2 or t.count(" confirm     slot_b, ") != W.cuts - 3:
    fails += 1
    print("FAIL: --inside, or a line without its slot\n", t)
t = case("too few inside: goes on to twice as many, no PASS", "run", "cuts wanted inside the write, no verdict", only=["confirm"],
         more=(*AIM, "--into", "b", "--inside", "99"), tail=0.3)
if not 12 <= t.count(" confirm     slot_b, ") <= 18:
    fails += 1
    print("FAIL: not up to 12 around the edge\n", t)
versions["shift.bin"] = B
case("shift.bin is one of the two versions: no cut", "run", "needs a version of its own", 0, more=("--into", "b"))
case("a half-written slot starts after a cut in confirm()", "run", "RESULT FAIL run", only=["confirm"], more=AIM, tail=0.3, torn_starts=1)
TEN = {"only": ["first"], "more": ("--each", "10")}
t = case("first start of an update, 10 cuts in 20 s", "run", "RESULT PASS run: 10 real cuts", 10, **TEN)
if W.taken < 10 or "copy: none" not in t or "copy: same" not in t or " 19.8 s after" not in t or "9.0.1 in" not in t or "0.112 in" not in t:
    fails += 1
    print("FAIL: first", W.taken, "\n", t)
if W.normal != 10 or not all(x in t for x in ("before the self-test", ", self-test,", ", confirmed,", ", product,")) or "long" in t.lower():
    fails += 1
    print("FAIL: normal state or stages", W.normal, "\n", t)
t = case("first: a long start is named", "run", "RESULT SETUP run after 8 good cuts: 2 long starts", 8, long=1, **TEN)
case("first: the WiFi data is lost", "run", "RESULT FAIL run after 3 good cuts: first", 4, file_lost=4, **TEN)
case("first: the old software copies the phones: fine", "run", "RESULT PASS run: 10 real cuts", 10, copied=1, **TEN)
t = case("first: --skip 5 makes only the last 5", "run", "RESULT PASS run: 5 real cuts", 5, only=["first"], more=("--each", "10", "--skip", "5"))
t = case("first: a cut empties the Store, the phones come back", "run", "emptied the Store: 1, phones back", 10, wiped_at=6, wiped=True, **TEN)
if t.count("STORE EMPTIED") != 1:
    fails += 1
    print("FAIL: STORE EMPTIED\n", t)
case("first: a cut empties the Store, the phones are gone", "run", "RESULT FAIL run after 5 good cuts", 6, wiped_at=6, wiped=False, **TEN)
start = u.Test.start
u.Test.start = lambda self, i, n, span=2.0: (setattr(self.p, "cut", (lambda con, cut=type(self.p).cut: cut(self.p, con))), self.p.arm(), start(self, i, n, span))[2]
case("first: the charger is off in the self-test: no PASS", "run", "RESULT SETUP run after", only=["first"], more=("--each", "10"))
u.Test.start = start
case("first: hello says not paired", "run", "hello says not paired", 6, unpaired_at=6, **TEN)
case("first: the Store copy differs in more than the phones", "run", "Store copy of the WiFi data differs", 3, store_differs=3, **TEN)
case("first: a damaged copy", "run", "copy of the phones in wifi.json is wrong", copy="OTHER", **TEN)
case("first: the new version makes no copy", "run", "copy of the phones in wifi.json is wrong or missing", copy="none", **TEN)
case("first: the copy cannot be taken out, no cut", "run", "RESULT SETUP run after 0 good cuts", 0, stays=1, **TEN)
o = u.Test(None, None, None)
o.con = type("C", (), {"buf": b"[wifi] rejoin attempt 1 (kick)\n[wifi] rejoined (attempt 2)"})
if o.offline(0):
    fails += 1
    print("FAIL: rejoined counts as offline")
for x in t.splitlines():                                # begun on the console is no proof, only the unreadable slot is
    if "proven inside;" in x and int(x.split(" proven inside;")[0].split()[-1]) != t.count("proven inside the confirm write"):
        fails += 1
        print("FAIL: counted without proof\n", t)
u.random = type("R", (), {"random": staticmethod(lambda: 0.9), "uniform": staticmethod(u.random.uniform)})
case("cut at the end hits the switch: old version, fine", "run", "RESULT PASS run", fell_at=5)
case("fell back after an early cut: not fine", "run", "RESULT FAIL run after 1 good cuts", 2, fell_at=2)
case("the new version started and fell back: not fine", "run", "RESULT FAIL run after 4 good cuts", 5, fell_at=5, seen=1)
print("RESULT", "FAIL %d" % fails if fails else "PASS")
sys.exit(1 if fails else 0)
