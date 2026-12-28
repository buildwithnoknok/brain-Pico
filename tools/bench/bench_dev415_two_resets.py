#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev415_two_resets.py - DEV-415: does a second reset in the first second of a start leave an ESP32-S3
# brain in "user" safe mode, where safemode.py does not run and the brain stays dark?
# Runs on the bench host, brain on a UART adapter:
#   PICO_PORT=/dev/serial/by-id/<adapter> python3 bench_dev415_two_resets.py [tries, default 20] [fixed | hand]
#
# Without a second word: the fault on an image before 0.106. NOT a test of the fix: the cases early and dip plant
# the mark themselves, and a fixed image (0.106 and later) still obeys a planted mark. It only no longer saves one.
#
# fixed = for images from 0.106 on. Nothing plants the mark:
#   plain  a normal restart                                  -> normal start
#   dip    reset reported as a power dip, no mark            -> safemode.py runs once, then a normal start
#   other  safe mode asked for by the program                -> the same (the marks of other reasons still work)
#   That no mark is saved in the first second is proven without hardware (tools/test_safe_mode_mark.py + the check of
#   the finished image in the workflow), with real resets by "hand".
#   dip (and the 2 minutes of watching after it) needs CircuitPython's memorymap. ESP32-S3 images from code.py 0.129 on do not have it
#   (DEV-470): there the script runs plain and other, and says that dip did not run. For dip use an image up to 0.128, for example 0.125.
# hand = a person makes the resets, the script says when and reads the result. Also for a Pico 2 W.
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

ASK = """import sys, supervisor, microcontroller, struct
w = "-"
if sys.platform == "Espressif":
    try:
        import memorymap
        w = "%%08x" %% struct.unpack("<I", memorymap.AddressRange(start=%d, length=4)[0:4])[0]
    except ImportError:
        w = "unreadable"
print("ST", supervisor.runtime.safe_mode_reason, microcontroller.cpu.reset_reason, w, microcontroller.nvm[6])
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


def hand(tries):
    """A person resets the brain; every try reads the safe mode reason. Only reads, writes nothing."""
    count = {}
    for n in range(1, tries + 1):
        input("%d/%d: do the step now, wait until the brain has started (about 20 s), then press Enter " % (n, tries))
        got = None
        for _ in range(10):                                # a Pico's USB console comes back after a while
            try:
                p = Pico()
                got = state(p)
                p.enter_raw()                              # start the program again for the next try
                p.ser.write(b"import microcontroller\nmicrocontroller.reset()\n\x04")
                p.ser.flush()
                time.sleep(0.5)
                p.ser.close()
                break
            except (OSError, TimeoutError, SystemExit):
                time.sleep(2)
        name = got[0] if got else "NO ANSWER"
        count[name] = count.get(name, 0) + 1
        print("  safe mode %s, reset %s" % (name, got[1] if got else "?"), flush=True)
    print("RESULT hand:", ", ".join("%s %d" % kv for kv in count.items()))


def main():
    tries = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    mode = sys.argv[2] if len(sys.argv) > 2 else ""
    if mode not in ("", "fixed", "hand"):
        raise SystemExit("unknown mode %r" % mode)
    if mode == "hand":
        return hand(tries)
    fixed = mode == "fixed"
    mark = "" if fixed else poke(STORE0, MARK)
    cases = [("plain", ""), ("early", mark), ("dip", mark + poke(STORE6, DIP))]
    if fixed:
        cases[1] = ("other", "import microcontroller\nmicrocontroller.on_next_reset(microcontroller.RunMode.SAFE_MODE)\n")
    p = Pico()
    print("found:", state(p))
    can_poke = "MAP yes" in run(p, "try:\n    import memorymap\n    print('MAP yes')\nexcept ImportError:\n    print('MAP no')\n")
    if not can_poke:
        if not fixed:
            raise SystemExit("RESULT SETUP: this image has no memorymap (ESP32-S3 from 0.129 on). Without 'fixed' the script needs an older image.")
        cases = [c for c in cases if c[0] != "dip"]
        print("no memorymap in this image: dip and dark are NOT RUN")
    nvm = re.search(r"NVM ([0-9a-f]+)", run(p, "import microcontroller, binascii\n"
                    "print('NVM', binascii.hexlify(microcontroller.nvm[0:64]).decode())\n")).group(1)
    count = {}
    sm_text = {}
    back = None
    try:
        for case, code in cases:
            for n in range(1, tries + 1):
                if case in ("dip", "other"):                        # full count of restarts for safemode.py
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
        if can_poke:
            reset(p, "import microcontroller\nmicrocontroller.nvm[6] = 0xA0\n"
                  + mark + poke(STORE6, DIP), 0.1)
            text = listen(p, 126)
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
    if fixed:
        names = [c for c, _ in cases] + (["dark"] if can_poke else [])
        good = (all(set(count.get(c, {})) == {"NONE"} for c in names) and (back or not can_poke)
                and all(sm_text.get(c) == (0 if c == "plain" else tries) for c in names if c != "dark"))
        print("VERDICT", "PASS" if good else "FAIL", "" if can_poke else "for plain and other only; NOT RUN: dip, dark (no memorymap in this image)")
    print("RESULT", "; ".join("%s: %s" % (c, ", ".join("%s %d" % kv for kv in v.items()))
                              for c, v in count.items()), "| safemode.py ran in tries:", sm_text)


if __name__ == "__main__":
    main()
