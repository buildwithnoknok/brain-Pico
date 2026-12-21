# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_signal.py - DEV-389: what the brain's own LED shows (lifecycle-target.md, "Signals").
# set("waiting") / set("attention") / set(None) picks a pattern, tick() moves it on. tick() never
# waits, so it can run in the product's service slot. No LED on this board: every call does nothing.
import time

# name -> (on, off, on, off, ...) in seconds, repeated
PATTERNS = {
    "waiting":   (0.15, 0.2, 0.15, 1.5),       # double blink, about every 2 s
    "attention": (1.0, 3.0),                   # one long blink every 4 s
}

_led = None
_steps = None
_i = 0
_next = 0.0


def _write(on):
    global _led
    try:
        if _led is None:
            import board
            import digitalio
            _led = digitalio.DigitalInOut(board.LED)
            _led.direction = digitalio.Direction.OUTPUT
        _led.value = on
    except Exception:
        _led = False                           # no LED here: _write(False).value fails quietly


def set(name):
    global _steps, _i, _next
    _steps = PATTERNS.get(name)
    _i, _next = -1, 0.0
    if _steps is None and _led:
        _write(False)


def tick():
    global _i, _next
    if _steps is None or _led is False:
        return
    now = time.monotonic()
    if now < _next:
        return
    _i = (_i + 1) % len(_steps)
    _next = now + _steps[_i]
    _write(_i % 2 == 0)
