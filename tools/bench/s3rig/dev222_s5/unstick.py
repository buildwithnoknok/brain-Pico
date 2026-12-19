# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-222 S5 recovery: the S3 is in a ROM download-mode reset loop because the RTC watchdog stays armed
# across a SYSTEM reset (~80 ms period). Blast SYNC + WRITE_REG(unlock RWDT) + WRITE_REG(RWDT off) as one
# burst, repeatedly, until a burst lands inside a ROM listening window and the reset spam stops.
import struct, sys, time, serial

RTC = 0x60008000
WDTCONFIG0 = RTC + 0x98
WDTWPROTECT = RTC + 0xB0
WKEY = 0x50D83AA1


def slip(pkt):
    return b"\xc0" + pkt.replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc") + b"\xc0"


def cmd(op, data, chk=0):
    return slip(struct.pack("<BBHI", 0, op, len(data), chk) + data)


SYNC = cmd(0x08, b"\x07\x07\x12\x20" + b"\x55" * 32)


def wreg(addr, val):
    return cmd(0x09, struct.pack("<IIII", addr, val, 0xFFFFFFFF, 0))


BURST = SYNC + wreg(WDTWPROTECT, WKEY) + wreg(WDTCONFIG0, 0) + wreg(WDTWPROTECT, 0)

s = serial.Serial("COM30", 115200, timeout=0)
t_end = time.time() + float(sys.argv[1] if len(sys.argv) > 1 else 60)
last_boot = time.time()
buf = b""
n = 0
while time.time() < t_end:
    s.write(BURST)
    n += 1
    time.sleep(0.004)
    d = s.read(4096)
    if d:
        buf = (buf + d)[-2000:]
        if b"ESP-ROM" in d or b"rst:" in d:
            last_boot = time.time()
    if time.time() - last_boot > 1.5:
        print("reset spam stopped after %d bursts" % n)
        s.close()
        sys.exit(0)
print("still looping after %d bursts; tail: %r" % (n, buf[-200:]))
sys.exit(1)
