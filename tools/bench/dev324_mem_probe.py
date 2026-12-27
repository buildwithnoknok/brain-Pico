# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# dev324_mem_probe.py - DEV-324 bench probe: what one noknok_main build costs the product's heap.
#
# Runs ON the brain at the REPL (code.py stopped). It imports the brain libraries a product
# boot has loaded, then ONE noknok_main build under a test name WITHOUT calling main(), and
# prints the heap before/after, the largest free block and whether the BLE setup code got
# imported (it must not be outside setup mode). Run it once per build and compare the cost.
#
#   1. mpy-cross-10.3.1 each build to a test name: noknok_main.py (old) -> dev324_a.mpy,
#      noknok_main.py (new) -> dev324_b.mpy; put both in / with pico.py put (write window).
#   2. Edit NAME below (or copy the file per build) and: python3 pico.py run dev324_mem_probe.py 90
#   3. Remove /dev324_*.mpy again (storage.remount("/", readonly=False), os.remove, remount ro).
#
# Output: RESULT <name> code <ver> free_before <b> free_after <b> cost <b> largest <b>
#         ble_imported <bool> routes <list or None>
# Bench 6 Dec 2026, Pico 2 W a324, CP 10.3.1: 0.70 cost 128112, 0.71 cost 128832 (+720 B),
# largest free block 132624 both, ble_imported False, routes ['hotspot'].
import gc
import sys

import noknok          # noqa: F401 - loaded on every product boot
import noknok_rpc      # noqa: F401
import wifi            # noqa: F401
import socketpool      # noqa: F401

NAME = "dev324_b"      # the test name of the build to measure


def largest_free_block(limit):
    """Size of the largest bytearray the heap can hand out now. Never with a network connection open: CircuitPython 11 grows
    the heap for the probes and WiFi/TLS stalls (DEV-382)."""
    gc.collect()
    lo, hi = 0, min(limit, gc.mem_free())
    while lo < hi:
        mid = (lo + hi + 1) // 2
        try:
            bytearray(mid)
            lo = mid
        except MemoryError:
            hi = mid - 1
    return lo


gc.collect()
f0 = gc.mem_free()
m = __import__(NAME)
gc.collect()
f1 = gc.mem_free()
print("RESULT", NAME, "code", m.CODE_VERSION, "free_before", f0, "free_after", f1, "cost", f0 - f1,
      "largest", largest_free_block(262144), "ble_imported", "noknok_ble" in sys.modules,
      "routes", m._setup_routes() if hasattr(m, "_setup_routes") else None)
