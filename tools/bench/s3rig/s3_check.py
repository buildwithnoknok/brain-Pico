#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# s3_check.py - DEV-326: preflight of the ESP32-S3 rig. Read-only: switches nothing, does not touch the REPL.
# One line per item, then "RESULT READY" (exit 0) or "RESULT NOT READY: <items>" (exit 1).
# Items: rig config, console port, Bluetooth adapter powered, PoP file (mode/length only), Shelly plug ON,
# reservation of rig `s3`, BLE advertising of the brain (only if --ble; it is in setup mode only then).
import argparse, asyncio, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "rig"))
from s3rig_conf import conf, DEFAULT_POP_FILE, PATH  # noqa: E402


def sh(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return 99, str(e)


def main():
    ap = argparse.ArgumentParser(description="DEV-326 S3 rig preflight")
    ap.add_argument("--ble", action="store_true", help="also scan for the brain's setup advertising")
    a = ap.parse_args()
    c, bad = conf(), []

    def item(name, ok, detail):
        print("%-10s %-4s %s" % (name, "OK" if ok else "FAIL", detail))
        if not ok:
            bad.append(name)

    item("config", bool(c), PATH if c else "missing %s (README step 1)" % PATH)
    p = c.get("port") or os.environ.get("PICO_PORT")
    item("console", bool(p) and os.path.exists(p or ""), p or "no port configured")
    rc, out = sh(["bluetoothctl", "show"])
    item("bluetooth", rc == 0 and "Powered: yes" in out, "adapter powered" if "Powered: yes" in out else out.splitlines()[0] if out else "bluetoothctl missing")
    pop = os.path.expanduser(c.get("pop_file", DEFAULT_POP_FILE))
    if os.path.exists(pop):
        mode = os.stat(pop).st_mode & 0o777
        item("pop-file", mode == 0o600 and os.path.getsize(pop) > 1, "mode %o, %d bytes" % (mode, os.path.getsize(pop)))
    else:
        item("pop-file", False, "missing %s (s3_pop.py init)" % pop)
    if c.get("plug"):
        try:
            import shelly
            s = shelly.status(c["plug"])
            item("plug", s.get("output") is True, "%s output=%s %.1f W" % (c["plug"], s.get("output"), s.get("apower_w") or 0))
        except Exception as e:  # noqa: BLE001
            item("plug", False, "%s: %s" % (c["plug"], e))
    else:
        item("plug", False, "no \"plug\" in config")
    rc, out = sh([os.path.expanduser("~/bench/rig"), "status"])
    line = next((l for l in out.splitlines() if l.startswith("s3 ")), "no s3 entry in the rig table")
    print("%-10s %-4s %s" % ("rig", "info", line))
    if a.ble:
        async def scan():
            from bleak import BleakScanner
            f = await BleakScanner.discover(timeout=8, return_adv=True)
            pre = c.get("ble_prefix", "noknok-setup")
            return [(a_.local_name or d.name, a_.rssi) for d, a_ in f.values() if (a_.local_name or d.name or "").startswith(pre)]
        try:
            hits = asyncio.run(scan())
            item("ble-adv", bool(hits), ", ".join("%s %d dBm" % h for h in hits) or "no brain advertising (setup mode?)")
        except Exception as e:  # noqa: BLE001
            item("ble-adv", False, str(e))
    print("RESULT READY" if not bad else "RESULT NOT READY: " + ", ".join(bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
