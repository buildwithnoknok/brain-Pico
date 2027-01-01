# SPDX-FileCopyrightText: 2027 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_guard.py - DEV-466: a product that froze restarts by itself.
#
# Uses the chip's own hardware watchdog through CircuitPython's `microcontroller.watchdog`: a timer that restarts
# the chip when nobody feeds it. The brain feeds it each time the product uses a module or sleeps with c.sleep().
#
# It must never restart a product that only waits on purpose, so:
#   - It starts to guard after the product has answered without a break for WARM_S. A script that always waits
#     longer than CALM_S in one piece (time.sleep(30)) is never guarded, and works as before.
#   - It is off during the brain's own long steps (WiFi, downloads, module search, saving): noknok.long_step().
#   - After HANGS_MAX restarts since the plug-in it only watches. Does it then see a break longer than LIMIT_S that
#     ended by itself, the script was only waiting: no guard for this version of the product any more. A day
#     without such a break: it guards again.
#
# Not covered: a freeze before the product starts, in its first WARM_S, or inside one of the brain's own long steps.
# CircuitPython switches the watchdog off at every reload and at Ctrl-C.
#
# The state is in the Store (key "hang"), written only after a restart or a change of mind, never in normal use:
#   {"p": version of the product, "n": restarts since the plug-in, "off": 1 = never guard this version}

import time

import microcontroller

__version__ = "1.0.0"

KEY = "hang"
LIMIT_S = 8             # the most the Pico's chip can do
CALM_S = 4              # a longer break during the warm-up starts it again
WARM_S = 60
HANGS_MAX = 2
FORGET_S = 86400

OFF, WARM, GUARD, WATCH = range(4)

_g = None               # the state while a product runs, see start()


def _rec(store, product):
    r = store.get(KEY)
    return r if isinstance(r, dict) and r.get("p") == product else {}


def _arm(on):
    """Switch the hardware timer. Off first: the ESP32-S3 refuses a new limit while it runs."""
    from watchdog import WatchDogMode
    w = microcontroller.watchdog
    w.mode = None
    if on:
        w.timeout = LIMIT_S
        w.mode = WatchDogMode.RESET
        w.feed()


def start(store, product, log=print, on_wait=None):
    """The product starts now. `product` names its version. on_wait() is called when it turns out that the
    script only waits: the restarts were not its fault."""
    global _g
    r = _rec(store, product)
    now = time.monotonic()
    _g = {"store": store, "p": product, "log": log, "on_wait": on_wait, "depth": 0, "t0": now, "last": now,
          "calm": now, "n": r.get("n", 0), "mode": OFF if r.get("off") else WARM, "max": 0}
    if r.get("off"):
        log("[guard] off: this product waits longer than %d s on purpose" % LIMIT_S)


def stop():
    """The product ended, or the brain takes over."""
    global _g
    g, _g = _g, None
    if g is not None and g["mode"] == GUARD:
        _arm(False)


def feed():
    """The product is alive. Called by the brain's service step, many times a second."""
    g = _g
    if g is None or g["depth"] or g["mode"] == OFF:
        return
    now = time.monotonic()
    gap, g["last"] = now - g["last"], now
    mode = g["mode"]
    if mode == WARM:
        if gap > CALM_S:
            g["calm"] = now
        elif now - g["calm"] >= WARM_S:
            g["max"] = 0
            if g["n"] >= HANGS_MAX:
                g["mode"] = WATCH
                g["log"]("[guard] only watching: %d restarts after a hang since the plug-in" % g["n"])
            else:
                _arm(True)
                g["mode"] = GUARD
                g["log"]("[guard] on: a product that stops for %d s restarts" % LIMIT_S)
        return
    if gap > g["max"]:
        g["max"] = gap
    if mode == GUARD:
        microcontroller.watchdog.feed()
    elif gap > LIMIT_S:
        g["mode"] = OFF
        g["store"].set(KEY, {"p": g["p"], "n": 0, "off": 1})
        g["log"]("[guard] the product waited %d s and went on: no guard for it from now on" % gap)
        if g["on_wait"] is not None:
            g["on_wait"]()
        return
    if g["n"] and now - g["t0"] > FORGET_S:
        g["n"] = 0
        g["store"].delete(KEY)
        if mode == WATCH:
            _arm(True)
            g["mode"] = GUARD
            g["log"]("[guard] on again: a day without a hang")


def hold(on):
    """noknok.long_step(): True = a long step of the brain begins, False = it ended. Steps may be nested."""
    g = _g
    if g is None:
        return
    g["depth"] = max(0, g["depth"] + (1 if on else -1))
    if g["depth"] == (1 if on else 0):
        if g["mode"] == GUARD:
            _arm(not on)
        g["last"] = time.monotonic()


def note_restart(store, product):
    """The watchdog restarted the brain while this product ran. Returns how often since the plug-in."""
    r = _rec(store, product)
    n = r.get("n", 0) + 1
    store.set(KEY, {"p": product, "n": n, "off": r.get("off", 0)})
    return n


def plugged_in(store, product):
    """A new plug-in: the restarts are forgotten, a product that waits on purpose stays without a guard."""
    r = store.get(KEY)
    if r is not None and not (_rec(store, product).get("off")):
        store.delete(KEY)


def report():
    """{"state", "max_s": longest break since it guards, "hangs"} for `status`, None = no product runs."""
    if _g is None:
        return None
    return {"state": ("off", "warm_up", "on", "watching")[_g["mode"]], "max_s": round(_g["max"], 1), "hangs": _g["n"]}
