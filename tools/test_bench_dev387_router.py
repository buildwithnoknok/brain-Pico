# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_bench_dev387_router.py - checks the bench script tools/bench/bench_dev387_router.py on a PC, before it runs
# unattended: its router code and its brain code run here against a simulated access point and radio, with the real
# noknok_rpc, in simulated time. All cases must pass with the present link watch, and must FAIL with one that never
# notices a dead link, rejoins for ever, or loses the network for good.
#
#   python tools/test_bench_dev387_router.py      -> "PASS (0 failures)", exit 1 otherwise
import contextlib, importlib.util, io, os, sys, tempfile, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "bench"))
sys.dont_write_bytecode = True
import bench_dev387_router as bench
sys.modules["supervisor"] = types.SimpleNamespace(runtime=types.SimpleNamespace(safe_mode_reason="SafeModeReason.NONE"))

class Clock:
    def __init__(self):
        self.t, self.brains = 1000.0, []
    def time(self):
        return self.t
    def sleep(self, s):
        end = self.t + s
        while self.t < end - 1e-6:
            self.t += 0.1
            for b in self.brains:
                b.step()

class Air:
    """The access point as the brains see it."""
    def __init__(self):
        self.on, self.own, self.gw, self.dhcp, self.life = False, None, None, True, 0

class Station:
    """A brain's radio. ghost: does not notice that the access point restarted without a goodbye (the fault)."""
    def __init__(self, air, clock, ip, ghost):
        self.air, self.clock, self.mine, self.ghost = air, clock, ip, ghost
        self.link, self.life, self.ip, self.gw, self.join_at = False, 0, None, None, None
    connected = property(lambda s: s.link)
    ipv4_address = property(lambda s: s.ip if s.link else None)
    ipv4_gateway = property(lambda s: s.gw if s.link else None)
    def heard(self):
        return self.air.on and self.link and self.life == self.air.life
    def tick(self):
        if self.link and not self.heard() and not self.ghost:
            self.link, self.ip = False, None
        if self.join_at is not None and self.clock.t >= self.join_at + 3.6:
            self.join_at = None
            if self.air.on:
                self.link, self.life, self.ip = True, self.air.life, None
        if self.heard() and self.ip is None and self.air.dhcp:
            self.ip, self.gw = self.mine, self.air.gw
    def connect(self, ssid, pw, timeout=None):
        assert (ssid, pw) != ("home", "secret-home-pw"), "the brain joined its own network"
        if not self.link:
            self.join_at = self.clock.t
            raise ConnectionError("Unknown failure 1")
    def stop_station(self):
        self.link, self.ip, self.join_at = False, None, None
    def start_station(self):
        pass
    def ping(self, ip, timeout=None):
        return 0.004 if self.heard() and self.air.own == str(ip) else None

class Brain:
    """Stands for bench.Board: runs the script's own brain code around the real noknok_rpc."""
    def __init__(self, name, air, clock, ip, ghost=False, change=None):
        self.name, self.clock, self.lines, self.t0 = name, clock, [], clock.t
        self.radio = Station(air, clock, ip, ghost)
        spec = importlib.util.spec_from_file_location("noknok_rpc", os.path.join(HERE, "..", "software", "noknok_rpc.py"))
        self.rpc = rpc = importlib.util.module_from_spec(spec)
        self.mods = {"wifi": types.SimpleNamespace(radio=self.radio, PowerManagement=types.SimpleNamespace(NONE=0)),
                     "noknok_rpc": rpc, "gc": types.SimpleNamespace(mem_free=lambda: 270000, collect=lambda: None),
                     "time": types.SimpleNamespace(monotonic=lambda: clock.t - self.t0, sleep=lambda s: None,
                                                   monotonic_ns=lambda: int((clock.t - self.t0) * 1e9))}
        with self.here():
            spec.loader.exec_module(rpc)
        rpc._logfn = self.say
        rpc._restart_http = lambda: setattr(rpc, "_carrier", types.SimpleNamespace(server=1, poll=lambda: None, stop=lambda: None))
        if change:
            change(rpc)
        self.main = m = types.SimpleNamespace(service_tasks=[], load_wifi_credentials=lambda: {"ssid": "home", "password": "secret-home-pw"})
        self.mods["noknok_main"] = m
        def main():
            c = m.load_wifi_credentials()
            rpc.on_event = self.say
            rpc.set_wifi_credentials(c["ssid"], c["password"], 80, on_up=lambda: self.say("[wifi] online while the product runs - post-join work"))
        m.main = main
    @contextlib.contextmanager
    def here(self):
        old = {k: sys.modules.get(k) for k in self.mods}
        sys.modules.update(self.mods)
        try:
            yield
        finally:
            for k, v in old.items():
                sys.modules.pop(k, None) if v is None else sys.modules.__setitem__(k, v)
    def say(self, text):
        self.lines += [(self.clock.t, l) for l in str(text).split("\n") if l]
    def start(self, code):
        out = io.StringIO()
        self.space = {"print": lambda *a: self.say(" ".join(str(x) for x in a))}
        with self.here():
            exec(code, self.space)
        self.clock.brains.append(self)
    def step(self):
        self.radio.tick()
        with self.here():
            self.rpc.service(force=True)
            for f in self.main.service_tasks:
                f()
    def pump(self):
        pass
    def repl(self):
        if self in self.clock.brains: self.clock.brains.remove(self)
    def ex(self, code, timeout=30):
        """The join test by hand."""
        out, me = [], self
        class R:
            enabled = True
            def start_scanning_networks(s): return [types.SimpleNamespace(ssid="noknok-t197", rssi=-40)] if me.radio.air.on else []
            def stop_scanning_networks(s): pass
            def stop_station(s): me.radio.stop_station()
            def connect(s, ssid, pw, timeout):
                assert (ssid, pw) != ("home", "secret-home-pw")
                if me.refused(): raise ConnectionError("Unknown failure 205")
                me.radio.link, me.radio.life, me.radio.ip = True, me.radio.air.life, None
                me.radio.tick()
        with self.here():
            sys.modules["wifi"] = types.SimpleNamespace(radio=R())
            exec(code, {"print": lambda *a: out.append(" ".join(str(x) for x in a))})
        self.radio.stop_station()
        return "\n".join(out)
    refused = lambda self: False

class Router:
    """Stands for bench.Board: runs the script's own router code on the simulated access point."""
    def __init__(self, air, clock, pico=False):
        self.air, self.clock, self.brains, self.pico, self.used = air, clock, [], pico, False
    def repl(self):
        pass
    def ex(self, code, timeout=30):
        out = []
        air, me = self.air, self
        class R:
            ap_active = property(lambda s: air.on)
            ipv4_address_ap = property(lambda s: air.own)
            def stop_station(s): pass
            def start_ap(s, ssid, pw, channel, max_connections):
                assert len(pw) >= 8
                if me.pico and me.used: raise RuntimeError("AP could not be started")
                me.used = True
                air.on, air.life = True, air.life + 1
            def stop_ap(s): air.on = False
            def set_ipv4_address_ap(s, *, ipv4, netmask, gateway):
                air.own, air.gw, air.dhcp = str(ipv4), str(ipv4 if me.pico else gateway), True
            def stop_dhcp_ap(s): air.dhcp = False
        class Sock:
            def __enter__(s): return s
            def __exit__(s, *a): pass
            def settimeout(s, t): pass
            def connect(s, to):
                s.b = next((b for b in me.brains if b.radio.heard() and b.radio.ip == to[0]), None)
                if s.b is None or air.own.rsplit(".", 1)[0] != to[0].rsplit(".", 1)[0]: raise OSError(116)
            def send(s, data): assert data.endswith(b'{"id":1,"op":"hello"}'); s.b.rpc.link_alive()
            def recv_into(s, buf): d = b'HTTP/1.1 200 OK\r\n\r\n{"ok": true}'; buf[:len(d)] = d; return len(d)
        fake = {"os": types.SimpleNamespace(uname=lambda: types.SimpleNamespace(sysname="rp2350" if me.pico else "ESP32S3")),
                "wifi": types.SimpleNamespace(radio=R()), "socketpool": types.SimpleNamespace(SocketPool=lambda r: types.SimpleNamespace(
            socket=lambda *a: Sock(), AF_INET=0, SOCK_STREAM=0))}
        old = {k: sys.modules.get(k) for k in fake}
        sys.modules.update(fake)
        try:
            if "import" in code: self.space = {}
            self.space["print"] = lambda *a: out.append(" ".join(str(x) for x in a))
            exec(code, self.space)
        finally:
            for k, v in old.items():
                sys.modules.pop(k, None) if v is None else sys.modules.__setitem__(k, v)
        return "\n".join(out)
    def reset(self):
        self.air.on = self.used = False
        self.clock.sleep(8)

def run(cases=bench.CASES, ghost=False, change=None, scale=1.0, pico=False):
    air, clock = Air(), Clock()
    a, b = [Brain(n, air, clock, ip, ghost, change) for n, ip in (("pico", "192.168.47.2"), ("s3", "192.168.47.3"))]
    router = Router(air, clock, pico)
    router.brains = [a, b]
    trouble = None
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as text:
        r = bench.Run(router, [a, b], d, scale, clock)
        t = clock.t
        try:
            r.go(cases)
        except bench.Setup as e:
            trouble = str(e)
        res = r.verdict(trouble)
        files = "".join(open(os.path.join(d, f)).read() for f in os.listdir(d))
    assert r.pw not in text.getvalue() + files, "the password of the test network is in the output"
    return res, (clock.t - t) / 60, r

fails = 0
def check(name, ok, note=""):
    global fails
    fails += not ok
    print(("PASS " if ok else "FAIL ") + name + ("  " + note if note else ""))

res, mins, r = run()
check("all cases pass with the present link watch", res == "RESULT PASS", "%.0f min of bench time" % mins + ("" if res == "RESULT PASS" else "\n" + res))
if "-v" in sys.argv: print("\n".join("     %s  %s" % x for x in r.rows))
res, mins, r = run(("restart",), ghost=True)
check("a radio that does not notice a router restart is healed, and the rejoins are counted",
      res == "RESULT PASS" and r.needed and max(r.needed) == 1, res if res != "RESULT PASS" else str(r.needed))
FIVE = ("healthy", "dead", "deadlong", "restart", "proof")
res, mins, r = run(FIVE, pico=True)
check("a Pico as the router: opens its network once per start, names itself as router", res == "RESULT PASS", "%.0f min" % mins + (
    "" if res == "RESULT PASS" else "\n" + res))
res, mins, r = run(pico=True)
check("a Pico as the router: silent and stopped are refused", res.startswith("RESULT SETUP a Pico as the router"), res[:80])
res, mins, r = run(scale=0.2)
check("the trial run goes through and gives no verdict", res.startswith("RESULT TRIAL"), "%.0f min" % mins)

def off(rpc): rpc.DEAF_PINGS = 10 ** 9
def forever(rpc): rpc.DEAF_ROW_MAX = rpc.DEAF_BLIND_MAX = 10 ** 6; rpc.DEAF_WAIT_MAX_S = 60
def deaf_to_app(rpc): rpc.link_alive = lambda: None
def lost(rpc): rpc.kick = lambda *a, **k: "no"
def never_back(rpc):                              # leaves a dead link, but never joins again
    kick, t = rpc.kick, []
    rpc.kick = lambda *a, **k: "no" if rpc._link["dead"] else kick(*a, **k)
for name, change, cases in (("a watch that never notices a dead link", off, ("dead",)), ("endless rejoins, silent router", forever, ("silent",)),
                            ("endless rejoins, router that stopped answering", forever, ("stopped",)),
                            ("a watch that ignores app requests", deaf_to_app, ("proof",))):
    res, mins, r = run(cases, change=change)
    check("found: " + name, res.startswith("RESULT FAIL"), res[:150] if not res.startswith("RESULT FAIL") else "")
res, mins, r = run(("healthy",), change=lost)
check("a brain that never joins is a SETUP fault, not a verdict", res.startswith("RESULT SETUP"), res[:90])

# The console side: a simulated board with CircuitPython's REPL on a simulated serial port.
import time
class Serial:
    """>>> prompt, raw REPL, a program that runs until Ctrl-C, and a port that goes away for a moment at a restart."""
    boards = {}
    def __init__(self, port=None, baud=0, timeout=0):
        self.port, self.dead = port, False
    def open(self):
        self.b = self.boards.setdefault(self.port, {"out": b"", "in": b"", "raw": False, "runs": True, "away": 0, "version": "old", "starts": 0})
        if time.time() < self.b["away"]: raise OSError("no port")
        self.b["ser"] = self
    def close(self): self.dead = True
    def read(self, n):
        b = self.b
        if time.time() < b["away"] or self.dead: raise OSError("gone")
        d, b["out"] = b["out"][:n], b["out"][n:]
        if not d: time.sleep(0.005)
        return d
    def write(self, data):
        b = self.b
        if time.time() < b["away"] or self.dead: raise OSError("gone")
        for c in data:
            c = bytes([c])
            if c == b"\x03":
                if time.time() < b.get("c", 0): crowd.append(1)
                b["c"] = time.time() + 0.02
                b.update(runs=False, **{"in": b""}); b["out"] += b"KeyboardInterrupt\r\n>>> " if not b["raw"] else b"\r\n>"
            elif c == b"\x02": b["raw"] = False; b["out"] += b"" if b["runs"] else b"\r\n>>> "
            elif c == b"\x01" and not b["runs"]: b["raw"] = True; b["in"] = b""; b["out"] += b"raw REPL; CTRL-B to exit\r\n>"
            elif c == b"\x04" and b["raw"]: self.run(b.pop("in").decode()); b["in"] = b""
            elif not b["runs"]: b["in"] += c
    def run(self, code):
        b, out, err = self.b, io.StringIO(), ""
        b["out"] += b"OK"
        if "m.reset()" in code:
            free = 200000 if b["version"] == "old" else 199500
            b.update(raw=False, runs=True, away=time.time() + 0.5, starts=b["starts"] + 1)
            b["out"] = b"[mem] product start: free 180000 -> %d (+20000), in use 1\r\n" % free
            return
        if "forever" in code:
            b.update(raw=False, runs=True); b["out"] += b"first line\r\nhalf a li"
            return
        try: exec(code, {"print": lambda *a: print(*a, file=out)})
        except Exception as e: err = "Traceback: %r" % e
        b["out"] += out.getvalue().encode() + b"\x04" + err.encode() + b"\x04>"
crowd = []                                        # several Ctrl-C at once: they crash a real ESP32-S3 (DEV-462)
sys.modules["serial"] = types.SimpleNamespace(Serial=Serial)
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, contextlib.redirect_stdout(io.StringIO()):
    b = bench.Board("x", "/dev/fake", d)
    b.repl()
    check1 = b.ex("print(6 * 7)").strip() == "42"
    try: b.ex("1 / 0"); check2 = False
    except bench.Setup as e: check2 = "ZeroDivisionError" in str(e)
    b.start("forever")
    time.sleep(0.1); b.pump()
    check3 = [l for _, l in b.lines] == ["first line"]
    real_sleep, bench.time.sleep = time.sleep, lambda s: real_sleep(min(s, 0.05))
    b.reset()
    b.repl()
    check4 = b.ex("print('again')").strip() == "again"
    state = lambda: {"version": Serial.boards["/dev/fake"]["version"], "state": "confirmed", "slot": Serial.boards["/dev/fake"]["version"]}
    # like a Pico: the only way to another version is to write its image, also for a version that was there before
    def load(name): Serial.boards["/dev/fake"]["version"] = name[:3]; return True, b""
    new_app, old_app = os.path.join(d, "new.bin"), os.path.join(d, "old.bin")
    for f, v in ((new_app, b"..new\0.."), (old_app, b"..old\0..")):
        with open(f, "wb") as o: o.write(v)
    bench.slots = lambda b, image=None: types.SimpleNamespace(state=state, load=load)
    r = bench.Run(None, [], d); r.wait = lambda s: None
    tries = []
    r.probe = lambda b, own, n: (tries.append(own), (len(tries) > 2, ""))[1]
    now = bench.install(r, b, new_app), state()["version"]
    then = bench.install(r, b, old_app, compare=False), state()["version"]
    check5 = (now, then, r.bad) == (("new",) * 2, ("old",) * 2, []) and "199500" in r.rows[0][1] and len(r.rows) == 1 and (
        tries == [True] * 4)
    n = len(tries); check5 = check5 and bench.install(r, b, old_app) == "old" and len(tries) == n   # there already: nothing to do
    b.close()

    # the run in two parts: install only, later the cases and the way back
    def main(*args):
        sys.argv = ["x", "--brain", "x=/dev/fake", "--out", d, *args]
        try: bench.main()
        except SystemExit as e: return e.code, state()["version"], open(os.path.join(d, "verdict.txt")).read()
    bench.os.path.exists, exists = (lambda p: p.startswith("/dev/") or exists(p)), os.path.exists
    kept = {k: getattr(bench.Run, k) for k in ("wait", "probe", "go")}
    bench.Run.wait, bench.Run.probe = lambda s, *a: None, lambda s, b, own=False, n=5: (n, "")
    bench.Run.go = lambda s, cases: s.r.ex("print(1)") if s.r.repl() is None else 0
    one = main("--image", "x=" + new_app, "--install-only")
    two = main("--router", "/dev/router", "--back", "x=" + old_app)
    sys.argv = ["x", "--brain", "x=/dev/fake", "--out", d, "--router", "/dev/router", "--image", "x=" + new_app]
    try: bench.main(); no_back = ""
    except SystemExit as e: no_back = str(e)
    check6 = one[:2] == (0, "new") and "RESULT PASS" in one[2] and two[:2] == (0, "old") and "back on old (confirmed)" in two[2] and "--back" in no_back
    os.path.exists = exists
    for k, f in kept.items(): setattr(bench.Run, k, f)
    bench.time.sleep = real_sleep
    # a router board in safe mode is restarted, not used
    why = ["SafeModeReason.HARD_FAULT", "SafeModeReason.NONE"]
    rt = sys.modules["supervisor"].runtime
    class R(bench.Board):
        def __init__(s): s.name, s.n = "router", 0
        repl = lambda s: None
        def ex(s, code, timeout=30):
            o = io.StringIO()
            if "SAFE" in code: exec(code, {"print": lambda *a: print(*a, file=o)})
            return o.getvalue()
        def reset(s): s.n += 1; rt.safe_mode_reason = why[1]
    rt.safe_mode_reason = why[0]
    q = bench.Run(R(), [], d); q.router_start()
    check7 = q.r.n == 1
check("console: code runs, an error is an error, half lines wait, a restart with a lost port is survived", check1 and check2 and check3 and check4,
      str((check1, check2, check3, check4)))
check("never two Ctrl-C at once", not crowd)
check("in two parts: the new software stays after the first, the old one is back after the second", check6, str((one[:2], two[:2])))
check("a router board in safe mode is restarted first", check7)
check("install, memory before and after, back to the old software", check5, r.rows[0][1])

res, mins, r = run(("dead",), change=never_back)
check("not back, but joins by hand: the link watch is at fault", "FAIL before that" in res and "joins by hand" in res, res[:200] if "joins by hand" not in res else "")
Brain.refused = lambda self: self.rpc._link["dead"] > 0
res, mins, r = run(("dead",), change=never_back)
check("not back, and the network refuses it by hand, too: not blamed on the link watch",
      res.startswith("RESULT SETUP") and "joins by hand:" not in res and any("not the link watch" in t for _, t in r.rows), "" if "SETUP" in res else res)
Brain.refused = lambda self: True
res, mins, r = run(("dead",))
check("a brain that joins badly from the start gets no verdict", res.startswith("RESULT SETUP") and "too badly" in res, res[:120])

print("%s (%d failures)" % ("FAIL" if fails else "PASS", fails))
sys.exit(1 if fails else 0)
