# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_orders.py - DEV-409: WHEN an update is installed. (HOW is noknok_install / DEV-396.)
#
# Two separate orders, "product" and "release". An order is a version and a time, never a file or an
# address. Store key "orders":
#   {"product": {"to": "1.3.0" or None = newest, "at": epoch, "due": 1, "n": attempts, "auto": 1},
#    "release": {...}, "tz": minutes from UTC, "ok": last check (epoch), "try": last automatic try,
#    "last": [what, "installed" / "failed" / "dropped", reason]}
# A release that is there except for a module (noknok.release_behind(), DEV-505) ends as "dropped": older
# apps know no other word. `behind` in updates.get tells it apart.
# Store key "auto_update": 0 = switched off; no key = on. A factory reset clears both.
#
# Life of an order: the app sends it -> the running brain marks it due when its time has come (tick)
# and restarts -> the boot installs it (begin / end) -> 3 failed attempts drop it.
# An order whose time passed while the brain was unplugged is marked due once the date is known.
#
# Automatic orders (the 6-month check, or sent by the app with "auto") follow D-050: only with the
# switch on, on a brain whose own software is in the image (own_image), with the local time known, at
# night, and while nobody uses the product. One try; the next automatic one 7 days later.
#
# Loaded for a moment when needed, then dropped (ADR-016): keeps no state in the module.

import noknok as nk

__version__ = "1.2.1"   # 1.2.1 = DEV-59: fetch_again(); 1.2.0 = DEV-505: modules that stayed behind

KEY = "orders"
AUTO_KEY = "auto_update"
KINDS = ("release", "product")      # in this order: a new product may need the new release
MAX_TRIES = 3
RETRY_S = 3600                      # next attempt of a customer's order after a failed one
DAY = 86400
CHECK_EVERY = 182 * DAY             # the 6-month check
AUTO_AGAIN = 7 * DAY
NIGHT_FROM, NIGHT_TO = 2 * 3600, 5 * 3600        # local time
BUSY_WAIT, MAX_WAIT = 600, 6 * 3600


def load():
    """A copy, orders too: the Store compares with what it holds, a change in place is not written."""
    v = nk.store().get(KEY)
    if not isinstance(v, dict):
        return {}
    return {k: dict(x) if isinstance(x, dict) else x for k, x in v.items()}


def save(rec):
    return nk.store().set(KEY, rec)


def auto_on():
    return nk.store().get(AUTO_KEY) != 0


def release_installer():
    """noknok_update (DEV-396), or None on a brain without it."""
    try:
        import noknok_update
        return noknok_update
    except ImportError:
        return None


def version(v):
    try:
        t = tuple(int(x) for x in v.split("."))
        return t if 2 <= len(t) <= 3 else None
    except (AttributeError, ValueError):
        return None


def night_start(pick):
    """Second of the local day when this brain begins; `pick` 0..255 is drawn at every start, so not
    every brain downloads at the same minute. At least 30 minutes of the window are left."""
    return NIGHT_FROM + pick * (NIGHT_TO - NIGHT_FROM - 1800) // 255


def tick(now, in_use, pick):
    """Called by the running brain. `now` = UTC epoch, or None while the date is unknown. Returns
    (restart, wait): restart True = an order is due now; `wait` = seconds until the next call."""
    if now is None:
        return False, 60
    rec, changed, wait = load(), False, MAX_WAIT
    if not isinstance(rec.get("ok"), int) or rec["ok"] > now:
        rec["ok"], changed = now, True              # the 6 months start counting here
    if rec.get("try", 0) > now:                     # DEV-471: saved while the clock was wrong
        del rec["try"]
        changed = True
    may = auto_on() and nk.own_image() and isinstance(rec.get("tz"), int)
    if may and now - rec["ok"] >= CHECK_EVERY and now - rec.get("try", 0) >= AUTO_AGAIN:
        for what in KINDS:
            if what not in rec and what == "product":   # nothing says yet which release is the newest
                rec[what], changed = {"to": None, "at": now, "auto": 1}, True
    due = False
    for what in KINDS:
        o = rec.get(what)
        if not o:
            continue
        if o.pop("wait", None):                     # the last start had no network, see later()
            o["at"], changed = now + RETRY_S, True
        # DEV-471: a time the brain chose itself (automatic order, next attempt) while the clock was wrong
        if (o.get("to") is None and o["at"] > now) or (o.get("n") and o["at"] > now + RETRY_S):
            o["at"], changed = now, True
        if o.get("due"):
            due = True
        elif now < o["at"]:
            wait = min(wait, o["at"] - now)
        elif not o.get("auto"):
            o["due"], due, changed = 1, True, True
        elif may:
            sec, start = (now + rec["tz"] * 60) % DAY, night_start(pick)
            if not start <= sec < NIGHT_TO:
                wait = min(wait, (start - sec) % DAY)
            elif in_use:
                wait = min(wait, BUSY_WAIT)
            else:
                o["due"], due, changed = 1, True, True
    if changed and not save(rec):
        return False, 3600                          # cannot save: never restart for it again and again
    return due, max(5, wait)


def due():
    rec = load()
    return [w for w in KINDS if isinstance(rec.get(w), dict) and rec[w].get("due")]


def later():
    """The boot found no network: the due orders wait an hour and do not lose an attempt. (Without
    the pause a brain that always joins late would restart its product again and again.)"""
    rec = load()
    for w in KINDS:
        if isinstance(rec.get(w), dict) and rec[w].pop("due", None):
            rec[w]["wait"] = 1
    save(rec)


def begin(what, now):
    """Count the attempt BEFORE it starts, so a power cut in the middle counts too. Returns the order,
    or None when it is used up or may not run (then it is gone)."""
    rec = load()
    o = rec.get(what)
    if not o:
        return None
    if o.get("n", 0) >= MAX_TRIES:
        return _drop(rec, what, "3 attempts failed")
    if o.get("auto"):
        if not (auto_on() and nk.own_image()):
            return _drop(rec, what, "automatic updates are off")
        if o.get("n", 0):
            return _drop(rec, what, "the automatic try was interrupted")
        rec["try"] = now
    o["n"] = o.get("n", 0) + 1
    return o if save(rec) else None


def _drop(rec, what, why):
    rec.pop(what, None)
    rec["last"] = [what, "dropped", why]
    save(rec)


def hold(what):
    """The attempt did not really start (something else comes first): it does not count."""
    rec = load()
    if rec.get(what):
        rec[what]["n"] = max(0, rec[what].get("n", 0) - 1)
        save(rec)


def fetch_again(what):
    """The saved parts do not do any more: the next start, online, gets them once more. The attempt goes on,
    it is not a new one."""
    rec = load()
    o = rec.get(what)
    if o:
        o["n"] = max(0, o.get("n", 0) - 1)
        for k in ("got", "s"):
            o.pop(k, None)
        save(rec)


def step(what, now=None):
    """A release: `now` = its parts are in the cache (step 1 done). Without it: count one start of
    step 2 and return (count, time of step 1)."""
    rec = load()
    o = rec[what]
    if now is not None:
        o["got"], o["s"] = now or 1, 0
    else:
        o["s"] = o.get("s", 0) + 1
    save(rec)
    return o["s"], o["got"] if o["got"] > 1 else 0


def end(what, ok, why, now):
    """The attempt is over. Returns "installed", "partial", "retry" or "dropped"."""
    rec = load()
    o = rec.get(what) or {}
    if ok is True:
        rec.pop(what, None)
        rec["last"] = [what, "installed", why]
        if now:                             # 0 = the clock is not set
            rec["ok"] = now
        out = "installed"
    elif ok == "partial":                   # DEV-505: no further attempt
        if now:
            rec["ok"] = now
        _drop(rec, what, why)
        return ok
    elif o.get("auto") or o.get("n", 0) >= MAX_TRIES:
        _drop(rec, what, why)
        return "dropped"
    else:
        o.pop("got", None)
        if not o.get("fast"):                       # fast: a product install waits for it
            o.pop("due", None)
            o["at"] = now + RETRY_S
        rec["last"] = [what, "failed", why]
        out = "retry"
    save(rec)
    return out


# -- /rpc ------------------------------------------------------------------------------------

def behind():
    """DEV-505 for the app: {"to": "2.1.0", "modules": [{type, uid, fw, want, why}]} or None."""
    b = nk.release_behind()
    return b and {"to": b["to"], "modules": [{"type": e[0], "uid": u, "fw": e[1], "want": e[2], "why": e[3]}
                                             for u, e in b["m"].items()]}


def report():
    rec = load()
    return {"auto": auto_on(), "auto_possible": nk.own_image() and isinstance(rec.get("tz"), int),
            "release_possible": release_installer() is not None, "product": rec.get("product"),
            "release": rec.get("release"), "behind": behind(), "utc_offset": rec.get("tz"), "checked": rec.get("ok"),
            "last": rec.get("last")}


def change(args):
    """updates.set. Everything is checked before anything is saved. Returns (error or None, due)."""
    rec = load()
    auto = args.get("auto")
    if auto is not None and not isinstance(auto, bool):
        return "bad auto", False
    for key, name, low, high in (("tz", "utc_offset", -720, 840), ("ok", "checked", 1600000000, 4000000000)):
        v = args.get(name)
        if v is not None:
            if not isinstance(v, int) or isinstance(v, bool) or not low <= v <= high:
                return "bad " + name, False
            rec[key] = v
    now_due = False
    for what in KINDS:
        if what not in args:
            continue
        o = args[what]
        if o is None:                               # cancel
            rec.pop(what, None)
            continue
        if not isinstance(o, dict) or version(o.get("to")) is None:
            return "bad " + what, False
        at = o.get("at", 0)
        if not isinstance(at, int) or isinstance(at, bool) or not 0 <= at <= 4000000000:
            return "bad " + what, False
        if what == "release" and release_installer() is None:
            return "release updates are not supported yet", False
        new = {"to": o["to"], "at": at}
        if o.get("auto"):
            if not nk.own_image() or auto is False or (auto is None and not auto_on()):
                return "automatic updates are off", False
            b = nk.release_behind()
            if what == "release" and b and version(b["to"]) >= version(o["to"]):
                continue                            # DEV-505: here already, except for a module: no loop
            new["auto"] = 1
        elif at == 0:                               # "now"
            new["due"], now_due = 1, True
        rec[what] = new
    if auto is False:
        for what in KINDS:                          # off = nothing installs by itself
            if (rec.get(what) or {}).get("auto"):
                rec.pop(what)
    st = nk.store()
    if auto is not None and auto != auto_on():
        if not (st.delete(AUTO_KEY) if auto else st.set(AUTO_KEY, 0)) and auto != auto_on():
            return "cannot save", False
    return (None, now_due) if save(rec) else ("cannot save", False)
