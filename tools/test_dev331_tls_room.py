# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev331_tls_room.py - DEV-331, tier S (host Python, no hardware).
#
# On the Pico, mbedtls takes its record buffers from the Python heap. The Store's first
# load spread its objects through the one big free block (largest block 135 KB -> 19 KB)
# and the daily OTA pass failed with "module registry unavailable (MemoryError())".
# code.py 0.63 holds a block (TLS_ROOM_BYTES) from before the Store's first use until
# right before the boot's TLS work. This test runs the REAL noknok_main.py and checks:
#   - an RP2 board profile takes the block, an ESP32-S3 profile takes none (S3 unchanged),
#     and so does a brain without noknok_board on another platform (host Python)
#   - the block is big enough for the bench-measured need (open connection ~40 KB + ~15 KB
#     at its first reuse), freeing is idempotent, and a MemoryError while taking it is
#     swallowed (boot as before)
#   - main() takes it BEFORE the first Store use (log_new_boot / nk.store())
#   - every path that does TLS or hands the heap on frees it first: the OTA pass,
#     the product download, the product, the setup hotspot, safe idle, offline rescue
#
# Run from the repo root:   python -I tools/test_dev331_tls_room.py

import os
import re
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


nvm = bytearray(4096)
for name in ("busio", "board", "digitalio", "socketpool", "ssl"):
    stub(name)
stub("adafruit_requests", Session=_Any)
stub("microcontroller", nvm=nvm, cpu=types.SimpleNamespace(uid=bytes([0x82, 0x32, 0xA3, 0x24])))
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=_Any())
stub("adafruit_connection_manager", get_radio_socketpool=lambda r: _Any(),
     get_radio_ssl_context=lambda r: _Any())
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")

src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read().rstrip()
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)
nk = ns["nk"]

fails = 0


def check(name, cond, extra=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name + (("  " + extra) if extra and not cond else ""))
    if not cond:
        fails += 1


class Board:
    def __init__(self, family):
        self.family = family
    def profile(self):
        return {"family": self.family}


def held():
    return ns["_tls_room"]


def reset():
    ns["_free_tls_room"]()


# ── DEV-429: every path with downloads gives the block back first ────────────
_src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
_f = _src[_src.index("def _run_orders("):]
_f = _f[:_f.index("\ndef ", 1) if "\ndef " in _f[1:] else None]
check("_run_orders frees the block before a release is fetched", 0 < _f.find("_free_tls_room()") < _f.index("nu.get("))

# ── which brains take the block ──────────────────────────────────────────────
saved_board = nk._board
try:
    for fam, want in (("rp2350", True), ("rp2040", True), ("esp32s3", False), ("unknown", False)):
        nk._board = Board(fam)
        reset()
        ns["_hold_tls_room"]()
        got = held()
        check("%s takes the block: %s" % (fam, want), (got is not None) == want, repr(type(got)))
        if want:
            check("%s block is TLS_ROOM_BYTES (%d)" % (fam, ns["TLS_ROOM_BYTES"]),
                  isinstance(got, bytearray) and len(got) == ns["TLS_ROOM_BYTES"])
    reset()
    nk._board = None                                  # no noknok_board: sys.platform decides
    ns["_hold_tls_room"]()
    check("no noknok_board on a host Python: no block", held() is None)

    check("block >= 55 KB (bench: ~40 KB connection + ~15 KB at first reuse)",
          ns["TLS_ROOM_BYTES"] >= 55 * 1024, str(ns["TLS_ROOM_BYTES"]))

    nk._board = Board("rp2350")
    ns["_hold_tls_room"]()
    first = held()
    ns["_hold_tls_room"]()
    check("holding twice keeps the one block", held() is first)
    ns["_free_tls_room"]()
    check("free gives it back", held() is None)
    ns["_free_tls_room"]()
    check("free twice is harmless", held() is None)

    # MemoryError while taking it -> boot as before (no block, no exception)
    real_bytearray = ns.get("bytearray", bytearray)
    def no_room(n):
        raise MemoryError()
    ns["bytearray"] = no_room
    try:
        ns["_hold_tls_room"]()
        check("MemoryError while taking it is swallowed", held() is None)
    except MemoryError:
        check("MemoryError while taking it is swallowed", False)
    finally:
        if real_bytearray is bytearray:
            del ns["bytearray"]
        else:
            ns["bytearray"] = real_bytearray
finally:
    nk._board = saved_board
    reset()

# ── order in main(): before the Store's first use ────────────────────────────
main_src = src[src.index("\ndef main():"):]
i_hold = main_src.find("_hold_tls_room()")
i_newboot = main_src.find("log_new_boot()")
i_store = main_src.find("nk.store()")
check("main() takes the block", i_hold > 0)
check("... before log_new_boot()", 0 < i_hold < i_newboot, "%d %d" % (i_hold, i_newboot))
check("... before the first nk.store() in main()", 0 < i_hold < i_store, "%d %d" % (i_hold, i_store))
i_fresh = main_src.find("supervisor.reload()")
check("... after the power-on reload (that run takes nothing)", 0 < i_fresh < i_hold)

# ── every TLS / hand-over path frees it first ────────────────────────────────
for fn in ("check_and_flash_modules", "install_product", "run_product",
           "run_ap_provisioning", "safe_idle", "rescue_offline"):
    m = re.search(r'\ndef %s\([^)]*\):\n    """.*?"""\n(.*?)\n' % fn, src, re.S)
    first = m.group(1).strip() if m else ""
    check("%s frees the block first" % fn, first.startswith("_free_tls_room()"), first[:60])

# The OTA pass's session and the product download's session come after the free.
for fn in ("check_and_flash_modules", "install_product"):
    body = src[src.index("\ndef %s(" % fn):]
    body = body[:body.index("\ndef ", 5)]
    check("%s: free before adafruit_requests.Session" % fn,
          0 < body.find("_free_tls_room()") < max(body.find("adafruit_requests.Session("), body.find("_session()")))

# The OTA pass really runs with the block freed (behaviour, not only source order).
nk._board = Board("rp2350")
ns["_hold_tls_room"]()
seen = []
ns["_skip_ota_once"] = True
ns["_rescue_from_cache"] = lambda why: seen.append(held())
ns["check_and_flash_modules"]({"buzzer": {"min": "3.3.1"}})
check("check_and_flash_modules: block already free when it does its work", seen == [None], repr(seen))
nk._board = saved_board
reset()

print()
print("ALL PASS" if not fails else "%d FAILED" % fails)
sys.exit(1 if fails else 0)
