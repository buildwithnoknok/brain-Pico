#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# s3_console.py - DEV-326: the ESP32-S3 brain's UART0 console (GPIO43 TX / GPIO44 RX, 115200) on the rig host.
# The S3's own USB is the USB HOST (hub + LEDs 16x), so this adapter is the only console: REPL, logs, recovery.
# The adapter is powered by the host, not by the brain, so the port survives a power cut of the brain.
#
#   s3_console.py capture SECONDS [--out FILE]     passive log, every line time-stamped (does not touch the REPL)
#   s3_console.py wait REGEX [--timeout S] [--out FILE]   capture until a line matches (exit 0) or timeout (exit 1)
#   s3_console.py mac                              WiFi MAC of the brain (for the agent24-open allow-list)
# REPL work (run / exec / put / reset) = tools/pico.py with PICO_PORT=<port> (README). One user of the port at a
# time: never run capture and pico.py together.
import argparse, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from s3rig_conf import conf  # noqa: E402

BAUD = 115200


def port_path():
    return os.environ.get("PICO_PORT") or conf().get("port") or ""


def reset_reason():
    """microcontroller.cpu.reset_reason as text (e.g. 'microcontroller.ResetReason.POWER_ON'), then restart code.py."""
    os.environ.setdefault("PICO_PORT", port())
    import pico
    p = pico.Pico()
    p.enter_raw()
    try:
        out, _ = p.exec_raw("import microcontroller as m;print('RR=' + str(m.cpu.reset_reason))", echo=False, timeout=10)
    finally:
        p.exit_raw()
    p.reset()
    m = re.search(r"RR=(\S+)", out.decode("utf-8", "replace"))
    return m.group(1) if m else None


def port():
    p = port_path()
    if not p:
        sys.exit("no console port: set \"port\" in ~/.config/noknok/s3rig.json or PICO_PORT")
    if not os.path.exists(p):
        sys.exit("console port %s not found - USB-UART adapter plugged in?" % p)
    return p


def log_port():
    """The port to LISTEN on: "log_port" (S3_LOG_PORT) when the rig has a host-powered adapter that only
    listens on GPIO43 (DEV-326: it keeps logging through a power cut and cannot reset the S3), else the
    console "port". The REPL (pico.py, reset_reason, mac, s3_pop) always uses "port"."""
    p = os.environ.get("S3_LOG_PORT") or conf().get("log_port") or ""
    if not p:
        c = port()
        return c + "-log" if not c.startswith("/dev/") and os.path.exists(c + "-log") else c
    if not os.path.exists(p):
        c = port_path()
        if c and not c.startswith("/dev/") and os.path.exists(c + "-log"):
            # DEV-350: the console is the keeper's pty; its listen-only copy `<port>-log` cannot reset the S3 either,
            # does not steal bytes from the REPL, and the keeper reopens the CH340 after a power cut.
            print("note: log port %s not found, listening on the console keeper %s-log" % (p, c), file=sys.stderr)
            return c + "-log"
        sys.exit("log port %s not found - listen-only adapter plugged in?" % p)
    return p


def open_port(timeout=0.5):
    """Open the console with DTR and RTS RELEASED. On a DevKit, DTR/RTS of the on-board USB-UART drive EN and
    IO0 (auto-reset circuit); pyserial asserts both on open, which held the S3 in reset for the whole capture
    and restarted it on close (seen 6 Dec 2026 on the DevKitC: capture read 0 lines, /rpc went down).
    Same rule as tools/pico.py. A plain adapter on GPIO43/44 (no DTR/RTS wired) is not affected."""
    import serial
    s = serial.Serial(None, BAUD, timeout=timeout)
    s.port = log_port()
    s.dtr = False
    s.rts = False
    s.open()
    return s


def stream(seconds, out=None, pattern=None, ser=None):
    """Read lines for up to `seconds`; write them time-stamped to stdout (+ out). Returns the matching line."""
    s = ser or open_port()
    rx = re.compile(pattern) if pattern else None
    f = open(out, "a") if out else None
    buf, t_end = b"", time.monotonic() + seconds
    try:
        while time.monotonic() < t_end:
            buf += s.read(512)
            while b"\n" in buf:
                raw, _, buf = buf.partition(b"\n")
                line = raw.decode("utf-8", "replace").rstrip("\r")
                stamped = "%s %s" % (time.strftime("%H:%M:%S"), line)
                print(stamped, flush=True)
                if f:
                    f.write(stamped + "\n")
                    f.flush()
                if rx and rx.search(line):
                    return line
    finally:
        if f:
            f.close()
        if ser is None:
            s.close()
    return None


def open_test(count, listen):
    """DEV-350: open the REPL console (`port`) `count` times and listen `listen` s each time. A hard reset of the S3
    prints the ROM banner ("ESP-ROM:esp32s3" / "rst:0x"), an idle brain prints nothing. PASS = no open reset it.
    On a DevKit this only passes when `port` is the keeper's pty (s3_console_keeper.py): opening the CH340
    itself always pulses EN (the kernel raises DTR+RTS), whatever the program sets afterwards."""
    import serial
    p, resets = port(), 0
    for i in range(1, count + 1):
        s = serial.Serial(p, BAUD, timeout=0.3)
        buf, t_end = b"", time.monotonic() + listen
        while time.monotonic() < t_end:
            buf += s.read(512)
        s.close()
        hit = b"ESP-ROM" in buf or b"rst:0x" in buf
        resets += hit
        print("open %2d/%d: %s (%d bytes)" % (i, count, "RESET" if hit else "ok", len(buf)), flush=True)
        time.sleep(0.3)
    print("RESULT %s %d of %d opens reset the S3" % ("PASS" if not resets else "FAIL", resets, count))
    return 0 if not resets else 1


def main():
    ap = argparse.ArgumentParser(description="DEV-326 S3 rig UART console")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("capture"); c.add_argument("seconds", type=float); c.add_argument("--out")
    w = sub.add_parser("wait"); w.add_argument("regex"); w.add_argument("--timeout", type=float, default=120); w.add_argument("--out")
    sub.add_parser("mac")
    o = sub.add_parser("opentest", help="DEV-350: open the REPL console N times, fail if any open resets the S3")
    o.add_argument("count", type=int, nargs="?", default=20)
    o.add_argument("--listen", type=float, default=2.0, help="seconds to listen after each open")
    a = ap.parse_args()
    if a.cmd == "capture":
        stream(a.seconds, a.out)
        return 0
    if a.cmd == "wait":
        hit = stream(a.timeout, a.out, a.regex)
        print("RESULT %s" % ("MATCH " + hit if hit else "TIMEOUT after %.0f s" % a.timeout))
        return 0 if hit else 1
    if a.cmd == "opentest":
        return open_test(a.count, a.listen)
    if a.cmd == "mac":
        os.environ.setdefault("PICO_PORT", port())
        import pico
        p = pico.Pico()
        p.enter_raw()
        try:
            out, err = p.exec_raw("import wifi;print(':'.join('%02x' % b for b in wifi.radio.mac_address))", echo=False, timeout=10)
        finally:
            p.exit_raw()
        m = re.search(r"([0-9a-f]{2}(:[0-9a-f]{2}){5})", out.decode("utf-8", "replace"))
        print("RESULT mac %s" % (m.group(1) if m else "UNKNOWN " + (err or out).decode("utf-8", "replace").strip()))
        p.reset()                      # Ctrl-C stopped code.py: start it again
        return 0 if m else 1


if __name__ == "__main__":
    sys.exit(main())
