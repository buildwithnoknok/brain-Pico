# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_bench_brain_update.py - DEV-229, host test of the POWER-CUT BENCH SCRIPT itself (tools/bench/bench_brain_update.py):
# every case runs against a made-up brain with two slots on a made-up clock. Shows that a good brain passes and that
# planted faults are caught (a brain that starts nothing, lost WiFi data, a cut that was no cut, a wrong image that stays).
# It proves NOTHING about a real brain.
# Run from the repo root:   python -I tools/test_bench_brain_update.py [cases, faults]      default: everything
import contextlib
import io
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "bench")]
import bench_brain_update as b        # noqa: E402

fails = 0
SIZE = 1700000


class Clock:
    t = 1000.0

    def time(self):
        return self.t

    def sleep(self, s):
        end = self.t + s
        while BRAIN.queue and BRAIN.queue[0][0] <= end:
            at, gen, f = BRAIN.queue.pop(0)
            self.t = max(self.t, at)
            if gen == BRAIN.gen:
                f()
        self.t = max(self.t, end)

    def strftime(self, f):
        return "00:00:00" if ":" in f else "000000"


class Brain:
    """Two slots, the bootloader's rules, the Store, and a console."""
    def __init__(self, **fault):
        self.fault, self.queue, self.gen = fault, [], 0
        self.slots, self.run_, self.next = [["0.99", "confirmed"], [None, "unknown"]], 0, None
        self.store = {"orders": {"tz": 60}, "release": None, "img": None, "auto": None}
        self.wifi, self.keep = True, {"wifi": "aa", "settings": "bb"}
        self.power, self.out, self.web, self.waits, self.loading = True, b"", None, 0, None

    def later(self, s, f):
        self.queue.append((CLOCK.t + s, self.gen, f))
        self.queue.sort(key=lambda x: x[0])

    def say(self, text):
        self.out += text.encode() + b"\r\n"

    def off(self):
        self.gen += 1
        self.power = False

    def reset(self, line="rst:0x15 (USB_UART)"):
        self.gen += 1
        if self.slots[self.run_][1] == "pending" and not self.fault.get("no_rollback"):
            self.slots[self.run_][1] = "aborted"
            self.run_ = 1 - self.run_
        elif self.next is not None:
            self.run_, self.next = self.next, None
            self.slots[self.run_][1] = "pending"
        self.say(line)
        if self.fault.get("dead") and "POWERON" in line:
            return
        if self.fault.get("half_starts") and "POWERON" in line and (self.store["img"] or {}).get("st") == "get":
            self.run_, self.slots[1 - self.run_] = 1 - self.run_, ["9.0.1", "confirmed"]     # the half image is taken for good
            self.store["orders"].pop("release", None)
        self.later(1, lambda: self.say("noknok boot: CIRCUITPY drive hidden"))
        self.later(3, self.main)

    def main(self):
        img, o = self.store["img"] or {}, self.store["orders"].get("release")
        if self.slots[self.run_][1] == "pending":
            self.say("[upd] trial: noknok-%s runs for the first time" % self.slots[self.run_][0])
            self.later(4 if self.wifi else 25, self.tested)
            return
        if img.get("st") == "test":
            if self.slots[self.run_][0] == img.get("to"):
                self.store["img"] = {"st": "ok", "to": img["to"]}
            else:
                self.store["img"] = {"st": "back", "to": img.get("to"), "why": img.get("why") or "it did not finish its first start"}
                if o:
                    o.pop("due", None)
        if o and o.get("auto") and not o.get("due") and self.store["auto"] != 0:
            self.later(60, lambda: (self.say("[orders] update order is due"), o.update(due=1), self.reset()))
        if o and o.get("due"):
            return self.update(o)
        self.later(2, self.product)

    def product(self):
        if self.fault.get("wifi_lost") and self.run_ == 1:
            self.keep["wifi"] = "zz"
        self.say("[boot] product.py present - running")

    def tested(self):
        if not self.wifi:
            self.store["img"] = dict(self.store["img"] or {}, st="test", why="WiFi does not join")
            return self.reset()
        self.slots[self.run_][1] = "confirmed"
        self.say("[upd] confirmed")
        v = self.slots[self.run_][0]
        self.store["img"] = {"st": "ok", "to": v}
        o = self.store["orders"].pop("release", None)
        if o:
            self.store["release"] = o["to"]
        self.later(2, self.product)

    def update(self, o):
        rec = RIG.records[o["to"]]
        if RIG.signed:
            why = "changed after it was signed" if RIG.test_key else "a key this brain does not trust" if rec["sig"] else "it is not signed"
            if not self.fault.get("no_signatures"):
                self.store["orders"].pop("release")
                self.store["orders"]["last"] = ["release", "failed", why]
                return self.later(2, self.product)
        self.store["img"] = {"st": "get", "to": rec["v"]}
        self.say("[upd] get: brain software %s" % rec["v"])
        t = SIZE / (self.web.rate or 170000)
        if self.web.drops and len(self.web.drops) < 3 and not self.web.silent and not self.fault.get("one_try"):
            return self.broken(t, rec["v"])
        if self.web.at:
            part, f = self.web.at
            self.web.at = None
            self.later(t * part, f)
        tries = min(3, len(self.web.drops) + self.web.silent // 2)
        self.web.asked = [None] * (1 + len(self.web.drops) + self.web.silent)
        self.web.drops, self.web.silent = (), 0
        if tries == 3 or tries and self.fault.get("one_try"):
            return self.later(t * 0.5, self.lost)
        self.later(t + 30 * tries, lambda: self.got(rec["v"]))

    def broken(self, t, v):
        """The line breaks off at `drops`; 2.3 s later the brain asks for the rest."""
        w, late, last = self.web, 0, 0
        w.asked = [*w.asked, None]
        for i, d in enumerate(w.drops):
            if w.at and last <= w.at[0] < d:
                self.later(t * w.at[0] + late, w.at[1])
                w.at = None
            self.later(t * d + late + 0.1, lambda i=i: self.say("[upd] try %d of 3: OSError - download: broke off" % (i + 1)))
            late, last = late + 2.3, d
            if self.fault.get("never_asks"):
                w.drops = ()
                return self.later(t * d + 60, self.lost)
            self.later(t * d + late, lambda d=d: setattr(w, "asked", [*w.asked, "bytes=%d-" % (d * SIZE)]))
        w.drops = ()
        self.later(t + late, lambda: self.got(v))

    def lost(self):
        self.store["img"] = {"st": "refused", "why": "download: ENOMEM" if self.fault.get("no_words") else "download: the internet connection broke off"}
        self.store["orders"]["release"].pop("due")
        self.reset()

    def got(self, v):
        self.say("[upd] downloaded and checked: 1700 KB in 10 s")
        self.later(0.05, lambda: self.store.__setitem__("img", {"st": "test", "to": v}))
        self.later(1.2, lambda: self.write(v))
        self.later(1.8, self.reset)

    def write(self, v):
        self.slots[1 - self.run_] = [v, "new"]
        self.next = 1 - self.run_

    def confirm(self):
        self.slots[self.run_][1] = "confirmed"

    # what the script types
    def typed(self, code):
        c = code.decode()
        if "m.reset()" in c:
            return self.reset()
        if c.startswith("\x01"):
            self.gen += 1
            return self.say("raw REPL; CTRL-B to exit")
        if "'%.3f'" in c:
            self.say("<A>")
            t0 = CLOCK.t

            def tick():
                self.say("%.3f" % (CLOCK.t - t0))
                self.later(0.02, tick)
            return tick()
        if "microcontroller.reset()" in c:
            self.say("<A>")
            return self.later(float(re.search(r"sleep\(([\d.]+)\)", c).group(1)), self.reset)
        if "dualbank.confirm()" in c:
            d = float(re.search(r"sleep\(([\d.]+)\)", c).group(1))
            self.say("<A>")
            self.later(d, lambda: self.say("<B>"))
            self.later(d + 0.03, self.confirm)
            return self.later(d + 0.06, lambda: self.say("<E>"))
        if "dualbank.switch()" in c:
            v = "9.0.1" if "good.bin" in c else "0.99"
            d = 12 + float(re.search(r"<B>'\)\ntime.sleep\(([\d.]+)\)", c).group(1))
            self.later(12, lambda: self.say("<B>"))
            self.later(d, lambda: self.say("<S>"))
            self.later(d + 1.1, lambda: self.write(v))
            self.later(d + 1.15, lambda: self.say("<E>"))


class Con:
    """Console on the made-up clock."""
    def __init__(self, port, log):
        self.ser, self.gone = self, False
        self.start = len(BRAIN.out)                     # like the real one: nothing from before it was opened

    buf = property(lambda self: BRAIN.out[self.start:])
    mark = lambda self: len(BRAIN.out) - self.start
    wait = b.Console.wait
    write = lambda self, d: BRAIN.typed(d) if len(d) > 4 or d == b"\x01" else None
    note = close = lambda self, *a: None

    def restart(self):
        at = self.mark()
        BRAIN.reset()
        return at


class Power:
    lat = 0.25                                          # the real S3 lives on for 4.3 s (25 Dec 2026)

    def off(self):
        CLOCK.sleep(self.lat)
        BRAIN.off()

    def on(self):
        if not BRAIN.power:
            BRAIN.power = True
            BRAIN.reset("rst:0x15" if BRAIN.fault.get("no_cut") else "rst:0x1 (POWERON),boot:0x8")

    def wait_on(self, con):
        CLOCK.sleep(5)
        self.on()


class Web:
    rate = at = None
    drops, silent, asked = (), 0, ()

    def __init__(self, folder, port):
        BRAIN.web = self


class FakeRig(b.Rig):
    def __init__(self, a, power, web):
        global RIG
        RIG = self
        self.records, self.signed, self.test_key = {}, False, False
        super().__init__(a, power, web)

    def publish(self, image="good.bin", sig=None, **change):
        n = super().publish(image, sig, **change)
        self.records[n] = {"v": b.image_version(os.path.join(self.a.images, image)), "sig": sig}
        return n

    def run(self, code, timeout=60):
        BRAIN.gen += 1                                  # Ctrl-C ends the program
        s = BRAIN.store
        lit = lambda pat: eval(re.search(pat, code).group(1))
        if "'LOOK'" in code:
            one = lambda i: ("ota_%d" % i, BRAIN.slots[i][0] and "noknok-" + BRAIN.slots[i][0], BRAIN.slots[i][1])
            return "LOOK " + json.dumps({"me": one(BRAIN.run_), "other": one(1 - BRAIN.run_), "keep": BRAIN.keep, "drive": "d", "ro": True, **s}), ""
        if "SET OK" in code:
            new = lit(r"new = (\[.*\])\n")
            self.signed = "NOKNOK_REQUIRE_SIGNED = 1" in new
            self.test_key = any(x.startswith("NOKNOK_TEST_KEY") for x in new)
            return "SET OK", ""
        if "'ORDERED'" in code:
            s.update(img=None, release="1.9.0", orders=lit(r"set\('orders', (\{.*\})\)"))
            return "ORDERED True", ""
        if "'LOADED'" in code:
            s["img"] = None
            BRAIN.write("9.0.1" if "good.bin" in code else "0.99")
            return "LOADED 1", ""
        if "'BADWIFI'" in code:
            BRAIN.wifi = False
            return "BADWIFI True", ""
        if "GOODWIFI True" in code:
            BRAIN.wifi = True
            return "GOODWIFI True", ""
        if "'ST'" in code:
            s["img"] = {"st": "test", "to": "9.0.1"}
            return "ST True", ""
        if "'AUTO'" in code:
            on = "if True:" in code
            s.update(img=None, release="1.9.0", auto=None if on else 0, orders={"release": {"to": lit(r"\{'to': ('[\d.]+')"), "auto": 1}})
            return "AUTO True %s True" % on, ""
        if "'CLEAN'" in code:
            s.update(img=None, orders=lit(r"\('orders', (.*?)\), \('release'"), release=lit(r"\('release', (.*?)\), \('auto"), auto=None)
            return "CLEAN", ""
        raise AssertionError("unknown code " + code[:80])


def go(cases, *more, **fault):
    global BRAIN
    BRAIN = Brain(**fault)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = b.main([cases, "--images", IMG, "--url", "http://x:8099", "--logs", IMG] + (list(more) or ["--cut", "hand"]))
    return code, out.getvalue()


def check(what, ok, text=""):
    global fails
    fails += not ok
    print("  %-86s %s" % (what, "PASS" if ok else "FAIL\n" + text))


CLOCK = Clock()
SHELLY_REAL = b.Shelly
b.time, b.Console, b.Web, b.Hand, b.Shelly, b.Rig = CLOCK, Con, Web, Power, lambda a: Power(), FakeRig
os.environ["PICO_PORT"] = "/dev/null"
IMG = tempfile.mkdtemp()
for name, v in (("base.bin", "0.99"), ("good.bin", "9.0.1")):
    with open(os.path.join(IMG, name), "wb") as fh:
        fh.write(bytes(48) + ("noknok-" + v).encode().ljust(32, b"\0") + bytes(SIZE - 80))

ONLY = sys.argv[1:]
SHELLY = ("--cut", "shelly", "--sweep", "8", "--cycles", "4")
print("a good brain")
for c in ("dark", "p1", "p2", "p3", "p5", "p7", "p11", "p11cut", "p13", "nowifi", "p12", "p4", "p4switch", "p4first"):
    if ONLY and c not in ONLY:
        continue
    code, text = go(c, *SHELLY)
    check("%s: PASS, brain left on its own image, orders as before" % c, code == 0 and "RESULT PASS" in text and "CLEAN-UP" not in text
          and BRAIN.slots[BRAIN.run_] == ["0.99", "confirmed"] and BRAIN.store["orders"] == {"tz": 60} and BRAIN.wifi, text)
    if c == "p4":
        check("  ...at least 3 cuts proven inside the write", int(re.search(r"'inside': (\d+)", text).group(1)) >= 3, text)
print("a supply that keeps the brain alive for 4.3 s: every cut still hits where it should")
Power.lat = 4.3
for c, word in (("p1", "3 rounds, 0 bad"), ("p2", "'inside': 5"), ("p4switch", "'inside': "),
                ("p11cut", "'pause': 1, 'going on': 3")):
    if ONLY and c not in ONLY:
        continue
    code, text = go(c, *SHELLY)
    check("%s: PASS and aimed" % c, code == 0 and word in text, text)
if not ONLY or "p3" in ONLY:
    code, text = go("p3", *SHELLY)                      # this brain confirms after 4 s, the real one after 7 s
    check("p3 on a brain that confirms before its power is gone: no verdict instead of PASS", code == 2 and "smaller delays" in text, text)
Power.lat = 0.25
print("planted faults")
for what, c, fault, want, word in (
        ("starts nothing after a cut", "p2", {"dead": 1}, 1, "did not start"),
        ("starts nothing: the sweep stops at once", "p4", {"dead": 1}, 1, "NO-GO"),
        ("the cut was no cut", "dark", {"no_cut": 1}, 2, "NOT off"),
        ("WiFi data lost in the update", "p12", {"wifi_lost": 1}, 1, "'wifi' changed"),
        ("a new image without confirm stays", "p3", {"no_rollback": 1}, 1, "9.0.1"),
        ("a broken download is not tried again", "p11", {"one_try": 1}, 1, "0.99 runs"),
        ("the reason of a failed download is a code word", "p11", {"no_words": 1}, 1, "not in words"),
        ("a half image starts after a cut in try 2", "p11cut", {"half_starts": 1}, 1, "was not started again"),
        ("starts nothing after a cut in try 2: stops at once", "p11cut", {"dead": 1}, 1, "p11cut: 1 rounds, 1 bad"),
        ("the brain never asks for the rest", "p11cut", {"never_asks": 1}, 2, "no cut at the right place"),
        ("signatures are not checked", "p7", {"no_signatures": 1}, 1, "downloaded")):
    if ONLY and "faults" not in ONLY:
        continue
    code, text = go(c, *SHELLY, **fault)
    check("%s -> %s" % (what, "FAIL" if want == 1 else "SETUP"), code == want and word in text, "%s %s" % (code, text))


class Plug(SHELLY_REAL):
    """Follows only the command number `obey`, `late` seconds after it."""
    def __init__(self, obey, late=0, gap=0):
        self.gone = (CLOCK.t, CLOCK.t + gap)
        self.hub, self.obey, self.late, self.sent, self.out, self.at = None, obey, late, 0, True, None

    def ask(self, path):
        if self.gone[0] <= CLOCK.t < self.gone[1]:
            raise OSError(113, "No route to host")
        if "Set" in path:
            self.sent += 1
            if self.sent == self.obey:
                self.at = CLOCK.t + self.late
            return {"was_on": self.out}
        if self.at is not None and CLOCK.t >= self.at:
            self.out = False
        return {"output": self.out}


for what, plug, word, slow in (("a plug that follows late", Plug(1, 1.5), "off after 1.5 s, 1 command(s)", True),
                               ("a plug that ignores one command", Plug(2), "off after 3.", True),
                               ("no network for 5 minutes", Plug(1, 0, 300), "without network", True),
                               ("a plug that never follows", Plug(9), "asked twice", False)):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            plug.off()
        except b.Setup as x:
            print(x)
    check("%s: seen in the log" % what, word in out.getvalue() and (not slow or plug.took > 0.5), out.getvalue())
plug = Plug(1)
plug.off()
plug.obey, plug.at, plug.out, plug.late = 0, None, True, 0
quick, plug.gone = plug.took, (CLOCK.t, CLOCK.t + 120)
with contextlib.redirect_stdout(io.StringIO()):
    plug.on()
check("a slow switch-on says nothing about the moment of the cut", plug.took == quick <= 0.5)
try:
    Plug(1, 0, 5000).off()
    check("no network for longer than 15 minutes: stops", False)
except OSError:
    check("no network for longer than 15 minutes: stops", True)
code, text = go("p4")
check("the p4 sweep by hand is refused", code == 2 and "need --cut shelly" in text, text)
code, text = go("p11cut")
check("p11cut by hand is refused", code == 2 and "need --cut shelly" in text, text)
print("RESULT", "FAIL %d" % fails if fails else "PASS")
sys.exit(1 if fails else 0)
