# SPDX-FileCopyrightText: 2027 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev507_keep.py - DEV-507, tier S (host Python, no hardware).
#
# The setup code in its own flash sector. Real noknok_secret and the real Store on two simulated sectors. A write is
# erase, then program, like on the Pico; a power cut comes before, in or after each of the two, with five kinds of debris.
#   1 -wipe file (Store and settings.toml gone), recovery file + emptied Store: the code is back
#   2 cut at every step of a new code, a changed code, a removal, the first start after an update, and a repair; also a
#     second cut in the start after it: old or new code, never open on a brain that had one
#   3 "" removes it for good, a brain without a code writes nothing, random bytes are no code
#   4 a board without the sector works as before; a flash that refuses does not stop the start
#   5 noknok_main brings the copies in line at every cold start
#
# Run from the repo root:   python -I tools/test_dev507_keep.py

import os
import random
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, HERE)
import hostfs                                   # noqa: E402  never the PC's own /data
hostfs.sandbox()
sys.path.insert(0, SW)
sys.dont_write_bytecode = True
import gc                                       # noqa: E402
gc.mem_free = lambda: 100000
gc.mem_alloc = lambda: 50000
fails = 0
OLD, NEW = "ABCDE23456", "K7MPQ2WXRT"


def check(name, cond, extra=""):
    global fails
    print("  %-96s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    fails += not cond


class PowerCut(BaseException):
    pass


class Flash:
    """Erase and program of whole sectors, with a cut at step `at`."""
    n, at, kind = 0, None, 0
    rnd = random.Random(1)

    @classmethod
    def step(cls, mem, want):
        cls.n += 1
        have = bytes(mem)
        if cls.n != cls.at:
            bytearray.__setitem__(mem, slice(0, len(want)), want)
            return
        half = len(want) // 2
        r = cls.rnd.randbytes(len(want))
        got = (have, want[:half] + have[half:], have[:half] + want[half:], want,
               bytes((h & x) | (w & ~x & 255) for h, w, x in zip(have, want, r)))[cls.kind]
        bytearray.__setitem__(mem, slice(0, len(want)), got)
        raise PowerCut()

    @classmethod
    def write(cls, mem, data):
        cls.step(mem, b"\xff" * len(mem))
        if data.strip(b"\xff"):
            cls.step(mem, data)


class Nvm(bytearray):
    def __setitem__(self, i, v):
        new = bytearray(self)
        new[i] = v
        Flash.write(self, bytes(new))


class Keep(bytearray):
    writes, broken = 0, False

    def read(self):
        return bytes(self[:256])

    def write(self, data):
        Keep.writes += 1
        if Keep.broken:
            raise OSError(5)
        Flash.write(self, bytes(data).ljust(4096, b"\xff") if data else b"")


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


NVM, KEEP = Nvm(b"\xff" * 4096), Keep(b"\xff" * 4096)
sys.modules["microcontroller"] = types.SimpleNamespace(nvm=NVM, reset=lambda: None,
                                                       cpu=types.SimpleNamespace(uid=bytes(8)))
for m in ("busio", "board", "digitalio", "supervisor", "storage"):
    sys.modules[m] = _Any()
sys.modules["noknok_keep"] = KEEP
import noknok as nk                             # noqa: E402
import noknok_secret as sec                     # noqa: E402
nk._print = lambda *a, **k: None
TOML = {}                                       # settings.toml: the code line, or nothing
events = []


def start():
    """A cold start: what the hotspot gets."""
    nk._store = None
    return sec.setup_code(TOML.get, nk.store(), events.append)


def blank(mem):
    bytearray.__setitem__(mem, slice(0, 4096), b"\xff" * 4096)


def brain(code, toml=True, sector=True):
    """A brain that has this code and a saved WiFi."""
    Flash.at = None
    blank(NVM), blank(KEEP), TOML.clear()
    nk._store = None
    nk.store().set("wifi", {"ssid": "Home"})
    if code:
        nk.store().set(sec.CODE_KEY, code)
        if toml:
            TOML["NOKNOK_SETUP_CODE"] = code
        if sector:
            sec.keep_code(code)
    del events[:]


def snap():
    return bytes(NVM), bytes(KEEP), dict(TOML)


def put(s):
    bytearray.__setitem__(NVM, slice(0, 4096), s[0])
    bytearray.__setitem__(KEEP, slice(0, 4096), s[1])
    TOML.clear()
    TOML.update(s[2])


def cuts(name, allowed, final):
    """From the state now: a start with a cut at every step, a second cut in the next start, then a whole start."""
    s, bad, runs = snap(), [], 0
    Flash.n, Flash.at = 0, None
    start()
    steps = Flash.n
    for kind in range(5):
        for a in range(1, steps + 1):
            for again in range(0, steps + 3):
                put(s)
                Flash.kind = kind
                seen = []
                for at in (a, again):
                    Flash.n, Flash.at = 0, at or None
                    try:
                        seen.append(start())
                    except PowerCut:
                        pass
                Flash.at = None
                seen += [start(), start()]
                runs += 1
                if any(x not in allowed for x in seen) or seen[-1] not in final or sec.kept_code() != seen[-1]:
                    bad.append((kind, a, again, seen))
    check("%s: %d flash steps, %d runs" % (name, steps, runs), steps and not bad, bad[:3])


print("the files")
brain(OLD)
blank(NVM), TOML.clear()
check("-wipe file: the code of the label is back, also in the Store", start() == OLD and nk.store().get(sec.CODE_KEY) == OLD)
check("WiFi is gone, one event without the code", nk.store().get("wifi") is None and len(events) == 1 and OLD not in events[0])
brain(OLD)
TOML.clear()
check("recovery file: the code stays", start() == OLD and not events)
blank(NVM)
check("and after the Store was emptied too", start() == OLD)
Keep.writes = 0
start(), start()
check("nothing is written when all copies are right", Keep.writes == 0)

print("power cuts")
brain(OLD)
TOML["NOKNOK_SETUP_CODE"] = NEW
cuts("new code from settings.toml", (NEW,), (NEW,))
brain(OLD)
TOML.clear()
nk.store().set(sec.CODE_KEY, NEW)               # the label station was cut between Store and sector
cuts("Store new, sector old", (OLD, NEW), (NEW,))
brain(None)
TOML["NOKNOK_SETUP_CODE"] = NEW
cuts("first code", (NEW,), (NEW,))
brain(OLD, sector=False)
cuts("first start after the update", (OLD,), (OLD,))
brain(OLD, toml=False, sector=False)
cuts("the same, code only in the Store", (OLD,), (OLD,))
brain(OLD, toml=False)
blank(NVM)
cuts("repair after the -wipe file", (OLD,), (OLD,))
brain(OLD)
TOML["NOKNOK_SETUP_CODE"] = ""
cuts("removal", (None,), (None,))
brain(OLD, toml=False)
s, bad = snap(), []
for kind in range(5):                           # any other save: the cut empties the Store
    for at in (1, 2):
        put(s)
        nk._store = None
        st = nk.store()
        st.get("wifi")
        Flash.n, Flash.at, Flash.kind = 0, at, kind
        try:
            st.set("x", kind)
        except PowerCut:
            pass
        Flash.at = None
        bad += [(kind, at)] * (start() != OLD)
check("a cut in any other save of the Store: still protected", not bad, bad)

print("removing, no code, rubbish")
brain(OLD)
TOML["NOKNOK_SETUP_CODE"] = ""
check("removed", start() is None and sec.kept_code() is None and nk.store().get(sec.CODE_KEY) is None)
TOML.clear()
check("stays removed without the line", start() is None and KEEP.count(255) == 4096)
brain(None)
Keep.writes, Flash.n = 0, 0
check("no code: open as before, nothing written", start() is None and Flash.n == 0 and Keep.writes == 0)
bad = 0
for n in range(3000):                           # the sector of an old brain lies in its old drive
    bytearray.__setitem__(KEEP, slice(0, 256), Flash.rnd.randbytes(256))
    if n % 2:
        bytearray.__setitem__(KEEP, slice(0, 5), b"NKC1\x0a")
    bad += start() is not None
check("random bytes are never a code", not bad)
brain(OLD)
bad = 0
good = bytes(KEEP)
for bit in range(8 * 23):
    bytearray.__setitem__(KEEP, bit // 8, good[bit // 8] ^ 1 << bit % 8)
    bad += sec.kept_code() is not None
    bytearray.__setitem__(KEEP, bit // 8, good[bit // 8])
check("one wrong bit anywhere: not used", not bad and sec.kept_code() == OLD)
for code in ("x" * 8, "~" * 63):
    brain(code)
    blank(NVM), TOML.clear()
    check("code with %d characters" % len(code), start() == code)

print("without the sector, and a flash that refuses")
brain(OLD)
Keep.broken = True
TOML["NOKNOK_SETUP_CODE"] = NEW
check("the sector cannot be written: the code works", start() == NEW and nk.store().get(sec.CODE_KEY) == NEW)
Keep.broken = False
check("written at the next start", start() == NEW and sec.kept_code() == NEW)
sys.modules["noknok_keep"] = None               # import fails, as on an ESP32-S3
TOML.clear()
check("other board: Store copy as before", start() == NEW and sec.kept_code() is None)
blank(NVM)
check("other board: empty Store = no code, as before", start() is None)
TOML["NOKNOK_SETUP_CODE"] = ""
check("other board: removing works", start() is None)

print("where it is called")
src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
body = src[src.index("\ndef _main():"):]
i = body.index("if _is_fresh_start():")
block = body[i:body.index("_rewifi_boot(", i)]
check("every cold start, before the restart and before any hotspot", "_pair_back()" in block and "_setup_code()" in block)
print("RESULT", "FAIL %d" % fails if fails else "PASS")
sys.exit(fails != 0)
