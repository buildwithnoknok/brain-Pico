# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-222 S5 host helper for the S3-Zero on its CH340 UART adapter (no auto-reset wiring).
# Usage:
#   python zs.py log SECONDS            - print console output (incl. ROM/2nd-stage bootloader lines)
#   python zs.py exec "python code"     - run code via raw REPL, print result
#   python zs.py dl                     - enter ROM download mode from CP (force-download bit + reset)
#   python zs.py resetlog SECONDS       - microcontroller.reset() then log
import sys, time, serial

PORT = "COM30"


def opn():
    return serial.Serial(PORT, 115200, timeout=0.1)


def read_for(s, secs, until=None):
    buf = b""
    end = time.time() + secs
    while time.time() < end:
        d = s.read(4096)
        if d:
            buf += d
            if until and until in buf:
                break
    return buf


def raw_enter(s):
    s.write(b"\r\x03\x03")
    time.sleep(0.3)
    s.write(b"\r\x03")
    read_for(s, 1.0)
    s.write(b"\x01")
    b = read_for(s, 3.0, b"raw REPL; CTRL-B to exit\r\n>")
    if b"raw REPL" not in b:
        # maybe at "press any key" prompt
        s.write(b"\r")
        read_for(s, 2.0)
        s.write(b"\x03\x01")
        b = read_for(s, 3.0, b"raw REPL; CTRL-B to exit\r\n>")
        if b"raw REPL" not in b:
            raise RuntimeError("no raw REPL: %r" % b[-300:])


def raw_exec(s, code, timeout=30):
    data = code.encode()
    for i in range(0, len(data), 256):
        s.write(data[i:i + 256])
        time.sleep(0.03)
    s.write(b"\x04")
    b = read_for(s, timeout, b"\x04>")
    if not b.startswith(b"OK"):
        raise RuntimeError("raw exec failed: %r" % b[:300])
    out, _, rest = b[2:].partition(b"\x04")
    err = rest.partition(b"\x04")[0]
    return out.decode(errors="replace"), err.decode(errors="replace")


def exec_code(code, timeout=30, leave=True):
    with opn() as s:
        raw_enter(s)
        out, err = raw_exec(s, code, timeout)
        if leave:
            s.write(b"\x02")
        return out, err


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "log":
        with opn() as s:
            sys.stdout.write(read_for(s, float(sys.argv[2])).decode(errors="replace"))
    elif cmd == "exec":
        o, e = exec_code(sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 30)
        print(o, end="")
        if e:
            print("ERR:", e)
    elif cmd == "dl":
        with opn() as s:
            raw_enter(s)
            s.write(b"import microcontroller as m\r\nm.on_next_reset(m.RunMode.BOOTLOADER)\r\nm.reset()\r\n\x04")
            print(read_for(s, 3.0).decode(errors="replace"))
    elif cmd == "resetlog":
        with opn() as s:
            raw_enter(s)
            s.write(b"import microcontroller\r\nmicrocontroller.reset()\r\n\x04")
            sys.stdout.write(read_for(s, float(sys.argv[2])).decode(errors="replace"))
