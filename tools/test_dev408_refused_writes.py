# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev408_refused_writes.py - DEV-408, tier S (host Python, no hardware).
# The brain refuses every save although its drive is hidden by setting, because boot.py did not hide
# it at the last hard reset and a USB host owns it. Real noknok.writable() and the real start
# (_main()) of noknok_main, with a model of CircuitPython's drive lock:
#   ok       - writable: no restart, no nvm write, no alert
#   once     - refused, a hard reset cures it: ONE restart, then the save works
#   forever  - refused after the restart too: no second restart, alert E5, one event only
#   loop     - fine at the check, refused again at the save: still one restart per power-on
#   resume   - a pending product switch / update check / download is kept over the restart
#   maker    - drive visible on purpose: never a restart
# Run from the repo root:   python -I tools/test_dev408_refused_writes.py
import os
import sys
import types

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
SW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "software")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostfs                     # noqa: E402
hostfs.sandbox()                  # the brain's /data is a temporary folder, never the PC's own
sys.path.insert(0, SW)


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


class HardReset(BaseException):
    pass


class Reload(BaseException):
    pass


class Reached(BaseException):
    """The start got as far as the step named in args[0]."""


class Drive:
    """'/' as CircuitPython sees it: while a USB host owns the drive, remount raises."""
    def __init__(self):
        self.readonly, self.owned, self.remounts = True, False, 0

    def getmount(self, path):
        return self

    def remount(self, path, readonly=False):
        self.remounts += 1
        if self.owned:
            raise RuntimeError("Cannot remount path when visible via USB.")
        self.readonly = readonly


def raiser(exc, *args):
    def f(*a, **k):
        raise exc(*args)
    return f


drive = Drive()
RR = types.SimpleNamespace(POWER_ON="POWER_ON", SOFTWARE="SOFTWARE", WATCHDOG="WATCHDOG")
RUN = types.SimpleNamespace(STARTUP="STARTUP", REPL_RELOAD="REPL", SUPERVISOR_RELOAD="RELOAD",
                            AUTO_RELOAD="AUTO")
mc = types.ModuleType("microcontroller")
mc.nvm = bytearray(4096)
mc.ResetReason = RR
mc.cpu = types.SimpleNamespace(uid=bytes([0x82, 0x32, 0xA3, 0x24]), reset_reason=RR.SOFTWARE)
mc.reset = raiser(HardReset)
sys.modules["microcontroller"] = mc
st = types.ModuleType("storage")
st.getmount, st.remount = drive.getmount, drive.remount
sys.modules["storage"] = st
sv = types.ModuleType("supervisor")
sv.RunReason = RUN
sv.runtime = types.SimpleNamespace(safe_mode_reason=None, run_reason=RUN.SUPERVISOR_RELOAD)
sv.reload = raiser(Reload)
sys.modules["supervisor"] = sv
for name in ("busio", "board", "digitalio", "socketpool", "ssl", "adafruit_requests",
             "adafruit_connection_manager"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["wifi"] = types.SimpleNamespace(radio=_Any(), AuthMode=_Any())
m = types.ModuleType("adafruit_httpserver")
m.Server, m.Request, m.Response, m.POST = _Any, _Any, _Any, "POST"
sys.modules["adafruit_httpserver"] = m

import noknok as nk        # noqa: E402

SETTING = {"NOKNOK_USB_DRIVE": 0}
nk.env = lambda key, default=None: SETTING.get(key, default)
nk.clean_tmp = lambda *a: 0
nk.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: 0.0, time=lambda: 0)
src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
code = compile(src, "noknok_main.py", "exec")
KEYS = []                                # Store keys of pending work, filled from the real code
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-74s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    fails += not cond


def start(reason=RR.SOFTWARE, **over):
    """One start of the brain (new interpreter state). Returns (how it ended, ns, events)."""
    ns = {"__name__": "code_under_test"}
    exec(code, ns)
    KEYS[:] = [ns["SWITCH_STORE_KEY"], ns["OTA_DUE_KEY"]]
    events = []
    mc.cpu.reset_reason = reason
    if reason == RR.POWER_ON:            # only this block of _main() needs a fresh start
        ns["_is_fresh_start"] = lambda: True
        ns["_fast_boot_wanted"] = lambda: True
    else:
        ns["_is_fresh_start"] = lambda: False
        ns["_fast_boot_wanted"] = lambda: False
    ns["event"] = events.append
    ns["log"] = events.append
    ns["log_new_boot"] = ns["set_signal"] = ns["_report_pin_config"] = lambda *a: None
    ns["_board_line"] = lambda: "host"
    ns["_hold_tls_room"] = ns["_release_conductor"] = lambda *a: None
    ns["_need_tls_run"] = ns["sync_time_ntp"] = lambda *a: None
    ns["load_wifi_credentials"] = lambda: {"ssid": "x", "password": "y", "manifest_url": "m"}
    ns["_fast_boot"] = raiser(Reached, "fast boot")
    ns["connect_wifi"] = raiser(Reached, "wifi")
    ns["run_ap_provisioning"] = raiser(Reached, "setup")
    ns["run_product"] = raiser(Reached, "product")
    ns["alert_customer"] = raiser(Reached, "past the update check")
    ns.update(over)
    try:
        ns["_main"]()
        end = "returned"
    except HardReset:
        end = "restart"
    except Reload:
        end = "reload"
    except Reached as e:
        end = e.args[0]
    return end, ns, events


def cold(owned=False):
    mc.nvm[:] = bytes(4096)
    for k in KEYS:
        nk.store().delete(k)
    drive.owned, drive.readonly = owned, True
    SETTING["NOKNOK_USB_DRIVE"] = 0


def fs(events):
    return [e for e in events if e.startswith("[FS]")]


def e5(ns):
    return [r for r in ns["_alert_rows"]() if r["code"] == "E5"]


W = 26
print("writable")
cold()
before = bytes(mc.nvm)
end, ns, ev = start()
check("start goes on, no restart", end == "wifi", end)
check("no event, no alert, nvm untouched, drive read-only again",
      not fs(ev) and not e5(ns) and bytes(mc.nvm) == before and drive.readonly)

print("refused once (a hard reset runs boot.py, which hides the drive)")
cold(owned=True)
end, ns, ev = start()
check("the brain restarts itself", end == "restart" and mc.nvm[W] == 0x5C, (end, mc.nvm[W]))
check("one event names the reason", len(fs(ev)) == 1 and "visible via USB" in fs(ev)[0], fs(ev))
drive.owned = False
end, ns, ev = start()
check("the next start goes on", end == "wifi" and not fs(ev) and not e5(ns), (end, fs(ev)))
with nk.writable():
    check("and a save works", not drive.readonly and nk.fs_refused is None)

print("refused for ever")
cold(owned=True)
ends, evs = [], []
for _ in range(5):
    end, ns, ev = start()
    ends.append(end)
    evs += fs(ev)
check("exactly one restart in 5 starts", ends == ["restart"] + ["wifi"] * 4, ends)
check("the app gets E5 with the reason", len(e5(ns)) == 1 and "visible via USB" in str(e5(ns)), e5(ns))
check("two events in all (restarting, still refused), not one per start",
      len(evs) == 2 and " E5 " in evs[1], evs)
check("a failed download is reported as E5", ns["_download_code"]() == "E5")
end, ns, ev = start(RR.POWER_ON)
check("a real power-on grants one new restart", end == "restart", end)
end, ns, ev = start()
check("... and only one", end == "wifi", end)

print("fine at the check, refused at the save (the USB host comes back later)")
cold()
SWITCH = {"script_url": "s", "manifest_url": "m2", "product_id": "p"}
n_restart = 0


def refused_install(*a):
    drive.owned = True
    with nk.writable():
        pass
    return False


for i in range(3):                      # DEV-396: three counted attempts
    drive.owned = False
    end, ns, ev = start(connect_wifi=lambda *a: True, socketpool=_Any(),
                        product_script_exists=lambda: False, install_product=refused_install)
    n_restart += end == "restart"
    if i == 0:
        check("missing product: restart instead of setup mode", end == "restart", end)
check("no restart loop although every start's own check passes", n_restart == 1, n_restart)
check("then, after the third attempt, setup is offered", end == "setup", end)

print("what was pending is kept over the restart")
cold()
_, ns, _ = start()
KEY = ns["SWITCH_STORE_KEY"]
nk.store().set(KEY, SWITCH)
end, ns, ev = start(connect_wifi=lambda *a: True, socketpool=_Any(),
                    product_script_exists=lambda: True, install_product=refused_install)
check("product switch: restart, the switch is still pending",
      end == "restart" and nk.store().get(KEY) == SWITCH, (end, nk.store().get(KEY)))
for i in range(2):                      # DEV-396: attempts 2 and 3
    drive.owned = False
    end, ns, ev = start(connect_wifi=lambda *a: True, socketpool=_Any(),
                        product_script_exists=lambda: True, install_product=refused_install,
                        check_and_flash_modules=lambda f: None)
check("refused three times: the switch is dropped, old product stays",
      end == "past the update check" and nk.store().get(KEY) is None, (end, nk.store().get(KEY)))


def refused_check(f):
    mc.nvm[1:5] = b"\x01\x02\x03\x04"            # _mark_ota_checked()
    refused_install()


cold()
nk.store().set(ns["OTA_DUE_KEY"], 1)
end, ns, ev = start(connect_wifi=lambda *a: True, socketpool=_Any(),
                    product_script_exists=lambda: True, check_and_flash_modules=refused_check)
check("update check: restart, the check is due again",
      end == "restart" and nk.store().get(ns["OTA_DUE_KEY"]) == 1 and mc.nvm[1:5] == bytes(4),
      (end, bytes(mc.nvm[1:5])))

print("limits")
cold(owned=True)
SETTING["NOKNOK_USB_DRIVE"] = 1
end, ns, ev = start()
check("drive visible on purpose: no restart, no alert", end == "wifi" and not fs(ev) and not e5(ns), end)
cold(owned=True)


class DeadNvm(bytearray):
    def __setitem__(self, k, v):
        if k == W:
            return                       # the write does not stick
        super().__setitem__(k, v)


keep, mc.nvm = mc.nvm, DeadNvm(4096)
end, ns, ev = start()
check("marker cannot be stored: no restart (it could loop), alert instead",
      end == "wifi" and len(e5(ns)) == 1, end)
mc.nvm = keep

print("\n%s (%d failure%s)" % ("ALL PASS" if not fails else "FAIL", fails, "" if fails == 1 else "s"))
sys.exit(1 if fails else 0)
