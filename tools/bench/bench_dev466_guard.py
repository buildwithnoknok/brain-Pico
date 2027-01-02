#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2027 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev466_guard.py - DEV-466: a product that froze restarts by itself; one that waits on purpose does not.
#
#   PICO_SERIAL=<serial> python3 -u bench_dev466_guard.py STEPS [--n 3]       (ESP32-S3: PICO_PORT=<UART adapter>)
#
# Runs on the host that has the brain's console. The brain is set up and runs code.py 0.139 or newer from its image.
# A test product takes the place of the installed one (/data/product.py, WiFi data without manifest_url); it does what it
# is told over the console. The installed product is not touched and runs again at the end.
# STEPS, comma separated:
#   hang    n times: freeze the product, measure the time to the restart and until the product runs again
#   keep    what must not restart: the brain's long steps (20 s), 40 saves, Ctrl-C, an exception
#   wait    a script that waits 12 s at a time: two restarts, then given up, also after the next start
#   soak    --hours with the INSTALLED product: every start of the brain is listed, --ip: asks `mem` every 5 minutes
#           (the brain must not be paired, or this host is its phone: tools/rpc_call.py)
#   hold    only put the test product in and leave it    /    back: only put the installed product back
# It writes to the brain's drive and Store. Prints no WiFi name or password. Ends with one RESULT line.
import argparse
import os
import re
import sys
import time

import serial

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pico                                   # noqa: E402

UP = re.compile(r"BENCH up")
ON = re.compile(r"\[guard\] on")
bad = []

PRODUCT = '''
import noknok, noknok_rpc, sys, supervisor, time
c = noknok.Conductor()
c.enumerate()
t = time.monotonic()        # a Pico drops what it prints before the host has the port open again
while not supervisor.runtime.serial_connected and time.monotonic() - t < 8: c.sleep(0.1)
c.sleep(0.5)
print("BENCH up")
def job(): time.sleep(20)
while True:
    c.sleep(0.05)
    if not supervisor.runtime.serial_bytes_available: continue
    k = sys.stdin.read(1)
    if k == "h":
        print("BENCH freeze")
        while True: pass
    elif k == "s": time.sleep(12); print("BENCH waited")
    elif k == "l":
        with noknok.long_step(): time.sleep(20)
        print("BENCH long")
    elif k == "j":
        noknok_rpc.defer(job); c.sleep(1); print("BENCH job")
    elif k == "w":
        for i in range(40): noknok.store().set("bench", i); c.sleep(0.05)
        noknok.store().delete("bench"); print("BENCH saves")
    elif k == "g": print("BENCH guard", noknok_rpc.guard and noknok_rpc.guard.report(), noknok.store().get("hang"))
    elif k == "x": raise ValueError("bench")
'''
PUT = """
import noknok as nk, microcontroller as m
d = nk.read_json('/data/wifi.json')
if d.get('manifest_url'):
    nk.write_json_atomic('/data/wifi.keep', d)
    d.pop('manifest_url')
    nk.write_json_atomic('/data/wifi.json', d)
nk.write_atomic('/data/product.py', %r)
nk.store().delete('hang')
b = bytearray(m.nvm[0:24]); b[0], b[23] = 0xC0, 0       # no strikes, not parked
m.nvm[0:24] = bytes(b)
print('PUT')
""" % PRODUCT
BACK = """
import noknok as nk, microcontroller as m
d = nk.read_json('/data/wifi.keep')
if d:
    nk.write_json_atomic('/data/wifi.json', d)
    nk.remove('/data/wifi.keep')
nk.remove('/data/product.py')
nk.store().delete('hang')
b = bytearray(m.nvm[0:24]); b[0], b[23] = 0xC0, 0
m.nvm[0:24] = bytes(b)
print('BACK', bool(d))
"""
STATE = """
import noknok as nk, noknok_main as nm, microcontroller as m, time
s = nk.store()
print('STATE', dict(strikes=m.nvm[0] & 15, hang=s.get('hang'), crash=s.get('crash'), events=[e for e in s.get('events') or []][-3:], up=int(time.monotonic()), reason=nm._reset_name()))
"""
RESET = "import microcontroller as m; m.reset()"


def say(*text):
    print(time.strftime("%H:%M:%S"), *text, flush=True)


def check(what, ok, note=""):
    say("PASS" if ok else "FAIL", what, note)
    if not ok:
        bad.append(what)
    return ok


def brain(code, after="", tries=8):
    """Stop the program, run code, return its output. after: code that ends in a restart."""
    for _ in range(tries):
        end = time.time() + 30
        while pico.brain_port() is None and time.time() < end:
            time.sleep(0.05)
        try:
            p = pico.Pico()
            try:
                p.enter_raw()
                out, err = p.exec_raw(code, echo=False, timeout=40)
                if after:
                    p.ser.write(after.encode() + b"\x04")
                    p.ser.flush()
                    time.sleep(0.3)
            finally:
                p.ser.close()
            if err:
                raise SystemExit("RESULT SETUP on the brain: %s" % err.decode("utf-8", "replace")[-300:])
            return out.decode("utf-8", "replace")
        except (OSError, TimeoutError, serial.SerialException):
            time.sleep(2)
    raise SystemExit("RESULT SETUP no console")


class Console:
    """Listens over restarts."""
    def __init__(self): self.ser, self.text, self.gone = None, "", None

    def read(self):
        try:
            if self.ser is None:
                if pico.brain_port() is None:
                    time.sleep(0.02)
                    return
                self.ser = serial.Serial(pico.brain_port(), 115200, timeout=0.05)
            new = self.ser.read(4096).decode("utf-8", "replace")
            self.text += new
        except (OSError, serial.SerialException, TypeError):
            self.gone = self.gone or time.time()
            self.ser = None
            time.sleep(0.02)

    def wait(self, what, limit):
        """Seconds until `what` shows up in new text, or None."""
        t0 = time.time()
        while time.time() - t0 < limit:
            self.read()
            m = what.search(self.text)
            if m:
                self.text = self.text[m.end():]
                return time.time() - t0
        return None

    def send(self, k):
        self.read()
        self.ser.write(k.encode())
        self.ser.flush()

    def close(self):
        if self.ser:
            self.ser.close()


def fresh():
    brain(PUT, RESET)
    c = Console()
    t = c.wait(UP, 90)
    if t is None:
        raise SystemExit("RESULT SETUP the test product does not start: " + c.text[-800:])
    return c


def guarded(c):
    t = c.wait(ON, 120)
    return check("guarded after the warm-up", t is not None and t > 50, "%s s" % (t and round(t)))


def freeze(c):
    """(seconds to the restart, seconds until the product runs again) or None."""
    c.gone, c.text = None, ""
    c.send("h")
    if c.wait(re.compile("BENCH freeze"), 3) is None:
        return None
    t0, n = time.time(), len(c.text)
    while time.time() - t0 < 60 and c.gone is None and len(c.text) == n:
        c.read()
    t1 = (c.gone or time.time()) - t0
    return (t1, t1 + (c.wait(UP, 60) or 999))


def state():
    out = brain(STATE)
    return eval(out[out.index("STATE ") + 6:].splitlines()[0], {})


def hang(n):
    got = []
    for i in range(n):
        c = fresh()
        if not guarded(c):
            break
        t = freeze(c)
        c.close()
        time.sleep(1)
        s = state()
        ok = t is not None and t[0] <= 8.5 and t[1] <= 30
        ok = ok and s["reason"] == "watchdog" and s["strikes"] >= 1 and (s["crash"] or {}).get("type") == "Hang" and any("E30" in str(e) for e in s["events"])
        say("hang", i + 1, "restart after %.1f s, product back after %.1f s" % t if t else t, "recorded" if ok else s)
        if not ok:
            break
        got.append(t)
    check("hang: restarts by itself", len(got) == n, "%d of %d: restart %s s, product %s s" % (
        len(got), n, [round(t[0], 1) for t in got], [round(t[1], 1) for t in got]))


def keep():
    c = fresh()
    guarded(c)
    for k, what, done in (("l", "a long step of 20 s", "BENCH long"), ("j", "an app job of 20 s", "BENCH job"), ("w", "40 saves", "BENCH saves")):
        c.send(k)
        check("no restart: " + what, c.wait(re.compile(done), 30) is not None and not UP.search(c.text))
    c.send("g")
    check("still guarded", c.wait(re.compile(r"BENCH guard \{[^}]*'on'"), 5) is not None)
    c.ser.write(b"\x03")
    c.ser.flush()
    c.close()
    time.sleep(1)
    up = state()["up"]
    time.sleep(20)
    s = state()
    check("no restart: Ctrl-C, 20 s at the prompt", s["up"] >= up + 20, (up, s["up"]))
    brain("print(1)", RESET)
    c = Console()
    c.wait(UP, 90)
    guarded(c)
    c.send("x")
    t = c.wait(UP, 60)
    c.close()
    time.sleep(1)
    s = state()
    check("an exception restarts the product without the watchdog", t is not None and s["reason"] == "reset" and not any("E30" in str(e) for e in s["events"][-1:]) and (s["crash"] or {}).get("type") == "ValueError",
          "%s s, %s" % (t and round(t, 1), s["reason"]))


def wait():
    c = fresh()
    for i in range(2):
        guarded(c)
        c.send("s")
        check("waits 12 s: restart %d" % (i + 1), c.wait(UP, 60) is not None and "BENCH waited" not in c.text)
    check("then only watched", c.wait(re.compile(r"\[guard\] only watching"), 120) is not None)
    c.send("s")
    check("waits 12 s again: no restart, no guard from now on", c.wait(re.compile("no guard for it"), 20) is not None)
    c.close()
    brain("print(1)", RESET)
    c = Console()
    c.wait(UP, 90)
    c.send("g")
    check("still without a guard after the next start", c.wait(re.compile(r"BENCH guard \{[^}]*'off'"), 5) is not None)
    c.close()
    s = state()
    check("no strikes left", s["strikes"] == 0, s["strikes"])


def soak(hours, ip):
    """Never touches the running product: reads the console and asks over WiFi."""
    import rpc_call
    c, starts, ups, longest, silent, asked = Console(), 0, [], 0, 0, 0
    end, ask = time.time() + hours * 3600, time.time() + 120
    log = open("soak_console.log", "a")
    while time.time() < end:
        c.read()
        if "\n" in c.text:
            new, c.text = c.text.rsplit("\n", 1)
            for ln in new.splitlines():
                log.write(time.strftime("%H:%M:%S ") + ln + "\n")
                if "product.py present" in ln or "[WDT]" in ln or "[CRASH]" in ln or "[guard]" in ln:
                    starts += "product.py present" in ln
                    say("console:", ln[:200])
            log.flush()
        if ip and time.time() > ask:
            ask, asked = time.time() + 300, asked + 1
            try:
                r = rpc_call.call(ip, "mem")
                g = r.get("guard") or {}
                say("mem", {k: r.get(k) for k in ("uptime", "strikes", "mem_free")}, g)
                if ups and r["uptime"] < ups[-1]:
                    bad.append("the brain restarted")
                ups.append(r["uptime"])
                longest = max(longest, g.get("max_s", 0))
                if r["uptime"] > 300 and g.get("state") != "on":
                    bad.append("not guarded: %s" % g)
            except Exception as e:
                silent += 1
                say("no answer:", repr(e)[:120])
    check("soak: no restart", not starts and not bad and (not ip or bool(ups)),
          "%.1f h, %d starts, %d of %d answers, longest break %.1f s" % (hours, starts, len(ups), asked, longest))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("steps")
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--hours", type=float, default=8)
    ap.add_argument("--ip", help="soak: the brain's address")
    a = ap.parse_args()
    if a.steps == "soak":
        soak(a.hours, a.ip)
        print("RESULT %s" % ("FAIL: " + "; ".join(sorted(set(bad))) if bad else "PASS"), flush=True)
        sys.exit(1 if bad else 0)
    say(brain("import noknok, noknok_guard as g, sys\nprint('noknok', noknok.__version__, 'guard', g.__version__, sys.platform, sys.implementation.version)").strip())
    for s in a.steps.split(","):
        {"hang": lambda: hang(a.n), "keep": keep, "wait": wait, "hold": lambda: fresh().close(), "back": lambda: None}[s]()
    if not a.steps.endswith("hold"):
        say(brain(BACK, RESET).strip())
    print("RESULT %s" % ("FAIL: " + "; ".join(bad) if bad else "PASS"), flush=True)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
