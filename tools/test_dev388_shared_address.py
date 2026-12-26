# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev388_shared_address.py - DEV-388, tier S (host Python, no hardware).
# ASSIGN [0x1D, addr] at 0x7F names no module: EVERY module listening there takes the address
# (firmware fact). Seen on the Pico rig: PicoHub + LED Button on one address, answers garbled.
#   shared  - two modules take one assign: the brain notices, restarts both, finds both.
#   other   - only the OTHER module took it: that one is registered, the first one still found.
#   lost    - nobody took it: the module knocks again and is found.
#   legacy  - firmware without 0xB4 is accepted, without a restart; an old module sharing
#             with a current one is separated once the brain knows the versions.
# Run from the repo root:   python -I tools/test_dev388_shared_address.py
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


def check(name, cond, extra=""):
    global fails
    print("  %-62s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    fails += not cond


def run(title, faults, learned, fw_led=(2, 5, 0)):
    print(title + (" (learned)" if learned else " (first search)"))
    noknok._store = noknok._pin_config = noknok._handover = None
    mc.nvm[:] = bytearray(4096)
    MODS[:] = [Mod("cdab315428be26be", C.TYPE_LEDBUTTON, fw_led),
               Mod("cdab6ba8bcbdf411", C.TYPE_BUZZER, (3, 6, 0)),
               Mod("cdabaaa8bcbd3312", C.TYPE_KNOB, (2, 4, 0))]
    FAULTS[:] = []
    if learned:
        C().enumerate()
        for m in MODS:
            m.addr, m.starts = None, 0
        noknok._store = None
    FAULTS[:] = faults
    c = C()
    n = c.enumerate()
    check("all 3 modules found", n == 3, n)
    check("one address each", len({m.addr for m in MODS}) == 3 and None not in [m.addr for m in MODS],
          [m.addr for m in MODS])
    check("each driver talks to its own module", all(
        c._registry.get(m.uid) is not None and c._registry[m.uid].address == m.addr for m in MODS))
    check("firmware versions read correctly", all(
        getattr(c._registry.get(m.uid), "firmware_version", None) == "%d.%d.%d" % m.fw for m in MODS))
    check("nothing reported missing", not c.missing, c.missing)
    return [m.starts for m in MODS]


for learned in (False, True):
    s = run("normal", [], learned)
    check("no restarts", s == [0, 0, 0], s)
    run("shared", ["shared"], learned)
    run("shared twice", ["shared", "shared"], learned)
    run("other", ["other"], learned)
    run("lost", ["lost"], learned)
    s = run("legacy", [], learned, fw_led=(2, 1, 0))
    check("legacy module: no restarts", max(s) == 0, s)
run("legacy shares with current", ["shared"], True, fw_led=(2, 1, 0))
print("\n%s" % ("ALL PASS" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
