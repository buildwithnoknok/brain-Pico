# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev390_signal.py - DEV-390, tier S (host Python, no hardware): the brain's light signals.
# A fake clock runs each pattern for 20 s; the on / off times must match the family LED table,
# on the brain LED and in red on the LED modules. Also: colour order, LED shared with a product.
# Run from the repo root:   python -I tools/test_dev390_signal.py
import os
import re
import sys
import types

SW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "software")
sys.path.insert(0, SW)
now = [100.0]
log, fails, pin_taken = [], 0, [False]


class Pin:
    open_pins = 0

    def __init__(self, p):
        if pin_taken[0]:
            raise ValueError("LED in use")
        Pin.open_pins += 1
        self.p, self.direction = p, None

    @property
    def value(self):
        return None

    @value.setter
    def value(self, v):
        log.append((round(now[0], 3), v))

    def deinit(self):
        Pin.open_pins -= 1


board = types.ModuleType("board")
board.LED, board.board_id = "LED", "raspberry_pi_pico2_w"
dio = types.ModuleType("digitalio")
dio.DigitalInOut, dio.Direction = Pin, types.SimpleNamespace(OUTPUT=1)
npw = types.ModuleType("neopixel_write")
npw.neopixel_write = lambda p, b: log.append((round(now[0], 3), bytes(b)))
sys.modules.update(board=board, digitalio=dio, neopixel_write=npw)
import noknok_signal as sg  # noqa: E402
sg.time = types.SimpleNamespace(monotonic=lambda: now[0],
                                sleep=lambda s: now.__setitem__(0, now[0] + s))


def check(name, cond, extra=""):
    global fails
    print("  %-62s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    fails += not cond


class Led:
    def __init__(self):
        self.seen = []

    def set_color(self, r, g, b):
        self.seen.append((round(now[0], 3), (r, g, b)))
    set_all = set_color

    def led_off(self):
        self.seen.append((round(now[0], 3), None))
    off = led_off


def run(name, secs=20.0, c=None):
    """[(on seconds, off seconds)] of the full cycles seen, loop step 20 ms."""
    del log[:]
    sg.set(name, c)
    end = now[0] + secs
    while now[0] < end:
        sg.tick()
        now[0] += 0.02
    edges = [e for i, e in enumerate(log) if i == 0 or e[1] != log[i - 1][1]]
    if edges and not edges[0][1]:
        edges = edges[1:]
    return [(edges[i + 1][0] - edges[i][0], edges[i + 2][0] - edges[i + 1][0])
            for i in range(0, len(edges) - 2, 2)]


near = lambda a, b, t=0.045: abs(a - b) <= t

print("patterns on the brain LED")
w = run("waiting")
check("waiting: double blink, about 2 s", len(w) >= 16 and near(w[0][0], .15) and near(w[0][1], .2)
      and near(w[1][1], 1.5) and near(sum(w[0]) + sum(w[1]), 2.0, .1), w[:3])
a = run("attention")
check("attention: 1 s on, 4 s cycle", len(a) >= 3 and all(near(x, 1) and near(x + y, 4, .08) for x, y in a), a)
check("  ...first blink only after 3 s", near(log[0][0], now[0] - 20 + 3, .1), log[0])
s = run("stopped", 4.0)
check("stopped: about 5 Hz", len(s) >= 17 and all(near(x + y, .2) for x, y in s), s[:3])
run("busy", 30.0)
check("busy: on at once, never off", [v for _, v in log] == [True], log)
del log[:]
sg.set(None)
check("off: LED dark and given back", log[-1][1] is False and Pin.open_pins == 0, log)
del log[:]
sg.set("waiting"); sg.tick(); now[0] += .1; n = len(log)
sg.set("waiting"); sg.tick()
check("same signal set again: the pattern runs on", len(log) == n, log)

print("mirror")
b, u = Led(), Led()
c = types.SimpleNamespace(ledbutton=[b], leds=[], leds16=[u])
run("stopped", 2.0, c)
for n, m in (("LED Button", b), ("LEDs 16x", u)):
    on = [t for t, v in m.seen if v]
    check(n + ": only red, same moments as the brain LED",
          all(v in (None, (sg.MIRROR, 0, 0)) for _, v in m.seen) and on == [t for t, v in log if v])
sg.set(None)
check("off: modules dark", b.seen[-1][1] is None and u.seen[-1][1] is None)


class Dead:
    def set_color(self, *a):
        raise OSError("gone")
    led_off = set_color


check("a module that fails does not stop the signal",
      len(run("stopped", 2.0, types.SimpleNamespace(ledbutton=[Dead()]))) > 7)
sg.set(None)

print("one-shot signals")
del log[:], b.seen[:]
t = now[0]
sg.flash(c)
check("reset accepted: three flashes, then dark", [v for _, v in log].count(True) == 3
      and log[-1][1] is False and near(now[0] - t, .9), (log, now[0] - t))
check("  ...also on the LED Button", len([1 for _, v in b.seen if v]) == 3 and b.seen[-1][1] is None)
sg.set("attention")
del log[:]
sg.once(c)
check("start-up alert: one long blink", [v for _, v in log] == [True, False] and near(log[1][0] - log[0][0], 1))
check("  ...attention goes on afterwards, without the modules", sg._steps == sg.PATTERNS["attention"] and not sg._mods)
sg.set(None)

print("sharing the LED")
pin_taken[0] = True
check("the product has the LED: no error, no signal", not run("attention", 9.0) and not log, log)
pin_taken[0] = False
check("free again: the signal is back", len(run("attention", 12.0)) >= 1)
sg.set(None)
check("LED given back", Pin.open_pins == 0, Pin.open_pins)

print("RGB LED on the board")
del board.LED
board.NEOPIXEL = "NEOPIXEL"
for bid, want in (("waveshare_esp32_s3_zero", bytes((sg.LEVEL, 0, 0))), ("some_other_board", bytes((sg.LEVEL // 2,) * 3))):
    board.board_id = bid
    sg.set(None)
    run("busy", 1.0)
    check(bid + (": red" if want[1] == 0 else ": white"), log[-1][1] == want, log)
del log[:]
sg.set(None)
check("off sends black (the LED keeps its last colour)", log[-1][1] == bytes(3) and Pin.open_pins == 0)
del board.NEOPIXEL
sg.set("stopped"); sg.tick(); sg.set(None)
check("no LED at all: nothing breaks", True)

print("wiring in noknok_main")
src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()


def body(name):
    return re.search(r"\ndef %s\(.*?(?=\n(?:def|class|# ──) |\Z)" % name, src, re.S).group(0)


check("setup shows waiting", 'set_signal("waiting")' in body("run_ap_provisioning") and "signal_tick()" in body("_serve_setup"))
check("parked shows stopped, both loops tick", body("safe_idle").count("signal_tick()") == 2 and 'set_signal("stopped", c)' in body("safe_idle"))
check("install and update show busy", 'set_signal("busy")' in body("_main") and 'set_signal("busy", c)' in body("check_and_flash_modules"))
m = body("_main")
check("dark before the product on every full path", all(
    "set_signal(None)" in m[:m.index(x)].rsplit("_back_to_fast_boot()", 1)[1]
    for x in ("run_product(connected=True)", "run_product(connected=False)")))
print("\n%s" % ("ALL PASS" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
