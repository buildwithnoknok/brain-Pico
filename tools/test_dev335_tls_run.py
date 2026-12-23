# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev335_tls_run.py - DEV-335 / DEV-334, tier S (host Python, no hardware).
#
# DEV-335 (brain deaf on the network ~1 s after the product starts, every boot) and DEV-334
# (product MemoryError after the PicoHub hard reset) come from the DEV-331 64 KB TLS block
# being held in the VM that later runs the product. code.py 0.67 holds it only in a
# "TLS run" (nvm[25]). This test runs the REAL noknok_main.py and checks:
#   - main() takes the block only in a TLS run (or on a parked brain), never otherwise
#   - _need_tls_run(): outside a TLS run it sets the marker and reloads; inside it does nothing
#   - the marker is consumed once (no reload loop)
#   - the due OTA pass, a pending product switch and a missing product ask for a TLS run
#     BEFORE their TLS work
#   - a TLS run always reloads (post-OTA marker set) before the product, offline too
#
# Run from the repo root:   python -I tools/test_dev335_tls_run.py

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
class Reloaded(Exception):
    pass
def _reload():
    raise Reloaded()
stub("supervisor", reload=_reload, runtime=_Any())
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

ns["log"] = lambda *a, **k: None
ns["_release_conductor"] = lambda: None
IDX, MAGIC = ns["TLS_RUN_NVM_INDEX"], ns["TLS_RUN_MAGIC"]
PIDX, PMAGIC = ns["POST_OTA_NVM_INDEX"], ns["POST_OTA_MAGIC"]
check("TLS-run byte does not collide with other nvm users",
      IDX not in (0, 1, 2, 3, 4, 5, 6, 24) and not 7 <= IDX <= 22 and IDX < 64, str(IDX))

# _need_tls_run outside a TLS run: marker + reload
nvm[IDX] = 0
ns["_tls_run"] = False
try:
    ns["_need_tls_run"]("test")
    check("outside a TLS run: reloads", False)
except Reloaded:
    check("outside a TLS run: reloads", True)
check("... and sets the marker", nvm[IDX] == MAGIC)
check("marker taken once", ns["_take_tls_run_marker"]() is True)
check("... and cleared (no loop)", ns["_take_tls_run_marker"]() is False and nvm[IDX] == 0)

# inside a TLS run: nothing happens
ns["_tls_run"] = True
try:
    ns["_need_tls_run"]("test")
    check("inside a TLS run: no reload", True)
except Reloaded:
    check("inside a TLS run: no reload", False)
check("... marker untouched", nvm[IDX] == 0)

# a TLS run always reloads before the product, with the post-OTA marker
ns["_ota_went_online"] = False
nvm[PIDX] = 0
try:
    ns["_reload_for_clean_heap"]()
    check("TLS run: clean-heap reload fires even without an online pass", False)
except Reloaded:
    check("TLS run: clean-heap reload fires even without an online pass", True)
check("... with the post-OTA marker set (next run skips the pass)", nvm[PIDX] == PMAGIC)
nvm[PIDX] = 0
ns["_tls_run"] = False
try:
    ns["_reload_for_clean_heap"]()
    check("normal run, no pass: no reload", True)
except Reloaded:
    check("normal run, no pass: no reload", False)

# source order
main_src = src[src.index("\ndef main():"):]
i_take = main_src.find("_take_tls_run_marker()")
i_hold = main_src.find("_hold_tls_room()")
hold_line = main_src[main_src.rfind("\n", 0, i_hold):i_hold]
cond = main_src[main_src.rfind("if ", 0, i_hold):i_hold]
check("main() reads the marker before taking the block", 0 < i_take < i_hold)
check("main() takes the block only under the TLS-run / parked condition",
      "_tls_run" in cond and "CRASH_MAX" in cond, cond[:80])
check("... still before the first nk.store()", 0 < i_hold < main_src.find("nk.store()"))
i_sw = main_src.find("SWITCH_STORE_KEY)")
check("product switch asks for a TLS run before deleting the request + installing",
      0 < main_src.find('_need_tls_run("product switch') < main_src.find("nk.store().delete(SWITCH_STORE_KEY)"))
i_miss = main_src.find("product.py missing")
check("missing product asks for a TLS run before the download",
      0 < i_miss < main_src.find('_need_tls_run("product download")') <
      main_src.find("_attempt_install(creds.get"))
i_off = main_src.find("offline — running the product")
check("offline branch: TLS run reloads before the product",
      0 < i_off < main_src.find("_reload_for_clean_heap()", i_off) < main_src.find("run_product(connected=False)"))
i_on = main_src.find("_reload_for_clean_heap()")
check("online branch: clean-heap reload before the product",
      0 < i_on < main_src.find("run_product(connected=True)"))
cf = src[src.index("\ndef check_and_flash_modules("):]
cf = cf[:cf.index("\ndef ", 5)]
check("due OTA pass asks for a TLS run after the due check, before going online",
      cf.find("if not _ota_check_due():") < cf.find('_need_tls_run("module update check due")') <
      cf.find("_ota_went_online = True"))

print()
print("ALL PASS" if not fails else "%d FAILED" % fails)
sys.exit(1 if fails else 0)
