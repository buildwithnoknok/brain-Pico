# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# Host test of tools/bench/bench_dev445_save_cuts.py itself, against a made-up brain. Proves nothing about a real brain.
# Run from the repo root:   python -I tools/test_bench_dev445.py
import contextlib
import io
import os
import re
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools", "bench"), os.path.join(ROOT, "software")]
for name in ("board", "busio", "digitalio", "supervisor", "storage"):
    sys.modules.setdefault(name, types.ModuleType(name))
import bench_dev445_save_cuts as t       # noqa: E402
import noknok as nk                      # noqa: E402

fails = 0


class Brain:
    """`lose` = what a hit does to the Store at cut number `at`; the save alternates between hit and not hit."""
    def __init__(self, lose=None, at=5, never=False):
        self.lose, self.at, self.never = lose, at, never
        self.out, self.n, self.cuts, self.held, self.keep, self.sizes = b"", 0, 0, -1, {"wifi": "aa", "pair": "bb"}, []


class Con:
    def __init__(self):
        self.ser, self.start = self, len(B.out)
    buf = property(lambda s: B.out[s.start:])
    mark = lambda s: len(s.buf)
    close = lambda s: None

    def wait(self, what, limit, since=0):
        i = self.buf.find(what, since)
        return None if i < 0 else i + len(what)

    def write(self, code):
        B.n = int(re.search(rb"\nn = (\d+)\n", code).group(1))
        B.sizes.append(b"if True" in code)
        for _ in range(3):
            B.n += 1
            B.out += b"<B %d>\r\n<E %d>\r\n" % (B.n, B.n)
        B.held = B.n


class Rig(t.Rig):
    console = lambda self, name: Con()
    look = lambda self: {"keep": dict(B.keep)}
    entry = lambda self: (B.held, "11.0.1")
    must = lambda self, *a: B.__setattr__("held", -1)

    def cut(self, con):
        B.cuts += 1
        if B.cuts % 3 and not B.never:                   # two of three cuts hit a save
            B.out += b"<B %d>\r\n" % (B.n + 1)
            B.held = B.n + B.cuts % 2                    # old or new
        if B.cuts == B.at:
            if B.lose == "all":
                B.held, B.keep = -1, {}
            elif B.lose == "old":
                B.held = B.n - 1
            elif B.lose == "damaged":
                B.held = -2
            elif B.lose == "wifi":
                B.keep = dict(B.keep, wifi="zz")
        B.out += b"rst:0x1 (POWERON"
        at = len(B.out) - con.start
        if B.lose == "safe" and B.cuts == B.at:
            B.out += b"noknok safemode.py: safe mode (HARD_FAULT) - restart 1 of 2"
        if not (B.lose == "dead" and B.cuts == B.at):
            B.out += t.b.PRODUCT
        return at


class Plug:
    on = lambda self: None


def run(brain, code, *words, **k):
    global B, fails
    B = brain
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        got = t.main(k.get("args", ["--plug", "x", "--plug-id", "y"]) + ["--logs", tempfile.mkdtemp()])
    ok = got == code and all(w in out.getvalue() for w in words)
    fails += not ok
    print("%s  %s" % ("PASS" if ok else "FAIL", k["what"]), "" if ok else (got, out.getvalue()[-600:]))


t.Rig, t.b.Shelly, t.b.stop_program, t.time.sleep = Rig, lambda a: Plug(), lambda c: None, lambda s: None
t.UsbOnly = lambda hub, log: Plug()
Plug.t_on, Rig.product_runs = t.time.time(), lambda self: True
run(Brain(), 0, "RESULT PASS", "20 inside", what="good brain: 20 cuts inside a save")
full = B.sizes
ok = full[0] and not full[1]
fails += not ok
print("%s  full and normal Store in turn" % ("PASS" if ok else "FAIL"))
for lose, word in (("all", "GONE"), ("old", "holds save"), ("damaged", "damaged"), ("wifi", "'wifi' changed"), ("dead", "did not start"),
                   ("safe", "through safe mode")):
    run(Brain(lose), 1, "RESULT FAIL", word, what="caught: %s" % lose)
for why, up, code, word in (("POWER_ON", 2, 0, "RESULT PASS"), ("POWER_ON", 999999, 2, "no real power loss"), ("SOFTWARE", 2, 1, "through safe mode")):
    Rig.why, Rig.up = "microcontroller.ResetReason." + why, up
    run(Brain(), code, word, what="fed by the Pi's USB: %s, up %d s" % (why, up), args=["--usb-only", "2", "--ip", "x"])
run(Brain(never=True), 2, "RESULT SETUP", "no verdict", what="cuts that never hit a save give no verdict")

# the code for the brain, with the real Store
nvm = bytearray(8192)
mc = types.ModuleType("microcontroller")
mc.nvm, mc.cpu = nvm, types.SimpleNamespace(uid=bytes(8), reset_reason="POWER_ON")
sys.modules["microcontroller"] = mc
nk.env = lambda k, d=None: d
nk.nvm_ready()
nk.store().set("events", ["event %d" % i for i in range(40)])
for full, least in ((True, 3900), (False, 300)):
    lines = []

    def say(*a, **k):
        lines.append(" ".join(map(str, a)))
        if lines[-1] == "<E 9>":
            raise KeyboardInterrupt
    try:
        exec(t.SAVE % (t.KEY, full, 6, t.KEY), {"print": say})
    except KeyboardInterrupt:
        pass
    nk._store = None
    n = int.from_bytes(nvm[nk.STORE_NVM_OFFSET + 8:nk.STORE_NVM_OFFSET + 12], "little") + 16
    exec(t.READ % t.KEY, {"print": say})
    ok = n >= least and n <= 4032 and nvm[4096] == nk.NVM_MARK and lines[-1].startswith("ENTRY 9 ") and len(nk.store().get("events")) == 40
    fails += not ok
    print("%s  brain code, %s Store: record of %d bytes, other entries kept, %s" % ("PASS" if ok else "FAIL", "full" if full else "normal", n, lines[-1]))
print("RESULT", "FAIL %d" % fails if fails else "PASS")
sys.exit(bool(fails))
