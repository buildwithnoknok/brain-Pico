#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""bench_dev471_wrong_date.py - DEV-471: a saved "last update check" in the future must not stop the daily update check.

  PICO_SERIAL=<serial> python3 bench_dev471_wrong_date.py [--lib /devlib]

Needs a set-up brain with internet and a product. Saves 1 Jan 2061 as the time of the last check, starts the brain's program from the
console and reads what it says: PASS = the check is due at once, FAIL = "not due" (software before 0.136). About 30 s.
--lib: run test modules (.mpy) from that folder of the drive instead of the ones in the image. Afterwards the time is deleted, so the
next start does a normal check, and the brain restarts. Exit 0 PASS, 1 FAIL, 2 no answer (no internet?).
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pico                                   # noqa: E402  (tools/pico.py)

lib = sys.argv[2] if sys.argv[1:2] == ["--lib"] else None
SET = "import microcontroller as u, noknok as nk\nu.nvm[1:5] = (%d).to_bytes(4, 'little'); nk.store().delete('ota_due'); u.nvm[25] = 0\n"
b = pico.Pico()
b.enter_raw()
b.exec_raw(SET % 2871763200, echo=False)
b.ser.write((("import sys; sys.path.insert(0, %r)\n" % lib if lib else "")
             + "import noknok_main as m\nprint('VERSION', m.CODE_VERSION)\nm.main()\n").encode() + b"\x04")
text, end, res = b"", time.time() + 40, 2
while time.time() < end and res == 2:
    text += b.ser.read(512)
    res = 0 if b"update check due" in text else 1 if b"update check not due" in text else 2
    if res == 2 and b"RTC synced" in text and end > time.time() + 4:
        end = time.time() + 4                 # the decision follows the clock within a second
if res == 2 and b"RTC synced" in text:
    res = 1                                   # the clock is right and nothing says "due"
for line in text.decode("utf-8", "replace").splitlines():
    if "VERSION" in line or "[ntp]" in line or "update check" in line:
        print("  ", line[:150])
b.enter_raw()
b.exec_raw(SET % 0, echo=False)
b.exit_raw()
b.ser.write(b"\x04")
print("RESULT", ("PASS", "FAIL", "SETUP: no internet time")[res])
sys.exit(res)
