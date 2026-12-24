# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_update.py - DEV-396: one way to install, for a first install, a product switch, a product
# update and a noknok release: get and check everything first, then install, the marker last, and
# after 3 attempts a defined end.
#
#   attempt(env, url, approve)   one counted attempt to install the product at `url`:
#                                True = installed, None = restart and try again, False = given up
#   bring(env, need, rec)        the product needs a newer release: order that first
#   get(env, to)                 release, step 1 (network, no Conductor): record + every part into
#                                the cache. Nothing is installed
#   install(env)                 release, step 2 (after a restart, no network): flash from the
#                                cache, look again, store the release number LAST
#
# `env` = globals() of noknok_main. An attempt is counted BEFORE it starts, so a power cut counts.
# Loaded only for an install and dropped before the product starts (ADR-016): no module-level state.

import json
import sys
import noknok as nk

__version__ = "1.2.0"   # 1.2.0 = DEV-437: a broken drive is made new once

KEY = "inst"                        # Store: {"src", "n", "why", "rel"}, the product install under way
MAX_TRIES = 3
MAX_STEPS = 8                       # starts of step 2: a USB module needs up to 4 (ota-update.md 6b)
RECORD = nk.DATA_DIR + "/release.json"
NEED = ("release_unknown", "release_too_old")


# -- products --------------------------------------------------------------------------------

def _rec(url):
    r = nk.store().get(KEY)
    return dict(r) if isinstance(r, dict) and r.get("src") == url else {"src": url, "n": 0}


def attempt(env, url, approve=None):
    st, rec = nk.store(), _rec(url)
    if rec["n"] >= MAX_TRIES:                       # the power went away in the third one
        return _give_up(env, rec, rec.get("why") or "interrupted %d times" % MAX_TRIES)
    rec["n"] += 1
    st.set(KEY, rec)
    env["log"]("[install] attempt %d of %d" % (rec["n"], MAX_TRIES))
    if env["install_product"](url, approve):
        st.delete(KEY)
        env["_drive_renewed"](False)
        return True
    env["_heal_writes"]()                           # DEV-408: saving refused = restart, try again
    why, code, need = env["_install_why"]
    if "drive fault" in why:                        # DEV-437: does not return when it helps
        env["_renew_drive"](why, lambda: st.set(KEY, dict(rec, n=rec["n"] - 1)))
    if code in NEED:
        if bring(env, need, rec):
            rec["n"] -= 1                           # this one only found out what is missing
            st.set(KEY, rec)
            return None
        why = "%s (%s)" % (why, _last_release())
    elif not code and rec["n"] < MAX_TRIES:         # a code = refused, the next try is no better
        rec["why"] = why
        st.set(KEY, rec)
        return None
    return _give_up(env, rec, why)


def _give_up(env, rec, why):
    nk.store().delete(KEY)
    env["_last_install"] = {"ok": False, "reason": why, "attempts": rec["n"]}
    env["event"]("[CFG] install given up after %d attempt(s): %s" % (rec["n"], why))
    return False


def _last_release():
    import noknok_orders as no
    last = no.load().get("last")
    return last[2] if last and last[0] == "release" else "the update did not help"


def bring(env, need, rec):
    """Order the release a product needs, before the product. False = already tried for it."""
    if rec.get("rel"):
        return False
    import noknok_release as nr
    import noknok_orders as no
    to = "%d.%d.%d" % nr.vtuple(need)
    o = no.load()
    old = o.get("release") or {}
    if old.get("to") and (no.version(old["to"]) or ()) >= no.version(to):
        to = old["to"]                              # the customer ordered an even newer one
    o["release"] = {"to": to, "at": 0, "due": 1, "fast": 1}
    if not no.save(o):
        return False
    rec["rel"] = to
    env["event"]("[FW] the product needs noknok %s: getting release %s first" % (need, to))
    return True


# -- a release -------------------------------------------------------------------------------

def brain_now(env):
    import noknok_release as nr
    ver = env["CODE_VERSION"]
    if nk.own_image():                  # the same number, except in a test image (freeze_set.py)
        import noknok_image
        ver = noknok_image.VERSION
    return {"platform": nr.platform(), "version": ver,
            "circuitpython": "%d.%d.%d" % tuple(sys.implementation.version[:3])}


def image_installer():
    """The step that installs a brain image (DEV-226), or None on a brain that cannot replace its
    own software (one slot): a release that needs a newer brain is refused there."""
    try:
        import noknok_image_step
        return noknok_image_step if noknok_image_step.possible() else None
    except ImportError:
        return None


def _wanted(env, rec):
    """The parts to have in the cache: the types this brain has ever seen, those the product
    names, and every bootloader."""
    import noknok_release as nr
    specs = nr.module_specs(rec)
    # "state" holds I2C types as numbers (Conductor._save_state), "usb" as names (DEV-429)
    name = nk.Conductor._TYPE_TO_MF_KEY
    seen = [name.get(e.get("type")) for e in (nk.store().get("state") or {}).values() if isinstance(e, dict)]
    usb = nk.store().get("usb") or {}
    seen += [e.get("type") for e in usb.values() if isinstance(e, dict)]
    seen += list((env["load_wifi_credentials"]() or {}).get("module_firmware") or {})
    seen += list(env["CARRIER_FIRMWARE"])
    return {t: specs[t] for t in specs if t in seen}, nr.stage1_specs(rec)


def get(env, to):
    """(ok, reason)."""
    import noknok_install as ni
    import noknok_release as nr
    import noknok_signed as ns
    if not to:
        return False, "no release number"
    limit = ni.deadline()
    session, _pool = env["_session"]()
    keep = {}
    try:
        rec = nr.fetch(session, to, keep)
    except (nr.ReleaseError, OSError, RuntimeError) as e:
        return False, "release record: %s" % (e,)
    left = [r for r in nr.differs(rec, [], brain_now(env)) if r["part"] == "brain"]
    if left:
        if left[0]["blocked"]:
            return False, left[0]["blocked"]
        if image_installer() is None:
            return False, "release %s needs brain software %s, this brain has %s and cannot " \
                "replace it yet" % (to, left[0]["release"], left[0]["installed"])
    specs, boots = _wanted(env, rec)
    bad = env["_refresh_cache"](session, specs, boots, limit)
    if bad:
        return False, "not downloaded: " + ", ".join(bad)
    try:
        nk.write_atomic(RECORD, json.dumps({"data": keep["data"].decode("utf-8"),
                                            "sig": keep["sig"].decode("utf-8") if keep["sig"] else None}))
    except OSError as e:
        env["_check_drive"]("release record")
        return False, "cannot save the release record: %r" % (e,)
    if ns.required() and not rec["signed"]:
        return False, "release record is not signed"
    return True, "release %s is in the cache" % to


def _saved(to):
    import noknok_release as nr
    try:
        with open(RECORD, "r") as fh:
            r = json.load(fh)
        rec = nr.load(r["data"].encode("utf-8"), r["sig"].encode("utf-8") if r["sig"] else None)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise nr.ReleaseError("the saved release record is damaged: %r" % (e,))
    if rec["noknok"] != to:
        raise nr.ReleaseError("the saved release record is for %s" % rec["noknok"])
    return rec


def install(env, to):
    """(ok, reason). ok None = a restart first (USB module, or the brain image is
    next), then go on."""
    import noknok_release as nr
    try:
        rec = _saved(to)
    except nr.ReleaseError as e:
        return False, str(e)
    specs, boots = nr.module_specs(rec), nr.stage1_specs(rec)
    env["_flash_from_cache"](specs, boots)
    if env["_hard_reset_why"]:
        return None, env["_hard_reset_why"]
    c = env["get_conductor"]()
    if c is None:
        return False, "the modules could not be checked"
    rows = nr.collect(c, rec, read_layout=True)
    env["_release_conductor"]()
    brain = brain_now(env)
    left = nr.differs(rec, rows, brain)
    if len(left) == 1 and left[0]["part"] == "brain" and not left[0]["blocked"]:
        step = image_installer()                    # the brain image is always the last part
        return step.install(env, rec, rows) if step else (False, "brain software is too old")
    if not left:
        try:
            left = nr.finish(rec, rows, brain)
        except OSError as e:
            return False, str(e)
    if left:
        return False, "; ".join("%s %s: %s" % (r["name"], r["installed"], r["blocked"] or "still not "
                                               + str(r["release"])) for r in left[:3])
    return True, "release %s" % to
