#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_pico_port.py - DEV-442 host test (no board): which Pico a bench script may use. pico.py must never
# guess between two boards, must stay on its board while that board resets, and no script in tools/ may
# pick "the first Pico" on its own. Made-up port lists only.
# Run: python -I tools/test_pico_port.py
import contextlib, fnmatch, io, os, re, sys, types

sys.modules["serial"] = types.ModuleType("serial")        # pico.py imports pyserial at load
TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
import pico

D = "/dev/serial/by-id/"
A = D + "usb-Raspberry_Pi_Pico_2_W_AAAA1111-if00"
B = D + "usb-Raspberry_Pi_Pico_W_BBBB2222-if00"
UART = D + "usb-1a86_USB_Serial-if00-port0"
FAILS = []
plugged = []
pico.glob.glob = lambda pat: [p for p in plugged if fnmatch.fnmatchcase(p, pat)]
pico.os.path.exists = lambda p: p in plugged


def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        FAILS.append(name)


def fresh(ports, **env):
    plugged[:] = ports
    for k in ("PICO_SERIAL", "PICO_PORT"):
        os.environ.pop(k, None)
    os.environ.update(env)


def run(fn, *args):
    """(return value or "EXIT", everything printed)"""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            r = fn(*args)
        except SystemExit as e:
            r = "EXIT"
            err.write(" %s" % e.code)
    return r, out.getvalue() + err.getvalue()


fresh([A])
check("one Pico, no name: take it", pico.brain_port() == A)
check("... and remember its serial", os.environ.get("PICO_SERIAL") == "AAAA1111")
plugged[:] = [B]
check("own board resetting, another one there: wait, do not move", pico.brain_port() is None)
check("... find_port stops instead", run(pico.find_port)[0] == "EXIT")
plugged[:] = [B, A]
check("own board back, two plugged in: still its own", pico.brain_port() == A)

fresh([A, B])
r, said = run(pico.brain_port)
check("two Picos, no name: stop", r == "EXIT")
check("... and the message names both and PICO_SERIAL", A in said and B in said and "PICO_SERIAL" in said)
check("... nothing was remembered", "PICO_SERIAL" not in os.environ)
for name, port in (("AAAA1111", A), ("BBBB2222", B)):
    fresh([A, B], PICO_SERIAL=name)
    check("two Picos, PICO_SERIAL=%s: that one" % name, pico.ports() == [port])

fresh([])
check("no Pico: None / empty list", pico.brain_port() is None and pico.ports() == [])
check("... find_port stops", run(pico.find_port)[0] == "EXIT")
fresh([A, B, UART], PICO_PORT=UART)
check("PICO_PORT is used as is", pico.find_port() == UART)
fresh([A, B, UART], PICO_SERIAL=UART)
check("PICO_SERIAL as a full path is used as is", pico.find_port() == UART)
fresh([A, B, UART], PICO_SERIAL="1a86")
check("any_device: an adapter by part of its name", pico.ports(any_device=True) == [UART])
fresh([A, A.replace("-if00", "-if02"), B], PICO_SERIAL="AAAA1111")
check("any_device: a second interface of one board is not a second board", pico.ports(any_device=True) == [A])
fresh([A, B], PICO_SERIAL="usb")
check("any_device: a name that fits two boards stops", run(pico.ports, True)[0] == "EXIT")
fresh([A])
check("any_device without a name stops", run(pico.ports, True)[0] == "EXIT")

# the command for shell scripts
fresh([A])
r, said = run(pico.main, ["pico.py", "serial"])
check("pico.py serial prints the serial", r == 0 and said.strip() == "AAAA1111")
fresh([])
r, said = run(pico.main, ["pico.py", "serial"])
check("pico.py serial with no Pico: empty, exit 0 (a power-cycle script must still run)", r == 0 and said.strip() == "")
fresh([A, B])
check("pico.py serial with two Picos stops", run(pico.main, ["pico.py", "serial"])[0] == "EXIT")

# no script picks on its own. bench_brain_update.py: finds its brain itself (--serial), not touched by DEV-442.
own = []
for base, _dirs, files in os.walk(TOOLS):
    for f in files:
        path = os.path.join(base, f)
        rel = os.path.relpath(path, TOOLS).replace("\\", "/")
        if not f.endswith((".py", ".sh")) or rel == "pico.py" or f.startswith("test_"):
            continue
        with open(path, encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh, 1):
                if re.search(r"usb-Raspberry_Pi_Pico(_2_W_)?\*-if00", line) and not line.lstrip().startswith("#"):
                    own.append("%s:%d" % (rel, n))
check("no script globs for any Pico itself %s" % own, not own)

print("RESULT %s" % ("FAIL (%d)" % len(FAILS) if FAILS else "PASS"))
sys.exit(1 if FAILS else 0)
