# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev388_h0.py - DEV-388 boot decisions + the DEV-404/405 fixes, tier S (host Python).
#   route   - _fast_boot_wanted(): fast only when nothing is due (ota_due, product switch, TLS run,
#             3 strikes, NOKNOK_FAST_BOOT = 0 each send the boot to the full path).
#   DEV-404 - a module below the product's floor forces the full path ONCE per daily cycle
#             (floor_try); the next fast boot starts the product with the alert, no reload loop.
#             The floor met again clears the flag; a new daily check (_after_join) clears it too.
#   DEV-405 - the full path that ends offline clears ota_due (source check of _main).
#
# Run from the repo root:   python -I tools/test_dev388_h0.py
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

class Done(Exception):
    pass

st = nk.store()
CREDS = {"ssid": "x", "password": "", "module_firmware": {"buzzer": {"min": "99.0.0"}}}
ns["load_wifi_credentials"] = lambda: CREDS
ns["product_script_exists"] = lambda: True
ns["_free_tls_room"] = lambda: None
ns["_usb_configured"] = lambda: False
ns["_hard_reset_if_needed"] = lambda: None
ns["start_app_channel"] = lambda: None
def _run_product(connected):
    raise Done()
ns["run_product"] = _run_product
ns["event"] = lambda *a, **k: None

def clear():
    for k in ("ota_due", "floor_try", ns["SWITCH_STORE_KEY"]):
        st.delete(k)
    nvm[ns["TLS_RUN_NVM_INDEX"]] = 0
    nvm[ns["CRASH_NVM_INDEX"]] = 0
    os.environ.pop("NOKNOK_FAST_BOOT", None)
    del ns["_field_alerts"][:]

print("route: _fast_boot_wanted")
clear()
check("nothing due -> fast", ns["_fast_boot_wanted"]() is True)
st.set("ota_due", 1)
check("ota_due -> full path", ns["_fast_boot_wanted"]() is False)
clear(); st.set(ns["SWITCH_STORE_KEY"], {"script_url": "u"})
check("product switch pending -> full path", ns["_fast_boot_wanted"]() is False)
clear(); nvm[ns["TLS_RUN_NVM_INDEX"]] = ns["TLS_RUN_MAGIC"]
check("TLS run marker -> full path", ns["_fast_boot_wanted"]() is False)
clear(); ns["_set_crash_count"](3)
check("3 strikes -> full path", ns["_fast_boot_wanted"]() is False)
clear(); os.environ["NOKNOK_FAST_BOOT"] = "0"
check("NOKNOK_FAST_BOOT = 0 -> full path", ns["_fast_boot_wanted"]() is False)
clear()
ns["product_script_exists"] = lambda: False
check("no product.py -> full path", ns["_fast_boot_wanted"]() is False)
ns["product_script_exists"] = lambda: True

class Mod:
    def __init__(self, fw):
        self.firmware_version = fw
class FakeC:
    _FW_GROUPS = nk.Conductor._FW_GROUPS
    _USB_FW_GROUPS = nk.Conductor._USB_FW_GROUPS
    def __init__(self, fw):
        self.buzzer = [Mod(fw)]; self.knob = []; self.ledbutton = []; self.display = []
        self.picohub = None; self.leds = []; self.leds16 = []; self.handed = False
    _picohub_fw = []
    def _i2c_total(self):
        return 1
    def hand_over(self):
        self.handed = True

def boot(fw):
    c = FakeC(fw)
    ns["get_conductor"] = lambda rescue_get_image=None: c
    try:
        ns["_fast_boot"](CREDS, False)
    except Reloaded:
        return "reload", c
    except Done:
        return "product", c
    return "returned", c

print("DEV-404: floor miss forces the full path once per daily cycle")
clear()
r, c = boot("3.6.0")
check("1st boot below the floor -> reload into the full path", r == "reload", r)
check("  ...ota_due + floor_try set", st.get("ota_due") and st.get("floor_try"))
st.delete("ota_due")                       # the full path ran its update pass
r, c = boot("3.6.0")
check("2nd boot still below the floor -> product starts (no loop)", r == "product", r)
check("  ...with the customer alert", any("floor" in a for a in ns["_field_alerts"]),
      str(ns["_field_alerts"]))
check("  ...and the hand-over", c.handed)
check("  ...no new ota_due written", not st.get("ota_due"))
loops = 0
for _ in range(10):
    r, _c = boot("3.6.0")
    loops += r == "reload"
check("10 more boots: 0 reloads", loops == 0, str(loops))
ns["_ota_check_due"] = lambda: True
ns["sync_time_ntp"] = lambda *a, **k: None
ns["_mdns_wanted"] = lambda: False
ns["socketpool"] = types.SimpleNamespace(SocketPool=lambda r: None)
ns["_after_join"]()
check("new daily check (_after_join) -> ota_due set, floor_try cleared",
      st.get("ota_due") and not st.get("floor_try"))
clear(); st.set("floor_try", 1)
r, c = boot("99.0.0")
check("floor met -> product, floor_try cleared", r == "product" and not st.get("floor_try"), r)

print("DEV-405: a full path that ends offline clears ota_due")
main_src = src[src.index("\ndef _main():"):]
off = main_src[main_src.index("offline — running the product without updates"):]
check("offline branch deletes ota_due before the product",
      off.find("delete(OTA_DUE_KEY)") != -1 and off.find("delete(OTA_DUE_KEY)") < off.find("run_product("))

print("reset: the boot flags are wiped by a factory reset")
check("ota_due + floor_try in Conductor._RESET_KEYS",
      "ota_due" in nk.Conductor._RESET_KEYS and "floor_try" in nk.Conductor._RESET_KEYS)

print("\n%s" % ("ALL PASS" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
