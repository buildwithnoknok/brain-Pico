# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# hashlib_leak_check.py - DEV-301: runs ON an S3 brain (pico.py run). Proves hashlib frees its PSA hash
# operation (adafruit/circuitpython#11966, fixed by #11995): CircuitPython 11.0.0-alpha/beta builds without the
# fix failed after ~1700-1950 hashlib objects ("Unsupported hash algorithm") and BLE no longer started.
#   A  6000 sha256 objects, no explicit gc (the finaliser only runs when the GC runs by itself)
#   B  6000 sha256 objects, gc.collect() every 200
#   C  3000 sha1 objects, no explicit gc
#   D  BLE afterwards: adapter on, advertise for 1 s, adapter state
# Last line: "RESULT hashlib leak PASS|FAIL <cp version> ..."
#   PICO_PORT=$HOME/s3rig/console python3 tools/pico.py run tools/bench/s3rig/hashlib_leak_check.py
import gc, os, time, hashlib

ver = os.uname().version
print("CP", ver)
fails = []


def run(name, algo, count, every):
    n = 0
    t = time.monotonic()
    try:
        while n < count:
            h = hashlib.new(algo)
            h.update(b"x")
            h.digest()
            n += 1
            if every and n % every == 0:
                gc.collect()
        print("%s: %d %s objects, no failure (%.1f s)" % (name, n, algo, time.monotonic() - t))
    except Exception as e:
        print("%s FAILED after %d: %r" % (name, n, e))
        fails.append(name)


run("A", "sha256", 6000, 0)
run("B", "sha256", 6000, 200)
run("C", "sha1", 3000, 0)
try:
    import _bleio
    a = _bleio.adapter
    a.enabled = True
    a.start_advertising(b"\x02\x01\x06\x05\x09leak", connectable=False)
    time.sleep(1)
    adv = a.advertising
    a.stop_advertising()
    print("D: BLE enabled=%s advertised=%s" % (a.enabled, adv))
    if not adv:
        fails.append("D")
except Exception as e:
    print("D FAILED: BLE did not start: %r" % (e,))
    fails.append("D")
gc.collect()
print("mem_free", gc.mem_free())
print("RESULT hashlib leak %s %s (15000 objects; failed: %s)" % ("FAIL" if fails else "PASS", ver, ",".join(fails) or "none"))
