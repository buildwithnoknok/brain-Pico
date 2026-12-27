# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_bench_dev415.py - host test of tools/bench/bench_dev415_two_resets.py with a simulated brain:
#   python -I tools/test_bench_dev415.py
# With memorymap (images up to code.py 0.128) all cases run; without it (ESP32-S3 from 0.129 on) plain and other run and the
# script says that dip did not. A brain that stays in safe mode is a FAIL in both.
import contextlib, io, os, re, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "bench"))


class Brain:
    """What the script sees of a brain: raw mode, one answer per code, console text after a reset."""
    has_map, broken = True, ""

    def __init__(self):
        self.ser, self.in_waiting, self.text, self.mode, self.sent = self, 0, b"", "NONE", []

    def enter_raw(self): pass
    def exit_raw(self): pass

    def exec_raw(self, code, echo=False):
        self.sent.append(code)
        def fake(name, *a):
            if name == "memorymap" and not self.has_map:
                raise ImportError(name)
            return types.SimpleNamespace(
                platform="Espressif", runtime=types.SimpleNamespace(safe_mode_reason="supervisor.SafeModeReason." + self.mode),
                cpu=types.SimpleNamespace(reset_reason="microcontroller.ResetReason.SOFTWARE"), nvm=bytearray(64),
                AddressRange=lambda start, length: b"\0\0\0\0", unpack=lambda f, b: (0,), hexlify=lambda b: b"00" * 64,
                unhexlify=lambda s: bytes(64))
        out = io.StringIO()
        env = {"__builtins__": {"__import__": fake, "print": lambda *a: print(*a, file=out), "ImportError": ImportError}}
        exec(code, env)
        return out.getvalue().encode(), b""

    def write(self, data):
        code = data.decode("latin-1")
        assert self.has_map or "memorymap" not in code, "memorymap used on an image without it"
        case = "other" if "SAFE_MODE" in code else "dip" if "memorymap" in code else "plain"
        self.mode = "USER" if case == self.broken else "NONE"
        self.text = (b"" if case == "plain" else b"safemode.py: safe mode\n") + b"code.py output\n"

    def read(self, n):
        t, self.text = self.text, b""
        return t


sys.modules["pico"] = types.SimpleNamespace(Pico=Brain)
import bench_dev415_two_resets as b                       # noqa: E402

clock = [0.0]
def tick():
    clock[0] += 0.5
    return clock[0]
b.time = types.SimpleNamespace(monotonic=tick, sleep=lambda s: None)
fails = 0


def case(what, has_map, broken, args, *expect):
    global fails
    Brain.has_map, Brain.broken = has_map, broken
    out = io.StringIO()
    sys.argv = ["x"] + args
    with contextlib.redirect_stdout(out):
        try:
            b.main()
        except SystemExit as e:
            print(e)
    bad = [e for e in expect if not re.search(e, out.getvalue(), re.M)]
    fails += bool(bad)
    print("  %s %s%s" % ("FAIL" if bad else "ok  ", what, "   missing %r in:\n%s" % (bad, out.getvalue()) if bad else ""))


case("memorymap, good brain: all four cases", True, "", ["2", "fixed"], r"^VERDICT PASS\s*$", r"RESULT plain: NONE 2; other: NONE 2; dip: NONE 2; dark: NONE 1")
case("memorymap, a dip leaves safe mode: FAIL", True, "dip", ["2", "fixed"], r"^VERDICT FAIL")
case("no memorymap, good brain: plain and other, dip named as not run", False, "", ["2", "fixed"], r"^VERDICT PASS for plain and other only; NOT RUN: dip, dark",
     r"RESULT plain: NONE 2; other: NONE 2 \|", "nvm.0:64. as found")
case("no memorymap, safe mode stays: FAIL", False, "other", ["2", "fixed"], r"^VERDICT FAIL")
case("no memorymap, without 'fixed': stops with the reason", False, "", ["2"], r"^RESULT SETUP: this image has no memorymap")
print("ALL PASS (0 failures)" if not fails else "FAIL (%d failures)" % fails)
sys.exit(1 if fails else 0)
