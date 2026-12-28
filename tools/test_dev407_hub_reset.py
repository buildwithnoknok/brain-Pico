# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev407_hub_reset.py - DEV-407, tier S (host Python, no hardware).
# After an address repair (DEV-388) the brain hard-resets for a fresh USB host. That costs ~4 s
# and is needed ONLY when the PicoHub itself went through its bootloader (J2 USB power off).
#   other bus  - LED Button + Buzzer share an address, PicoHub found later: NO hard reset.
#   hub shared - LED Button + PicoHub share an address: both restart -> hard reset.
#   unreadable - PicoHub status read fails after a repair: hard reset (safe side).
#   blank      - an all-zero status (passes the CRC) after a repair: hard reset (safe side).
#   waiting    - setup data was accepted (may_reset says no): no hard reset (DEV-479).
#   wiped      - modules kept their addresses, brain knows none: orphans() says so beforehand (DEV-479).
#   normal     - no repair: no hard reset.
# Harness: the DEV-388 bus simulator (test_dev388_shared_address.py).
# Run from the repo root:   python -I tools/test_dev407_hub_reset.py
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostfs                   # DEV-441: never the PC's own /data or /wifi.json
hostfs.sandbox()
import os
import sys
import types

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "software"))
board = types.ModuleType("board")
for n in range(29):
    setattr(board, "GP%d" % n, "GP%d" % n)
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


class Mod:
    def __init__(self, uid, mtype, fw):
        self.uid, self.type, self.fw = uid, mtype, fw
        self.addr, self.cmd, self.starts = None, None, 0

    def reply(self, n):
        rec = bytes.fromhex(self.uid) + bytes([self.type])
        since = noknok.Conductor.GET_ID_SINCE[self.type]
        if self.cmd == 0xB1:
            return (bytes([1]) + bytes(self.fw) + bytes(10))[:n]
        if self.cmd == 0xB4 and self.fw >= since:
            return (rec + bytes([crc8(rec)]))[:n]
        return bytes(n)


MODS, FAULTS, PARKED = [], [], []


class Bus:
    def __init__(self, scl, sda, frequency=0):
        self.last = None

    def try_lock(self): return True
    def unlock(self): pass
    def deinit(self): pass
    def scan(self): return sorted({m.addr for m in MODS if m.addr})

    def readfrom_into(self, addr, buf):
        if addr == 0x7F:
            w = [m for m in MODS if m.addr is None and m not in PARKED]
            if not w:
                raise OSError(19)
            self.last = w[0]
            rec = bytes.fromhex(w[0].uid) + bytes([w[0].type])
            buf[:10] = rec + bytes([crc8(rec)])
            return
        at = [m for m in MODS if m.addr == addr]
        if not at:
            raise OSError(19)
        out = bytes([0xFF]) * len(buf)
        for m in at:                                    # open drain: answers are ANDed
            out = bytes(a & b for a, b in zip(out, m.reply(len(buf))))
        buf[:] = out

    def writeto(self, addr, data):
        data = bytes(data)
        if addr == 0x7F:
            fault = FAULTS.pop(0) if FAULTS else None
            other = [m for m in MODS if m.addr is None and m is not self.last]
            takers = {"shared": [self.last] + other[:1], "other": other[:1],
                      "lost": []}.get(fault, [self.last])
            for m in takers:
                m.addr = data[1]
            return
        at = [m for m in MODS if m.addr == addr]
        if not at:
            raise OSError(19)
        for m in at:
            m.cmd = data[0]


class Flasher:
    def __init__(self, bus): pass
    def enter_bootloader(self, addr):
        PARKED[:] = [m for m in MODS if m.addr == addr]
        for m in PARKED:
            m.addr = None
    def wait_for_bootloader(self, timeout=0): assert PARKED
    def boot(self):
        for m in PARKED:
            m.starts += 1
        PARKED[:] = []
    def wait_for_bootloader_gone(self, timeout=0): pass


busio = types.ModuleType("busio")
busio.I2C = Bus
sys.modules["busio"] = busio
mf = types.ModuleType("module_flasher")
mf.ModuleFlasher = Flasher
sys.modules["module_flasher"] = mf
import noknok   # noqa: E402
noknok.time.sleep = lambda s: None
os.environ.update({"NOKNOK_I2C_SDA": "GP10", "NOKNOK_I2C_SCL": "GP11"})
C = noknok.Conductor
fails = 0
RESETS = []
STATUS_FAILS = []
BLANK = []


def check(name, cond, extra=""):
    global fails
    print("  %-62s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    fails += not cond


def _status(self):
    if STATUS_FAILS:
        raise OSError(5)
    if BLANK:
        return {"format": 0, "reset_cause": "power_on"}
    hub = [m for m in MODS if m.type == C.TYPE_PICOHUB][0]
    # The X035 clears its reset flags at every start: after a bootloader visit never power_on.
    return {"format": 1, "reset_cause": "power_on" if hub.starts == 0 else "software"}


_pins = noknok.pins
noknok.pins = lambda g: ("GP0", "GP1") if g == "usb" else _pins(g)
noknok.hard_reset = lambda radio_off=True: RESETS.append(1)
noknok.NoknokPicoHub.status = _status
noknok.NoknokPicoHub.firmware_version = "0.4.0"


def run(title, order, faults, learned, status_fails=False):
    print(title + (" (learned)" if learned else " (first search)"))
    noknok._store = noknok._pin_config = noknok._handover = None
    mc.nvm[:] = bytearray(4096)
    all_mods = {"led": Mod("cdab315428be26be", C.TYPE_LEDBUTTON, (2, 5, 0)),
                "buz": Mod("cdab6ba8bcbdf411", C.TYPE_BUZZER, (3, 6, 0)),
                "hub": Mod("cdab0011aa55c3c3", C.TYPE_PICOHUB, (0, 4, 0))}
    MODS[:] = [all_mods[k] for k in order]
    FAULTS[:] = []
    RESETS[:] = []
    STATUS_FAILS[:] = []
    if learned:
        C().enumerate()
        for m in MODS:
            m.addr, m.starts = None, 0
        noknok._store = None
        RESETS[:] = []
    FAULTS[:] = faults
    STATUS_FAILS[:] = [1] if status_fails else []
    c = C()
    n = c.enumerate()
    check("all 3 modules found", n == 3, n)
    check("one address each", len({m.addr for m in MODS}) == 3 and None not in [m.addr for m in MODS],
          [m.addr for m in MODS])
    check("PicoHub registered", c.picohub is not None)
    return [all_mods[k].starts for k in ("led", "buz", "hub")], len(RESETS)


for learned in (False, True):
    s, r = run("normal", ("led", "buz", "hub"), [], learned)
    check("no restarts, no hard reset", s == [0, 0, 0] and r == 0, (s, r))
    s, r = run("other bus: LED Button + Buzzer share", ("led", "buz", "hub"), ["shared"], learned)
    check("LED Button + Buzzer restarted, PicoHub not", s[0] and s[1] and not s[2], s)
    check("no hard reset (USB stayed powered)", r == 0, r)
    s, r = run("hub shared: LED Button + PicoHub share", ("led", "hub", "buz"), ["shared"], learned)
    check("PicoHub restarted", s[2] > 0, s)
    check("exactly one hard reset (USB power was off)", r == 1, r)
    s, r = run("unreadable: status fails after a repair", ("led", "buz", "hub"), ["shared"],
               learned, status_fails=True)
    check("hard reset (safe side)", r == 1, r)
    BLANK[:] = [1]
    s, r = run("blank: all-zero status after a repair", ("led", "buz", "hub"), ["shared"], learned)
    BLANK[:] = []
    check("hard reset (safe side)", r == 1, r)
    noknok.may_reset = lambda: False
    s, r = run("waiting: setup data accepted, hub shared", ("led", "hub", "buz"), ["shared"], learned)
    noknok.may_reset = None
    check("PicoHub restarted, no hard reset", s[2] > 0 and r == 0, (s, r))

print("wiped brain, modules still powered")
c = C()
check("known modules: no orphans", c.orphans() is False)
c.deinit()
mc.nvm[:] = bytearray(4096)
noknok._store = noknok._handover = None
RESETS[:] = []
c = C()
check("orphans() sees them, changes nothing", c.orphans() is True and not RESETS and all(m.addr for m in MODS))
c.enumerate()
check("the repair ends in one hard reset", len(RESETS) == 1, RESETS)
c.deinit()
noknok._store = None
RESETS[:] = []
c = C()
check("next start: no orphans, no second reset", c.orphans() is False and c.enumerate() == 3 and not RESETS, RESETS)
c.deinit()
mc.nvm[:] = bytearray(4096)
noknok._store = None
for m in MODS:
    m.addr = None
check("new modules (no address yet): no orphans", C().orphans() is False)
print("\n%s" % ("ALL PASS" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
