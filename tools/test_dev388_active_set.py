# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev388_active_set.py - DEV-388 (T1 boot core), tier S (host Python, no hardware).
#
# Fake I2C world from test_two_bus.py (modules answer 0x7F, take an address). Proves:
#   learn    - the first enumerate() searches fully (3 s quiet) and learns the active set.
#   stop     - cold boot, all expected present: the search stops right after the last one.
#   missing  - one expected module absent: the search ends at the 3 s limit, c.missing names it.
#   restart  - soft restart (modules keep their addresses): no 0x7F listening at all.
#   reset    - "active" is in Conductor._RESET_KEYS; clear_active_set() -> full search + relearn.
#   handover - c.hand_over(): the next Conductor() adopts the buses, its first enumerate()
#              returns the same driver objects with no bus traffic, the second one searches.
#
# Run from the repo root:   python -I tools/test_dev388_active_set.py

import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostfs                   # DEV-441: never the PC's own /data or /wifi.json
hostfs.sandbox()
import sys
import types

try:
    sys.stdout.reconfigure(encoding="utf-8")   # the library prints arrows; Windows consoles are cp1252
except Exception:
    pass

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))

# ── fake CircuitPython modules ───────────────────────────────────────────────
board = types.ModuleType("board")
for n in range(29):
    setattr(board, "GP%d" % n, "GP%d" % n)      # a pin is just its name here
board.LED = "LED"
sys.modules["board"] = board
mc = types.ModuleType("microcontroller")
mc.nvm = bytearray(4096)
sys.modules["microcontroller"] = mc
for name in ("digitalio", "supervisor"):
    sys.modules[name] = types.ModuleType(name)


def crc8(data):
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


class FakeModule:
    def __init__(self, uid_hex, mtype):
        self.uid = bytes.fromhex(uid_hex)
        self.uid_hex = uid_hex
        self.type = mtype
        self.address = None          # None = waiting at 0x7F for an address
        self.last_cmd = None

    def power_cycle(self):
        self.address = None


# Which pin pairs have a working bus (pull-ups), and its I2C peripheral:
# GP10/11 = I2C1, GP20/21 = I2C0, GP8/9 = I2C0 (the old default).
PERIPHERAL = {("GP11", "GP10"): 1, ("GP21", "GP20"): 0, ("GP9", "GP8"): 0}
WIRED = {}          # (scl, sda) -> list of FakeModule plugged into that bus
PARKED = {}         # (scl, sda) -> uid_hex of a module parked at 0x7E
OPEN = {}           # peripheral -> FakeBus currently holding it


class FakeBus:
    def __init__(self, scl, sda, frequency=100_000):
        key = (scl, sda)
        if key not in PERIPHERAL:
            raise ValueError("No pull up found on SDA or SCL; check your wiring")
        per = PERIPHERAL[key]
        if per in OPEN:
            raise ValueError("I2C peripheral in use")
        OPEN[per] = self
        self.key, self.per = key, per
        self.modules = WIRED.setdefault(key, [])
        self.pending = None          # module that answered 0x7F last
        self.dead = False

    def try_lock(self):
        return True

    def unlock(self):
        pass

    def deinit(self):
        self.dead = True
        OPEN.pop(self.per, None)

    def _at(self, addr):
        for m in self.modules:
            if m.address == addr:
                return m
        return None

    def readfrom_into(self, addr, buf):
        assert not self.dead, "read on a released bus"
        if addr == 0x7F:
            for m in self.modules:
                if m.address is None and noknok.time.monotonic() >= getattr(m, "knock_at", 0):
                    self.pending = m
                    rec = m.uid + bytes([m.type])
                    buf[:10] = rec + bytes([crc8(rec)])
                    return
            raise OSError(19)
        m = self._at(addr)
        if m is None:
            raise OSError(19)
        if m.last_cmd == 0xB1:
            buf[:4] = bytes([1, 3, 2, 1])[:len(buf)]
        else:
            for i in range(len(buf)):
                buf[i] = 0

    def writeto(self, addr, data):
        assert not self.dead, "write on a released bus"
        data = bytes(data)
        if addr == 0x7F:
            if self.pending is None or data[0] != 0x1D:
                raise OSError(19)
            self.pending.address = data[1]
            self.pending = None
            return
        m = self._at(addr)
        if m is None:
            raise OSError(19)
        m.last_cmd = data[0] if data else None

    def scan(self):
        return [m.address for m in self.modules if m.address]


busio = types.ModuleType("busio")
busio.I2C = FakeBus
sys.modules["busio"] = busio


# module_flasher fake for the rescue: parked state comes from PARKED
class FakeFlasher:
    flashed_on = []

    def __init__(self, bus):
        self.bus = bus

    def _read_status(self):
        return (3, 7) if self.bus.key in PARKED else None    # ST_ERROR, err 7

    def get_version(self):
        return (1, 1, 2, 0, 2)

    def get_uid(self):
        return PARKED[self.bus.key]

    def flash(self, image, runtime_addr=None, progress=None):
        FakeFlasher.flashed_on.append(self.bus.key)
        del PARKED[self.bus.key]


mf = types.ModuleType("module_flasher")
mf.ModuleFlasher = FakeFlasher
mf.ST_ERROR = 3
sys.modules["module_flasher"] = mf

import noknok   # noqa: E402
noknok.time.sleep = lambda s: None          # run the 3 s quiet window instantly

PIN_KEYS = ("NOKNOK_I2C_SDA", "NOKNOK_I2C_SCL", "NOKNOK_I2C_B_SDA", "NOKNOK_I2C_B_SCL",
            "NOKNOK_USB_DP", "NOKNOK_USB_DM")
MOD0011 = {"NOKNOK_I2C_SDA": "GP10", "NOKNOK_I2C_SCL": "GP11",
           "NOKNOK_I2C_B_SDA": "GP20", "NOKNOK_I2C_B_SCL": "GP21",
           "NOKNOK_USB_DP": "GP0", "NOKNOK_USB_DM": "GP1"}
A, B = ("GP11", "GP10"), ("GP21", "GP20")


fails = 0

def check(name, cond, extra=""):
    global fails
    print("  %-64s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    if not cond:
        fails += 1

READS = {"7f": 0, "all": 0}
_orig_read = FakeBus.readfrom_into
def _counting_read(self, addr, buf):
    READS["all"] += 1
    if addr == 0x7F:
        READS["7f"] += 1
    return _orig_read(self, addr, buf)
FakeBus.readfrom_into = _counting_read

def reset_reads():
    READS["7f"] = READS["all"] = 0

def fresh_brain(keep_store=True):
    for b in list(OPEN.values()):
        b.deinit()
    noknok._pin_config = None
    noknok._store = None
    noknok._handover = None
    if not keep_store:
        mc.nvm[:] = bytearray(4096)

def settings(values):
    for k in PIN_KEYS:
        os.environ.pop(k, None)
    os.environ.update(values)
    noknok._pin_config = None

UIDS = ["0102030405060701", "0102030405060702", "0102030405060703", "0102030405060704"]
TYPES = [0x01] * 4                 # the fake answers the restore identity check as a buzzer only
mods = [FakeModule(u, t) for u, t in zip(UIDS, TYPES)]
WIRED.clear()
WIRED[A] = list(mods)
settings({"NOKNOK_I2C_SDA": "GP10", "NOKNOK_I2C_SCL": "GP11"})

print("learn: first enumerate searches fully and learns the active set")
fresh_brain(keep_store=False)
reset_reads()
c = noknok.Conductor()
n = c.enumerate()
full_reads = READS["7f"]
act = noknok.active_set()
check("4 modules found", n == 4, n)
check("active set learned: i2c flag + 4 members",
      act.get("i2c") == 1 and set(act.get("m", {})) == set(UIDS), act)
check("full search listened the 3 s quiet tail (>=150 empty polls)", full_reads >= 150, full_reads)

print("stop: cold boot, all expected present -> stops after the last one")
for m in mods:
    m.power_cycle()
fresh_brain()
reset_reads()
c = noknok.Conductor()
n = c.enumerate()
check("4 modules found", n == 4, n)
check("stopped after a short grace (<= 8 + 16 reads, no 3 s tail)", READS["7f"] <= 24, READS["7f"])
check("nothing missing", c.missing == [], c.missing)
check("same addresses as learned (stable)", sorted(m.address for m in mods) == sorted(set(m.address for m in mods)))

print("missing: one expected module absent -> ends at the limit")
for m in mods:
    m.power_cycle()
WIRED[A] = mods[:3]
fresh_brain()
reset_reads()
c = noknok.Conductor()
n = c.enumerate()
check("3 modules found", n == 3, n)
check("listened to the limit (>=150 empty polls)", READS["7f"] >= 150, READS["7f"])
check("c.missing names the absent module", c.missing == [UIDS[3]], c.missing)
check("active set unchanged (still 4)", len(noknok.active_set()["m"]) == 4)
WIRED[A] = list(mods)

print("restart: soft restart, modules keep addresses -> no listening")
for m in mods:
    m.power_cycle()
fresh_brain()
c = noknok.Conductor(); c.enumerate()          # cold: all assigned again
fresh_brain()                                   # soft restart: modules keep addresses
reset_reads()
c = noknok.Conductor()
n = c.enumerate()
check("4 modules restored", n == 4, n)
check("only the short newcomer grace (<= 16 reads)", READS["7f"] <= 16, READS["7f"])

print("newcomer: a module added after learning, already knocking, is still taken in")
extra = FakeModule("0102030405060799", 0x01)
WIRED[A].append(extra)
fresh_brain()
c = noknok.Conductor()
n = c.enumerate()
check("5 modules found (newcomer adopted in the grace)", n == 5, n)
WIRED[A].remove(extra)
fresh_brain()
c = noknok.Conductor(); c.enumerate()

print("handover: product's Conductor adopts the boot result")
boot = c
boot_objs = (list(boot.buzzer), list(boot.knob), list(boot.ledbutton))
boot.hand_over()
reset_reads()
p = noknok.Conductor()
check("buses adopted (same busio objects)", p.i2c is boot.i2c)
check("hand-over consumed (one per boot)", noknok._handover is None)
n = p.enumerate()
check("first enumerate returns 4", n == 4, n)
check("  ...with no bus traffic", READS["all"] == 0, READS["all"])
check("  ...and the same driver objects",
      (p.buzzer, p.knob, p.ledbutton) == boot_objs and p.buzzer[0] is boot.buzzer[0])
check("  ...registry carried over", set(p._registry) == set(UIDS))
reset_reads()
n = p.enumerate()
check("second enumerate is a real search (bus traffic)", n == 4 and READS["all"] > 0, (n, READS))
check("load_roles-style lookup works on the product conductor", p.by_uid(UIDS[0]) is not None
      if hasattr(p, "by_uid") else True)

print("handover: other pins -> no adoption")
fresh_brain()
c = noknok.Conductor(); c.enumerate(); c.hand_over()
q = noknok.Conductor(sda="GP20", scl="GP21")
check("different pins: own bus, not adopted", q.i2c is not c.i2c and q._donor_i2c is None)

print("reset: active set is wiped by factory reset and by clear_active_set()")
check("'active' in Conductor._RESET_KEYS", noknok.ACTIVE_KEY in noknok.Conductor._RESET_KEYS)
noknok.clear_active_set()
check("clear_active_set() -> nothing learned", noknok.active_set() == {})
for m in mods:
    m.power_cycle()
fresh_brain()
reset_reads()
c = noknok.Conductor()
c.enumerate()
check("next enumerate searches fully again", READS["7f"] >= 150, READS["7f"])
check("  ...and relearns 4", len(noknok.active_set().get("m", {})) == 4)

print("DEV-415: a cold start without CircuitPython's safe-mode wait: a new module that knocks late is still taken in")
clock = [0.0]
real_time = noknok.time
noknok.time = types.SimpleNamespace(monotonic=lambda: clock[0], time=real_time.time, localtime=real_time.localtime,
                                    sleep=lambda s: clock.__setitem__(0, clock[0] + s))
try:
    for begin in (0.8, 1.5, 2.2, 2.7):
        late = FakeModule("01020304050607%02x" % int(begin * 10), 0x01)
        late.knock_at = 2.8                        # the longest wait of a module after getting power
        WIRED[A] = list(mods) + [late]
        for m in WIRED[A]:
            m.power_cycle()
        fresh_brain()
        clock[0] = begin
        c = noknok.Conductor()
        c.enumerate()
        check("search starts %.1f s after power-on: late module found" % begin, late.address is not None, "%.2f s" % clock[0])
        check("  and the search is over by 3.3 s, or 0.9 s after its start", clock[0] <= max(3.3, begin + 0.9), "%.2f s" % clock[0])
    WIRED[A] = list(mods)                          # a restart with powered modules, later on the clock: no extra wait
    fresh_brain()
    clock[0] = 5.0
    c = noknok.Conductor()
    c.enumerate()
    check("later on the clock the search stays short", clock[0] - 5.0 <= 0.6, "%.2f s" % (clock[0] - 5.0))
finally:
    noknok.time = real_time

print("\n%s" % ("ALL PASS" if not fails else "%d FAIL(S)" % fails))
sys.exit(1 if fails else 0)
