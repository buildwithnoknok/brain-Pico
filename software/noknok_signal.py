# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_signal.py - the five light signals of a noknok brain (DEV-389, DEV-390).
# Family LED table: Ecosystem repo, software/led-signals.md. One pattern, one meaning.
#
#   set(name, c)  pick a signal ("waiting", "busy", "attention", "stopped") or None = off.
#                 c = a Conductor: its LED modules show the same signal in red (the mirror).
#   tick()        move the pattern on. Never waits, so it can run in any loop.
#   flash(c)      "reset accepted": three quick flashes, then dark. Waits about 0.9 s.
#   once(c)       one long blink now: the start-up alert. Waits 1 s.
#   burst(s)      the "stopped" pattern for s seconds: a problem at start-up, the brain goes on.
#
# The brain's LED is opened only while it is lit and given back at once, so a maker's product.py
# can use the same LED. If the product has it, the signal stays off there. No LED: nothing happens.
import time

# (on, off, on, off, ...) in seconds, repeated. "busy" needs no timer: a download or a flash blocks
# the program, and a blinking LED would freeze in any state. Frozen "on" cannot mislead.
PATTERNS = {
    "waiting":   (0.15, 0.2, 0.15, 1.5),       # double blink, about every 2 s
    "busy":      (3600.0, 0.0),                # solid
    "attention": (1.0, 3.0),                   # one long blink every 4 s
    "stopped":   (0.1, 0.1),                   # fast blink, 5 Hz
}

LEVEL = 40                 # brain RGB LED, of 255
MIRROR = 80                # LED modules, of 255

# Byte order of the brain's RGB LED. A board that is not listed shows white: right in any order.
_ORDER = {"waveshare_esp32_s3_zero": "RGB", "waveshare_esp32s3_zero": "RGB"}

_steps = None
_i = 0
_next = 0.0
_pin = None                # the plain LED while it is lit
_mods = ()                 # LED modules that mirror


def _rgb(on):
    if not on:
        return bytes(3)
    try:
        import board
        order = _ORDER.get(board.board_id, "")
    except Exception:
        order = ""
    if order == "RGB":
        return bytes((LEVEL, 0, 0))
    return bytes((LEVEL // 2,) * 3)


def _led(on):
    global _pin
    try:
        import board
        import digitalio
        if hasattr(board, "LED"):
            if _pin is None:
                if not on:
                    return
                _pin = digitalio.DigitalInOut(board.LED)
                _pin.direction = digitalio.Direction.OUTPUT
            _pin.value = on
            if not on:
                _pin.deinit()
                _pin = None
        elif hasattr(board, "NEOPIXEL"):
            import neopixel_write
            p = digitalio.DigitalInOut(board.NEOPIXEL)
            try:
                p.direction = digitalio.Direction.OUTPUT
                neopixel_write.neopixel_write(p, _rgb(on))
            finally:
                p.deinit()
    except Exception:
        pass                                   # no LED, or the product uses it


def _write(on):
    _led(on)
    for m, call in _mods:
        try:
            if on:
                call(MIRROR, 0, 0)
            elif hasattr(m, "led_off"):
                m.led_off()
            else:
                m.off()
        except Exception:
            pass


def _find(c):
    out = []
    if c is not None:
        for m in getattr(c, "ledbutton", None) or ():
            out.append((m, m.set_color))
        for attr in ("leds", "leds16"):
            for m in getattr(c, attr, None) or ():
                out.append((m, m.set_all))
    return out


def set(name, c=None):
    """Same signal again: the pattern runs on (only the mirror modules are looked up again)."""
    global _steps, _i, _next, _mods
    steps = PATTERNS.get(name)
    mods = _find(c)
    if steps is not None and steps is _steps and len(mods) == len(_mods):
        return
    _write(False)                              # also clears a colour LED that kept its last state
    _steps, _mods = steps, mods
    _i, _next = -1, 0.0
    if name == "busy":
        tick()                                 # solid from now on, nobody has to call tick()
    elif name == "attention":
        _next = time.monotonic() + 3.0         # a product that wants the LED takes it first


def tick():
    global _i, _next
    if _steps is None:
        return
    now = time.monotonic()
    if now < _next:
        return
    _i = (_i + 1) % len(_steps)
    _next = now + _steps[_i]
    _write(_i % 2 == 0)


def flash(c=None):
    global _mods
    set(None)
    _mods = _find(c)
    for _ in range(3):
        _write(True)
        time.sleep(0.15)
        _write(False)
        time.sleep(0.15)
    _mods = ()


def once(c=None, seconds=1.0):
    """One long blink now ("attention"), also on the LED modules of `c`. Waits `seconds`."""
    global _mods
    keep, _mods = _mods, _find(c)
    _write(True)
    time.sleep(seconds)
    _write(False)
    _mods = keep


def burst(seconds=1.4):
    set("stopped")
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        tick()
        time.sleep(0.01)
    set(None)
