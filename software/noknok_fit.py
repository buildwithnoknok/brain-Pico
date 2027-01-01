# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_fit.py - DEV-389 (start-up ticket T2): can this hardware run the product?
#
# Runs once per fast boot, between the module search and the product (lifecycle-target.md, H3 / P3 / P7):
#   1. replacement rule: a new module of the same type takes over the place of a missing one
#   2. firmware floor: a needed module that is too old is updated from the on-device cache, once per
#      cached version. No network here.
#   3. result: go (the product starts; anything missing is reported) or halt: a needed module is there
#      but cannot run the product. The brain then serves only the app and starts, restarts and retries
#      nothing by itself. The app's `modules.update` starts one online update.
#
# "Needed" = its type is in the product's module_firmware, is not listed under modules_optional, and
# the module is in the active set. A missing module never halts the product.
#
# noknok_main imports this file only for that step and unloads it before the product starts.
# `m` is noknok_main's namespace (a dict), so this file has no state of its own.
import time

TRIED_KEY  = "fit_tried"       # Store: {uid: cached version already tried}
UPDATE_KEY = "fit_update"      # Store: 1 = the customer asked for an online update
C_KEYS     = {"noknokleds": "usb_leds", "noknokleds16": "usb_leds_16x"}   # active-set name -> manifest key
CARRIER    = "picohub"         # the carrier's firmware is not the product's business


def vtuple(v):
    try:
        return tuple(int(x) for x in str(v).split("-")[0].split("."))
    except Exception:
        return None


def _slot(nk):
    s = nk.store().get("pslot")
    return s if isinstance(s, dict) else {}


def check(m, c, creds, parked=None):
    """{"missing": {type: count}, "boards": [address], "too_old": [row], "stuck": [row]}.
    row = {"type", "uid", "fw", "need"}; too_old / stuck hold needed modules only, optional_old
    the others that are below the floor (reported, never a reason to halt)."""
    nk = m["nk"]
    mf = (creds or {}).get("module_firmware") or {}
    out = {"missing": {}, "boards": [], "too_old": [], "stuck": [], "optional_old": []}
    if c is None or not isinstance(mf, dict):
        return out
    slot = _slot(nk)
    optional = slot.get("opt") or ()
    act = nk.active_set().get("m") or {}
    here = {}                                    # uid -> type key, needed for "missing"
    for attr, key in tuple(c._FW_GROUPS) + tuple(c._USB_FW_GROUPS):
        for mod in getattr(c, attr, None) or ():
            uid = getattr(mod, "_uid_hex", None) or getattr(mod, "serial", None)
            here.setdefault(key, []).append((uid, mod))
    ids = {u for rows in here.values() for u, _ in rows}
    for u, v in act.items():                     # one of two knobs gone is missing too
        key = C_KEYS.get(v[0]) if isinstance(v[0], str) else c._TYPE_TO_MF_KEY.get(v[0])
        if u not in ids and key in mf and key != CARRIER:
            out["missing"][key] = out["missing"].get(key, 0) + 1
    for key, spec in mf.items():
        if key == CARRIER:
            continue
        rows = here.get(key)
        if not rows:
            if key not in optional:
                out["missing"].setdefault(key, 1)
            continue
        need = spec.get("min") if isinstance(spec, dict) else None
        if vtuple(need) is None:
            continue
        for uid, mod in rows:
            got = getattr(mod, "firmware_version", None)
            if act and uid not in act:
                continue                         # an extra module: not this product's
            if vtuple(got) is not None and vtuple(got) < vtuple(need):
                out["optional_old" if key in optional else "too_old"].append({"type": key, "uid": uid, "fw": got, "need": need})
    if parked and parked.get("type") in mf and parked.get("type") not in optional \
            and parked.get("type") != CARRIER:
        t = parked["type"]
        out["stuck"].append({"type": t, "uid": parked.get("uid"), "fw": None,
                             "need": mf[t].get("min") if isinstance(mf[t], dict) else None})
        n = out["missing"].pop(t, 0)             # it is there, it just cannot run
        if n > 1:
            out["missing"][t] = n - 1
    boards = slot.get("boards") or {}            # third-party boards with a fixed address
    seen = None
    for a, t in boards.items():
        if t in optional:
            continue
        if seen is None:
            seen = set()
            for _name, bus in c._buses():
                seen.update(c._scan(bus))
        if int(a, 16) not in seen:
            out["boards"].append({"type": t, "address": "0x" + a})
    return out


# why a product does not start -> alert code (DEV-212)
HALT_CODES = {"update_failed": "E12", "module_too_old": "E15", "module_stuck": "E13"}


def update_from_cache(m, c, rows):
    """Update too old needed modules from the on-device cache, once per module and cached
    version. True when something was flashed (or a USB module was asked into its bootloader)."""
    nk, log, event = m["nk"], m["log"], m["event"]
    tried = nk.store().get(TRIED_KEY)
    tried = dict(tried) if isinstance(tried, dict) else {}
    want, uids = {}, set()
    for r in rows:
        meta = m["_cache_meta"](r["type"]) or {}
        have = meta.get("version")
        if vtuple(have) is None or vtuple(have) < vtuple(r["need"]) or tried.get(r["uid"]) == have:
            continue
        want[r["type"]] = {"version": have, "layout": meta.get("layout"), "url": None,
                           "crc32": meta.get("crc32"), "size": meta.get("size")}
        uids.add(r["uid"])
        tried[r["uid"]] = have
    if not want:
        return False
    nk.store().set(TRIED_KEY, tried)             # before the flash: a power cut counts as a try
    others = [u for u in c._registry if u not in uids]
    log("[fit] %d module(s) too old - updating from the cache" % len(uids))
    done = False
    for r in c.update_all(want, lambda e: m["_cache_open"](e["type"])[0], logfn=log,
                          exclude_uids=others):
        ok = r.get("updated") or r.get("pending")
        event("[FW] %s %-11s uid=%s %s -> %s  %s" % (
            "  " if ok else "E12", r["type"], r["uid"], r.get("installed"), r.get("required"),
            "from the cache" if ok else "FAIL (%s)" % r.get("error")))
        done = done or bool(ok)
        if r.get("pending"):
            m["_need_hard_reset_for_usb"]("USB update of %s pending" % r["type"])
    return done


def run(m, c, creds, parked=None):
    """The whole step. Returns the result of check() plus "halt" (True / False)."""
    nk, event, st = m["nk"], m["event"], m["nk"].store()
    if c is not None:
        try:
            c.replace_missing()
        except Exception as e:
            m["log"]("[fit] replacement rule skipped: %r" % e)
    res = check(m, c, creds, parked)
    if res["too_old"]:
        try:
            m["set_signal"]("busy", c)
            if update_from_cache(m, c, res["too_old"]):
                m["_hard_reset_if_needed"]()     # USB: flashed after the reset
                res = check(m, c, creds, parked)
        except Exception as e:
            m["log"]("[fit] update from the cache failed: %r" % e)
        m["set_signal"](None)
    if res["missing"]:
        event("[MODULE] E10 product module type(s) missing at start: %s" % ",".join(sorted(res["missing"])))
    for r in res["optional_old"]:
        event("[MODULE] optional %s %s fw %s, should be %s" % (r["type"], r["uid"], r["fw"], r["need"]))
    for b in res["boards"]:
        event("[MODULE] E10 board %s at %s does not answer" % (b["type"], b["address"]))
    bad = res["too_old"] + res["stuck"]
    res["halt"] = bool(bad)
    if bad:
        res["reason"] = "update_failed" if st.get(UPDATE_KEY) else "module_too_old" \
            if res["too_old"] else "module_stuck"
        event("[MODULE] %s product not started (%s): %s" % (
            HALT_CODES[res["reason"]], res["reason"], ", ".join(
            "%s %s fw %s, needs %s" % (r["type"], r["uid"], r["fw"], r["need"]) for r in bad)))
    else:
        for k in (UPDATE_KEY, TRIED_KEY):
            if st.get(k) is not None:
                st.delete(k)
    return res


def halt(m, c, res):
    """P7: serve only the app. Never returns by itself: the way on is the app's modules.update,
    the reset button, or a power cycle with a module that fits."""
    nk, rpc, log = m["nk"], m["rpc"], m["log"]
    log("[fit] halted: waiting for the customer (modules.update in the app, or another module)")
    m["set_signal"]("waiting", c)

    def update(args, msg):
        """One online update: the next boot takes the full path, then this check decides again."""
        def _go():
            nk.store().set(UPDATE_KEY, 1)
            m["request_update_boot"]()
        rpc.defer(_go)
        return {"restarting": True}

    try:
        m["start_app_channel"]()
        rpc.dispatcher().register("modules.update", update)
        net = True
    except Exception as e:
        net = m["_park_offline"](e)
    knobs = list(getattr(c, "knob", None) or ()) if c is not None else []
    while True:
        for k in knobs[:1]:
            try:
                c.check_factory_reset(k.read())
            except Exception:
                pass
        net = m["_park_pump"](net)
        m["signal_tick"]()
        time.sleep(0.02)
