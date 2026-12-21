# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev388_shared.py - DEV-388: provoke "two modules take one address" on real modules, without
# a power cycle. Run on the Pico:  pico.py run bench_dev388_shared.py 900
# HUB = False: each round restarts every I2C module except the PicoHub. HUB = True: the PicoHub too
# (its restart drops the USB port, so the library must ask for a hard reset: "resets"). They
# all knock at 0x7F again, then searches with every ASSIGN sent 150 ms late: more modules
# are listening by then. Arm "old" = without the address check, arm "new" = with it.
# The Store (nvm) is put back at the end; hard-reset or power-cycle the rig afterwards.
import gc
import time
import microcontroller
import noknok

ROUNDS = 12
HUB = False
ARMS = ("old", "new")
C = noknok.Conductor
real_write, real_check = C._write, C._check_assigned
delay = [0.0]


def slow_write(self, address, data, i2c=None):
    if address == self.ENUM_ADDR and delay[0]:
        time.sleep(delay[0])
    return real_write(self, address, data, i2c)


C._write = slow_write
backup = bytes(microcontroller.nvm[:])
print("noknok", noknok.__version__)
resets = []
noknok.hard_reset = lambda *a, **k: resets.append(1)   # count it, do not reset mid-run
want = noknok._active_expected(noknok.active_set(), "i2c")
c = C()
c.enumerate()
hub = [m.address for m in c._registry.values() if type(m).__name__ == "NoknokPicoHub"]
print("expected:", len(want), "modules")


def restart_all():
    for name, bus in c._buses():
        for a in c._scan(bus):
            if 0x08 <= a <= 0x4F and (HUB or a not in hub):
                c._adopt_orphan(a, bus, name)


def truth():
    """What really sits on the buses: address -> uid (None = garbled answer)."""
    out = {}
    for name, bus in c._buses():
        for a in c._scan(bus):
            if 0x08 <= a <= 0x4F:
                who = c.identify(a, bus)
                out[a] = who[0] if who else None
    return out


try:
    for arm in ARMS:
        C._check_assigned = (lambda *a: None) if arm == "old" else real_check
        good = 0
        for r in range(ROUNDS):
            for _ in range(3):                  # a garbled round trip can leave one behind
                restart_all()
            c._registry.clear()
            c._unknown.clear()
            c.picohub = None if HUB else c.picohub
            c._roundtrips = 0                   # our own restarts do not count
            del resets[:]
            if HUB:                             # unserved modules knock again at random
                time.sleep(3 + 0.23 * r)        # intervals: far more overlaps, all pairs
            delay[0] = 0.15
            t = time.monotonic()
            n = c.enumerate()
            dt = time.monotonic() - t
            delay[0] = 0.0
            real = truth()
            ok = (set(c._registry) == set(want) and all(
                real.get(m.address) == u for u, m in c._registry.items()))
            good += ok
            print("ROUND %s %d %s n=%d %.1fs resets=%d real=%r" % (
                arm, r + 1, "OK" if ok else "BAD", n, dt, len(resets), real))
            gc.collect()
        print("RESULT %s: %d/%d complete" % (arm, good, ROUNDS))
finally:
    microcontroller.nvm[:] = backup
    print("Store restored")
