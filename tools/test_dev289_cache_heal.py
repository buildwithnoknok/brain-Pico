# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev289_cache_heal.py - DEV-289, tier S (host Python, no hardware).
#
# The online OTA pass skipped the download when the cache SIDECAR (fw_<type>.json)
# already named the published version + crc32. A .bin damaged after its sidecar was
# written was then refused at flash time on every boot and never fetched again.
# Since code.py 0.57 the pass streams the cached .bin against its sidecar before it
# skips (read-only); a damaged, truncated or missing .bin is fetched again.
# Drives the REAL check_and_flash_modules() cache loop with a real cache folder and
# the real noknok_fetch.open_cached(); only the download itself is faked.
#
# Run from the repo root:   python -I tools/test_dev289_cache_heal.py

import json
import os
import sys
import tempfile
import types
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)

fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-66s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    if not cond:
        fails += 1


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


for name in ("busio", "board", "digitalio", "socketpool", "ssl"):
    stub(name)
stub("adafruit_requests", Session=lambda pool, ctx: object())
stub("microcontroller", nvm=bytearray(4096), cpu=types.SimpleNamespace(uid=bytes(range(8)), temperature=25.0))
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=_Any())
stub("adafruit_connection_manager", get_radio_socketpool=lambda r: object(),
     get_radio_ssl_context=lambda r: object())
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")

src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)

import noknok_fetch  # noqa: E402  (the real one; only fetch_to_cache is replaced)

TMP = tempfile.mkdtemp(prefix="dev289_")
ns["_cache_paths"] = lambda t: (os.path.join(TMP, "fw_%s.bin" % t), os.path.join(TMP, "fw_%s.json" % t))
GOOD = bytes((i * 13 + 1) & 0xFF for i in range(16000))
CRC = "%08x" % (zlib.crc32(GOOD) & 0xFFFFFFFF)
SPEC = {"version": "3.5.0", "layout": 2, "url": "https://example.invalid/buzzer.bin",
        "size": len(GOOD), "crc32": CRC}
LOGS, FETCHES = [], []
ns["log"] = lambda m: LOGS.append(str(m))
ns["_ota_check_due"] = lambda: True
ns["_resolve_module_firmware"] = lambda session, mf: ({"buzzer": dict(SPEC)}, None)
ns["get_conductor"] = lambda rescue_get_image=None: None     # stop right after the cache loop


def fake_fetch(session, url, bin_path, meta_path, spec, limit=None):
    """Stands in for the download: writes the good image + sidecar like the real one."""
    FETCHES.append(url)
    with open(bin_path, "wb") as fh:
        fh.write(GOOD)
    with open(meta_path, "w") as fh:
        json.dump({"version": spec["version"], "layout": spec["layout"],
                   "size": len(GOOD), "crc32": CRC}, fh)
    return len(GOOD)


noknok_fetch.fetch_to_cache = fake_fetch


def cache(binary):
    b, j = ns["_cache_paths"]("buzzer")
    if binary is None:
        if os.path.exists(b):
            os.remove(b)
    else:
        with open(b, "wb") as fh:
            fh.write(binary)
    with open(j, "w") as fh:          # sidecar of the GOOD image, as the fetch wrote it
        json.dump({"version": "3.5.0", "layout": 2, "size": len(GOOD), "crc32": CRC}, fh)


def run():
    LOGS.clear(); FETCHES.clear()
    ns["_field_alerts"].clear()
    ns["check_and_flash_modules"]({"buzzer": {"min": "3.5.0"}})
    with open(ns["_cache_paths"]("buzzer")[0], "rb") as fh:
        return fh.read() == GOOD


print("DEV-289: the OTA pass heals a damaged cache entry")
cache(GOOD)
healed = run()
check("intact cache, current sidecar -> NO download", FETCHES == [] and healed, FETCHES)

flipped = bytearray(GOOD); flipped[5000] ^= 0x01
cache(bytes(flipped))
healed = run()
check("one flipped byte (sidecar still current) -> fetched again", len(FETCHES) == 1, FETCHES)
check("  ...cache holds the good image afterwards", healed)
check("  ...log says why", any("damaged" in l and "crc32" in l for l in LOGS),
      [l for l in LOGS if "damaged" in l][:1])
check("  ...next due boot: intact -> no download", (run(), FETCHES == [])[1], FETCHES)

cache(GOOD[:-100])
check("truncated .bin -> fetched again, healed", run() and len(FETCHES) == 1, FETCHES)
cache(None)
check(".bin missing, sidecar present -> fetched again, healed", run() and len(FETCHES) == 1, FETCHES)

cache(bytes(flipped))
SPEC["url"] = None
run_ok = run()
check("damaged but no URL published -> no download, no crash", FETCHES == [] and not run_ok, FETCHES)
SPEC["url"] = "https://example.invalid/buzzer.bin"

print("\nRESULT %s (%d failure(s))" % ("PASS" if not fails else "FAIL", fails))
sys.exit(1 if fails else 0)
