# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# corrupt_image_check.py - DEV-309 / QA-Testing T-MOD-004. Runs ON THE BRAIN PICO (pico.py run).
#
# Proves that a corrupted module image never gets past the brain's integrity gates, using the
# brain's OWN code (noknok_fetch + noknok_main), on a test-only cache slot "t004test":
#   /data/fw_t004test.bin + /data/fw_t004test.json   (removed again at the end)
# No module is touched: nothing is sent to any module, nothing is flashed, no module is parked.
#
# Cases (each prints "CASE <name> PASS|FAIL <detail>"):
#   dl_flip      download with one byte flipped  -> fetch_to_cache raises crc32, old cache kept, no .tmp
#   dl_short     download 100 bytes short        -> fetch_to_cache raises size,  old cache kept, no .tmp
#   cache_flip   cache .bin with one byte flipped after the sidecar was written
#                -> open_cached, _cache_open, _cached_image (parked-module rescue),
#                   _cached_usb_image (USB flash) all raise; _cache_damage names it (online pass refetches)
#   cache_short  cache .bin truncated            -> same gates raise
#   control_good intact cache + good download    -> accepted (proves the gates are not just always-refuse)
# Last line: "RESULT corrupt rejected K of N, control ok|FAIL". A brain where noknok_main does not
# import adds a failed case "noknok_main_import" (K < N), so the run can never PASS without it.
#
# Needs code 0.74+ (noknok_main.mpy with _cache_open/_cache_damage) and noknok_fetch 1.1.0.
import json
import os
import gc
import noknok as nk
import noknok_fetch as nf

T = "t004test"
BIN = "%s/fw_%s.bin" % (nk.DATA_DIR, T)
META = "%s/fw_%s.json" % (nk.DATA_DIR, T)
SIZE = 4096


def good_image():
    # deterministic, non-trivial bytes (a real app image is KBs; >= 256 B is required)
    return bytes(((i * 37) ^ (i >> 3)) & 0xFF for i in range(SIZE))


GOOD = good_image()
GOOD_CRC = nf._crc32_update(GOOD)


def flipped(b, at=1000):
    x = bytearray(b)
    x[at] ^= 0x01
    return bytes(x)


class FakeResp:
    def __init__(self, body):
        self.body = body
        self.status_code = 200
        self.headers = {"content-length": str(len(body))}

    def iter_content(self, chunk_size=1024):
        for i in range(0, len(self.body), chunk_size):
            yield self.body[i:i + chunk_size]

    def close(self):
        pass


class FakeSession:
    """Stands in for adafruit_requests: serves one fixed body, no network."""
    def __init__(self, body):
        self.body = body

    def get(self, url, timeout=30):
        return FakeResp(self.body)


SPEC = {"version": "9.9.9", "layout": 1, "size": SIZE, "crc32": "%08x" % GOOD_CRC}


def put_cache(image, meta):
    with nk.writable():
        nk.write_atomic(BIN, image)
        nk.write_atomic(META, json.dumps(meta))


def read_file(p):
    try:
        with open(p, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def cleanup():
    with nk.writable():
        for p in (BIN, META, BIN + ".tmp"):
            nk.remove(p)


results = []


def case(name, ok, detail):
    results.append((name, ok))
    print("CASE %s %s %s" % (name, "PASS" if ok else "FAIL", detail))


def raises(fn):
    """(True, reason) if fn() raised ValueError, (False, what it returned) otherwise."""
    try:
        r = fn()
        try:
            r[0].close()            # (CachedImage, meta) from _cache_open
        except Exception:
            pass
        return False, "accepted"
    except ValueError as e:
        return True, str(e)


try:
    import noknok_main as nm
    print("noknok_main", nm.CODE_VERSION, "| noknok", getattr(nk, "__version__", "?"),
          "| noknok_fetch", nf.__version__)
except Exception as e:                       # recorded as a FAILED case below
    nm = None
    print("noknok_main not importable (%r): brain-side gates tested via noknok_fetch only" % e)
gc.collect()

# a stale test slot from an aborted run must not decide anything
cleanup()

# Bob, DEV-309 review: without noknok_main only the noknok_fetch gates would be tested, and the
# rescue / USB / refetch gates would silently drop out - that must never be a PASS.
if nm is None:
    case("noknok_main_import", False, "noknok_main did not import: rescue/USB/refetch gates untested")


def dl_case(name, body, want_word):
    put_cache(GOOD, {"version": "1.0.0", "layout": 1, "size": SIZE, "crc32": "%08x" % GOOD_CRC})
    before_bin, before_meta = read_file(BIN), read_file(META)
    try:
        nf.fetch_to_cache(FakeSession(body), "http://t004.invalid/x.bin", BIN, META, SPEC)
        case(name, False, "download ACCEPTED")
        return
    except ValueError as e:
        why = str(e)
    kept = read_file(BIN) == before_bin and read_file(META) == before_meta
    no_tmp = read_file(BIN + ".tmp") is None
    case(name, want_word in why and kept and no_tmp,
         "refused (%s), old cache kept %s, tmp left %s" % (why, kept, not no_tmp))


def cache_case(name, image):
    put_cache(image, {"version": "9.9.9", "layout": 1, "size": SIZE, "crc32": "%08x" % GOOD_CRC})
    meta = json.loads(read_file(META))
    gates = [("open_cached", lambda: nf.open_cached(BIN, meta))]
    if nm is not None:
        gates += [("_cache_open", lambda: nm._cache_open(T)),
                  ("_cached_image(rescue)", lambda: nm._cached_image({"type": T, "bootloader_layout": 1})),
                  ("_cached_usb_image", lambda: nm._cached_usb_image({"type": T}))]
    ok, parts = True, []
    for g, fn in gates:
        r, why = raises(fn)
        ok = ok and r
        parts.append("%s %s" % (g, "refused" if r else "ACCEPTED"))
    if nm is not None:
        dmg = nm._cache_damage(T, meta)
        ok = ok and dmg is not None
        parts.append("_cache_damage=%r" % dmg)
    case(name, ok, "; ".join(parts))


dl_case("dl_flip", flipped(GOOD), "crc32")
dl_case("dl_short", GOOD[:-100], "size")
cache_case("cache_flip", flipped(GOOD))
cache_case("cache_short", GOOD[:-100])

# control: the same gates accept an intact image (else the cases above prove nothing)
control = True
try:
    nf.fetch_to_cache(FakeSession(GOOD), "http://t004.invalid/x.bin", BIN, META, SPEC)
    meta = json.loads(read_file(META))
    nf.open_cached(BIN, meta).close()
    if nm is not None:
        img, _ = nm._cache_open(T)
        img.close()
        nm._cached_image({"type": T, "bootloader_layout": 1}).close()
        if nm._cache_damage(T, meta) is not None:
            raise ValueError("_cache_damage flags a good image")
    print("CASE control_good PASS intact image accepted by every gate")
except Exception as e:
    control = False
    print("CASE control_good FAIL %r" % e)

cleanup()
print("slot removed:", read_file(BIN) is None and read_file(META) is None)
n_ok = sum(1 for _, ok in results if ok)
print("RESULT corrupt rejected %d of %d, control %s" % (n_ok, len(results), "ok" if control else "FAIL"))
