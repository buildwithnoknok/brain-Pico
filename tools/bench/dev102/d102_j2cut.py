# SPDX-License-Identifier: MIT
# Copyright (c) noknok
#
# d102_j2cut.py (DEV-102 bench, runs ON THE PICO via pico.py run): cut the PicoHub's J2
# (USB host port VBUS) with the X035's CYCLE_RAIL (0x21, rail 2) at the given times after
# start, i.e. a power cut for every USB module behind J2. MOD-0011 must already have its
# address (normally after code.py ran): CFG["x035"] (default 0x30), bus A GP11/GP10.
#   CFG = {"cuts": [[delay_s, off_ms], ...], "x035": 0x30}
CFG = {}
import time
import board
import busio
i2c = busio.I2C(board.GP11, board.GP10, frequency=100000)
while not i2c.try_lock():
    pass
x = CFG.get("x035", 0x30)
print("bus A scan", [hex(a) for a in i2c.scan()])
t0 = time.monotonic()
for delay, off in CFG.get("cuts", [[0, 2000]]):
    while time.monotonic() - t0 < delay:
        time.sleep(0.05)
    i2c.writeto(x, bytes([0x21, 2, off & 0xFF, off >> 8, 0x5A]))
    print("t=%.1f s: J2 off for %d ms" % (time.monotonic() - t0, off))
i2c.unlock()
