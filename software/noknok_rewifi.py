# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""
noknok_rewifi - new WiFi for a set-up brain, without a button (DEV-418, decision D-049).

"New WiFi? Unplug, plug in, wait 3 minutes, connect within 10 minutes." A brain that could not get
on its WiFi for 3 minutes after it was plugged in opens its password-protected hotspot for 10 minutes,
once per plug-in, BESIDE the running product. noknok_main decides when (_wifi_tick) and imports this
file only then, so a normal start pays nothing for it. Ships as noknok_rewifi.mpy.

    begin(main)  -> read the network list (SCANS short passes), open the hotspot
    tick()       -> called from rpc.service(), before its link check: the clock of it all
    close        -> the home WiFi is back, the new WiFi works, or the 10 minutes are over

Over this hotspot the brain answers `hello`, `wifi.scan` and `wifi.change`, nothing else (_gate).
The setup code (WPA2) protects the link, so these need no signature from a paired phone.

wifi.change {ssid, password, join_id, force}: the reply goes out first, then the brain tries the new
WiFi TRIES times. It is saved only when it worked; if not, the old one stays, the hotspot stays open
and hello.setup.last_join says why.

Radio rules, all measured (DEV-130, DEV-136, DEV-393):
  - never scan while the hotspot is open, nor shortly after a join attempt, nor after "Authentication
    failure": each of these can hang the Pico for good
  - joins are only started here (rpc.LINK_KICK_S); the radio finishes them in the background
  - Pico: after a hotspot the internet stays dead until a hard restart. noknok_main does it once the
    brain is back on WiFi (D-052, DEV-427). The ESP32-S3 needs none.
"""

import gc
import json
import time

__version__ = "1.0.0"

WINDOW_S = 600          # the hotspot stays open this long (D-049)
SCANS    = 3            # passes for the network list; one alone misses networks (DEV-150)
SCAN_GAP = 4            # s between passes, so the product runs in between
SETTLE   = 8            # s after the last join attempt before the radio is used for something else
AP_TRIES = 3            # start_ap() failed once on the bench right after a join attempt
TRIES    = 3            # attempts with the new WiFi ...
TRY_S    = 10           # ... and how long each one may take (a join takes about 4 s)
REPLY_S  = 5            # the reply of wifi.change must be out before the join (DEV-141)

ALLOWED = ("hello", "wifi.scan", "wifi.change")

_m      = None          # noknok_main's globals
_state  = None          # None, "scan", "open", "closed" (Pico: waits for the WiFi to restart)
_next   = 0.0
_end    = 0.0
_left   = 0             # scan passes / hotspot tries still to do
_nets   = None
_auth   = None          # the dispatcher's own authorize, put back at the end
_job    = None          # wifi.change under way


def is_open():
    return _state == "open"


def info():
    """hello.setup.wifi_change: {"left_s"} while the hotspot is open, else None."""
    return {"left_s": max(0, int(_end - time.monotonic()))} if _state == "open" else None


def begin(main):
    """Returns False when this brain must not open a hotspot."""
    global _m, _state, _left, _nets, _next
    _m = main
    if main["_setup_code"]() is None:
        main["log"]("[rewifi] no setup code on this brain - the hotspot stays closed (D-049)")
        return False
    if not main["_hotspot_wanted"]():
        return False
    _state, _left, _nets, _next = "scan", SCANS, None, 0.0
    if "auth" in str(_rpc()._link.get("last_err")).lower():
        main["log"]("[rewifi] no network list: the router refused the password (DEV-136)")
        _left = 0
    return True


def _rpc():
    return _m["rpc"]


def _quiet(now):
    """No join attempt is running. Holds the next one back while this module uses the radio."""
    link = _rpc()._link
    link["retry_at"] = max(link["retry_at"], now + 2 * SCAN_GAP)
    return now - link.get("kicked", -SETTLE) >= SETTLE


def tick():
    """rpc.link_hook. An error must never leave the hotspot open for good: it closes it."""
    global _state
    try:
        return _tick()
    except Exception as e:
        _m["log"]("[rewifi] error, closing: %r" % (e,))
        try:
            return _close()
        except Exception:
            _state = None
            return False


def _tick():
    """One look, at most 4 times a second. Returns False when there is nothing left to do."""
    global _next
    now = time.monotonic()
    if _state is None:
        return False
    if now < _next:
        return True
    _next = now + 0.25
    if _rpc()._radio_up():
        return _online()
    if _state == "scan":
        if _quiet(now):
            if _left > 0:
                _scan(now)
            else:
                _open(now)
    elif _state == "open":
        if _job is not None:
            _try(now)
        elif now >= _end:
            _m["log"]("[rewifi] time is up, nobody changed the WiFi")
            return _close()
    return _state is not None


# -- Opening ----------------------------------------------------------------------------------

def _scan(now):
    global _left, _nets, _next
    _left -= 1
    _next = now + SCAN_GAP
    got = _m["_scan_networks"]()
    if got is not None:
        _nets = _nets or {}
        for n in got:
            if n["ssid"] not in _nets or n["rssi"] > _nets[n["ssid"]]["rssi"]:
                _nets[n["ssid"]] = n
    if _left == 0:
        if _nets is not None:
            _m["_scan_cache"] = sorted(_nets.values(), key=lambda x: -x["rssi"])[:25]
            _m["_scan_at"] = time.monotonic()
        _nets = None
        _next = now + 1


def _open(now):
    global _state, _end, _auth, _left, _next
    import socketpool
    import wifi
    rpc, log = _rpc(), _m["log"]
    gc.collect()
    try:
        wifi.radio.start_ap(ssid=_m["AP_SSID"], password=_m["_setup_code"](),
                            authmode=(wifi.AuthMode.WPA2, wifi.AuthMode.PSK))
    except Exception as e:
        _left -= 1
        log("[rewifi] hotspot did not start: %r" % (e,))
        if _left <= -AP_TRIES:
            _m["_wifi_window_opened"]()          # not again on this plug-in; restart later (Pico)
            _state = "closed"
        _next = now + 20
        return
    _m["_wifi_window_opened"]()                  # the marker: once per plug-in, survives a restart
    d = rpc.dispatcher()
    _auth, d.authorize = d.authorize, _gate
    _state, _end = "open", now + WINDOW_S        # from here on _close() undoes it all
    _end = now + float(_m["nk"].env("NOKNOK_BENCH_WIFI_OPEN_S", WINDOW_S))
    d.register("wifi.change", _h_change)
    rpc.start_http(socketpool.SocketPool(wifi.radio), port=80, logfn=log)
    _m["event"]("[WIFI] no WiFi since the plug-in - hotspot %s open for %d min to change it"
                % (_m["AP_SSID"], (_end - now) // 60))
    log("[rewifi] open, mem_free %d" % gc.mem_free())


def _gate(msg):
    """The dispatcher's check while the hotspot is open: WiFi only."""
    if msg.get("op") not in ALLOWED:
        return {"reason": "wifi_change_only"}
    if _rpc()._radio_up():
        return {"reason": "closing"}             # on the home WiFi already: this link is not the hotspot
    if isinstance(msg.get("argj"), str):         # a paired app may sign; the setup code is enough here
        try:
            msg["args"] = json.loads(msg["argj"]) if msg["argj"] else {}
        except Exception:
            return {"reason": "bad argj"}
    return True


# -- Closing ----------------------------------------------------------------------------------

def _close():
    """Hotspot and server down. Returns False when this module has nothing more to do."""
    global _state
    rpc = _rpc()
    if _state == "open":
        rpc.stop_http()
        try:
            _m["_stop_ap"]()
        except Exception as e:
            _m["log"]("[rewifi] stop_ap: %r" % (e,))
        d = rpc.dispatcher()
        d.authorize = _auth
        d._ops.pop("wifi.change", None)
        _m["log"]("[rewifi] hotspot closed")
    _drop_job()
    _state = "closed" if _m["_wifi_restart_due"]() else None
    return _state is not None


def _drop_job():
    """Back to the saved WiFi."""
    global _job
    if _job is None:
        return
    link = _rpc()._link
    link["ssid"], link["password"] = _job["old"]
    link["next"] = link["retry_at"] = 0.0
    _job = None
    _m["pending"].update(ready=False, ssid=None, password=None)


def _online():
    """On WiFi: the old one came back, or the new one works."""
    global _state
    job = _job if _job is not None and _job["n"] else None      # n = tries started
    opened = _state in ("open", "closed")
    _m["_rewifi_off"]()                          # this plug-in has been online: no hotspot any more
    if job is None:
        _close()
    else:
        ssid, pw = job["ssid"], job["pw"]
        ok = _save(ssid, pw)
        _close()
        if ok:
            _rpc()._link["ssid"], _rpc()._link["password"] = ssid, pw
            _m["_last_join"] = {"join_id": job["id"], "ssid": ssid, "ok": True, "reason": None,
                                "attempts": job["n"], "detail": None}
            _m["event"]("[WIFI] new WiFi saved: %s" % ssid)
        else:
            _m["event"]("[WIFI] E5 the new WiFi works but could not be saved - the old one stays")
    _state = None
    if opened:
        _m["_restart_after_hotspot"]()           # Pico: does not come back from here (D-052)
    return False


def _save(ssid, pw):
    """The new WiFi in the saved record; everything else in it stays. True = the next start uses it."""
    c = _m["load_wifi_credentials"]() or {}
    _m["save_wifi_credentials"](ssid, pw, c.get("script_url"), c.get("module_firmware"),
                                c.get("product_id"), c.get("manifest_url"))
    c = _m["load_wifi_credentials"]() or {}      # a refused file write would leave the old file in front
    return c.get("ssid") == ssid and (c.get("password") or "") == pw


# -- The new WiFi -----------------------------------------------------------------------------

def _h_change(args, msg):
    global _job
    RpcError = _rpc().RpcError
    ssid, pw = args.get("ssid"), args.get("password") or ""
    if not isinstance(ssid, str) or not 0 < len(ssid.encode()) <= 32:
        raise RpcError("bad ssid", "1 to 32 bytes")
    if not isinstance(pw, str) or (pw and not 8 <= len(pw.encode()) <= 64):
        raise RpcError("bad password", "8 to 64 characters, or empty for an open network")
    if _job is not None:
        if args.get("join_id") and args.get("join_id") == _job["id"]:
            return _accepted(_job["id"])         # the same request again: its reply was lost
        raise RpcError("busy", "a WiFi is being tried")
    nets, once = _m["_scan_cache"], _m["_refused_once"]
    if not args.get("force") and nets is not None and ssid not in [n["ssid"] for n in nets]:
        if ssid not in once:                     # asked again = tried anyway, as in the setup
            once.add(ssid)
            return {"accepted": False, "reason": "network_not_found", "networks": nets}
    jid = _m["_clean_join_id"](args.get("join_id"))
    if jid is None:
        _m["_join_seq"] += 1
        jid = "%s-%d" % (_m["_JOIN_BOOT"], _m["_join_seq"])
    link = _rpc()._link
    now = time.monotonic()
    _job = {"id": jid, "ssid": ssid, "pw": pw, "old": (link["ssid"], link["password"]),
            "at": now + REPLY_S, "n": 0, "why": []}
    link["ssid"] = None                          # no attempts with the old WiFi meanwhile
    _m["_received_join"], _m["_last_join"] = jid, None
    # `pending` as in the setup: hello {ack} marks it, and the log filter masks its password
    _m["pending"].update(ready=True, acked=False, join_id=jid, ssid=ssid, password=pw)
    _m["log"]("[rewifi] new WiFi received: '%s'" % ssid)
    return _accepted(jid)


def _accepted(jid):
    return {"accepted": True, "mode": "wifi", "join_id": jid, "uptime": round(time.monotonic(), 1)}


def _try(now):
    """Start the next attempt, or give up. Success is seen by tick() (_radio_up)."""
    j, link = _job, _rpc()._link
    if j["n"] == 0 and _m["pending"].get("acked") and j["at"] > now + 0.5:
        j["at"] = now + 0.5                      # the app has the reply; let the ack's reply leave too
    if now < j["at"] or (j["n"] == 0 and now - link.get("kicked", -SETTLE) < SETTLE):
        return
    if j["n"] >= TRIES or "auth" in j["why"]:
        return _give_up()
    j["n"] += 1
    j["at"] = now + TRY_S
    _m["log"]("[rewifi] trying '%s' (%d/%d)" % (j["ssid"], j["n"], TRIES))
    err = _rpc().kick(j["ssid"], j["pw"])
    if err:
        j["why"].append(_m["_join_reason"](err))
        j["err"] = err


def _give_up():
    j, nets = _job, _m["_scan_cache"]
    if "auth" in j["why"] or _m["_timeout_means_auth"](j["ssid"], ["timeout"]):
        why = "auth"                             # DEV-411: the Pico only times out on a wrong password
    elif "not_found" in j["why"] or (nets is not None and j["ssid"] not in [n["ssid"] for n in nets]):
        why = "not_found"
    else:
        why = "timeout"
    _m["_last_join"] = {"join_id": j["id"], "ssid": j["ssid"], "ok": False, "reason": why,
                        "attempts": j["n"], "detail": j.get("err")}
    _m["log"]("[rewifi] '%s' did not work (%s) - the old WiFi stays, hotspot still open" % (j["ssid"], why))
    _drop_job()
    # The last attempt with the new WiFi may still run: leave the radio alone first.
    _rpc()._link["retry_at"] = time.monotonic() + SETTLE
