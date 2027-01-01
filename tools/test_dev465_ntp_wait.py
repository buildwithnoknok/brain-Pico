# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev465_ntp_wait.py - DEV-465: the product does not stand still while the brain looks for internet time.
# Run: python -I tools/test_dev465_ntp_wait.py
#
# Part 1 runs the real noknok_ntp against a real DNS and time server on this PC (UDP on 127.0.0.1).
# Part 2 runs the real functions of noknok_main.py with a socket that would show every wait.
import ast, os, socket, struct, sys, threading, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)
import noknok_ntp as nn

fails = 0
def check(what, ok, info=""):
    global fails
    print(("  ok   " if ok else "  FAIL ") + what + ("" if ok else "   -> %r" % (info,)))
    fails += not ok

NOW = 1798370000
class Net:
    """DNS and time server; `mode` says how they behave. The pool sends port 53 / 123 to them."""
    AF_INET, SOCK_DGRAM = socket.AF_INET, socket.SOCK_DGRAM
    def __init__(self, dns="ok", ntp="ok"):
        self.dns, self.ntp, self.names, self.open, self.box = dns, ntp, [], 0, []
        self.sends, self.timeouts = 0, []
    def socket(self, *a):
        self.open += 1
        return Sock(self)
    def answer(self, data, to):
        if to[1] == 53:
            name, at = [], 12
            while data[at]:
                name.append(data[at + 1:at + 1 + data[at]].decode()); at += data[at] + 1
            self.names.append(".".join(name))
            head = data[:2] + b"\x81\x80\x00\x01"
            a = b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04\x0a\x00\x00\x07"
            cname = b"\xc0\x0c\x00\x05\x00\x01\x00\x00\x00\x3c\x00\x04\x01x\xc0\x0c"
            m = self.dns
            if m == "ok": return [head + b"\x00\x01\0\0\0\0" + data[12:] + a]
            if m == "cname": return [head + b"\x00\x02\0\0\0\0" + data[12:] + cname + b"\x01x" + a]
            if m == "none": return [data[:2] + b"\x81\x83\x00\x01\0\0\0\0\0\0" + data[12:]]
            if m == "cut": return [(head + b"\x00\x01\0\0\0\0" + data[12:] + a)[:-9]]
            if m == "forged": return [b"\0\0" + head[2:] + b"\x00\x01\0\0\0\0" + data[12:] + a]
            if m == "third" and len(self.names) == 3: return [head + b"\x00\x01\0\0\0\0" + data[12:] + a]
            return []
        m = self.ntp
        def pkt(first=0x24, stratum=2, cookie=data[40:48], secs=NOW + nn.NTP_TO_UNIX):
            return bytes([first, stratum]) + bytes(22) + cookie + bytes(8) + struct.pack("!II", secs & 0xFFFFFFFF, 0)
        return {"ok": [pkt()], "cookie": [pkt(cookie=bytes(8))], "alarm": [pkt(0xE4)], "kiss": [pkt(stratum=0)],
                "zero": [pkt(secs=0x80000000)], "short": [pkt()[:40]], "wrong+ok": [pkt(cookie=bytes(8)), pkt()],
                "2101": [pkt(secs=4133980800 + nn.NTP_TO_UNIX)], "2099": [pkt(secs=4070908800 + nn.NTP_TO_UNIX)],
                "2040": [pkt(secs=2208988800 + nn.NTP_TO_UNIX)]}.get(m, [])

class Sock:
    def __init__(self, net): self.net = net
    def settimeout(self, t): self.net.timeouts.append(t)
    def close(self): self.net.open -= 1
    def sendto(self, data, to):
        self.net.sends += 1
        if self.net.dns == "gone": raise OSError(118, "no route")
        self.net.box = [(p, to) for p in self.net.answer(bytes(data), to)]
    def recvfrom_into(self, buf):
        if not self.net.box: raise OSError(11, "EAGAIN")
        p, frm = self.net.box.pop(0)
        if self.net.ntp == "stranger" and frm[1] == 123: frm = ("6.6.6.6", 123)
        buf[:len(p)] = p
        return len(p), frm

clock = [1000.0]
nn.time = types.SimpleNamespace(monotonic_ns=lambda: int(clock[0] * 1e9))
def run(net, dns="192.168.8.1", tick=0.1, limit=60):
    look = nn.Lookup(net, dns); t0 = clock[0]; r = None
    while r is None and clock[0] - t0 < limit:
        r = look.step(); clock[0] += tick
    return r, clock[0] - t0, look

print("1. the lookup itself")
net = Net(); r, t, look = run(net)
check("DNS and time server answer: the time", r == NOW, r)
check("one socket, closed again, never waits (timeout 0)", net.open == 0 and net.timeouts == [0], net.timeouts)
check("answer with an alias in front (CNAME)", run(Net("cname"))[0] == NOW)
check("a wrong packet first, then the right one", run(Net(ntp="wrong+ok"))[0] == NOW)
check("after 2036 (counter started again)", run(Net(ntp="2040"))[0] == 2208988800)
check("2099 is still a date (DEV-471)", run(Net(ntp="2099"))[0] == 4070908800)
for dns in ("silent", "forged", "cut"):
    net = Net(dns); r, t, look = run(net)
    check("DNS %s: False after four names, about 8 s" % dns, r is False and len(set(net.names)) == 4 and 8 <= t < 10 and net.open == 0, (r, t))
check("... and the reason names the DNS server", "DNS 192.168.8.1" in look.why, look.why)
r, t, look = run(Net("none"))
check("DNS says 'no such name': False at once", r is False and t < 2, t)
net = Net("third"); r, t, look = run(net)
check("only the third name answers: the time", r == NOW and len(net.names) == 3, net.names)
for ntp in ("silent", "cookie", "alarm", "kiss", "zero", "short", "stranger", "2101"):
    net = Net(ntp=ntp); r, t, look = run(net)
    check("time server %s: refused, False, closed" % ntp, r is False and net.open == 0 and t < 10, (r, t))
net = Net("gone"); r, t, look = run(net)
check("WiFi gone while asking: False at once, closed", r is False and t < 1 and net.open == 0, t)
check("no DNS server known: False, no socket", run(Net(), dns=None)[0] is False)
r, t, look = run(Net(), tick=10)
check("a product that calls only every 10 s: the time, right to 1 s", r is not None and abs(r - NOW - 10) <= 1, r)
check("the cut-off answers never raise", all(run(Net("cut"))[0] is False for _ in range(3)))

print("1b. over a real UDP socket")
srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); srv.bind(("127.0.0.1", 0)); port = srv.getsockname()[1]
fake = Net()
def serve():
    for kind in (53, 123):
        data, peer = srv.recvfrom(600)
        for p in fake.answer(data, ("", kind)): srv.sendto(p, peer)
threading.Thread(target=serve, daemon=True).start()
class Real:
    AF_INET, SOCK_DGRAM = socket.AF_INET, socket.SOCK_DGRAM
    def socket(self, *a):
        s, last = socket.socket(*a), [None]
        def send(d, to): last[0] = to; return s.sendto(d, ("127.0.0.1", port))
        def recv(b):
            try: n, _ = s.recvfrom_into(b)
            except BlockingIOError: raise OSError(11, "EAGAIN")
            return n, last[0]
        return types.SimpleNamespace(settimeout=s.settimeout, close=s.close, sendto=send, recvfrom_into=recv)
nn.time = time; look = nn.Lookup(Real(), "127.0.0.1"); r = None; end = time.time() + 5
while r is None and time.time() < end: r = look.step(); time.sleep(0.01)
check("the time", r == NOW, (r, look.why))
nn.time = types.SimpleNamespace(monotonic_ns=lambda: int(clock[0] * 1e9))

print("2. the running brain (functions of noknok_main.py)")
src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
want = {"_ntp_lookup", "_ntp_result", "sync_time_ntp", "ntp_start", "_ntp_tick", "_after_join", "_after_ntp"}
tree = ast.parse(src)
body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in want]
check("all functions found", {n.name for n in body} == want)
class Rtc: datetime = None
sys.modules["rtc"] = types.SimpleNamespace(RTC=lambda: Rtc)
net, logs, store, src_set = Net("silent"), [], {}, []
def sleep(s): clock[0] += s
ns = {"sys": sys, "log": logs.append, "_rtc_synced": False, "_rtc_synced_at": None, "_ntp_job": None, "_ntp_retry_at": None,
      "NTP_RETRY_S": 300, "OTA_DUE_KEY": "ota_due", "_ota_check_due": lambda: True, "_mdns_wanted": lambda: False,
      "socketpool": types.SimpleNamespace(SocketPool=lambda r: net),
      "wifi": types.SimpleNamespace(radio=types.SimpleNamespace(ipv4_dns="192.168.8.1", connected=True)),
      "time": types.SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep, localtime=time.gmtime),
      "rpc": types.SimpleNamespace(link_alive=lambda: None),
      "nk": types.SimpleNamespace(set_time_source=src_set.append, store=lambda: types.SimpleNamespace(get=store.get, set=store.__setitem__))}
exec(compile(ast.Module(body, []), "noknok_main.py", "exec"), ns)
def ticks(seconds):
    sys.modules["noknok_ntp"] = nn
    end = clock[0] + seconds
    while clock[0] < end: ns["_ntp_tick"](); clock[0] += 0.05
t0 = clock[0]; sys.modules["noknok_ntp"] = nn
ns["_after_join"]()
check("join without internet: returns at once, no step waits", clock[0] == t0 and net.timeouts in ([], [0]))
ticks(12)
check("after 12 s: ended without the time, module dropped, socket closed", ns["_ntp_job"] is None and not ns["_rtc_synced"]
      and Rtc.datetime is None and net.open == 0 and "sync skipped" in logs[-1], logs)
check("update check NOT marked due without the time", not store)
n = net.sends; ticks(280)
check("quiet until the 5 minutes are over", net.sends == n)
net.dns = "ok"; ticks(30)
check("internet is back: time set within 5 min, no new join needed", ns["_rtc_synced"] and src_set == ["ntp"]
      and abs(time.mktime(Rtc.datetime) - time.mktime(time.gmtime(NOW))) <= 1, logs)
check("now the due update check is marked", store.get("ota_due") == 1)
n = net.sends; ticks(700)
check("no more questions once the time is set", net.sends == n)
got = []; ns["ntp_start"](got.append); check("clock already set: done(True) at once", got == [True])
got = []; sys.modules["noknok_ntp"] = nn
ns["ntp_start"](got.append, force=True); ns["ntp_start"](got.append, force=True)
check("two callers share one lookup", net.open == 0 and got == [])
ticks(2); check("both get the answer", got == [True, True], got)
ns["_rtc_synced"] = False; net.dns = "silent"; ns["wifi"].radio.connected = False; ns["_ntp_retry_at"] = clock[0]; n = net.sends
ticks(20); check("retry time while the WiFi is away: nothing sent", net.sends == n and ns["_ntp_job"] is None)
sys.modules["noknok_ntp"] = nn; t0 = clock[0]
check("boot without internet: gives up after 6 s", ns["sync_time_ntp"]() is False and 6 <= clock[0] - t0 < 6.2 and net.open == 0, clock[0] - t0)
sys.modules["noknok_ntp"] = nn; net.dns = "ok"
check("boot with internet: the time", ns["sync_time_ntp"]() is True)
code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
check("no blocking name lookup for the time any more", "adafruit_ntp" not in code)
check("_service() does the steps", "_ntp_tick()" in src.split("def _service():")[1].split("\ndef ")[0])
print("\n%s" % ("ALL PASS (0 failures)" if not fails else "FAIL (%d failures)" % fails))
sys.exit(1 if fails else 0)
