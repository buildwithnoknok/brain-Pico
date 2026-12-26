# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev447_rejoin.py - runs ON the brain (paste into the REPL or pico.py run), ESP32-S3 (DEV-447) and Pico 2 W (DEV-448).
# Does a join with the right password work after one with a wrong password, and does connect() keep its time limit?
# Uses only CircuitPython (no noknok_rpc.fresh_join, which would hide a fault). Reads the brain's own saved WiFi, prints
# no password, writes nothing. Restart the brain afterwards.
# MODE "rejoin":  ROUNDS times wrong, then right. LIMITS = time limit of the wrong and of the right join.
# MODE "limit":   time that connect(timeout=0.5) and connect(timeout=5) take. Run it with the router on, with the
#                 router off, and with the router's DHCP server off.
import json, time, wifi
import noknok_secret

MODE, ROUNDS, LIMITS = "rejoin", 10, (0.5, 15)

with open("/data/wifi.json") as f:
    c = noknok_secret.opened(json.load(f))
ssid, right = c["ssid"], c.get("password") or ""


def join(pw, limit):
    t = time.monotonic()
    try:
        wifi.radio.connect(ssid, pw, timeout=limit)
        how = "ok"
    except Exception as e:
        how = "%s: %s" % (type(e).__name__, e)
    return how, time.monotonic() - t


good, late = 0, 0
for n in range(1, ROUNDS + 1):
    wifi.radio.stop_station()
    time.sleep(1)
    if MODE == "rejoin":
        a, ta = join("wrong-password-1", LIMITS[0])
        b, tb = join(right, LIMITS[1])
        good += b == "ok"
        print("%d wrong: %s %.2f s | right: %s %.2f s" % (n, a, ta, b, tb))
    else:
        for limit in (0.5, 5):
            wifi.radio.stop_station()
            time.sleep(1)
            a, ta = join(right, limit)
            late += ta > limit + 0.1
            print("%d limit %.1f s: %s after %.2f s" % (n, limit, a, ta))
if MODE == "rejoin":
    print("RESULT %s joined %d/%d" % ("PASS" if good == ROUNDS else "FAIL", good, ROUNDS))
else:
    print("RESULT %s over the limit: %d of %d" % ("FAIL" if late else "PASS", late, 2 * ROUNDS))
