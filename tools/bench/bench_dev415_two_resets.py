#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev415_two_resets.py - DEV-415: does a second reset in the first second of a start leave an ESP32-S3
# brain in "user" safe mode, where safemode.py does not run and the brain stays dark?
# Runs on the bench host, brain on a UART adapter:
#   PICO_PORT=/dev/serial/by-id/<adapter> python3 bench_dev415_two_resets.py [tries, default 20]
#
# How the second reset is made: no program runs in the first second, so nothing on the serial line can reset
# the brain there. CircuitPython (supervisor/shared/safe_mode.c) writes a mark into a register that survives a
# reset (RTC_CNTL_STORE0 = "user" safe mode), waits 1 s and takes it away again. A reset during that second is
# a reset with the mark still set. This script sets the mark itself and then really resets the brain. So the
# result is measured; the moment of the reset is emulated. A real button or a real power dip is a separate test.
#
#   plain  reset without the mark (control)                -> expected: normal start
#   early  mark set, then reset                            -> two resets within a second
#   dip    mark set, reset reported as a power dip         -> a dip in the first second: safemode.py runs
#          (the hint IDF's own brownout handler leaves)       and restarts the brain, with the mark still set
#   dark   after one dip: watch the console for 2 minutes. Does the brain come back by itself?
#
# Result 25 Dec 2026, S3-Zero, image 0.99.2: plain 0/20, early 20/20, dip 20/20 in "user" safe mode, dark for 2 min.
#
# Writes nothing to the drive. The dip case makes safemode.py count in nvm[6]; nvm[0:64] is put back at the end.
# The saved event history (Store "events", 30 lines) is NOT put back: the dip case fills it with [SAFE] BROWNOUT lines.
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from pico import Pico                                                                    # noqa: E402

MARK = 0xAD000000 | (18 << 8) | 0xAF        # SAFE_MODE_DATA_GUARD | SAFE_MODE_USER << 8 (11.0.0)
DIP = 0x80000000 | (9 << 16) | 9            # esp_reset_reason_set_hint(ESP_RST_BROWNOUT)
STORE0, STORE6 = 0x60008050, 0x600080C8     # RTC_CNTL_STORE0_REG, RTC_CNTL_STORE6_REG (ESP32-S3)

ASK = """import supervisor, microcontroller, memorymap, struct
r = memorymap.AddressRange(start=%d, length=4)
print("ST", supervisor.runtime.safe_mode_reason, microcontroller.cpu.reset_reason, "%%08x" %% struct.unpack("<I", r[0:4])[0], microcontroller.nvm[6])
""" % STORE0


def poke(address, value):
    return ("import memorymap, struct\n"
            "memorymap.AddressRange(start=%d, length=4)[0:4] = struct.pack('<I', %d)\n" % (address, value))


def listen(p, secs, until=None):
    """Console text for up to `secs`; ends early when `until` (regex) shows up."""
    buf, end = "", time.monotonic() + secs
    while time.monotonic() < end:
        buf += p.ser.read(max(1, p.ser.in_waiting)).decode("utf-8", "replace")
        if until and re.search(until, buf):
            break
    return buf


def reset(p, code="", secs=12, until=None):
    """Run `code`, then a real chip reset. Returns the console text after it."""
    p.enter_raw()
    p.ser.write((code + "import microcontroller\nmicrocontroller.reset()\n").encode() + b"\x04")
    return listen(p, secs, until)


def state(p):
    for last in (False, True):
        try:
            p.enter_raw()
            out, err = p.exec_raw(ASK, echo=False)
            p.exit_raw()
            m = re.search(r"ST (\S+) (\S+) (\S+) (\d+)", out.decode("utf-8", "replace"))
            if m:
                return m.group(1).split(".")[-1], m.group(2).split(".")[-1], m.group(3), int(m.group(4))
            raise TimeoutError("no answer: %r %r" % (out[-200:], err[-200:]))
        except TimeoutError:
            if last:
                raise
            time.sleep(3)


def run(p, code):
    p.enter_raw()
    out, err = p.exec_raw(code, echo=False)
    p.exit_raw()
    if err:
        raise SystemExit("RESULT SETUP: %s" % err.decode("utf-8", "replace"))
    return out.decode("utf-8", "replace")


def main():
    tries = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    p = Pico()
    print("found:", state(p))
    nvm = re.search(r"NVM ([0-9a-f]+)", run(p, "import microcontroller, binascii\n"
                    "print('NVM', binascii.hexlify(microcontroller.nvm[0:64]).decode())\n")).group(1)
    count = {}
    sm_text = {}
    try:
        for case, code in (("plain", ""), ("early", poke(STORE0, MARK)),
                           ("dip", poke(STORE0, MARK) + poke(STORE6, DIP))):
            for n in range(1, tries + 1):
                if case == "dip":                          # full count of restarts for safemode.py
                    code_n = "import microcontroller\nmicrocontroller.nvm[6] = 0xA0\n" + code
                else:
                    code_n = code
                text = reset(p, code_n, 9)
                got = state(p)
                ran = len(re.findall(r"safemode\.py: safe mode", text))
                print("%s %2d/%d: safe mode %s, reset %s, mark %s, safemode.py ran %d time(s)"
                      % ((case, n, tries) + got[:3] + (ran,)), flush=True)
                count.setdefault(case, {}).setdefault(got[0], 0)
                count[case][got[0]] += 1
                sm_text[case] = sm_text.get(case, 0) + (1 if ran else 0)
                if got[0] != "NONE":                       # out of safe mode the same way a person would
                    reset(p, "", 4)
        reset(p, "import microcontroller\nmicrocontroller.nvm[6] = 0xA0\n"
              + poke(STORE0, MARK) + poke(STORE6, DIP), 6)
        text = listen(p, 120)
        back = re.search(r"code\.py output|noknok_main|Connect", text)
        got = state(p)
        print("dark: 120 s after one dip: %s, still %s" % ("came back" if back else "nothing started", got[0]))
        count["dark"] = {got[0]: 1}
    finally:
        try:
            state(p)
            run(p, "import microcontroller, binascii\nb = binascii.unhexlify('%s')\n"
                   "if microcontroller.nvm[0:64] != b: microcontroller.nvm[0:64] = b\n" % nvm)
            reset(p, "", 1)
            print("nvm[0:64] as found, brain restarted")
        except Exception as e:                             # noqa: BLE001
            print("RESTORE FAILED: %r - nvm[0:64] was %s" % (e, nvm))
    print("RESULT", "; ".join("%s: %s" % (c, ", ".join("%s %d" % kv for kv in v.items()))
                              for c, v in count.items()), "| safemode.py ran in tries:", sm_text)


main()
