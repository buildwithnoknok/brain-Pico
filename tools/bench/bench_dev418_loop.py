# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev418_loop.py - DEV-418 / DEV-427 on a real brain, unattended: install as /code.py, keep the original.
# Each cycle: hard reset that counts as a plug-in -> the saved WiFi is "away" (its name is changed in RAM) -> the
# real hotspot opens -> the WiFi is back, in even cycles while the hotspot is open, in odd ones after it timed
# out -> the brain joins and must restart itself once -> online with internet time -> next cycle.
# Start: nvm[28:36] = phase 1, cycles done 0,0, cycles wanted, failures 0, starts 0,0, 0   (dev418.py start N)
# Phase 3 instead of 1: ONE cycle with the real 3 and 10 minutes, the hotspot times out unused, then the WiFi is back.
# Phase 5: one plug-in with the WiFi away for good, hotspot open 200 s, for dev418_client.py (a real device changes it).
# Results in nvm (survive everything) and as "B418 ..." console lines. No file and no saved WiFi is changed.
import time
import microcontroller as mc
import noknok as nk
import noknok_main as m
import noknok_rpc as rpc

AT = 28
ph, lo, hi, want, bad, slo, shi, _ = mc.nvm[AT:AT + 8]
n = lo | hi << 8
starts = (slo | shi << 8) + 1
WAIT, OPEN, FAIL = "25", "200" if ph == 5 else "30", 90
seen = {"open": None, "closed": None, "up": None, "ntp": None, "next": 0, "gap": 0, "last": None, "back": None}


def put(ph, n, bad):
    mc.nvm[AT:AT + 8] = bytes((ph, n & 255, n >> 8, want, bad, starts & 255, starts >> 8, 0))


def go_on(bad):
    """The next plug-in."""
    put(1, n, bad)
    mc.nvm[m.REWIFI_NVM_INDEX] = m.REWIFI_ARMED
    time.sleep(1)
    nk.hard_reset()


def say(what):
    print("B418 %s cycle=%d/%d bad=%d starts=%d t=%.1f mark=%02x free=%d gap=%.2f %s" % (
        what, n, want, bad, starts, time.monotonic(), mc.nvm[m.REWIFI_NVM_INDEX], m.gc.mem_free(), seen["gap"],
        mc.cpu.reset_reason))


def away():                                     # phase 1: hotspot
    global n
    t = time.monotonic()
    if seen["last"] is not None:
        seen["gap"] = max(seen["gap"], t - seen["last"])
    if m._rewifi_open():
        if seen["open"] is None:
            seen["open"] = t
            say("OPEN")
    elif seen["open"] is not None and seen["closed"] is None:
        seen["closed"] = t
        say("TIMEOUT")
    if ph != 5 and seen["back"] is None and seen["open"] is not None and (
            seen["closed"] is not None if n % 2 or ph == 3 else t - seen["open"] > 12):
        seen["back"] = t
        n += 1
        put(2, n, bad)                          # the next start must be the restart of D-052
        say("BACK")
        rpc._link["ssid"], rpc._link["password"] = real["ssid"], real["password"]
        rpc._link["next"] = rpc._link["retry_at"] = 0.0
    if ph != 5 and t > (1000 if ph == 3 else 150 + FAIL):
        n += seen["back"] is None
        say("FAIL no-restart")
        go_on(bad + 1)
    seen["last"] = time.monotonic()


def online():                                   # phase 2: after the restart
    global bad
    t = time.monotonic()
    if t < seen["next"]:
        return
    seen["next"] = t + 2
    if seen["up"] is None and rpc._radio_up():
        seen["up"] = t
    if seen["ntp"] is None and m._rtc_synced:
        seen["ntp"] = t
    say("ONLINE up=%s ntp=%s" % (seen["up"], seen["ntp"]))
    ok = seen["ntp"] is not None and mc.nvm[m.REWIFI_NVM_INDEX] == m.REWIFI_DONE
    if (ok and t > seen["ntp"] + 5) or t > FAIL:
        if not ok:
            bad += 1
            say("FAIL no-internet")
        if n >= want:
            put(0, n, bad)
            m.service_tasks.remove(online)
            say("END")
            return
        go_on(bad)


if ph in (1, 2, 3, 5):
    put(0 if ph == 5 else ph, n, bad)
    _env, _load, _save = nk.env, m.load_wifi_credentials, m.save_wifi_credentials
    real = _load()
    if ph in (1, 5):
        nk.env = lambda k, d=None: {"NOKNOK_BENCH_WIFI_WAIT_S": WAIT, "NOKNOK_BENCH_WIFI_OPEN_S": OPEN}.get(k) or _env(k, d)

    def save(*a):                               # wifi.change saves: from here on the real record counts
        m.load_wifi_credentials = _load
        return _save(*a)

    if ph != 2:
        m.load_wifi_credentials = lambda: dict(real, ssid="noknok-away")
        m.save_wifi_credentials = save
    m.service_tasks.append(online if ph == 2 else away)
m.main()
