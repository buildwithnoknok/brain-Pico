# SPDX-License-Identifier: MIT
# Copyright (c) noknok
#
# d102_state.py (DEV-102 bench, runs ON THE PICO via pico.py run; read-only):
# versions, the USB modules found (app PID 4E4E with 0xB1, bootloader PID 4E42), the
# Store "usb" record, the last events, then a LIVENESS loop: every module's app is asked
# 0xB1 once per second for LIVE_S seconds. An app that is reset in between (e.g. an IWDG
# that should not run) stops answering in this host session (DEV-45) -> counted as a miss.
CFG = {}
LIVE_S = CFG.get("live_s", 30)
import time
import microcontroller
import noknok
import noknok_usb
try:
    import noknok_main as m
    code = m.CODE_VERSION
except Exception as e:
    code = "?(%s)" % e
print("code", code, "noknok", noknok.__version__, "noknok_usb", noknok_usb.__version__)
print("ota last check nvm[1:5] =", bytes(microcontroller.nvm[1:5]))
print("usb record:", noknok.store().get("usb"))
for line in (noknok.store().get("events") or [])[-30:]:
    print("  ev", line)
found = noknok_usb.discover()
print("bootloaders (PID 4E42):", sorted(getattr(noknok_usb, "last_bootloaders", None) or []))
apps = []
for serial, kind, mod in found:
    try:
        v = mod.version()
    except Exception as e:
        v = "ERR %r" % e
    print("app", serial, kind, v)
    apps.append((serial, kind, mod))
miss = {s: 0 for s, _, _ in apps}
t0 = time.monotonic()
n = 0
while apps and time.monotonic() - t0 < LIVE_S:
    n += 1
    for serial, kind, mod in apps:
        try:
            if not mod.version():
                miss[serial] += 1
        except Exception:
            miss[serial] += 1
    time.sleep(1)
for serial, kind, mod in apps:
    print("LIVE %s %s: %d/%d answers over %d s" % (kind, serial, n - miss[serial], n, LIVE_S))
