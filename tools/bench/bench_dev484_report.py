#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""bench_dev484_report.py - DEV-484: does `report` tell why a USB module is missing? Runs on the bench Pi (about 2 min).

  PICO_SERIAL=<serial> python3 tools/bench/bench_dev484_report.py <brain ip>

Needs a PicoHub with a USB module on J2 and a product that needs it. Cases: all well; USB port without power (the PicoHub
holds J2 off, as with a weak charger); module waiting in its bootloader. Puts everything back. An unpaired brain, or one paired
with this machine (rpc_call.py pair).
"""
import json
import os
import subprocess
import sys
import time

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, TOOLS)
import rpc_call  # noqa: E402

HOST, fails = sys.argv[1], 0
PRE = "import noknok; c = noknok.Conductor(); c.enumerate_all(); "


def pico(*a):
    return subprocess.run([sys.executable, os.path.join(TOOLS, "pico.py")] + list(a), capture_output=True, text=True,
                          timeout=60).stdout


def reports(max_s=60):
    end = time.time() + max_s
    while time.time() < end:
        try:
            r = rpc_call.call(HOST, "report", {"part": "hardware"})
            if r.get("part") == "hardware":
                return rpc_call.call(HOST, "report", {}), r
        except Exception:
            pass
        time.sleep(1)
    sys.exit("RESULT FAIL no answer from the brain")


def check(name, ok, r):
    global fails
    fails += not ok
    size = len(json.dumps(r))
    print("%s %s (%d bytes)%s" % ("PASS" if ok else "FAIL", name, size, "" if ok else "  " + json.dumps(r)), flush=True)


try:
    a, r = reports()
    print("brain", a["versions"], "usb", r["usb"], "expected", r["expected"], "boot", r["boot"])
    good = r["usb"]["devices"] or []
    check("all well: powered, detected, listed", r["usb"]["powered"] and r["usb"]["detected"] and good and not r["missing"], r)
    check("normal report as before", "power" not in a and a["versions"] and a["boot"].get("reset"), a)
    for _ in range(3):                      # a Ctrl-C can crash the brain (DEV-462): then the port was not switched
        pico("exec", PRE + "print(c.picohub.set_rail('usb', False)); noknok.hard_reset()")
        time.sleep(8)
        n, r = reports()
        if n["boot"]["reason"] == "safemode":
            print("NOTE the brain went through safe mode:", [e for e in n["events"] if "[SAFE]" in e][-1:])
        if r["usb"]["powered"] is False:
            break
    print("usb", r["usb"], "missing", r["missing"], "warnings", r["power"].get("warnings"))
    check("no power on the USB port", r["usb"]["powered"] is False and r["missing"], r)
    pico("exec", PRE + "print(c.picohub.set_rail('usb', 'auto')); noknok.hard_reset()")
    time.sleep(8)
    _, r = reports()
    check("power back: found again", r["usb"]["powered"] and not r["missing"], r)
    rpc_call.call(HOST, "reboot", {})       # the starts without the module parked the product: three new tries
    time.sleep(12)
    _, r = reports()
    check("product runs again", r["state"] == "provisioned", r)
finally:
    print("RESULT", "FAIL" if fails else "PASS")
sys.exit(1 if fails else 0)
