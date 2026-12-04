# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev336_cp_hashlib.py - DEV-336, tier S (host Python, no hardware).
#
# CircuitPython 10.3.1 on the Pico 2 W has a hashlib with ONLY new() (dir(hashlib) == ['new'],
# measured on Pi4RFID 5 Dec 2026). noknok_install 1.0.0 called hashlib.sha256(), which CPython
# has, so its host tests passed while every multi-file switch crashed the real brain.
# This test runs the whole DEV-120 install test (tools/test_dev120_install.py) with a hashlib
# shaped like CircuitPython's, and checks code.py keeps the old product when the installer raises.
#
# Run from the repo root:   python -I tools/test_dev336_cp_hashlib.py

import hashlib as _real
import os
import runpy
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))

cp = types.ModuleType("hashlib")
cp.new = _real.new                      # the only name CircuitPython's hashlib has
assert not hasattr(cp, "sha256")
sys.modules["hashlib"] = cp

print("== DEV-120 install test with a CircuitPython-like hashlib (only new())")
try:
    runpy.run_path(os.path.join(HERE, "test_dev120_install.py"), run_name="__main__")
    code = 0
except SystemExit as e:
    code = e.code or 0

# code.py: an exception from the installer must not end code.py (old product stays).
src = open(os.path.join(HERE, "..", "software", "noknok_main.py"), encoding="utf-8").read()
body = src[src.index("\ndef install_product("):]
body = body[:body.index("\ndef ", 5)]
i = body.find("ni.install(")
wrapped = i > 0 and body.rfind("try:", 0, i) > body.rfind("\n    del m", 0, i) and "except Exception" in body[i:]
print("install_product catches any installer exception:", "PASS" if wrapped else "FAIL")
if not wrapped:
    code = code or 1
print()
print("ALL PASS" if code == 0 else "FAILED (exit %s)" % code)
sys.exit(code)
