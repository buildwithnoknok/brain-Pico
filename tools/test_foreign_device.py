# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_foreign_device.py - DEV-119, tier S (host Python, no hardware).
#
# A fake two-bus world with noknok modules AND non-noknok I2C devices (a Qwiic /
# Stemma QT board at a fixed address). Proves:
#   skip     - enumerate() never hands out an address where a foreign device
#              answers, on either bus (one address space), and logs it once.
#   nak      - a device that ACKs the scan but NAKs reads is skipped as well.
#   phantom  - a remembered module is gone and a foreign board sits on its old
#              address: no noknok object is created; the state entry is kept.
#   busy     - a real module that misses the first GET_VERSION is still restored.
#   regress  - a noknok-only bus enumerates and restores exactly as before.
#   orphan   - DEV-188: a WIPED brain (no saved modules) finds noknok modules that kept
#              their addresses, restarts them through the bootloader round trip and
#              adopts them; a module without a bootloader stays skipped; a foreign
#              board gets at most one 0xB1 probe there, and none on a brain that has
#              saved modules.
#   dev204   - a module of another type at a saved address: other firmware -> not restored,
#              round trip, re-adopted as itself; same firmware -> verify_modules() catches it;
#              check_factory_reset() wipes only after the knob verified.
#
# Run from the repo root:   python -I tools/test_foreign_device.py

import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostfs                   # DEV-441: never the PC's own /data or /wifi.json
hostfs.sandbox()
import io
import os
import sys
import types
import contextlib

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))

board = types.ModuleType("board")
for n in range(29):
    setattr(board, "GP%d" % n, "GP%d" % n)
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


class NoknokDev:
    def __init__(self, uid_hex, mtype):
        self.uid = bytes.fromhex(uid_hex)
        self.type = mtype
        self.address = None          # None = waiting at 0x7F
        self.last_cmd = None
        self.miss_b1 = 0             # GET_VERSION replies to drop (module busy)
        self.armed = False           # a 0xB1 was just written (not a presence ping)
        self.has_bl = True           # answers 0xB0 by going to its bootloader at 0x7E
        self.fw = (2, 3, 0)          # GET_VERSION reply (DEV-204 compares it)
        self.get_id = False          # DEV-21: app answers 0xB4 GET_ID (old apps: zeros)

    def reply(self, buf):
        if self.last_cmd == 0xB4 and self.get_id:
            rec = self.uid + bytes([self.type])
            buf[:10] = (rec + bytes([crc8(rec)]))[:len(buf)]
        elif self.last_cmd == 0xB1:
            if self.miss_b1 and self.armed:
                self.miss_b1 -= 1
                self.armed = False
                raise OSError(19)
            self.armed = False
            buf[:4] = bytes([1] + list(self.fw))[:len(buf)]
        else:
            for i in range(len(buf)):
                buf[i] = 0


class ForeignDev:
    """A non-noknok chip at a fixed address: answers every read with its
    register contents (0x00 / 0x3C...), never the noknok protocol byte."""
    def __init__(self, address, nak_reads=False):
        self.address = address
        self.nak_reads = nak_reads
        self.writes = 0
        self.cmds = []

    def reply(self, buf):
        if self.nak_reads:
            raise OSError(19)
        for i in range(len(buf)):
            buf[i] = 0x3C if i == 0 else 0


PERIPHERAL = {("GP11", "GP10"): 1, ("GP21", "GP20"): 0}
WIRED = {}
OPEN = {}


class FakeBus:
    def __init__(self, scl, sda, frequency=100_000):
        key = (scl, sda)
        if key not in PERIPHERAL:
            raise ValueError("No pull up found on SDA or SCL; check your wiring")
        per = PERIPHERAL[key]
        if per in OPEN:
            raise ValueError("I2C peripheral in use")
        OPEN[per] = self
        self.per = per
        self.devs = WIRED.setdefault(key, [])
        self.pending = None

    def try_lock(self):
        return True

    def unlock(self):
        pass

    def deinit(self):
        OPEN.pop(self.per, None)

    def _at(self, addr):
        for d in self.devs:
            if d.address == addr:
                return d
        return None

    def readfrom_into(self, addr, buf):
        if addr == 0x7E:
            d = self._at(0x7E)
            if d is None:
                raise OSError(19)
            for i in range(len(buf)):
                buf[i] = 0                   # bootloader status: idle, no error
            return
        if addr == 0x7F:
            for d in self.devs:
                if isinstance(d, NoknokDev) and d.address is None:
                    self.pending = d
                    rec = d.uid + bytes([d.type])
                    buf[:10] = rec + bytes([crc8(rec)])
                    return
            raise OSError(19)
        d = self._at(addr)
        if d is None:
            raise OSError(19)
        d.reply(buf)

    def writeto(self, addr, data):
        data = bytes(data)
        if addr == 0x7F:
            if self.pending is None or data[0] != 0x1D:
                raise OSError(19)
            self.pending.address = data[1]
            self.pending = None
            return
        d = self._at(addr)
        if d is None:
            raise OSError(19)
        if addr == 0x7E and isinstance(d, NoknokDev):
            if data and data[0] == 0x05:     # bootloader BOOT: the app restarts at 0x7F
                d.address = None
            return
        if isinstance(d, NoknokDev) and data and data[0] == 0xB0 and d.has_bl:
            d.address = 0x7E                 # app -> bootloader
            return
        if isinstance(d, ForeignDev):
            d.writes += 1
            d.cmds.append(data[0] if data else None)
        else:
            d.last_cmd = data[0] if data else None
            d.armed = d.last_cmd == 0xB1

    def scan(self):
        return sorted(d.address for d in self.devs if d.address and 0x08 <= d.address <= 0x77)


busio = types.ModuleType("busio")
busio.I2C = FakeBus
sys.modules["busio"] = busio

import noknok   # noqa: E402
noknok.time.sleep = lambda s: None

MOD0011 = {"NOKNOK_I2C_SDA": "GP10", "NOKNOK_I2C_SCL": "GP11",
           "NOKNOK_I2C_B_SDA": "GP20", "NOKNOK_I2C_B_SCL": "GP21"}
os.environ.update(MOD0011)
A, B = ("GP11", "GP10"), ("GP21", "GP20")
BUZ, KNOB, LEDB = "cdab67a8bcbdf011", "cdabaaa8bcbd3312", "cdab315428be26be"
HUB = "cdab6e273abc758f"

fails = 0
def check(name, cond, extra=""):
    global fails
    print("  %-66s %s %s" % (name, "PASS" if cond else "FAIL", extra if not cond else ""))
    if not cond:
        fails += 1


def boot(keep_store=True):
    """New VM: buses released, Store re-read; modules keep their addresses
    (a brain reload, not a power cycle) unless power_cycle() was called."""
    for b in list(OPEN.values()):
        b.deinit()
    noknok._pin_config = None
    noknok._store = None
    if not keep_store:
        mc.nvm[:] = bytearray(4096)
    c = noknok.Conductor()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        c.enumerate()
    return c, out.getvalue()


def power_cycle():
    for devs in WIRED.values():
        for d in devs:
            if isinstance(d, NoknokDev):
                d.address = None


def addrs(c):
    return {m._uid_hex: m.address for m in c._registry.values() if m is not None}


# ── skip ──────────────────────────────────────────────────────────────────────
print("skip: addresses where a foreign device answers are never handed out")
WIRED.clear()
oled = ForeignDev(0x08)                        # like an SSD1306, at the first free address
WIRED[A] = [oled, NoknokDev(BUZ, 0x01), NoknokDev(KNOB, 0x02)]
c, log = boot(keep_store=False)
got = addrs(c)
check("two modules found", len(got) == 2, repr(got))
check("...neither got 0x08 (foreign device there)", 0x08 not in got.values(), repr(got))
check("...the log names the skipped address", "device at 0x08 (bus A)" in log, log)
check("...fresh brain: the foreign device got at most one write, a 0xB1 probe (DEV-188)",
      oled.writes <= 1 and set(oled.cmds) <= {0xB1}, "cmds=%r" % oled.cmds)

WIRED.clear()
WIRED[A] = [NoknokDev(BUZ, 0x01)]
WIRED[B] = [ForeignDev(0x08)]                  # on the OTHER bus: same address space
c, log = boot(keep_store=False)
check("foreign device on bus B blocks 0x08 for a bus-A module too",
      addrs(c).get(BUZ) not in (None, 0x08), repr(addrs(c)))

print("nak: ACKs the scan, NAKs reads")
WIRED.clear()
WIRED[A] = [ForeignDev(0x08, nak_reads=True), NoknokDev(BUZ, 0x01)]
c, log = boot(keep_store=False)
check("address still skipped", addrs(c).get(BUZ) not in (None, 0x08), repr(addrs(c)))

# ── phantom ───────────────────────────────────────────────────────────────────
print("phantom: a foreign board on a remembered module's old address")
WIRED.clear()
buz = NoknokDev(BUZ, 0x01)
WIRED[A] = [buz, NoknokDev(KNOB, 0x02)]
c, log = boot(keep_store=False)
old = addrs(c)[BUZ]
check("buzzer enumerated and saved", BUZ in c._state_map(), repr(c._state_map()))
WIRED[A].remove(buz)                           # buzzer unplugged ...
foreign = ForeignDev(old)                      # ... a Qwiic board at its old address
WIRED[A].append(foreign)
c, log = boot()
check("no buzzer object created", not c.buzzer and BUZ not in addrs(c), repr(addrs(c)))
check("...the log says why", "answers but not as a noknok module" in log, log)
check("...the knob still restores at its address", KNOB in addrs(c))
check("...the buzzer's state entry is kept (rescue needs UID -> type)",
      isinstance(c._state_map().get(BUZ), dict), repr(c._state_map().get(BUZ)))
check("...only GET_ID (max 2, DEV-21) + GET_VERSION (max 3) probes reached the foreign chip",
      set(foreign.cmds) <= {0xB1, 0xB4} and foreign.cmds.count(0xB4) <= 2
      and foreign.cmds.count(0xB1) <= 3, repr(foreign.cmds))
new = NoknokDev(LEDB, 0x03)                    # a newcomer must not get that address
WIRED[A].append(new)
c, log = boot()
check("a newcomer does not get the foreign device's address", addrs(c).get(LEDB) not in (None, old),
      repr(addrs(c)))

# ── busy ──────────────────────────────────────────────────────────────────────
print("busy: a real module that misses one GET_VERSION")
WIRED.clear()
buz = NoknokDev(BUZ, 0x01)
WIRED[A] = [buz]
c, log = boot(keep_store=False)
a0 = addrs(c)[BUZ]
buz.miss_b1 = 1
c, log = boot()
check("still restored at its address", addrs(c).get(BUZ) == a0, repr(addrs(c)))
check("...firmware version read", c.buzzer and c.buzzer[0].firmware_version == "2.3.0",
      repr(c.buzzer and c.buzzer[0].firmware_version))

# ── regress ───────────────────────────────────────────────────────────────────
print("regress: noknok-only buses behave as before")
WIRED.clear()
WIRED[A] = [NoknokDev(BUZ, 0x01), NoknokDev(KNOB, 0x02)]
WIRED[B] = [NoknokDev(LEDB, 0x03)]
c, log = boot(keep_store=False)
first = addrs(c)
check("three modules, unique addresses from 0x08",
      len(first) == 3 and sorted(first.values()) == [0x08, 0x09, 0x0A], repr(first))
check("...no 'skipped' line", "address skipped" not in log, log)
c, log = boot()
check("reload: all three restored at the same addresses", addrs(c) == first, repr(addrs(c)))
check("...no 'skipped' line", "address skipped" not in log, log)
power_cycle()
c, log = boot()
check("power cycle: same stable addresses", addrs(c) == first, repr(addrs(c)))

# ── orphan (DEV-188) ──────────────────────────────────────────────────────────
print("orphan: wiped brain, modules kept their addresses (J1 powered)")
import module_flasher                          # noqa: E402
module_flasher.time.sleep = lambda s: None
WIRED.clear()
buz, knob, ledb = NoknokDev(BUZ, 0x01), NoknokDev(KNOB, 0x02), NoknokDev(LEDB, 0x03)
WIRED[A] = [buz, knob]
WIRED[B] = [ledb]
c, log = boot(keep_store=False)
first = addrs(c)
check("setup: three modules enumerated", len(first) == 3, repr(first))
c, log = boot(keep_store=False)                # the wipe: Store empty, modules NOT power-cycled
got = addrs(c)
check("wiped brain adopts all three", len(got) == 3, repr(got) + log)
check("...the log says 'adopted orphan' three times", log.count("adopted orphan") == 3, log)
check("...no 'address skipped' line", "address skipped" not in log, log)
c, log = boot()
check("...reload afterwards: restored, no adoption", addrs(c) == got and "adopted" not in log,
      repr(addrs(c)) + log)

print("orphan: a module without a 0x7E bootloader")
WIRED.clear()
buz, knob = NoknokDev(BUZ, 0x01), NoknokDev(KNOB, 0x02)
WIRED[A] = [buz, knob]
c, log = boot(keep_store=False)
knob.has_bl = False
c, log = boot(keep_store=False)
check("buzzer adopted", BUZ in addrs(c), repr(addrs(c)))
check("...knob not adopted, logged, its address stays skipped",
      KNOB not in addrs(c) and "no bootloader answer" in log and "address skipped" in log, log)

print("orphan: foreign board next to modules")
WIRED.clear()
oled = ForeignDev(0x3C)
WIRED[A] = [NoknokDev(BUZ, 0x01), oled]
c, log = boot(keep_store=False)
check("wiped brain: foreign board got at most one 0xB1 probe",
      oled.writes <= 1 and set(oled.cmds) <= {0xB1}, repr(oled.cmds))
check("...and was never adopted or given an object",
      0x3C not in addrs(c).values() and len(addrs(c)) == 1, repr(addrs(c)))
oled.writes, oled.cmds = 0, []
c, log = boot()                                # brain with saved modules
check("brain with saved modules: foreign board gets NO write", oled.writes == 0, repr(oled.cmds))

# ── DEV-204: a different module at a saved address ────────────────────────────
print("dev204: PicoHub-like module on a saved Knob address (other firmware)")
WIRED.clear()
knob, hub = NoknokDev(KNOB, 0x02), NoknokDev(HUB, 0x07)
hub.fw = (0, 3, 1)
WIRED[A] = [knob, hub]
c, log = boot(keep_store=False)
first = addrs(c)
check("setup: knob + hub enumerated, fw saved", len(first) == 2
      and c._state_map()[KNOB].get("fw") == "2.3.0", repr(c._state_map()))
ka, ha = first[KNOB], first[HUB]
WIRED[A].remove(knob)                          # the knob is gone ...
hub.address = ka                               # ... and the hub sits on the knob's saved address
c, log = boot()
check("hub NOT restored as the knob", not c.knob, repr(addrs(c)))
check("...[MODULE] mismatch logged", "[MODULE]" in log and "not restored" in log, log)
check("...hub re-enumerated as itself (round trip)", c.picohub is not None
      and c.picohub._uid_hex == HUB, repr(addrs(c)) + log)

print("dev204: same firmware, swapped type (restore cannot tell) -> verify_modules catches it")
WIRED.clear()
knob, ledb = NoknokDev(KNOB, 0x02), NoknokDev(LEDB, 0x03)
WIRED[A] = [knob, ledb]
c, log = boot(keep_store=False)
first = addrs(c)
knob.address, ledb.address = first[LEDB], first[KNOB]   # swapped, both report fw 2.3.0
c, log = boot()
check("restore (version only) still builds a knob object", len(c.knob) == 1, repr(addrs(c)))
check("...that knob is not verified", not getattr(c.knob[0], "_verified", False))
out = io.StringIO()
with contextlib.redirect_stdout(out):
    ok = c.verify_modules(c.knob + c.ledbutton)   # all pressables, as the reset paths do
check("verify_modules: both re-enumerate as themselves, knob = its own UID",
      ok and c.knob and c.knob[0]._uid_hex == KNOB and c.knob[0]._verified, out.getvalue())

print("dev204: an impostor that cannot round-trip fails verification")
WIRED.clear()
knob = NoknokDev(KNOB, 0x02)
WIRED[A] = [knob]
c, log = boot(keep_store=False)
ka = addrs(c)[KNOB]
WIRED[A].remove(knob)
imp = NoknokDev(LEDB, 0x03)
imp.address, imp.has_bl = ka, False            # same fw, no bootloader: restore takes it
WIRED[A].append(imp)
c, log = boot()
out = io.StringIO()
with contextlib.redirect_stdout(out):
    ok = c.verify_modules(c.knob)
check("verify_modules False and [MODULE] logged (its button is ignored: no reset)",
      not ok and "[MODULE]" in out.getvalue(), out.getvalue())

print("dev204: check_factory_reset only wipes after the knob verified")
calls = []
class St:
    pressed = True
c._do_factory_reset = lambda: calls.append("reset")
c._reset_feedback = lambda warn: None
c.knob = [noknok.NoknokKnob(c.i2c, address=ka)]          # an unverified knob object
c.knob[0]._uid_hex, c.knob[0].i2c_bus = KNOB, "A"
def hold6(c):
    """Press, then pretend the press started 6 s ago, press again (no clock patching:
    enumerate() inside verify_modules() needs a running clock)."""
    with contextlib.redirect_stdout(io.StringIO()):
        c.check_factory_reset(St())
        c._reset_hold_start -= 6.0
        c.check_factory_reset(St())
hold6(c)
check("impostor knob held 6 s: NO factory reset", calls == [], repr(calls))
WIRED.clear()
real = NoknokDev(KNOB, 0x02)
WIRED[A] = [real]
c, log = boot(keep_store=False)
c._do_factory_reset = lambda: calls.append("reset")
c._reset_feedback = lambda warn: None
hold6(c)
check("real (verified) knob held 6 s: factory reset", calls == ["reset"], repr(calls))

print("dev204: a PicoHub round trip ends in ONE hard reset (fresh USB host), a knob round trip not")
_orig_pins, _orig_hr = noknok.pins, noknok.hard_reset
resets = []
noknok.pins = lambda g: ("GP0", "GP1") if g == "usb" else _orig_pins(g)
noknok.hard_reset = lambda *a, **k: resets.append("hard")
WIRED.clear()
knob, hub = NoknokDev(KNOB, 0x02), NoknokDev(HUB, 0x07)
hub.fw = (0, 3, 1)
WIRED[A] = [knob, hub]
c, log = boot(keep_store=False)
first = addrs(c)
knob.address, hub.address = first[HUB], first[KNOB]      # swapped on the bus
resets.clear()
c, log = boot()
check("swap incl. the PicoHub: exactly one hard reset after the save", resets == ["hard"],
      repr(resets) + log)
check("...the saved state is already corrected before it",
      c._state_map()[HUB]["address"] == hub.address and c._state_map()[KNOB]["address"] == knob.address,
      repr(c._state_map()))
resets.clear()
c, log = boot()
check("...next boot: restored normally, no reset (no loop)", resets == [] and "[MODULE]" not in log,
      repr(resets) + log)
WIRED.clear()
knob, ledb = NoknokDev(KNOB, 0x02), NoknokDev(LEDB, 0x03)
ledb.fw = (2, 4, 1)
WIRED[A] = [knob, ledb]
c, log = boot(keep_store=False)
first = addrs(c)
knob.address, ledb.address = first[LEDB], first[KNOB]
resets.clear()
c, log = boot()
check("swap without the PicoHub: re-adopted, no hard reset", resets == [] and "[MODULE]" in log
      and len(addrs(c)) == 2, repr(resets) + log)
noknok.pins, noknok.hard_reset = _orig_pins, _orig_hr

# ── DEV-21: identity read (0xB4 GET_ID) ───────────────────────────────────────
def new_fw(d, ver):
    d.get_id, d.fw = True, ver
    return d


print("dev21: identify() reads 0xB4, rejects old apps' zeros and foreign chips")
WIRED.clear()
knob = new_fw(NoknokDev(KNOB, 0x02), (2, 4, 0))
old = NoknokDev(LEDB, 0x03)                       # LED Button on 2.3.0: answers 0xB4 with zeros
foreign = ForeignDev(0x40)
WIRED[A] = [knob, old, foreign]
c, log = boot(keep_store=False)
bus = c._bus("A")
check("new app: identify -> (uid, type)", c.identify(addrs(c)[KNOB], bus) == (KNOB, 0x02),
      repr(c.identify(addrs(c)[KNOB], bus)))
check("old app (zeros, CRC 0 matches): None", c.identify(addrs(c)[LEDB], bus) is None)
check("foreign chip: None", c.identify(0x40, bus) is None)

print("dev21: restore with new firmware")
WIRED.clear()
knob = new_fw(NoknokDev(KNOB, 0x02), (2, 4, 0))
buz = new_fw(NoknokDev(BUZ, 0x01), (3, 6, 0))
WIRED[A] = [knob, buz]
c, log = boot(keep_store=False)
first = addrs(c)
c, log = boot()
check("same UIDs answer 0xB4: both restored at their addresses", addrs(c) == first,
      repr(addrs(c)) + log)
check("...firmware version read", c.knob and c.knob[0].firmware_version == "2.4.0",
      repr(c.knob and c.knob[0].firmware_version))

print("dev21: foreign board on the address of a module saved with 0xB4 firmware")
WIRED[A].remove(buz)
foreign = ForeignDev(first[BUZ])
WIRED[A].append(foreign)
c, log = boot()
check("no buzzer object", not c.buzzer and BUZ not in addrs(c), repr(addrs(c)))
check("...it got 0xB4 only, no 0xB1 (silence = not it)", foreign.cmds
      and set(foreign.cmds) == {0xB4}, repr(foreign.cmds))
check("...[MODULE] event names it", "[MODULE]" in log and "not as a noknok module" in log, log)

print("dev21: stale entry - another noknok module (same type, same firmware) on a saved address")
WIRED.clear()
k1 = new_fw(NoknokDev(KNOB, 0x02), (2, 4, 0))
WIRED[A] = [k1]
c, log = boot(keep_store=False)
ka = addrs(c)[KNOB]
WIRED[A].remove(k1)
OTHER = "cdab0102030405ff"
k2 = new_fw(NoknokDev(OTHER, 0x02), (2, 4, 0))   # a second knob, same fw, sits on ka
k2.address = ka
WIRED[A].append(k2)
c, log = boot()
check("not restored under the saved UID", KNOB not in addrs(c), repr(addrs(c)) + log)
check("...re-enumerated as itself", addrs(c).get(OTHER) is not None and c.knob
      and c.knob[0]._uid_hex == OTHER, repr(addrs(c)) + log)
check("...[MODULE] 'another noknok module' logged", "another noknok module" in log, log)

print("dev21: mixed bus - old firmware + new firmware")
WIRED.clear()
knob = new_fw(NoknokDev(KNOB, 0x02), (2, 4, 0))
ledb = NoknokDev(LEDB, 0x03)                      # 2.3.0, no 0xB4
buz = new_fw(NoknokDev(BUZ, 0x01), (3, 6, 0))
WIRED[A] = [knob, ledb]
WIRED[B] = [buz]
c, log = boot(keep_store=False)
first = addrs(c)
check("enumerates all three", len(first) == 3, repr(first))
c, log = boot()
check("reload: all three restored (old one via 0xB1)", addrs(c) == first and "[MODULE]" not in log,
      repr(addrs(c)) + log)

print("dev21: rescue asks 0xB4 at 0x7E only for an unknown UID from a new stage-1")


class FakeFlasher:
    def __init__(self, uid, ver):
        self.uid, self.ver, self.flashed = uid, ver, None

    def get_version(self):
        return self.ver

    def get_uid(self):
        return self.uid

    def flash(self, image, runtime_addr=None):
        self.flashed = image


class IdBus:
    """Records what reaches 0x7E; answers 0xB4 like a DEV-22 stage-1."""
    def __init__(self, uid, mtype):
        self.cmds, self.uid, self.type, self.last = [], bytes.fromhex(uid), mtype, None

    def try_lock(self):
        return True

    def unlock(self):
        pass

    def writeto(self, addr, data):
        self.cmds.append((addr, bytes(data)[0]))
        self.last = bytes(data)[0]

    def readfrom_into(self, addr, buf):
        rec = self.uid + bytes([self.type])
        buf[:10] = (rec + bytes([crc8(rec)]))[:len(buf)]


NEVER = "cdab99887766554f"
images = []
lines = []
CASES = (  # (0xB1 reply = proto, maj, min, patch, layout), type at 0x7E, expected mf key / None
    ("V003 stage-1 1.3.0 (layout 2)", (1, 1, 3, 0, 2), 0x02, "knob"),
    ("V003 stage-1 1.2.0 (layout 2)", (1, 1, 2, 0, 2), 0x02, None),
    ("X035 stage-1 1.1.0 (layout 3, PicoHub; dropped, noknok 1.39)", (1, 1, 1, 0, 3), 0x07, None),
    ("X035 stage-1 1.0.0 (layout 3)", (1, 1, 0, 0, 3), 0x07, None),
    ("unknown layout 9, stage-1 2.0.0", (1, 2, 0, 0, 9), 0x02, None),
)
for name, ver, mtype, want in CASES:
    b = IdBus(NEVER, mtype)
    f = FakeFlasher(NEVER, ver)
    r = c._rescue_on(f, (0, 0), "A", lambda e: images.append(e["type"]) or b"img", lines.append, b)
    sent_b4 = any(cmd == 0xB4 for _, cmd in b.cmds)
    if want:
        check("%s: never-seen UID identified via 0xB4 -> %s app pushed" % (name, want),
              r["action"] == "reflashed" and r["type"] == want and sent_b4, repr(r) + repr(lines))
    else:
        check("%s: no 0xB4 sent, 'unknown UID' as before" % name,
              r["action"] == "none" and r["detail"] == "unknown UID" and not sent_b4, repr(r))

print("\n%s (%d failure%s)" % ("PASS" if not fails else "FAIL", fails, "" if fails == 1 else "s"))
sys.exit(1 if fails else 0)
