#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# s3_cut.py - DEV-326: a real power cut of the ESP32-S3 brain + the console log of its restart, in one call.
#   s3_cut.py [--off 5] [--capture 90] [--expect REGEX] [--out FILE]
# 1. opens the UART console first (the adapter is host-powered, so it keeps listening through the cut)
# 2. cuts the brain's supply with the rig's Shelly plug (shelly.py cycle: the PLUG switches itself back on
#    after --off seconds, so a crashed host cannot leave the brain dark)
# 3. logs the restart and decides:
#    PASS = the ESP32-S3 ROM printed "rst:0x1 (POWERON" (a real power-on, not a soft reset: the ROM line is
#           the hardware's own reset cause) AND, if --expect is given, that regex appeared afterwards
#           (default: CircuitPython's code.py banner).
# Exit 0 PASS, 1 FAIL, 2 setup problem. Plug name from s3rig.json "plug" (S3Power on agent-hq; shelly.py guards
# the others). Reserve the rig first: ~/bench/rig reserve s3 ...
import argparse, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "rig"))           # tools/bench/rig/shelly.py
from s3rig_conf import conf  # noqa: E402
import s3_console  # noqa: E402


def main():
    c = conf()
    ap = argparse.ArgumentParser(description="DEV-326 S3 power cut + restart log")
    ap.add_argument("--off", type=float, default=5, help="seconds without power")
    ap.add_argument("--capture", type=float, default=90, help="seconds of console log after the cut")
    ap.add_argument("--expect", default=r"code\.py output:", help="regex that must follow the power-on")
    ap.add_argument("--plug", default=c.get("plug"))
    ap.add_argument("--out", default=os.path.expanduser("~/runs/s3/cut_%s.log" % time.strftime("%Y%m%d_%H%M%S")))
    a = ap.parse_args()
    if not a.plug:
        print("RESULT SETUP no plug: set \"plug\" in ~/.config/noknok/s3rig.json")
        return 2
    import shelly
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    ser = s3_console.open_port()          # DTR/RTS released: opening must not reset the S3
    ser.reset_input_buffer()
    before = shelly.status(a.plug)
    if not before.get("output"):
        print("RESULT SETUP plug %s is OFF before the test - not cutting" % a.plug)
        return 2
    t_cut = time.strftime("%H:%M:%S")
    shelly.cycle(a.plug, a.off, wait=False)       # plug restores itself after a.off s
    with open(a.out, "a") as f:
        f.write("=== power cut %s, plug %s, %.0f s off ===\n" % (t_cut, a.plug, a.off))
    try:
        hit_rom = s3_console.stream(a.off + 30, a.out, r"rst:0x1 \(POWERON", ser=ser)
        hit_exp = s3_console.stream(a.capture, a.out, a.expect, ser=ser) if (hit_rom and a.expect) else None
        port_dropped = False
    except Exception:          # board-powered UART chip (DevKitC on-board CH340): the port vanished with the cut
        hit_rom, hit_exp, port_dropped = None, None, True
    try:
        ser.close()
    except Exception:  # noqa: BLE001
        pass
    reason = None
    if port_dropped:
        # Board-powered UART chip (DevKitC on-board CH340): the port vanishes with the cut and comes back at
        # power-on, and the FIRST open after that re-enumeration resets the S3 once (EN pulse; measured
        # 6 Dec 2026: /rpc uptime back to 0 after the first open, not after the second). Opening it here
        # would restart the very boot under test, and the new ROM line would also read rst:0x1 (an EN reset
        # is reported as POWERON), so this console cannot prove anything about a cut. Do not touch the port.
        t_end = time.time() + a.off + 10          # the plug restores itself after a.off s: wait for it
        while time.time() < t_end and not shelly.status(a.plug).get("output"):
            time.sleep(1.0)
        print("RESULT SETUP " + json.dumps({
            "verdict": "SETUP", "cut_at": t_cut, "plug": a.plug,
            "why": "console port dropped with the cut (board-powered USB-UART); its first re-open resets the S3. "
                   "Use a host-powered adapter listening on GPIO43 (RX + GND only), or check the brain over WiFi.",
            "plug_on_after": bool(shelly.status(a.plug).get("output")), "log": a.out}))
        return 2
    after = shelly.status(a.plug)
    ok = bool(hit_rom) and (bool(hit_exp) or not a.expect) and bool(after.get("output"))
    res = {"verdict": "PASS" if ok else "FAIL", "cut_at": t_cut, "off_s": a.off, "plug": a.plug,
           "poweron_proof": ("cpu.reset_reason " + str(reason)) if port_dropped else ("ROM rst:0x1" if hit_rom else None),
           "port_dropped": port_dropped, "expect": a.expect, "expect_seen": bool(hit_exp),
           "plug_on_after": bool(after.get("output")), "log": a.out}
    print("RESULT " + json.dumps(res))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
