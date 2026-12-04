# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# dev274_pico_check.py - DEV-274 / T-BRAIN-073: on a Pico 2 W brain the BLE-capable brain code
# leaves the setup path unchanged. Run on the brain at the REPL (code.py stopped):
#   python3 pico.py run dev274_pico_check.py 90
# Imports noknok_main WITHOUT running main(); expects "PICO REGRESSION OK".
import noknok as nk, noknok_main as m
try:
    import noknok_ble
    ver, avail = noknok_ble.__version__, noknok_ble.available()
except ImportError:
    ver, avail = "absent", False
print("versions", m.CODE_VERSION, nk.__version__, ver)
print("available", avail)
print("console kept", nk._console not in (None, False))
m._start_ble_setup()
print("ble after start", m._ble)
m._ble_event("joining", ssid="x")
m._poll_ble()
ok = (not avail) and m._ble is None and nk._console not in (None, False)
print("PICO REGRESSION OK" if ok else "PICO REGRESSION FAIL")
