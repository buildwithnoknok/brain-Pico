#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_flash_s3.py - DEV-322: break an ESP32-S3 brain on purpose and repair it with the browser image,
# hands-free, on the S3 rig (tools/bench/s3rig/README.md). Run with the rig venv (esptool + pyserial).
#
# The repair writes EXACTLY what the web page writes: the parts and offsets of manifest-recovery.json /
# manifest-wipe.json from a build_brain_s3.py output dir. The web page uses esptool-js over Web Serial;
# this uses esptool over the rig's USB-UART (auto-reset into the same ROM download mode). Only the
# transport differs, the bytes and addresses are the same.
#
#   bench_flash_s3.py break code DIR     code.py on the brain becomes garbage (SyntaxError at every boot)
#   bench_flash_s3.py break loop DIR     code.py resets the chip at once (endless reboot loop)
#   bench_flash_s3.py break fs DIR       the filesystem's first 64 KB are erased (FAT gone)
#   bench_flash_s3.py repair DIR [--wipe] [--seconds 240]   write the image like the web page, then judge the boot
#   bench_flash_s3.py observe SECONDS    console log only
# Every command prints one RESULT line; exit 0 PASS, 1 FAIL, 2 rig problem. Logs: ~/runs/s3/dev322/.
#
# Reserve the rig first (`~/bench/rig reserve s3 ...`). Back up the brain's flash before the first break
# (esptool read-flash 0 0x800000 ...): a repair replaces every file; the Store (nvs) is kept unless --wipe.

import argparse
import json
import os
import re
import subprocess
import sys
import time

BAUD_FLASH = 460800          # 921600 corrupts reads on the DevKitC's CH340 (4 Dec 2026)
BAUD_CONSOLE = 115200
LOGDIR = os.path.expanduser("~/runs/s3/dev322")


def conf_port():
    p = os.environ.get("PICO_PORT")
    if not p:
        try:
            p = json.load(open(os.path.expanduser("~/.config/noknok/s3rig.json"))).get("port")
        except OSError:
            p = None
    if not p or not os.path.exists(p):
        print("RESULT RIG console port not found (%s)" % p)
        sys.exit(2)
    return p


def esptool(port, *args):
    cmd = [sys.executable, "-m", "esptool", "--chip", "esp32s3", "-p", port, "-b", str(BAUD_FLASH)] + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def capture(port, seconds, log, until=None):
    """Console lines for `seconds` (DTR/RTS released: the CH340's auto-reset must not hold the chip)."""
    import serial
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, BAUD_CONSOLE, 0.5
    s.dtr = False
    s.rts = False
    s.open()
    lines, buf, t0 = [], b"", time.monotonic()
    with open(log, "a") as f:
        while time.monotonic() - t0 < seconds:
            buf += s.read(512)
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode("utf-8", "replace").rstrip("\r")
                stamp = "%7.1f " % (time.monotonic() - t0)
                lines.append(stamp + line)
                f.write(stamp + line + "\n")
                f.flush()
                if until and until(lines):
                    s.close()
                    return lines
    s.close()
    return lines


def manifest(d, kind):
    m = json.load(open(os.path.join(d, "manifest-%s.json" % kind)))
    return [(p["offset"], os.path.join(d, p["path"])) for p in m["builds"][0]["parts"]]


def build_info(d):
    for fn in os.listdir(d):
        if fn.startswith("noknok-brain-s3-") and fn.endswith(".json"):
            return json.load(open(os.path.join(d, fn)))
    print("RESULT RIG no build manifest in %s" % d)
    sys.exit(2)


def has(lines, rx):
    r = re.compile(rx)
    return any(r.search(l) for l in lines)


PROBE = (
    "import os\n"
    "def e(p):\n"
    "    try:\n"
    "        os.stat(p); return True\n"
    "    except OSError:\n"
    "        return False\n"
    "s = False\n"
    "try:\n"
    "    import noknok\n"
    "    s = bool((noknok.store().get('wifi') or {}).get('ssid'))\n"
    "except Exception as x:\n"
    "    s = 'err %r' % (x,)\n"
    "print('PROBE wifi=%s product=%s store_wifi=%s' % (e('/data/wifi.json'), e('/data/product.py'), s))\n")


def probe(port, log):
    """Read the brain's state over the UART REPL (interrupts the product), then restart code.py."""
    pico = os.environ.get("PICO_PY", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pico.py"))
    env = dict(os.environ, PICO_PORT=port)
    r = subprocess.run([sys.executable, pico, "exec", PROBE], capture_output=True, text=True, env=env, timeout=90)
    subprocess.run([sys.executable, pico, "reset"], capture_output=True, text=True, env=env, timeout=60)
    open(log, "a").write("--- probe ---\n" + r.stdout + r.stderr)
    m = re.search(r"PROBE wifi=(\w+) product=(\w+) store_wifi=(.+)", r.stdout)
    if not m:
        return {}
    b = lambda v: True if v == "True" else False if v == "False" else v.strip()
    return {"wifi": b(m.group(1)), "product": b(m.group(2)), "store_wifi": b(m.group(3))}


def cmd_break(a, port, log):
    info = build_info(a.dir)
    fs = next(p for p in info["parts"] if p["part"] == "fs")
    fs_off = int(fs["offset"], 16)
    if a.how == "fs":
        rc, out = esptool(port, "erase-region", hex(fs_off), "0x10000")
        open(log, "a").write(out)
        if rc:
            print("RESULT RIG esptool erase-region failed (see %s)" % log)
            return 2
    else:
        # Change code.py IN PLACE inside the image's filesystem part (same length: the FAT and the
        # directory entry stay valid), then write that part. The file content is contiguous in the image.
        img = bytearray(open(os.path.join(a.dir, fs["file"]), "rb").read())
        code = next(f for f in info["files"] if f["path"] == "code.py")
        orig = open(a.code_py, "rb").read()
        if len(orig) != code["size"] or img.count(orig) != 1:
            print("RESULT RIG code.py of %s not found once in the image (give --code-py of the same commit)" % a.code_py)
            return 2
        if a.how == "code":
            bad = b"\x00\xff\xfe noknok DEV-322 deliberately broken code.py ((("
        else:
            bad = b"import microcontroller\nmicrocontroller.reset()\n"
        bad = (bad + b"\n#" + b"x" * len(orig))[:len(orig) - 1] + b"\n"
        i = img.find(orig)
        img[i:i + len(orig)] = bad
        tmp = os.path.join(LOGDIR, "fs-broken-%s.bin" % a.how)
        open(tmp, "wb").write(img)
        rc, out = esptool(port, "write-flash", hex(fs_off), tmp)
        open(log, "a").write(out)
        if rc or "Hash of data verified" not in out:
            print("RESULT RIG esptool write failed (see %s)" % log)
            return 2
    lines = capture(port, a.seconds, log)
    boots = sum(1 for l in lines if "rst:0x" in l)
    ran = has(lines, r"\[boot\] noknok .* starting")
    syntax = has(lines, r"SyntaxError|Traceback")
    print("RESULT %s break=%s rom_boots=%d brain_started=%s traceback=%s log=%s" % (
        "PASS" if not ran else "FAIL", a.how, boots, ran, syntax, log))
    return 0 if not ran else 1


def cmd_repair(a, port, log):
    kind = "wipe" if a.wipe else "recovery"
    args = ["--after", "hard-reset", "write-flash"]
    for off, path in manifest(a.dir, kind):
        if not os.path.exists(path):
            print("RESULT RIG part missing: %s" % path)
            return 2
        args += [hex(off), path]
    t0 = time.monotonic()
    rc, out = esptool(port, *args)
    open(log, "a").write(out)
    n_parts = len(manifest(a.dir, kind))
    verified = out.count("Hash of data verified")
    if rc or verified != n_parts:
        print("RESULT FAIL esptool rc=%d, %d of %d parts verified (see %s)" % (rc, verified, n_parts, log))
        return 1
    t_flash = time.monotonic() - t0
    # The brain's own log lines reach UART0 only when the USB port is a host (noknok._print, DEV-274);
    # with the USB a device they go to the USB console. So the console is judged by CircuitPython's own
    # output and the product's print(), and the brain's STATE is read over the UART REPL afterwards.
    if a.wipe:
        done = lambda L: has(L, r"No credentials|\[ble\] setup over Bluetooth|starting AP provisioning")
    else:
        done = lambda L: has(L, a.expect)
    lines = capture(port, a.seconds, log, until=done)
    checks = {"boot.py ran": has(lines, r"noknok boot: CIRCUITPY drive"),
              "no traceback": not has(lines, r"Traceback")}
    st = probe(port, log)
    if a.wipe:
        checks["no wifi.json"] = st.get("wifi") is False
        checks["Store empty (no wifi copy)"] = st.get("store_wifi") is False
    else:
        # The image writes NO /data: a wifi.json + product.py there afterwards = restored from the Store
        # copy, joined the WiFi and downloaded the product, all without the app.
        checks["wifi.json rebuilt from Store"] = st.get("wifi") is True
        checks["product downloaded"] = st.get("product") is True
        checks["product runs"] = done(lines)
    ok = all(checks.values())
    t_ready = next((l.split()[0] for l in lines if done([l])), "-")
    print("RESULT %s repair=%s flash=%.0fs ready_after=%ss %s log=%s" % (
        "PASS" if ok else "FAIL", kind, t_flash, t_ready,
        " ".join("%s=%s" % (k.replace(" ", "_"), v) for k, v in checks.items()), log))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="Break and repair an ESP32-S3 brain with the browser image (DEV-322).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("break")
    b.add_argument("how", choices=("code", "loop", "fs"))
    b.add_argument("dir")
    b.add_argument("--code-py", default=os.path.expanduser("~/brain-Pico/software/code.py"))
    b.add_argument("--seconds", type=float, default=40)
    r = sub.add_parser("repair")
    r.add_argument("dir")
    r.add_argument("--wipe", action="store_true")
    r.add_argument("--seconds", type=float, default=240)
    r.add_argument("--expect", default=r"\[boot\] product.py present|bench product up",
                   help="console regex that means 'the product runs' (default: the brain's log line or the "
                        "Button Light bench product's start line)")
    o = sub.add_parser("observe")
    o.add_argument("seconds", type=float)
    a = ap.parse_args()
    os.makedirs(LOGDIR, exist_ok=True)
    log = os.path.join(LOGDIR, time.strftime("%Y%m%d-%H%M%S-") + a.cmd + ".log")
    port = conf_port()
    if a.cmd == "break":
        return cmd_break(a, port, log)
    if a.cmd == "repair":
        return cmd_repair(a, port, log)
    lines = capture(port, a.seconds, log)
    print("RESULT PASS %d lines log=%s" % (len(lines), log))
    return 0


if __name__ == "__main__":
    sys.exit(main())
