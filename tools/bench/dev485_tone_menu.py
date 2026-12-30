# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# dev485_tone_menu.py - DEV-485: every alarm tone can be chosen on a real brain, no hands. Runs ON the brain with Knob,
# LED Button, Buzzer, Display and LEDs 16x: a scripted knob opens the menu "Tone" and turns through all six (26 s).
#   python3 tools/pico.py put <poc>/scripts/smart_alarm_core.mpy /data/smart_alarm_core.mpy
#   python3 tools/pico.py run tools/bench/dev485_tone_menu.py 60
# PASS = the six names in "SHOW m_value" and "RESULT END without a crash". Delete the .mpy and reset the brain afterwards.
import time, sys, gc
import noknok
from noknok import NoknokKnob
t0 = [None]
class R:
    def __init__(s, d, p): s.delta = d; s.pressed = p; s.position = 0; s.is_pressed = p
EV = [(2.0, "down"), (4.4, "up"), (6.0, 1), (6.5, 1), (7.0, 1), (8.0, "down"), (8.15, "up")]
for i in range(7): EV.append((10.0 + 2 * i, 1))
END = 26
down = [False]
real = NoknokKnob.read
def read(self):
    r = real(self)
    now = time.monotonic()
    if t0[0] is None: t0[0] = now
    now -= t0[0]
    if now > END: raise SystemExit
    d = 0
    while EV and EV[0][0] <= now:
        e = EV.pop(0)[1]
        if e == "down": down[0] = True
        elif e == "up": down[0] = False
        else: d += e
    for k, v in (("delta", d), ("pressed", down[0]), ("button", down[0]), ("is_pressed", down[0])):
        try: setattr(r, k, v)
        except Exception: pass
    return r
NoknokKnob.read = read
D = noknok.NoknokDisplay
ds = D.set
def dset(self, name, *a, **k):
    if str(name).startswith("m_"): print("SHOW", name, a, k.get("text"))
    return ds(self, name, *a, **k)
D.set = dset
sys.path.insert(0, "/data")
gc.collect()
try:
    import smart_alarm_core
except SystemExit:
    print("RESULT END without a crash")
