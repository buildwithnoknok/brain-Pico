# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-445: noknok.nvm_ready() on the ESP32-S3 (8 KB nvm). On a PC:  python -I tools/test_dev445_nvm_mark.py
# The nvm model stores what CircuitPython 11.0.1 stores: everything up to the last byte that is not 0. An older
# image (11.0.0) breaks its heap when it writes behind that length, so it must always cover the whole Store.
# The flash side (power cuts) is tools/nvm_cut.
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "software"))
bad = 0


def check(what, ok, info=""):
    global bad
    bad += not ok
    print("%s  %s %s" % ("PASS" if ok else "FAIL", what, info))


class Nvm:
    def __init__(self, n):
        self.b, self.writes, self.short = bytearray(n), 0, []

    def __len__(self):
        return len(self.b)

    def __getitem__(self, i):
        return bytes(self.b[i]) if isinstance(i, slice) else self.b[i]

    def __setitem__(self, i, v):
        n = len(self.b)
        self.b[i] = v
        assert len(self.b) == n, "nvm changed its length"
        self.writes += 1
        self.short.append(len(self.stored()) < 4097)

    def stored(self):
        return self.b.rstrip(b"\0")


mc = types.ModuleType("microcontroller")
mc.cpu = types.SimpleNamespace(uid=bytes(8), reset_reason=None)
mc.ResetReason = types.SimpleNamespace(POWER_ON=1, SOFTWARE=2)
sys.modules["microcontroller"] = mc
for name in ("board", "busio", "digitalio", "supervisor", "storage"):
    sys.modules.setdefault(name, types.ModuleType(name))
import noknok as nk                                              # noqa: E402

nk._print = lambda *a: print(*a)
nk.env = lambda k, d=None: d


def life(nvm):
    """One start: the mark first, then what a brain saves."""
    mc.nvm = nvm
    nk._store = None
    nvm.short = []
    nk.nvm_ready()
    return nk.store()


# the Pico: untouched
p = Nvm(4096)
life(p)
check("Pico (4 KB): no write", p.writes == 0)

# an S3 that comes from 11.0.0: full blob, Store in it, upper half empty
n = Nvm(8192)
mc.nvm = n
nk.store().set("settings", {"color": "red"})
n[0] = 0xC1
check("S3 without the mark: the stored part is shorter than the Store can be (the fault)", len(n.stored()) < 4097)
n.writes = 0
s = life(n)
check("first start: one write", n.writes == 1)
check("Store and markers unchanged", s.get("settings") == {"color": "red"} and n[0] == 0xC1)
life(n)
check("next start: no write", n.writes == 1)

# whatever the brain saves, the stored part stays 4097 bytes: Store full, small, wiped, scrubbed
s = life(n)
s.set("big", "x" * 3900)
check("a nearly full Store fits below the mark", s.get("big") and n[4096] == nk.NVM_MARK)
s.set("events", ["e%d %s" % (i, "y" * 60) for i in range(80)])
s.delete("big")
s.scrub()
s.wipe()
n[0:24] = bytes(24)
check("no save shortens it", not any(n.short) and len(n.stored()) == 4097, "%d saves" % len(n.short))

# back on 11.0.0 and forward again: 11.0.0 saved whatever lay behind its buffer into the upper half
s.set("pair", "phone")
n.b[4097:] = b"\xEE" * 4095
n.writes = 0
s = life(n)
check("after an older image: upper half cleared in one write, Store kept",
      n.writes == 1 and not any(n.b[4097:]) and s.get("pair") == "phone")

# a crash before main(): safemode.py is the first to write
n = Nvm(8192)
mc.nvm = n
nk._store = None
nk.store().set("pair", "phone")
n.short = []
sup = sys.modules["supervisor"]
sup.runtime = types.SimpleNamespace(safe_mode_reason="supervisor.SafeModeReason.HARD_FAULT")
hit = []
mc.reset = lambda: hit.append(1)
exec(compile(open(os.path.join(ROOT, "software", "safemode.py"), encoding="utf-8").read(), "safemode.py", "exec"), {})
check("safemode.py sets the mark before its own write", hit and not any(n.short) and n[6] == 0xA1)
p = Nvm(4096)
mc.nvm = p
exec(compile(open(os.path.join(ROOT, "software", "safemode.py"), encoding="utf-8").read(), "safemode.py", "exec"), {})
check("safemode.py on the Pico: one write as before", p.writes == 1 and p[6] == 0xA1)

src = open(os.path.join(ROOT, "software", "noknok_main.py"), encoding="utf-8").read()
body = src[src.index("\ndef main():"):]
check("main() calls it before anything else", 0 < body.index("nk.nvm_ready()") < body.index("nk.lock_fs()"))

print("RESULT", "FAIL %d" % bad if bad else "PASS")
sys.exit(bool(bad))
