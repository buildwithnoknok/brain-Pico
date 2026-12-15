# SPDX-License-Identifier: MIT
# d102_cuthold.py (DEV-102 bench (c), ON THE PICO): while the 16x counts its IWDG strikes with the hang app,
# cut the PicoHub J2 rail (CYCLE_RAIL 0x21, rail 2) at the given times, then hold until CFG["s"] and hard-reset.
CFG = {}
import time, board, busio, microcontroller
t0 = time.monotonic()
i2c = busio.I2C(board.GP11, board.GP10, frequency=100000)
while not i2c.try_lock():
    pass
x = CFG.get("x035", 0x08)
print("bus A", [hex(a) for a in i2c.scan()])
for delay, off in CFG["cuts"]:
    while time.monotonic() - t0 < delay:
        time.sleep(0.05)
    i2c.writeto(x, bytes([0x21, 2, off & 0xFF, off >> 8, 0x5A]))
    print("t=%.1f s: J2 off for %d ms" % (time.monotonic() - t0, off))
i2c.unlock()
i2c.deinit()
while time.monotonic() - t0 < CFG.get("s", 35):
    time.sleep(0.1)
print("hard reset")
microcontroller.reset()
