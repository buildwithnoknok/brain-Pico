#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev387_router.py - DEV-387 / DEV-238 (QA T-BRAIN-197) without a router: an ESP32-S3 board plays the router, one or
# more brains join it, and the script takes the network away in different ways. Runs unattended on the bench host.
#
#   setsid nohup python3 bench_dev387_router.py --router PORT --brain pico=PORT --brain s3=PORT --out DIR > /dev/null 2>&1 &
#       [--image pico=APP.bin --image s3=APP.bin]  install this brain software first, compare the free memory with the old one
#       [--back pico=OLDAPP.bin]                   the old software, written again at the end. Needed with --image: a Pico does
#                                                  not switch back to a slot that was confirmed once ("Firmware is invalid")
#       In two parts, when the router board is not free yet: first --image ... --install-only (needs no --router; the new
#       software stays), later the cases with --back
#       [--lost 4096]  how much less free memory is allowed after --image: 1024 for one ticket, 4096 for a whole candidate
#       [--cases silent,healthy,...]  default: all; run in the order given       [--scale 0.2]  shorter waits, a trial run only
#
# PORT = /dev/serial/by-id/...; every board needs its console on the host. Result: DIR/verdict.txt (last line RESULT),
# DIR/run.log, DIR/<name>.console.log. Stop it with SIGTERM: it restarts the boards first.
#
# Nothing is saved on a board. The router part and the brains' network name live in RAM: the brain's normal program is
# started from the REPL with another network in place of the saved one. A restart ends all of it. The password of the test
# network is made anew for every run and is written nowhere.
#
# What the S3 can do (CircuitPython's own calls): its DHCP server hands out a router address that is not its own, so
# nobody answers there although the network works ("silent"); it can move to another subnet and stop its DHCP server, so
# the brain stays associated and nothing answers ("dead"); it can vanish with or without a goodbye. It has no internet.
# A Pico 2 W can play the router, too, for all cases but silent and stopped: its DHCP server always names itself as router.
import argparse
import os
import re
import secrets
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..")]

# not 192.168.4.x: a brain takes that for the setup hotspot of another brain and joins again (DEV-113)
GW, OTHER, AWAY = "192.168.47.1", "192.168.47.77", "10.99.0.1"
CASES = ("silent", "healthy", "dead", "deadlong", "restart", "proof", "stopped")
CHECK_S = 85                # a dead link must be noticed in this time (30 s to the next check, 8 pings, margin)
BACK_S = 100                # and the brain be back this long after the network works again (pause between tries: 60 s)

ROUTER = '''
import time, wifi, socketpool, ipaddress
r = wifi.radio; A = ipaddress.ip_address; pool = None
def net(own, gw, dhcp=True):
    r.set_ipv4_address_ap(ipv4=A(own), netmask=A("255.255.255.0"), gateway=A(gw))
    if not dhcp: r.stop_dhcp_ap()
    print("NET", r.ipv4_address_ap)
def up():
    try: r.start_ap(%(ssid)r, %(pw)r, channel=6, max_connections=4)
    except Exception as e: print("no start:", repr(e))
    print("UP", r.ap_active)
def ask(ip):
    global pool
    try:
        pool = pool or socketpool.SocketPool(r)
        with pool.socket(pool.AF_INET, pool.SOCK_STREAM) as s:
            s.settimeout(4); s.connect((ip, 80))
            b = b'{"id":1,"op":"hello"}'
            s.send(b"POST /rpc HTTP/1.1\\r\\nHost: b\\r\\nConnection: close\\r\\nContent-Type: application/json\\r\\nContent-Length: %%d\\r\\n\\r\\n" %% len(b) + b)
            buf = bytearray(512); got = b""
            while b'"ok"' not in got:
                n = s.recv_into(buf)
                if not n: break
                got += bytes(buf[:n])
        print("ASK", b"200" in got[:20])
    except Exception as e:
        print("ASK False", repr(e))
r.stop_station()
import os
print("BOARD", os.uname().sysname)
'''

BRAIN = '''
import gc, time
import noknok_main as m, noknok_rpc as rpc
_saved = m.load_wifi_credentials() or {}
m.load_wifi_credentials = lambda: dict(_saved, ssid=%(ssid)r, password=%(pw)r)
m.save_wifi_credentials = lambda *a, **k: False
'''
REPORT = '''
# The usual start, straight to the product. With an update check due the brain restarts after it, and that ends all this;
# without a clock from the internet the check is always due.
try: print("start flags: ota_due", m.nk.store().get("ota_due"), "last check", m._last_ota_check(), "orders", m._orders_due())
except Exception as e: print("start flags:", repr(e))
m._ota_check_due = lambda: False
m._fast_boot_wanted = lambda: True
_b = {"next": 0.0, "last": None, "gap": 0.0}
def _rep():
    t = time.monotonic()
    if _b["last"] is not None: _b["gap"] = max(_b["gap"], t - _b["last"])
    if t >= _b["next"]:
        _b["next"] = t + 10
        k = rpc._link
        print("\\nB197 up=%%d link=%%d dead=%%d row=%%d ok=%%d miss=%%d drops=%%d joins=%%d gap=%%.2f free=%%d" %% (t, rpc._radio_up(),
              k.get("dead", 0), k.get("dead_row", 0), k["gw_ok"], k["gw_miss"], k["drops"], k["rejoins"], _b["gap"], gc.mem_free()))
        _b["gap"] = 0.0
        t = time.monotonic()
    _b["last"] = t
m.service_tasks.append(_rep)
m.main()
'''
BRAIN += REPORT
# Joins from the console, the brain's program stopped: does the radio still work, and does this network take it? No restart
# before it, so a WiFi chip in a bad state stays in it. Prints the signal and the error texts, no password.
PROBE = '''
import time, wifi
ssid, pw = %(ssid)r, %(pw)r
if ssid is None:
    import noknok_main as m
    c = m.load_wifi_credentials() or {}
    ssid, pw = c.get("ssid"), c.get("password")
r = wifi.radio; r.enabled = True; rssi = None
try:
    for n in r.start_scanning_networks():
        if n.ssid == ssid: rssi = max(n.rssi, rssi or -999)
except Exception as e: print("scan", e)
r.stop_scanning_networks()
good, said = 0, []
for i in range(%(n)d):
    r.stop_station(); time.sleep(0.5)
    try:
        r.connect(ssid, pw, timeout=10); good += 1
    except Exception as e: said.append(str(e))
print("PROBE rssi=%%s joined=%%d/%(n)d errors=%%s" %% (rssi, good, said))
'''
REP = re.compile(r"B197 up=(\d+) link=(\d) dead=(\d+) row=(\d+) ok=(\d+) miss=(\d+) drops=(\d+) joins=(\d+) gap=([\d.]+) free=(\d+)")
KEYS = ("up", "link", "dead", "row", "ok", "miss", "drops", "joins", "gap", "free")


class Setup(Exception):
    """The rig is not as it must be: no verdict about the brain."""


class Board:
    """A board on a serial console: REPL work, or its running program, whose lines are collected with their time."""
    def __init__(self, name, port, out):
        from bench_brain_update import Console
        self.name, self.port = name, port
        for n in range(60):                     # the port may be away: the board is just restarting
            try:
                self.con = Console(port, os.path.join(out, name + ".console.log"))
                break
            except OSError as e:                # a serial error is one, too
                why = str(e)
                time.sleep(0.5)
        else:
            raise Setup("%s: no console (%s)" % (name, why))
        self.at, self.lines = 0, []

    def _write(self, b):
        for _ in range(100):                    # the port may just be coming back after a restart
            try:
                self.con.ser.write(b)
                return
            except Exception:
                time.sleep(0.2)
        raise Setup("%s: no console" % self.name)

    def repl(self):
        for n in range(4):
            self._write(b"\x03")                # ONE only: several at once crash an ESP32-S3 whose program runs (DEV-462)
            time.sleep(2)
            at = self.con.mark()
            self._write(b"\x02")                # leaves the raw REPL, or is the "any key" after a stopped program
            if self.con.wait(b">>> ", 4, at) is None:
                self._write(b"\r")
                if self.con.wait(b">>> ", 5, at) is None:
                    continue
            time.sleep(0.3)
            at = self.con.mark()
            self._write(b"\x01")
            if self.con.wait(b"raw REPL; CTRL-B to exit\r\n>", 5, at) is not None:
                return
        raise Setup("%s: no REPL" % self.name)

    def _send(self, code):
        at = self.con.mark()
        data = code.encode() + b"\x04"
        for n in range(0, len(data), 256):
            self._write(data[n:n + 256])
            time.sleep(0.02)
        p = self.con.wait(b"OK", 5, at)
        if p is None:
            raise Setup("%s: code not taken" % self.name)
        return p

    def ex(self, code, timeout=30):
        """Run code in the raw REPL, return what it prints; an error of the code is an error here."""
        p = self._send(code)
        q = self.con.wait(b"\x04", timeout, p)
        e = self.con.wait(b"\x04>", 5, q) if q else None
        if e is None:
            raise Setup("%s: no answer to %r" % (self.name, code[:40]))
        out, err = self.con.buf[p:q - 1], self.con.buf[q:e - 2]
        if err.strip():
            raise Setup("%s: %s" % (self.name, err.decode("utf-8", "replace").strip()[-200:]))
        return out.decode("utf-8", "replace")

    def start(self, code):
        self.repl()
        self.at = self._send(code)
        self.lines = []

    def pump(self):
        end = self.con.buf.rfind(b"\n") + 1
        if end > self.at:
            text, self.at = self.con.buf[self.at:end], end
            self.lines += [(time.time(), l) for l in text.decode("utf-8", "replace").replace("\r", "").split("\n") if l]

    def reset(self):
        """Hard restart; the board's own program starts, with its own network."""
        self.repl()
        try:
            self._write(b"import microcontroller as m; m.reset()\x04")
        except Setup:
            pass
        time.sleep(3)
        self.at = self.con.mark()

    def close(self):
        self.con.close()


class Run:
    def __init__(self, router, brains, out, scale=1.0, clock=time):
        self.r, self.brains, self.out, self.scale, self.clock = router, brains, out, scale, clock
        self.ssid, self.pw = "noknok-t197", secrets.token_hex(8)
        self.bad, self.rows, self.needed, self.stop = [], [], [], False

    # -- output
    def log(self, text):
        line = "%s %s" % (time.strftime("%d %b %H:%M:%S"), text)
        print(line, flush=True)
        with open(os.path.join(self.out, "run.log"), "a") as f:
            f.write(line + "\n")

    def check(self, ok, text):
        self.log("%s  %s" % ("PASS" if ok else "FAIL", text))
        self.rows.append(("PASS" if ok else "FAIL", text))
        if not ok:
            self.bad.append(text)

    def note(self, text):
        self.log("NOTE  " + text)
        self.rows.append(("NOTE", text))

    # -- time
    def pump(self):
        for b in self.brains:
            b.pump()

    def wait(self, seconds, until=None):
        end = self.clock.time() + seconds
        while self.clock.time() < end:
            if self.stop:
                raise Setup("stopped from outside")
            self.pump()
            if until is not None and until():
                return True
            self.clock.sleep(0.2)
        return until is not None and bool(until())

    def long(self, minutes):
        return minutes * 60 * self.scale

    # -- what the brains say
    def mark(self):
        self.pump()
        return {b.name: len(b.lines) for b in self.brains}

    def count(self, b, text, since):
        return sum(text in l for _, l in b.lines[since[b.name]:])

    def when(self, b, text, since):
        return next((t for t, l in b.lines[since[b.name]:] if text in l), None)

    def reps(self, b, since=None):
        out = []
        for _, l in b.lines[since[b.name] if since else 0:]:
            m = REP.search(l)
            if m:
                out.append({k: float(v) for k, v in zip(KEYS, m.groups())})
        return out

    def ip(self, b):
        for _, l in reversed(b.lines):
            m = re.search(r"(192\.168\.47\.\d+) \(router", l)
            if m:
                return m.group(1)

    # -- the router
    def net(self, what):
        own, gw, dhcp = {"ok": (GW, GW, True), "silent": (OTHER, GW, True), "dead": (AWAY, AWAY, False)}[what]
        if "NET" not in self.r.ex("net(%r, %r, %r)" % (own, gw, dhcp)):
            raise Setup("the router board did not change its network")

    def ask(self, b):
        ip = self.ip(b)
        for n in (1, 2):
            said = self.r.ex("ask(%r)" % ip, 20).strip() if ip else "no address"
            if "ASK True" in said:
                return True
            self.log("%s: app request %d not answered: %s" % (b.name, n, said))
            self.wait(3)
        return False

    def router_start(self):
        for n in range(3):
            self.r.repl()
            if "SAFE None" in self.r.ex("import supervisor as s; print('SAFE', s.runtime.safe_mode_reason if "
                                        "'NONE' not in str(s.runtime.safe_mode_reason) else None)"):
                break
            self.note("the router board was in safe mode, restarted")
            self.r.reset()
            self.wait(20)
        else:
            raise Setup("the router board stays in safe mode")
        said = self.r.ex(ROUTER % {"ssid": self.ssid, "pw": self.pw})
        self.pico = "BOARD ESP32" not in said

    def router_up(self, what):
        for n in range(3):
            said = self.r.ex("up()")
            if "UP True" in said:
                break
            # a Pico may open its network only once after a start (a known limit, see CircuitPython's Radio.c)
            self.log("the router board is restarted, it opened no network: %s" % said.strip())
            self.r.reset()
            self.router_start()
        else:
            raise Setup("the router board opens no network")
        self.net(what)

    def answered(self, b, since):
        """A ping answered since `since`, seen in two reports."""
        k = self.reps(b, since)
        return len(k) > 1 and k[-1]["link"] == 1 and k[-1]["ok"] > k[0]["ok"]

    def probe(self, b, own=False, n=5):
        """Joins by hand, see PROBE. (joined, text). Ends the brain's program."""
        b.repl()
        text = b.ex(PROBE % {"ssid": None if own else self.ssid, "pw": None if own else self.pw, "n": n}, 20 + 14 * n)
        m = re.search(r"PROBE rssi=(\S+) joined=(\d+)/.*", text)
        if not m:
            raise Setup("%s: no answer from the join test" % b.name)
        self.log("%s, %s: %s" % (b.name, "its own WiFi" if own else "test network", m.group(0)))
        return int(m.group(2)), m.group(0)

    def heal(self, why):
        """Network fine, all brains on it and their pings answered: the start of the next case."""
        self.net("ok")
        since = self.mark()
        if not self.wait(150, lambda: all(self.answered(b, since) for b in self.brains)):
            for b in self.brains:               # the link watch, or a network that takes nobody? (DEV-387, 26 Dec: phases of 205)
                if self.answered(b, since):
                    continue
                joined, text = self.probe(b)
                if joined:
                    self.check(False, "%s, %s: not back on a working network in 150 s, but joins by hand: %s" % (why, b.name, text))
                else:
                    self.note("%s, %s: not back, and does not join by hand either (radio or network, not the link watch): %s" % (why, b.name, text))
            raise Setup("%s: no use to go on" % why)

    def back(self, b, since, t0, what):
        """After a dead link: how long until it is on the network again, how many rejoins of ours that took."""
        t = self.when(b, "(router ", since)
        dead = self.count(b, "link DEAD", since)
        self.check(t is not None and t - t0 <= BACK_S, "%s, %s: back on the network %s after it worked again (limit %d s)" % (
            what, b.name, "%.0f s" % max(0, t - t0) if t else "NOT", BACK_S))
        self.needed.append(dead)
        return dead

    # -- cases
    def silent(self):
        """A router that never answers a ping, from the start of the brain."""
        since = self.mark()
        self.wait(self.long(30))
        for b in self.brains:
            n = self.count(b, "link DEAD", since)
            self.check(n == 2 if self.scale >= 1 else n <= 2, "silent, %s: %d rejoins in the first half hour without other traffic (2)" % (b.name, n))
            self.check(self.count(b, "[WIFI] connected, but no answer", since) == 0, "silent, %s: no line in the event history" % b.name)
        since, bad = self.mark(), {b.name: 0 for b in self.brains}
        for _ in range(max(3, int(15 * self.scale))):
            for b in self.brains:
                bad[b.name] += not self.ask(b)
            self.wait(60 * min(1, self.scale * 2))
        for b in self.brains:
            n = self.count(b, "link DEAD", since)
            self.check(n == 0 and not bad[b.name], "silent, %s: with an app request every minute no rejoin (%d), all answered (%d not)" % (
                b.name, n, bad[b.name]))
        since = self.mark()                       # the work after a join also runs on a router that never answers
        self.r.ex("r.stop_ap()")
        self.wait(60)
        self.router_up("silent")
        ok = self.wait(180, lambda: all(self.count(b, "post-join work", since) for b in self.brains))
        self.check(ok, "silent: the work after a join runs after the router was away (%s)" % ", ".join(
            "%s %d" % (b.name, self.count(b, "post-join work", since)) for b in self.brains))
        self.heal("after silent")

    def healthy(self):
        """The control: nothing is wrong, nothing may happen."""
        since = self.mark()
        for _ in range(max(1, int(12 * self.scale))):
            self.wait(300 * min(1, self.scale * 2))
            for b in self.brains:
                if not self.ask(b):
                    self.check(False, "healthy, %s: an app request was not answered" % b.name)
        for b in self.brains:
            k = self.reps(b, since)
            self.check(len(k) > 2 and k[-1]["dead"] == k[0]["dead"] and k[-1]["drops"] == k[0]["drops"],
                       "healthy, %s: no rejoin and no lost link, %d pings answered, %d lost" % (
                           b.name, k[-1]["ok"] - k[0]["ok"] if k else 0, k[-1]["miss"] - k[0]["miss"] if k else 0))
            if k:
                self.note("healthy, %s: free memory %d to %d, longest pause of the product %.2f s" % (
                    b.name, min(x["free"] for x in k), max(x["free"] for x in k), max(x["gap"] for x in k)))

    def dead(self):
        """Linked, but nothing comes through until the brain has left once. The case the fix was made for."""
        for n in range(1, 6 if self.scale >= 1 else 3):
            since, t0 = self.mark(), self.clock.time()
            self.net("dead")
            seen = self.wait(CHECK_S + 15, lambda: all(self.count(b, "link DEAD", since) for b in self.brains))
            for b in self.brains:
                t = self.when(b, "link DEAD", since)
                self.check(t is not None and t - t0 <= CHECK_S, "dead %d, %s: noticed after %s (limit %d s)" % (
                    n, b.name, "%.0f s" % (t - t0) if t else "NOT", CHECK_S))
            t0 = self.clock.time()
            self.net("ok")
            if seen:
                self.wait(BACK_S, lambda: all(self.when(b, "(router ", since) for b in self.brains))
                for b in self.brains:
                    dead = self.back(b, since, t0, "dead %d" % n)
                    self.check(dead == 1, "dead %d, %s: one rejoin was enough (%d)" % (n, b.name, dead))
            self.heal("dead %d" % n)
            for b in self.brains:
                self.check(self.ask(b), "dead %d, %s: answers the app" % (n, b.name))

    def deadlong(self):
        """The same for 15 minutes: one line in the event history, the product goes on, then back by itself."""
        since = self.mark()
        self.net("dead")
        self.wait(self.long(15))
        # only up to here: once it is online again, the time request without internet may hold it (not of this fix)
        gaps = {b.name: max([x["gap"] for x in self.reps(b, since)] or [99]) for b in self.brains}
        t0 = self.clock.time()
        self.net("ok")
        self.wait(BACK_S, lambda: all(self.when(b, "(router ", since) for b in self.brains))
        for b in self.brains:
            self.back(b, since, t0, "dead for long")
            n = self.count(b, "[WIFI] connected, but no answer", since)
            self.check(n == 1, "dead for long, %s: one line in the event history (%d)" % (b.name, n))
            self.check(gaps[b.name] <= 2.5, "dead for long, %s: longest pause of the product %.2f s (limit 2.5 s)" % (
                b.name, gaps[b.name]))
        self.heal("after dead for long")

    def restart(self):
        """The router restarts: away 60 s, away 3 s, and a hard reset without a goodbye."""
        for how in ("60 s", "60 s", "3 s", "3 s", "3 s", "reset", "reset", "reset")[:: 1 if self.scale >= 1 else 3]:
            since = self.mark()
            if how == "reset":
                self.r.reset()
                self.router_start()
            else:
                self.r.ex("r.stop_ap()")
                self.wait(float(how.split()[0]))
            t0 = self.clock.time()
            self.router_up("ok")
            ok = self.wait(CHECK_S + BACK_S, lambda: all(self.answered(b, since) for b in self.brains))
            took = self.clock.time() - t0
            for b in self.brains:
                dead = self.count(b, "link DEAD", since)
                self.check(self.answered(b, since) and self.ask(b), "router restart (%s), %s: back, %d 'link DEAD', %d 'link DOWN'" % (
                    how, b.name, dead, self.count(b, "link DOWN", since)))
                if dead:
                    self.needed.append(dead)
                    self.note("router restart (%s), %s: here the link was really dead, %d rejoin(s) of ours" % (how, b.name, dead))
            self.note("router restart (%s): all back after %s" % (how, "%.0f s" % took if ok else "more than %.0f s" % took))
            self.heal("router restart")

    def proof(self):
        """The router stops answering pings, but the app gets through: that is proof enough."""
        since, bad = self.mark(), {b.name: 0 for b in self.brains}
        self.net("silent")
        end = self.clock.time() + max(150, self.long(10))
        while self.clock.time() < end:
            for b in self.brains:
                bad[b.name] += not self.ask(b)
            self.wait(10)
        for b in self.brains:
            n = self.count(b, "link DEAD", since)
            self.check(n == 0 and not bad[b.name], "app gets through, %s: no rejoin (%d), all requests answered (%d not)" % (b.name, n, bad[b.name]))
        self.heal("after app gets through")

    def stopped(self):
        """The router answered pings once, then never again, and nothing else is on the network."""
        since = self.mark()
        self.net("silent")
        self.wait(self.long(45))
        for b in self.brains:
            at = [t for t, l in b.lines[since[b.name]:] if "link DEAD" in l]
            gaps = [round(y - x) for x, y in zip(at, at[1:])]
            self.check(1 <= len(at) <= 5 and all(y >= x for x, y in zip(gaps, gaps[1:])),
                       "answered once, then stopped, %s: %d rejoins (at most 5), pauses %s s" % (b.name, len(at), gaps))
            n = self.count(b, "[WIFI] connected, but no answer", since)
            self.check(n == 1, "answered once, then stopped, %s: one line in the event history (%d)" % (b.name, n))
        self.heal("after stopped")

    # -- all of it
    def go(self, cases):
        self.router_start()
        if self.pico and {"silent", "stopped"} & set(cases):
            raise Setup("a Pico as the router cannot play silent and stopped, name the others with --cases")
        self.router_up("silent" if "silent" in cases else "ok")
        for b in self.brains:                   # a weak place fails a join now and then: then this run would prove nothing
            joined, text = self.probe(b)
            if joined < 4:
                raise Setup("%s joins the test network too badly for a verdict: %s" % (b.name, text))
        for b in self.brains:
            b.start(BRAIN % {"ssid": self.ssid, "pw": self.pw})
        since = {b.name: 0 for b in self.brains}
        if not self.wait(120, lambda: all((self.reps(b) or [{"link": 0}])[-1]["link"] == 1 for b in self.brains)):
            raise Setup("not on the test network after 120 s: %s" % ", ".join(
                "%s (%s)" % (b.name, (b.lines or [(0, "silent console")])[-1][1][:80]) for b in self.brains
                if (self.reps(b) or [{"link": 0}])[-1]["link"] != 1))
        self.log("all brains are on the test network")
        if "silent" not in cases:
            self.heal("start")
        for c in cases:
            t = self.clock.time()
            self.log("case %s" % c)
            getattr(self, c)()
            self.log("case %s took %.0f min" % (c, (self.clock.time() - t) / 60))
        for b in self.brains:
            k = self.reps(b, since)
            self.check(all(y["up"] >= x["up"] for x, y in zip(k, k[1:])) and self.count(b, "Traceback", since) == 0,
                       "%s: ran through without a restart or an error (%.1f h)" % (b.name, (k[-1]["up"] - k[0]["up"]) / 3600))
            self.note("%s: free memory at the start %d, lowest %d, at the end %d" % (
                b.name, k[0]["free"], min(x["free"] for x in k), k[-1]["free"]))
        self.note("rejoins of ours per dead link: %s (often more than 5: make DEAF_LATE_S shorter)" % (self.needed or "none seen"))

    def verdict(self, trouble=None):
        res = "RESULT SETUP %s" % trouble if trouble else "RESULT FAIL %d: %s" % (len(self.bad), "; ".join(self.bad)) if self.bad \
            else "RESULT PASS" if self.scale >= 1 else "RESULT TRIAL (short waits, no verdict)"
        if trouble and self.bad:
            res += " | FAIL before that: " + "; ".join(self.bad)
        self.log(res)
        with open(os.path.join(self.out, "verdict.txt"), "w") as f:
            f.write("\n".join("%s  %s" % r for r in self.rows) + "\n" + res + "\n")
        return res


# -- the brain software ----------------------------------------------------------------------------------------------
MEM = re.compile(rb"\[mem\] product start: free \d+ -> (\d+) ")

def slots(b, image=None):
    """pico_slots for this board; both boards take an image over the console in the same way."""
    import pico_slots
    os.environ["PICO_PORT"] = b.port
    if image:
        sys.argv = [sys.argv[0], os.path.dirname(os.path.abspath(image))]
    return pico_slots

def off_console(b, fn):
    """pico_slots opens the port itself: ours is closed meanwhile. The program is stopped here, with one Ctrl-C:
    pico.py sends two at once, and those crash an ESP32-S3 whose program runs (DEV-462)."""
    b.repl()
    b.con.close()
    try:
        return fn()
    except SystemExit as e:
        raise Setup("%s: %s" % (b.name, e))
    finally:
        out = os.path.dirname(b.con.log.name)
        b.__init__(b.name, b.port, out)

def product_memory(b, times=3):
    got = []
    for _ in range(times):
        at = b.con.mark()
        b.reset()
        p = b.con.wait(MEM, 90, at)
        if p is None:
            raise Setup("%s: its product does not start" % b.name)
        got.append(int(MEM.search(b.con.buf, at).group(1)))
        time.sleep(5)
    return got

def install(run, b, image, compare=True, limit=1024):
    """Old software -> image, confirmed by the brain's own self-test. Returns the new version."""
    s = slots(b, image)
    old = off_console(b, s.state)
    with open(image, "rb") as f:
        data = f.read()
    if old["state"] == "confirmed" and old["version"].encode() + b"\0" in data:
        b.reset()                               # reading the slots stopped its program
        return old["version"]                   # it is there already
    if old["state"] != "confirmed":
        raise Setup("%s: %s is not confirmed" % (b.name, old["version"]))
    for n in range(60):                         # its self-test needs its own WiFi, and that refuses it at times (error 205)
        if run.probe(b, own=True, n=2)[0]:
            break
        run.wait(60)
    else:
        raise Setup("%s: does not join its own WiFi for an hour, nothing installed" % b.name)
    before = product_memory(b) if compare else 0
    ok, _ = off_console(b, lambda: s.load(os.path.basename(image)))
    if not ok:
        raise Setup("%s: the image was not written" % b.name)
    b.reset()
    run.wait(100)
    new = off_console(b, s.state)
    if new["state"] != "confirmed" or new["slot"] == old["slot"]:
        raise Setup("%s: %s did not confirm the new software" % (b.name, new["version"]))
    if new["version"].encode() + b"\0" not in data:
        raise Setup("%s: runs %s, not the new software" % (b.name, new["version"]))
    if not compare:
        b.reset()                               # reading the slots stopped its program
        return new["version"]
    after = product_memory(b)
    lost = min(before) - min(after)
    run.check(lost <= limit, "%s: free memory at the product's start %s with %s, %s with %s (at most %d less)" % (
        b.name, before, old["version"], after, new["version"], limit))
    return new["version"]


def main():
    pair = lambda t: tuple(t.split("=", 1))
    a = argparse.ArgumentParser()
    a.add_argument("--router")
    a.add_argument("--install-only", action="store_true")
    a.add_argument("--back", type=pair, action="append", default=[])
    a.add_argument("--brain", type=pair, action="append", required=True)
    a.add_argument("--image", type=pair, action="append", default=[])
    a.add_argument("--out", required=True)
    a.add_argument("--cases", default=",".join(CASES))
    a.add_argument("--lost", type=int, default=1024)
    a.add_argument("--scale", type=float, default=1.0)
    a = a.parse_args()
    back = dict(a.back)
    cases = a.cases.split(",")
    if set(cases) - set(CASES):
        sys.exit("cases: " + ",".join(CASES))
    if "silent" in cases[1:]:                   # the brains have to join a network that is silent from the start
        sys.exit("silent has to be the first case")
    os.makedirs(a.out, exist_ok=True)
    if not a.router and not a.install_only:
        sys.exit("--router is missing")
    if a.install_only:
        a.router = None
    elif set(dict(a.image)) - set(back):
        sys.exit("--image needs --back with the old software's file")
    missing = [p for p in ([a.router] if a.router else []) + [p for _, p in a.brain] if not os.path.exists(p)] + [
        f for _, f in a.image + a.back if not os.path.isfile(f)]
    if missing:
        sys.exit("RESULT SETUP not there: " + ", ".join(missing))
    boards = [Board(n, p, a.out) for n, p in a.brain]
    router = Board("router", a.router, a.out) if a.router else None
    run = Run(router, boards, a.out, a.scale)
    signal.signal(signal.SIGTERM, lambda *x: setattr(run, "stop", True))
    trouble = None
    try:
        for b in boards:
            if b.name in dict(a.image):
                install(run, b, dict(a.image)[b.name], limit=a.lost)
        if router:
            run.go(cases)
    except Setup as e:
        trouble = str(e)
    except Exception as e:
        trouble = "script error %r" % (e,)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)       # a second stop must not cut off the way back
    run.stop = False
    ends = boards + ([router] if router else [])
    for b in ends:                              # in every case: their own program, their own network
        try:
            b.reset()
        except Exception as e:
            run.note("%s: NOT restarted (%s) - power it off and on" % (b.name, e))
    for b in boards:
        if b.name in back and (router or trouble):    # --install-only: the new software stays for the cases
            try:
                run.note("%s: back on %s (confirmed)" % (b.name, install(run, b, back[b.name], compare=False)))
            except Exception as e:
                run.check(False, "%s: NOT back on %s (%s)" % (b.name, back[b.name], e))
    res = run.verdict(trouble)
    for b in ends:
        b.close()
    sys.exit(0 if res == "RESULT PASS" else 1)


if __name__ == "__main__":
    main()
