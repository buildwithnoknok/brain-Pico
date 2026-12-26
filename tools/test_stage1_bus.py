# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_stage1_bus.py - DEV-316, tier S (host Python, no hardware).
#
# Reproduces the v1.5.0 gate failure of the brain's daily stage-1 pass
# (_stage1_pass -> Conductor.stage1_update -> ModuleFlasher.flash_stage1) and
# proves the fix. Real noknok_main._stage1_pass, real Conductor.stage1_update /
# _entry_bus / _remember_bl, real ModuleFlasher; only the I2C buses, the modules
# and the clock are fakes. A fake V003 module speaks the stage-1 protocol:
# 0xB0 at its runtime address -> 0x7E; ERASE / WRITE_CHUNK / VERIFY_STAGE1 /
# BOOT -> gone for a few polls (stage-0 copying) -> new stage-1 at 0x7E;
# VERIFY + BOOT -> back at its runtime address.
#
#   1. bus B module (the gate's Buzzer 0x0C / Knob 0x0A / LED Button 0x0D):
#      before the fix the 0xB0 went to bus A (entry had no "i2c_bus", so
#      _entry_bus fell back to A) and the pass failed with
#      "bootloader did not appear at 0x7E" after 2 s, module untouched.
#   2. bus A module (the gate's Buzzer 0x08 / Display 0x0B): passes before and after.
#   3. DEV-147: a module that misses the first 0xB0 - flash_stage1 now asks twice.
#   4. _entry_bus: an entry without "i2c_bus" resolves the module's own bus by UID.
#
# Run from the repo root:   python -I tools/test_stage1_bus.py
# Exit code 0 = all pass. With the pre-fix files it prints the FAILs of case 1/3/4.

import os
import sys
import types

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


for name in ("busio", "board", "digitalio", "socketpool", "ssl", "adafruit_requests"):
    stub(name)
stub("microcontroller", nvm=bytearray(4096), cpu=types.SimpleNamespace(uid=bytes(range(8)), temperature=25.0))
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=_Any())
stub("adafruit_connection_manager", get_radio_socketpool=lambda r: object(),
     get_radio_ssl_context=lambda r: object())
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")


# ── fake clock: sleep() advances monotonic(), so 2 s timeouts cost nothing ──
class Clock:
    t = 1000.0
    @classmethod
    def monotonic(cls):
        cls.t += 0.0005          # every poll costs a little bus time
        return cls.t
    @classmethod
    def sleep(cls, s):
        cls.t += s

fake_time = types.SimpleNamespace(monotonic=Clock.monotonic, sleep=Clock.sleep,
                                  time=lambda: 0, localtime=lambda *a: None)

import module_flasher as mf   # noqa: E402  (real file)
mf.time = fake_time
import noknok                  # noqa: E402  (real file)
noknok.time.sleep = lambda s: None

src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read().rstrip()
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)

fails = 0
def check(name, cond, extra=""):
    global fails
    print("  %-66s %s %s" % (name, "PASS" if cond else "FAIL", extra if not cond else ""))
    if not cond:
        fails += 1


# ── fake I2C world ───────────────────────────────────────────────────────────
class FakeBus:
    def __init__(self, name):
        self.name, self.devs, self.log = name, [], []
    def try_lock(self): return True
    def unlock(self): pass
    def _dev(self, addr):
        for d in self.devs:
            d.tick(addr)
        for d in self.devs:
            if d.claims(addr):
                return d
        return None
    def writeto(self, addr, data):
        d = self._dev(addr)
        self.log.append(("w", addr, bytes(data[:1]), d is not None))
        if d is None:
            raise OSError(19)            # NACK: nobody at that address on THIS bus
        d.write(addr, bytes(data))
    def readfrom_into(self, addr, buf):
        d = self._dev(addr)
        if d is None:
            raise OSError(19)
        d.read(addr, buf)


class FakeV003:
    """A V003 module on stage-1 `s1`, app running at `addr`."""
    def __init__(self, addr, s1=(1, 1, 2, 0, 2), miss_b0=0):
        self.protection = b"\xB5\x01\xFE"        # DEV-359: 0xB5 answer, not read-protected
        self.addr, self.s1, self.miss_b0 = addr, s1, miss_b0
        self.mode = "app"                 # app | bl | installing
        self.armed = self.app_valid = False
        self.countdown = 0
        self.reply = None
        self.status = [mf.ST_IDLE, 0]
        self.b0_seen = 0
    def claims(self, addr):
        return (self.mode == "app" and addr == self.addr) or (self.mode == "bl" and addr == mf.BL_ADDR)
    def tick(self, addr):
        if self.mode == "installing" and addr == mf.BL_ADDR:
            self.countdown -= 1
            if self.countdown <= 0:       # stage-0 done: the NEW stage-1 answers
                self.mode, self.s1, self.armed = "bl", self.new_s1, False
                self.status = [mf.ST_IDLE, 0]
    def write(self, addr, data):
        c = data[0]
        if self.mode == "app":
            if c == mf.APP_CMD_ENTER:
                self.b0_seen += 1
                if self.b0_seen > self.miss_b0:
                    self.mode, self.status = "bl", [mf.ST_IDLE, 0]
            elif c == 0xB5:
                self.reply = self.protection
            return
        if c == mf.CMD_GET_VERSION:
            self.reply = bytes(self.s1)
        elif c == mf.CMD_ERASE:
            self.app_valid = False; self.status = [mf.ST_READY, 0]
        elif c == mf.CMD_WRITE:
            self.status = [mf.ST_READY, 0]
        elif c == mf.CMD_VERIFY_STAGE1:
            self.armed = True; self.status = [mf.ST_READY, 0]
        elif c == mf.CMD_VERIFY:
            self.app_valid = True; self.status = [mf.ST_READY, 0]
        elif c == mf.CMD_BOOT:
            if self.armed:
                self.mode, self.countdown = "installing", 5
                self.new_s1 = (1, 1, 3, 0, 2)
            elif self.app_valid:
                self.mode = "app"
    def read(self, addr, buf):
        src = self.reply if self.reply is not None else bytes(self.status)
        self.reply = None
        for i in range(len(buf)):
            buf[i] = src[i] if i < len(src) else 0


class Mod:
    def __init__(self, uid, addr, bus):
        self._uid_hex, self.address, self.i2c_bus = uid, addr, bus
        self.bootloader = (1, 1, 2, 0, 2)


class Rig(noknok.Conductor):
    """Two buses (MOD-0011: A = GP10/11, B = GP20/21), modules from `mods`."""
    _FW_GROUPS = (("buzzer", "buzzer"),)
    def __init__(self, mods):
        self.i2c, self.i2c_b = FakeBus("A"), FakeBus("B")
        self._registry, self._bl_seen = {}, {}
        self.buzzer = []
        for uid, addr, bus, dev in mods:
            m = Mod(uid, addr, bus)
            self._registry[uid] = m
            self.buzzer.append(m)
            (self.i2c if bus == "A" else self.i2c_b).devs.append(dev)
    def by_uid(self, uid):
        return self._registry.get(uid)
    def enumerate(self, *a, **k):
        return list(self._registry.values())
    def _save_state(self, filename=None):
        pass


# ── the pass's cache, as in test_rescue_paths.py ─────────────────────────────
S1_PUB = {2: {"version": "1.3.0", "layout": 2, "url": "x", "size": 1, "crc32": "0"}}
IMG = {"stage1_2": (b"\x11" * 3504, {"version": "1.3.0"}),
       "buzzer": (b"\x22" * 3048, {"version": "3.6.0", "layout": 2})}
def cache_read(key):
    if key not in IMG:
        raise ValueError("no cached image for %r" % key)
    return IMG[key]
ns["_cache_read"] = cache_read
ns["_cache_meta"] = lambda key: IMG[key][1] if key in IMG else None
ns["_cache_paths"] = lambda key: (key, key + ".json")
stub("noknok_fetch", open_cached=lambda path, meta: IMG[path][0])
logs, events = [], []
ns["log"] = lambda m: logs.append(str(m))
ns["event"] = lambda m: events.append(str(m))


def run_pass(mods):
    logs.clear(); events.clear(); ns["_field_alerts"].clear()
    rig = Rig(mods)
    ns["_stage1_pass"](rig, S1_PUB)
    return rig


# ── 1. bus B ─────────────────────────────────────────────────────────────────
print("DEV-316 case 1: module on bus B (gate: Buzzer 0x0C, Knob 0x0A, LED Button 0x0D)")
devA, devB = FakeV003(0x08), FakeV003(0x0C)
rig = run_pass([("uidA", 0x08, "A", devA), ("uidB", 0x0C, "B", devB)])
okB = [e for e in events if "uidB" in e and " OK " in e]
check("bus B module: stage-1 1.2.0 -> 1.3.0 OK, app restored", bool(okB),
      "events=%r logs=%r" % (events, [l for l in logs if "uidB" in l]))
check("bus B module ends on stage-1 1.3.0, app running", devB.s1[:4] == (1, 1, 3, 0) and devB.mode == "app",
      "s1=%r mode=%s" % (devB.s1, devB.mode))
check("no 0xB0 for 0x0C was sent on bus A",
      not any(w == ("w", 0x0C, b"\xb0", False) for w in rig.i2c.log),
      [w for w in rig.i2c.log if w[1] == 0x0C])
check("no field alert", not ns["_field_alerts"], ns["_field_alerts"])

# ── 2. bus A control ────────────────────────────────────────────────────────
print("\nDEV-316 case 2: module on bus A (gate: Buzzer 0x08, Display 0x0B - passed)")
check("bus A module: OK", any("uidA" in e and " OK " in e for e in events), events)
check("bus A module ends on 1.3.0, app running", devA.s1[:4] == (1, 1, 3, 0) and devA.mode == "app")

# ── 3. DEV-147: first 0xB0 missed ───────────────────────────────────────────
print("\nDEV-316 case 3: module misses the first 0xB0 (DEV-147, seen 2-3 in 12 passes)")
devM = FakeV003(0x08, miss_b0=1)
run_pass([("uidM", 0x08, "A", devM)])
check("stage-1 update still OK (0xB0 asked a second time)",
      any("uidM" in e and " OK " in e for e in events), events)
check("0xB0 sent exactly twice", devM.b0_seen == 2, "b0_seen=%d" % devM.b0_seen)

devN = FakeV003(0x08, miss_b0=5)          # never enters: must fail cleanly, module untouched
run_pass([("uidN", 0x08, "A", devN)])
check("module that never enters: FAIL reported, alert queued",
      any("uidN" in e and "FAIL" in e for e in events) and ns["_field_alerts"], events)
check("...and it is left running its app on stage-1 1.2.0",
      devN.mode == "app" and devN.s1[:4] == (1, 1, 2, 0))

# ── 4. _entry_bus resolves the module's own bus ─────────────────────────────
print("\nDEV-316 case 4: an entry without i2c_bus (bench scripts, older callers)")
rig = Rig([("uidB", 0x0C, "B", FakeV003(0x0C))])
bus = rig._entry_bus({"bus": "i2c", "address": 0x0C, "uid": "uidB"})
check("_entry_bus({uid of a bus-B module}) -> bus B", bus is rig.i2c_b, getattr(bus, "name", bus))
bus = rig._entry_bus({"bus": "i2c", "address": 0x08, "uid": "unknown"})
check("unknown UID, no i2c_bus -> bus A (unchanged default)", bus is rig.i2c)
bus = rig._entry_bus({"bus": "i2c", "address": 0x0C, "uid": "uidB", "i2c_bus": "A"})
check("explicit i2c_bus wins", bus is rig.i2c)

# -- 5. review additions (Sue): same address on both buses, other callers, error text --
print("\nDEV-316 case 5: the SAME runtime address on bus A and bus B (UID decides the bus)")
dA, dB = FakeV003(0x0A), FakeV003(0x0A)
rig = run_pass([("uidA2", 0x0A, "A", dA), ("uidB2", 0x0A, "B", dB)])
check("both modules at 0x0A updated, each on its own bus",
      dA.s1[:4] == (1, 1, 3, 0) and dB.s1[:4] == (1, 1, 3, 0) and dA.mode == dB.mode == "app",
      "A=%r/%s B=%r/%s" % (dA.s1, dA.mode, dB.s1, dB.mode))
check("each module saw exactly one 0xB0", dA.b0_seen == 1 and dB.b0_seen == 1,
      "A=%d B=%d" % (dA.b0_seen, dB.b0_seen))
bus = rig._entry_bus({"bus": "i2c", "address": 0x0A, "uid": "uidB2"})
check("bus-less entry, address shared with bus A: UID resolves bus B", bus is rig.i2c_b)

print("\nDEV-316 case 6: stage1_update() / bootloader_version() called WITHOUT i2c_bus (bench scripts)")
dX = FakeV003(0x0C); dX.app_valid = True      # a healthy module: BOOT goes back to its app
rig = Rig([("uidX", 0x0C, "B", dX)])
ent = {"bus": "i2c", "address": 0x0C, "uid": "uidX", "type": "buzzer"}
try:
    ver = rig.bootloader_version(dict(ent))
    check("bootloader_version() reaches the bus-B module, app running again",
          ver is not None and dX.mode == "app", "ver=%r mode=%s" % (ver, dX.mode))
except Exception as e:
    check("bootloader_version() reaches the bus-B module, app running again", False, repr(e))
res = None
try:
    res = rig.stage1_update(dict(ent), b"\x11" * 3504, app_image=b"\x22" * 3048)
except Exception as e:
    res = repr(e)
check("stage1_update() without i2c_bus: module on 1.3.0, app running",
      dX.s1[:4] == (1, 1, 3, 0) and dX.mode == "app", "s1=%r mode=%s res=%r" % (dX.s1, dX.mode, res))

print("\nDEV-316 case 7: error text and time budget of enter_and_wait()")
import time as _t
dZ = FakeV003(0x0C, miss_b0=9)
rigz = Rig([("uidZ", 0x0C, "B", dZ)])
fl = mf.ModuleFlasher(rigz.i2c)                    # wrong bus on purpose: nobody ACKs
t0 = _t.monotonic()
try:
    fl.enter_and_wait(0x0C); msg = ""
except mf.FlashError as e:
    msg = str(e)
dt = _t.monotonic() - t0
check("wrong bus: 'NOT acknowledged' in the error", "NOT acknowledged" in msg, msg)
check("wrong bus: gives up after about 2 x (0.2 + 2.0) s", dt < 5.0, "%.1f s" % dt)
fl = mf.ModuleFlasher(rigz.i2c_b)                  # right bus, module ACKs but never enters
try:
    fl.enter_and_wait(0x0C); msg = ""
except mf.FlashError as e:
    msg = str(e)
check("right bus, ACKed but never enters: 'ACKed' (not NOT) in the error",
      "ACKed" in msg and "NOT" not in msg, msg)

# -- 8. DEV-359: only a module that says "not read-protected" gets a stage-1 ------
print("\nDEV-359: read-protected or unknown -> no stage-1, module not touched")
ns["events"] = lambda: list(events)                # the event history
import noknok_alerts                                # noqa: E402  (real file)
codes = lambda: noknok_alerts.codes(events)
CASES = (("read-protected", b"\xB5\x02\xFD", "on"),
         ("old app, answers its normal read", b"\x00\x00\x00", None),
         ("old app, zeros after its status", None, None),
         ("complement wrong", b"\xB5\x01\x01", None),
         ("unknown state byte", b"\xB5\x03\xFC", None),
         ("all ones", b"\xFF\xFF\xFF", None))
for bus_name, addr in (("A", 0x08), ("B", 0x0C)):
    for name, reply, want in CASES:
        d = FakeV003(addr)
        d.protection = reply
        rig = run_pass([("uidP", addr, bus_name, d)])
        ent = {"bus": "i2c", "address": addr, "uid": "uidP", "type": "buzzer", "i2c_bus": bus_name}
        check("bus %s, %s: no 0xB0, old stage-1, app running" % (bus_name, name),
              d.b0_seen == 0 and d.s1[:4] == (1, 1, 2, 0) and d.mode == "app", (d.b0_seen, d.s1, d.mode))
        check("  ...customer alert only for 'protected'",
              len(ns["_field_alerts"]) == (want == "on") and codes() == (["E11"] if want == "on" else []),
              (ns["_field_alerts"], codes()))
        check("  ...flash_protection() = %r, the reason is logged" % want,
              rig.flash_protection(ent) == want
              and any(("is read-protected" if want == "on" else "protection unknown") in l
                      for l in events + logs), (events, logs))
        check("  ...only 'protected' goes into the event history", len(events) == (want == "on"), events)
        try:
            rig.stage1_update(dict(ent), b"\x11" * 3504, app_image=b"\x22" * 3048)
            raised = False
        except ValueError:
            raised = True
        check("  ...stage1_update() called directly refuses too", raised and d.b0_seen == 0)

d = FakeV003(0x08)
d.protection = b"\xB5\x02\xFD"
rig = run_pass([("uidP", 0x08, "A", d)])
ns["_stage1_pass"](rig, S1_PUB)
check("next day, same version: no second event line, no second cue, E11 stays",
      len(events) == 1 and len(ns["_field_alerts"]) == 1 and codes() == ["E11"], events)
S1_PUB[2]["version"] = IMG["stage1_2"][1]["version"] = "1.4.0"
ns["_stage1_pass"](rig, S1_PUB)
check("a newer stage-1 is published: one more line and cue", len(events) == 2 and "1.4.0" in events[-1]
      and len(ns["_field_alerts"]) == 2, events)
S1_PUB[2]["version"] = IMG["stage1_2"][1]["version"] = "1.3.0"

rig.update_module({"bus": "i2c", "address": 0x08, "uid": "uidP", "type": "buzzer"}, b"\x22" * 3048)
check("app update of the read-protected module still runs", d.b0_seen == 1 and d.mode == "app"
      and d.app_valid and d.s1[:4] == (1, 1, 2, 0), (d.b0_seen, d.mode, d.app_valid))
events.append("[FW]    buzzer uid=uidP bus=i2c  3.5.0 -> 3.6.0  OK (verified 3.6.0)")
ns["_field_alerts"].clear()
ns["_stage1_pass"](rig, S1_PUB)
check("an app update took E11 away: the next pass brings it back, without a cue",
      codes() == ["E11"] and not ns["_field_alerts"], (events, ns["_field_alerts"]))
d.protection = b"\xB5\x01\xFE"                    # opened with a clamp meanwhile
ns["_stage1_pass"](rig, S1_PUB)
check("protection gone: asked live, so the stage-1 goes out now", d.s1[:4] == (1, 1, 3, 0), d.s1)
ns["_stage1_pass"](rig, S1_PUB)
n = len(events)
ns["_stage1_pass"](rig, S1_PUB)
check("  ...and the next pass clears E11, with one line only", codes() == [] and len(events) == n, events)

rig = Rig([("uidP", 0x08, "A", FakeV003(0x08))])
check("module without an address (in its bootloader): unknown",
      rig.flash_protection({"bus": "i2c", "address": None, "uid": "uidP"}) is None)
check("nobody at the address: unknown",
      rig.flash_protection({"bus": "i2c", "address": 0x44, "uid": "gone"}) is None)

print("\n%s - %d failure(s)" % ("ALL PASS" if not fails else "FAILED", fails))
sys.exit(1 if fails else 0)
