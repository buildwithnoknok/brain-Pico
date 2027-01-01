# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev402_security.py - DEV-402, tier S (host Python, no hardware, no network).
#
# Regression tests for what the brain must refuse, sent through the whole chain: the real web
# server (tools/fixtures), noknok_rpc, noknok_pair and the real ops of noknok_main. The single
# parts have their own tests (test_dev35_pairing, test_dev397_signed, test_dev398_setup_security,
# test_http_freeze); this one checks that they also hold together:
#   - paired brain: unsigned, changed and repeated requests change nothing; old form pages: 401
#   - too large, broken or odd requests: a plain error, no crash, nothing carried out
#   - no reply is longer than MAX_REPLY (a longer one stalled the network stack, DEV-169)
#   - no page, reply or error text contains the WiFi password, setup code or a phone's key
#   - files on the brain cannot be fetched
#   - DEV-493: no big reply, no command from a web page, setup values of a wrong type, no error text
#   - downloads: https from the allowed sources only, and only with the standard TLS settings
#
# Run from the repo root:   python -I tools/test_dev402_security.py

import glob
import json
import os
import re
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path[:0] = [SW, os.path.join(HERE, "fixtures"), HERE]
import hostfs                   # DEV-441: never the PC's own /data or /wifi.json
hostfs.sandbox()
sys.dont_write_bytecode = True

import gc
gc.mem_free = lambda: 100000      # CircuitPython names, used by status / mem
gc.mem_alloc = lambda: 50000

SSID, PASSWORD, CODE = "Zuhause-7", "Geheim-Wort-77", "918273"
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-78s %s %s" % (name, "PASS" if cond else "FAIL", str(extra)[:300] if not cond else ""))
    if not cond:
        fails += 1


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


class Radio:
    ap_active = False
    connected = True
    ipv4_address = "192.168.1.50"


ENV = {}
real_getenv = os.getenv
os.getenv = lambda k, d=None: ENV.get(k, d) if k.startswith(("NOKNOK_", "CIRCUITPY_")) else real_getenv(k, d)
for name in ("microcontroller", "wifi", "socketpool", "mdns"):
    stub(name)
import adafruit_httpserver       # noqa: E402,F401 - the real library; it needs the PC's own ssl module
for name in ("busio", "board", "digitalio", "socketpool", "ssl", "adafruit_requests",
             "adafruit_connection_manager", "mdns"):
    stub(name)
did = []                          # what the brain really did: restart, delete files
stub("microcontroller", nvm=bytearray(4096), reset=lambda: did.append("reset"),
     cpu=types.SimpleNamespace(uid=bytes([0x1F, 0x87, 0x95, 0x1B])))
stub("supervisor", reload=lambda: did.append("reload"), runtime=_Any())
stub("wifi", radio=Radio())


class FakeStore:
    backend = "nvm"
    def __init__(self):
        self.d = {"wifi": {"ssid": SSID, "password": PASSWORD, "product_id": "lamp-v1"},
                  "roles": {"r": "aa"}, "settings": {"x": 1}, "device_settings": {"y": 2}}
    def get(self, k): return self.d.get(k)
    def set(self, k, v):
        self.d[k] = v
        return True
    def delete(self, k):
        self.d.pop(k, None)
        return True
    def append(self, k, line, n):
        self.d[k] = (self.d.get(k) or [])[-(n - 1):] + [line]


class Client:
    """A connection that delivers `data` at once and then nothing more."""
    def __init__(self, data):
        self.data, self.sent, self.closed = data, b"", False
    def settimeout(self, t): pass
    def setblocking(self, f): pass
    def recv_into(self, buf, n=0):
        if not self.data:
            raise OSError(11)
        n = min(len(buf), len(self.data))
        buf[:n], self.data = self.data[:n], self.data[n:]
        return n
    def send(self, data):
        self.sent += bytes(data)
        return len(data)
    def close(self): self.closed = True


class Listener:
    def __init__(self): self.queue = []
    def accept(self):
        if self.queue:
            return self.queue.pop(0), ("192.168.1.77", 40000)
        raise OSError(11)


def brain(**env):
    """A started brain with the web server and all ops; b.http(bytes) -> (status, body text)."""
    ENV.clear()
    ENV.update(env)
    did[:] = []
    for m in ("noknok", "noknok_rpc", "noknok_controls", "noknok_tp_rpc", "noknok_board", "noknok_pair",
              "noknok_secret"):
        sys.modules.pop(m, None)
    ns = {"__name__": "code_under_test"}
    exec(compile(open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read(),
                 "noknok_main.py", "exec"), ns)
    nk, rpc = ns["nk"], ns["rpc"]
    b = types.SimpleNamespace(ns=ns, nk=nk, rpc=rpc, store=FakeStore(), logged=[])
    nk.store = lambda: b.store
    nk.hard_reset = lambda *a, **k: did.append("reset")
    nk.remove = lambda *f: did.append("files") or len(f)
    ns["load_wifi_credentials"] = lambda: b.store.d.get("wifi")
    ns["product_script_exists"] = lambda: True
    ns["_setup_code"] = lambda: CODE
    ns["register_ops"]()
    b.pair = sys.modules["noknok_pair"]
    car = rpc.HttpCarrier(logfn=ns["log"])
    cls = rpc._safe_server_class()
    cls.start = lambda self, host, port=80: None      # no socket is opened on this PC
    srv = car.start(types.SimpleNamespace())
    srv.stopped = False
    srv._sock = b.net = Listener()
    ns["register_routes"](srv)

    def http(raw):
        c = Client(raw)
        b.net.queue.append(c)
        for _ in range(5000):
            car.poll()
            if c.closed or (c.sent and not c.data):
                break
        nap, time.sleep = time.sleep, lambda s: None
        while rpc._deferred:                          # work the brain does after its reply
            rpc._deferred.pop(0)()
        time.sleep = nap
        c.close()
        head, _, body = c.sent.partition(b"\r\n\r\n")
        first = head.split(b" ")
        return (int(first[1]) if len(first) > 1 else None), body.decode("utf-8", "replace")
    b.http = http
    b.post = lambda path, body, extra=b"": http(
        b"POST " + path.encode() + b" HTTP/1.1\r\nHost: brain\r\nConnection: close\r\n" + extra
        + (b"" if b"Content-Length" in extra else b"Content-Length: %d\r\n" % len(body)) + b"\r\n" + body)
    b.get = lambda path: http(b"GET " + path.encode() + b" HTTP/1.1\r\nHost: brain\r\nConnection: close\r\n\r\n")

    def rpc_raw(body):
        st, text = b.post("/rpc", body)
        try:
            return json.loads(text)
        except ValueError:
            return {"no json": text, "status": st}
    b.raw = rpc_raw
    b.op = lambda op, **a: rpc_raw(json.dumps({"id": 1, "op": op, "args": a}).encode())
    return b


def signed(b, op, args, key, c):
    argj = json.dumps(args)
    boot = b.pair.BOOT
    return json.dumps({"id": 9, "op": op, "argj": argj, "auth": {
        "p": "phone-aaaa", "b": boot, "c": c,
        "m": b.pair.sign(bytes.fromhex(key), boot, c, op, argj)}}).encode()


def setup_mode(on):
    sys.modules["wifi"].radio.ap_active = on


def state(b):
    """What a refused request must not change (event lines aside)."""
    return json.dumps({k: v for k, v in b.store.d.items() if k != "events"}, sort_keys=True) + repr(did)


# -- a paired brain on the home WiFi ------------------------------------------------------------
print("paired brain, through the web server")
b = brain()
setup_mode(True)
KEY = b.op("pair", phone="phone-aaaa", name="Phone")["key"]
setup_mode(False)
b.ns["register_ops"]()                      # as after the restart: the controls exist now
SECRETS = [PASSWORD, CODE, KEY]
clean = lambda text: not any(s in text for s in SECRETS)
MAX = b.rpc.MAX_REPLY
before = state(b)
ops = [o for o in b.rpc.dispatcher().ops() if o not in ("hello", "pair")]
bad = [o for o in ops if b.op(o).get("error") != "unauthorized"]
check("each of the %d protected ops without a signature: unauthorized" % len(ops), len(ops) > 10 and not bad, bad)
check("... nothing stored, no restart, no file deleted", state(b) == before)
good = signed(b, "settings.reset", {}, KEY, 1)
r = b.raw(good.replace(b"settings.reset", b"factory_reset"))
check("a signature moved to another op: refused", r.get("reason") == "bad_signature", r)
r = b.raw(signed(b, "settings.set", {"values": {"x": 5}}, "00" * 32, 1))
check("signed with a wrong key: refused", r.get("reason") == "bad_signature", r)
check("... still nothing changed", state(b) == before)
r = b.raw(good)
check("the right signature gets through", r.get("ok") is True, r)
r = b.raw(good)
check("the same bytes a second time: refused", r.get("reason") == "counter", r)
form = b"ssid=Other&password=abcdefgh"
before = state(b)
res = [b.post("/connect", form), b.post("/roles/assign", b"role_id=r&module_type=knob")]
check("old form pages: 401", [s for s, _ in res] == [401, 401], res)
check("... nothing changed", state(b) == before)

# -- broken requests ------------------------------------------------------------------------------
print("too large, broken and odd requests")
limit = b.rpc.MAX_BODY
hello = b'{"id": 1, "op": "hello"}'
r = b.raw(hello + b" " * (limit - len(hello)))
check("a body of exactly MAX_BODY is still read", r.get("ok") is True, r)
r = b.raw(hello + b" " * (limit + 1 - len(hello)))
check("one byte more: 'body too large'", r.get("error") == "body too large", r)
junk = {"no JSON": b"hello", "cut JSON": b'{"id": 1, "op": "hel', "not UTF-8": b"\xff\xfe\x00", "empty": b"",
        "a list": b"[1, 2]", "null": b"null", "a number": b"7", "2000 x [": b"[" * 2000}
for name, body in junk.items():
    r = b.raw(body)
    check("%s: refused with a plain error" % name, r.get("ok") is False
          and r.get("error") in ("bad json", "bad message") and set(r) == {"id", "ok", "error"}, r)
for cl in (b"-5", b"abc", b"99999999999999999999"):
    st, text = b.post("/rpc", hello, b"Content-Length: " + cl + b"\r\n")
    check("Content-Length %s: answered or dropped, no crash" % cl.decode(), clean(text) and len(text) <= MAX, text)
check("after all of that the brain still answers", b.op("hello").get("ok") is True)

print("length of the replies (limit %d bytes)" % MAX)
big = "k" * 3900
for name, msg in (("a very long id", {"id": big, "op": "hello"}),
                  ("a very long id, unsigned op", {"id": big, "op": "reboot"}),
                  ("a very long op", {"id": 1, "op": big}),
                  ("an id that is a long list", {"id": [1] * 1200, "op": "hello"})):
    st, text = b.post("/rpc", json.dumps(msg).encode())
    check("%s: reply not longer than the limit" % name, 0 < len(text) <= MAX, len(text))
r = b.raw(b'{"id": "abc-1", "op": "hello"}')
check("a normal text id comes back unchanged", r.get("id") == "abc-1", r.get("id"))
r = b.raw(json.dumps({"id": 123456789, "op": "nope"}).encode())
check("a normal number id and op come back in the error", r == {"id": 123456789, "ok": False,
                                                                "error": "unknown op: nope"}, r)

# -- nothing secret comes out ----------------------------------------------------------------------
print("no secret in pages, replies and errors")
st, home = b.get("/")
check("setup page: nothing about this home", st == 200 and clean(home) and SSID not in home, st)
for path in ("/settings.toml", "/data/wifi.json", "/wifi.json", "/../data/wifi.json", "/code.py", "/lib/", "/rpc"):
    st, text = b.get(path)
    check("GET %s: no file, no secret" % path, st != 200 and clean(text) and SSID not in text, (st, text))
b = brain(NOKNOK_APP_CONTROLS="1")          # not paired: every op answers, the worst case
odd = ({}, {"values": 5}, {"values": {"x" * 60: [1]}}, {"since": "x"}, {"since": -1}, {"scope": ["a"]}, {"scope": big[:600]},
       {"part": "hardware"}, {"full": True}, {"uid": 5}, {"ssid": 5, "password": PASSWORD}, {"role_id": None, "exclude": 5},
       {"phone": 5}, {"ssid": SSID, "password": 7, "script_url": "http://x"}, {"epoch": "now"}, {"mode": big[:600]})
wrong, long_, leak = [], [], []
for op in b.rpc.dispatcher().ops():
    if op in ("roles.assign", "wifi.scan"):   # wait for a person / the radio
        continue
    for args in odd:
        st, text = b.post("/rpc", json.dumps({"id": 1, "op": op, "args": args}).encode())
        try:
            r = json.loads(text)
            if not isinstance(r.get("ok"), bool):
                wrong.append((op, args, text[:80]))
        except ValueError:
            wrong.append((op, args, st, text[:80]))
        if not clean(text):
            leak.append((op, args))
        if len(text) > MAX:
            long_.append((op, len(text)))
        b.store.d.setdefault("wifi", {"ssid": SSID, "password": PASSWORD, "product_id": "lamp-v1"})
check("every op with %d odd arguments: always a JSON reply" % len(odd), not wrong, wrong)
check("... never a secret in it", not leak, leak)
check("... never longer than the limit", not long_, long_)

print("a setup request that arrives broken")
b = brain(NOKNOK_APP_CONTROLS="1")
b.store.d["wifi"] = None                    # new brain: it does not know the password yet
setup_mode(True)
r = b.raw(json.dumps({"id": 3, "args": {"password": PASSWORD, "ssid": SSID}, "op": "provision"}).encode()[:-3])
check("refused as bad json", r.get("error") == "bad json", r)
check("the console log does not show its password", PASSWORD not in "\n".join(b.ns["_log_ring"]), b.ns["_log_ring"])
for op, args in (("status", {"full": True}), ("report", {}), ("log.get", {}), ("mem", {})):
    text = json.dumps(b.op(op, **args))
    check("%s does not show its password" % op, PASSWORD not in text, text[-300:])
r = b.op("status", full=True)
check("... but status still says what was wrong", "error" in (r.get("last_bad_request") or {}), r.get("last_bad_request"))
setup_mode(False)

# -- DEV-493 ---------------------------------------------------------------------------------------
print("big replies")
b = brain(NOKNOK_APP_CONTROLS="1")
for name, op, args in (("430 unknown settings", "settings.set", {"values": {"k%03d" % i: 1 for i in range(430)}}),
                       ("a setting with a very long name", "settings.set", {"values": {"x" * 3900: 1}}),
                       ("a very long scope", "settings.get", {"scope": "s" * 3900}),
                       ("a very long product source", "provision", {"manifest_url": "http://" + "u" * 3900}),
                       ("540 capabilities", "provision", {"requires": ["c%d" % i for i in range(540)]})):
    st, text = b.post("/rpc", json.dumps({"id": 1, "op": op, "args": args}, separators=(",", ":")).encode())
    check("%s: refused, short answer" % name, json.loads(text).get("ok") is not None and len(text) < 2000
          and not json.loads(text).get("accepted"), len(text))
r = b.op("settings.set", values={"a%d" % i: 1 for i in range(32)})
check("32 refused settings are all named", len(r["rejected"]) == 32, r)
b.rpc.dispatcher().register("t.big", lambda a, m: {"x": "y" * 9000})
r = b.op("t.big")
check("any other reply over the limit becomes a short error, with the id", (r["id"], r["ok"], r["error"]) == (1, False, "reply too large"), r)
b.rpc.dispatcher().register("t.edge", lambda a, m: {"x": "y" * (b.rpc.REPLY_LIMIT - 30)})
check("one just below it is sent", len(b.op("t.edge").get("x", "")) == b.rpc.REPLY_LIMIT - 30)

print("errors inside the brain")
def broken(a, m):
    raise ValueError("text with " + PASSWORD)
b.rpc.dispatcher().register("t.err", broken)
r = b.op("t.err")
check("only the kind of error goes out", (r["error"], r["detail"]) == ("internal", "ValueError"), r)

print("requests of a web page")
POST = json.dumps({"id": 1, "op": "reboot", "args": {}}).encode()
for o in (b"http://192.168.1.9", b"https://example.org", b"null", b"http://brain"):
    b = brain(NOKNOK_APP_CONTROLS="1")
    before = state(b)
    for op in ("reboot", "factory_reset", "settings.set", "hello"):
        st, text = b.post("/rpc", json.dumps({"id": 1, "op": op, "args": {"values": {"x": 2}}}).encode(), b"Origin: " + o + b"\r\n")
        check("%s from %s: 403, nothing done" % (op, o.decode()), st == 403 and json.loads(text)["error"] == "web page refused"
              and not did and state(b) == before, (st, text, did))
    for path in ("/connect", "/roles/assign"):
        st, text = b.post(path, b"ssid=x&role_id=r", b"Origin: " + o + b"\r\nContent-Type: application/x-www-form-urlencoded\r\n")
        check("%s from %s: 403" % (path, o.decode()), st == 403 and not did and state(b) == before, (st, did))
st, text = b.post("/rpc", POST)
check("the same request without a page (app, script): done", st == 200 and did == ["reset"], (st, text, did))
b = brain(NOKNOK_APP_CONTROLS="1")
b.store.d["wifi"] = None
setup_mode(True)
FORM = b"Content-Type: application/x-www-form-urlencoded\r\n"
st, text = b.post("/connect", b"ssid=Home&password=12345678", b"Origin: http://brain\r\n" + FORM)
check("setup mode: the brain's own setup page still works", st == 200, (st, text[:80]))
st, text = b.post("/connect", b"ssid=Home&password=12345678", b"Origin: http://example.org\r\n" + FORM)
check("  ...another page does not", st == 403, st)
st, text = b.post("/rpc", POST, b"Origin: http://example.org\r\n")
check("  ...and not /rpc", st == 403 and not did, (st, did))

print("setup values of a wrong type")
import noknok_install                     # noqa: E402
ni_main = noknok_install.POC_MAIN
GOOD = {"ssid": "Home net", "password": "12345678", "script_url": ni_main + "scripts/a.py", "manifest_url": ni_main + "manifests/a.json",
        "product_id": "a-v1", "module_firmware": {"knob": {"min": "2.0.0"}}, "config_defaults": {"on": True}}
for k, v in (("ssid", 5), ("ssid", "n" * 33), ("ssid", "\u00e4" * 17), ("password", ["a"]), ("password", "p" * 65), ("product_id", {"a": 1}),
             ("product_id", "p" * 65), ("module_firmware", "text"), ("module_firmware", {"knob": "2.0.0"}), ("module_firmware", [1]),
             ("config_defaults", [1]), ("script_url", 7)):
    r = b.op("provision", **dict(GOOD, **{k: v}))
    check("%s = %s: refused" % (k, json.dumps(v)[:20]), r.get("error") == "bad " + k and r.get("ok") is False and not b.ns["pending"]["ready"], r)
r = b.op("provision", **dict(GOOD, ssid="n" * 32, password="f" * 64, module_firmware=None, config_defaults=None, product_id=None))
check("longest allowed values, the rest left out: accepted", r.get("accepted") is True, r)
b.ns["pending"]["ready"] = False
check("a normal setup: accepted", b.op("provision", **GOOD).get("accepted") is True)
setup_mode(False)

# -- downloads -------------------------------------------------------------------------------------
print("downloads")
import noknok_install as ni               # noqa: E402
P = ni.POC_MAIN
check("a file of the catalog is allowed", ni.url_ok(P + "scripts/a.py"))
for u in (P.replace("https:", "http:") + "a.py", P.replace(".com/", ".com.example.org/") + "a.py",
          "https://user@example.org/" + P + "a.py", P + "../../other/a.py", P + "a.py?x=1", P + "a.py#x", P,
          P.replace("/main/", "/other/") + "a.py", P.replace("/poc/", "/poc-private/") + "a.py", None, 5):
    check("refused: %s" % u, not ni.url_ok(u))
ENV["NOKNOK_DEV_SOURCES"] = "http://example.org/x/, https://"
check("a maker's own source must be https too", ni.sources() == [P], ni.sources())
ENV.clear()
SHIPPED = [f for f in glob.glob(os.path.join(SW, "*.py")) if not os.path.basename(f).startswith(("bench_", "usb_host"))]
weak = re.compile(r"check_hostname|verify_mode|CERT_NONE|_create_unverified|SSLContext|load_verify_locations|set_default_verify")
hits = [os.path.basename(f) for f in SHIPPED if weak.search(open(f, encoding="utf-8").read())]
check("no brain file changes the certificate check of CircuitPython", not hits, hits)
make = [os.path.basename(f) for f in SHIPPED if "get_radio_ssl_context" in open(f, encoding="utf-8").read()]
check("... and downloads use the standard TLS settings", "noknok_main.py" in make, make)

print("\n%s (%d failures)" % ("ALL PASS" if not fails else "FAILED", fails))
sys.exit(1 if fails else 0)
