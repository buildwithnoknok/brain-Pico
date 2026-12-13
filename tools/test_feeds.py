# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""Host test (tier S) for software/noknok_feeds.py: Python 3 standard library only.

    python tools/test_feeds.py

Real API answers recorded on 20 Nov 2026 live in tools/fixtures/feeds/. The HTTP layer is replaced by a
fake that serves them, so this proves parsing, size caps, error handling, time maths and the poll loop,
NOT the network, TLS or RAM on a real Pico (that is a bench test).
"""
import datetime
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))
import noknok_feeds as nf                                                    # noqa: E402

FIX = os.path.join(HERE, "fixtures", "feeds")
FAILS = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def fixture(name):
    with open(os.path.join(FIX, name), "rb") as f:
        return f.read()


class FakeNet:
    def __init__(self):
        self.urls = []
        self.fail = None             # exception to raise
        self.override = {}           # url substring -> bytes

    def __call__(self, url, timeout, max_bytes):
        self.urls.append(url)
        if self.fail:
            raise self.fail
        for k, v in self.override.items():
            if k in url:
                if len(v) > max_bytes:
                    raise nf.FeedError("too big")
                return v
        if "stationboard" in url:
            return fixture("departures_bern.json")
        if "geocoding" in url:
            return fixture("geocode_bern.json")
        if "open-meteo.com/v1/forecast" in url:
            return fixture("weather_bern.json")
        if "energy-charts" in url:
            return fixture("power_ch.json")
        raise nf.FeedError("http 404")


net = FakeNet()
nf._http[0] = net


def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except nf.FeedError as e:
        return str(e)
    except Exception as e:
        return "WRONG %r" % (e,)
    return None


print("url and text helpers")
check(nf.quote("Zürich, Bellevue") == "Z%C3%BCrich%2C%20Bellevue", "quote umlauts, comma and space")
check(nf.quote("a-b_c.d~") == "a-b_c.d~", "quote keeps safe characters")

print("time maths (against datetime)")
ok = True
random.seed(5)
for _ in range(400):
    e = random.randint(0, 4102444800)
    d = datetime.datetime.fromtimestamp(e, datetime.timezone.utc)
    if nf.civil(e) != (d.year, d.month, d.day, d.hour, d.minute):
        ok = False
        break
check(ok, "civil() equals datetime for 400 random epochs 1970-2100")
ok = all(nf._days(y, m, 1) == (datetime.date(y, m, 1) - datetime.date(1970, 1, 1)).days
         for y in (1999, 2000, 2024, 2026, 2100) for m in range(1, 13))
check(ok, "_days() equals datetime")
for y in (2025, 2026, 2027):
    ls = nf._last_sunday(y, 3)
    check(datetime.date(y, 3, ls).weekday() == 6 and ls + 7 > 31, "last Sunday of March %d is %d" % (y, ls))
    lo = nf._last_sunday(y, 10)
    check(datetime.date(y, 10, lo).weekday() == 6 and lo + 7 > 31, "last Sunday of October %d is %d" % (y, lo))
utc = lambda *a: int(datetime.datetime(*a, tzinfo=datetime.timezone.utc).timestamp())
check(nf.utc_offset(utc(2026, 3, 29, 0, 59)) == 3600, "29 Mar 2026 00:59 UTC = CET (+1)")
check(nf.utc_offset(utc(2026, 3, 29, 1, 0)) == 7200, "29 Mar 2026 01:00 UTC = CEST (+2)")
check(nf.utc_offset(utc(2026, 10, 25, 0, 59)) == 7200, "25 Oct 2026 00:59 UTC = still CEST")
check(nf.utc_offset(utc(2026, 10, 25, 1, 0)) == 3600, "25 Oct 2026 01:00 UTC = CET")
check(nf.utc_offset(utc(2026, 7, 1, 12, 0), 0) == 3600, "UK/Portugal rule: summer = +1")
check(nf.local_hm(utc(2026, 11, 20, 7, 25)) == (8, 25), "07:25 UTC in November = 08:25 local")

print("departures")
r = nf.departures("Bern, Bahnhof")
check(r["stop"] == "Bern, Bahnhof" and len(r["rows"]) == 15, "15 rows, resolved stop name")
row = r["rows"][0]
check(set(row) == {"cat", "line", "to", "ts", "delay", "pl"} and isinstance(row["ts"], int), "row fields: %s" % row)
check(r["src"].startswith("transport.opendata.ch"), "attribution carried")
u = net.urls[-1]
check("fields%5B%5D=stationboard/stop/departureTimestamp" in u and "limit=15" in u and "station=Bern%2C%20Bahnhof" in u,
      "request uses the field filter (small answer): " + u[:90])
check(len(fixture("departures_bern.json")) < 3000, "recorded answer is %d bytes for 15 departures" % len(fixture("departures_bern.json")))
check(raises(nf.departures, "") == "no stop", "empty stop refused before any request")
net.override["stationboard"] = b'{"stationboard": []}'
check(raises(nf.departures, "Nowhere") == "no departures", "empty board = error")
net.override["stationboard"] = b'{"oops": 1}'
check(raises(nf.departures, "X") == "bad data", "unexpected shape = bad data")
net.override["stationboard"] = b"<html>502</html>"
check(raises(nf.departures, "X") == "bad json", "html answer = bad json")
net.override["stationboard"] = b"x" * (nf.MAX_BYTES + 1)
check(raises(nf.departures, "X") == "too big", "answer over MAX_BYTES refused")
net.override.clear()
net.fail = OSError(110)
check(raises(nf.departures, "X").startswith("fetch"), "OSError becomes FeedError")
net.fail = MemoryError()
check(raises(nf.departures, "X") == "memory", "MemoryError becomes FeedError")
net.fail = None

print("weather")
w = nf.weather("Bern")
check(w["place"] == "Bern" and w["temp"] == 7.4 and w["code"] == 61 and len(w["h"]) == 12, "Bern: %s C, code %s, 12 hours" % (w["temp"], w["code"]))
check(w["off"] == 3600 and set(w["h"][0]) == {"t", "p", "c"}, "utc offset and hourly fields")
n = len([x for x in net.urls if "geocoding" in x])
nf.weather("Bern")
check(len([x for x in net.urls if "geocoding" in x]) == n, "place is geocoded once (cached)")
check(raises(nf.weather, "") == "no place", "empty place refused")
net.override["geocoding"] = b'{"generationtime_ms": 0.3}'
nf._geo_cache.clear()
check(raises(nf.weather, "Qqqq") == "unknown place", "unknown place")
net.override.clear()
nf._geo_cache.clear()

print("power price")
real_time = time.time
time.time = lambda: float(utc(2026, 11, 20, 7, 25))
p = nf.power_price("CH")
check(p["zone"] == "CH" and len(p["p"]) == 24 and p["h0"] == utc(2026, 11, 19, 23, 0), "24 hourly averages from local midnight")
check(p["cur"] is not None and 5 < p["cur"] < 40, "current price %s ct/kWh" % p["cur"])
raw = json.loads(fixture("power_ch.json"))
check(abs(p["p"][0] - round(sum(raw["price"][:4]) / 40.0, 2)) < 0.011, "hour 0 = mean of 4 quarter hours / 10")
check("start=2026-11-20&end=2026-11-21" in net.urls[-1], "request dates are local days: " + net.urls[-1][-40:])
check(raises(nf.power_price, "XX") == "zone", "unknown zone refused")
time.time = lambda: 100.0
check(raises(nf.power_price, "CH") == "no clock", "no clock (RTC not synced) = error, no request")
time.time = real_time

print("real-fetch guard (heap)")
import types
fake_wifi = types.ModuleType("wifi")
fake_wifi.radio = types.SimpleNamespace(connected=True)
sys.modules["wifi"] = fake_wifi
nf._http[0] = None
real_gc = nf.gc
nf.gc = types.SimpleNamespace(collect=lambda: None, mem_free=lambda: 30000)
check(raises(nf._real_get, "https://example.invalid/", 6, 6144) == "low memory 30000", "less than MIN_FREE heap: FeedError('low memory'), no request attempted")
nf.gc = real_gc
nf._http[0] = net
del sys.modules["wifi"]

print("hostile answers (DEV-281 review: every bad answer is a FeedError, never a crash in the product)")
W = json.loads(fixture("weather_bern.json"))


def wx_with(**patch):
    """The recorded weather answer with some fields replaced (dotted keys: 'current.temperature_2m')."""
    j = json.loads(json.dumps(W))
    for k, v in patch.items():
        o = j
        ks = k.split("__")
        for x in ks[:-1]:
            o = o[x]
        o[ks[-1]] = v
    return json.dumps(j).encode()


def wx(body):
    nf._geo_cache.clear()
    net.override["open-meteo.com/v1/forecast"] = body
    try:
        return nf.weather("Bern")
    finally:
        net.override.clear()


check(raises(wx, wx_with(current__temperature_2m=None)) == "bad data", "weather: current temperature null = bad data (the board did round(None) and crashed)")
r = wx(wx_with(current__wind_speed_10m=None, current__precipitation=None))
check(r["wind"] == 0 and r["rain"] == 0, "weather: null wind / rain read as 0, not None")
t = list(W["hourly"]["temperature_2m"])
t[3] = None
r = wx(wx_with(hourly__temperature_2m=t))
check(len(r["h"]) == 11 and all(isinstance(x["t"], (int, float)) for x in r["h"]), "weather: an hour with null temperature is left out (min() over None crashed page 2)")
r = wx(wx_with(hourly__weather_code=[None] * 12))
check(all(isinstance(x["c"], int) for x in r["h"]), "weather: null hourly weather code read as 0")
check(raises(wx, wx_with(hourly__temperature_2m=[None] * 12)) == "bad data", "weather: no usable hour at all = bad data (page 2 did min() of nothing)")
check(raises(wx, wx_with(hourly__temperature_2m=t[:5])) == "bad data", "weather: hourly lists of different length = bad data (was IndexError, 'bug')")
check(raises(wx, wx_with(current__temperature_2m="7.4")) == "bad data", "weather: temperature as text = bad data")
check(raises(wx, b"[]") == "bad data", "weather: a list instead of an object = bad data")
for body in (b'{"results": [{"name": "Bern"}]}', b'{"results": [null]}', b'{"results": {"a": 1}}',
             b'{"results": [{"latitude": "x", "longitude": 7}]}', b'{"results": 5}'):
    nf._geo_cache.clear()
    net.override["geocoding"] = body
    check(raises(nf.geocode, "Bern") in ("bad data", "unknown place"), "geocode: %s -> FeedError, not a crash (%s)" % (body.decode()[:34], raises(nf.geocode, "Bern")))
    net.override.clear()
nf._geo_cache.clear()
net.override["stationboard"] = b'{"station": "Bern", "stationboard": [{"number": "9", "stop": {"departureTimestamp": 1795159500}}]}'
check(raises(nf.departures, "Bern") is None and nf.departures("Bern")["stop"] == "Bern", "departures: 'station' as text instead of an object still works (was AttributeError)")
net.override["stationboard"] = b'{"stationboard": 5}'
check(raises(nf.departures, "Bern") == "bad data", "departures: stationboard not a list = bad data (was TypeError)")
net.override["stationboard"] = b'{"stationboard": [{"stop": {"departureTimestamp": 1795159500, "delay": "x"}}, {"stop": {"departureTimestamp": 1795159600}}]}'
check(len(nf.departures("Bern")["rows"]) == 1, "departures: a row with a bad delay is skipped, the rest kept")
net.override.clear()
time.time = lambda: float(utc(2026, 11, 20, 7, 25))
net.override["energy-charts"] = json.dumps({"unix_seconds": [0, 1795159500], "price": [10.0, 20.0]}).encode()
t0 = time.monotonic()
check(raises(nf.power_price, "CH") == "bad data" and time.monotonic() - t0 < 1, "power: timestamps 57 years apart = bad data at once (was a 500,000-hour list: minutes on a Pico, MemoryError)")
net.override["energy-charts"] = json.dumps({"unix_seconds": [1795159500.5], "price": [10.0]}).encode()
check(raises(nf.power_price, "CH") in (None, "bad data"), "power: float timestamps do not crash")
net.override["energy-charts"] = json.dumps({"unix_seconds": [1795159500], "price": [True]}).encode()
check(raises(nf.power_price, "CH") in (None, "bad data", "no prices"), "power: odd price values do not crash")
net.override.clear()
time.time = real_time

print("real fetch: body read and socket handling (fake adafruit_requests)")


class FakeResp:
    def __init__(self, status=200, headers=None, chunks=(), slow=0.0, fail_at=None):
        self.status_code, self.headers, self._chunks = status, headers or {}, chunks
        self.slow, self.fail_at = slow, fail_at
        self.socket = object()
        self.closed = False

    def iter_content(self, n):
        for i, ch in enumerate(self._chunks):
            if self.fail_at == i:
                raise OSError(116)
            mono[0] += self.slow
            yield ch

    def close(self):
        self.closed = True
        self.socket = None


class FakeCM:
    def __init__(self):
        self.closed = []

    def close_socket(self, s):
        self.closed.append(s)


mono = [0.0]
cm = FakeCM()
resp = [None]
fake_ar = types.ModuleType("adafruit_requests")
fake_ar.Session = lambda pool, ctx: types.SimpleNamespace(get=lambda url, timeout: resp[0])
fake_acm = types.ModuleType("adafruit_connection_manager")
fake_acm.get_radio_socketpool = lambda radio: "pool"
fake_acm.get_radio_ssl_context = lambda radio: "ctx"
fake_acm.get_connection_manager = lambda pool: cm
sys.modules.update({"wifi": fake_wifi, "adafruit_requests": fake_ar, "adafruit_connection_manager": fake_acm})
nf._http[0] = None
nf._session[0] = None
real_time_mod = nf.time
nf.gc = types.SimpleNamespace(collect=lambda: None, mem_free=lambda: 200000)
nf.time = types.SimpleNamespace(monotonic=lambda: mono[0], time=time.time)
fake_wifi.radio.connected = True


def real(r):
    resp[0] = r
    cm.closed.clear()
    return raises(nf._real_get, "https://x.invalid/", 6, 6144)


ok_r = FakeResp(chunks=[b"{}"])
check(real(ok_r) is None and ok_r.closed and not cm.closed, "good answer: socket kept for reuse (bench rule: never reopen)")
big = FakeResp(headers={"content-length": "99999"}, chunks=[b"x"])
sock = big.socket
check(real(big) == "too big 99999" and cm.closed == [sock], "too big by header: the half-read socket is closed, not handed back with 99 KB unread")
big2 = FakeResp(chunks=[b"x" * 4000] * 3)
sock = big2.socket
check(real(big2) == "too big" and cm.closed == [sock], "too big while reading: socket closed")
slow = FakeResp(chunks=[b"x" * 10] * 20, slow=2.0)
sock = slow.socket
check(real(slow) == "slow" and cm.closed == [sock], "a server that trickles (2 s per chunk) is cut after %d s in total, not 20 x 6 s" % (3 * 6))
cut = FakeResp(chunks=[b"{", b"}"], fail_at=1)
sock = cut.socket
check((real(cut) or "").startswith("net") and cm.closed == [sock], "connection lost mid-body: FeedError('net ...'), socket closed")
e500 = FakeResp(status=502, chunks=[b"<html>"])
sock = e500.socket
check(real(e500) == "http 502" and cm.closed == [sock], "HTTP 502: FeedError, body not read, socket closed")
bad_len = FakeResp(headers={"content-length": "abc"}, chunks=[b"{}"])
check(real(bad_len) in (None, "bad length"), "content-length that is not a number: no crash (%s)" % real(FakeResp(headers={"content-length": "abc"}, chunks=[b"{}"])))
fake_wifi.radio.connected = False
check(real(FakeResp(chunks=[b"{}"])) == "wifi down", "WiFi down: FeedError at once, no request")
fake_wifi.radio.connected = True
nf.time = real_time_mod
nf.gc = real_gc
nf._http[0] = net
for m in ("wifi", "adafruit_requests", "adafruit_connection_manager"):
    sys.modules.pop(m, None)

print("feed manager")
clock = [1000.0]
fm = nf.Feeds(clock=lambda: clock[0])
calls = []


def good(x):
    calls.append(x)
    return {"v": x}


f = fm.add("a", good, every=30, x=1)
check(fm.get("a") is None and fm.age("a") is None, "nothing before the first poll")
check(fm.poll() == "a" and fm.get("a") == {"v": 1} and fm.error("a") is None, "first poll fetches")
check(fm.poll() is None and len(calls) == 1, "not due again yet")
clock[0] += 31
check(fm.poll() == "a" and len(calls) == 2, "due after `every`")
check(fm.age("a") == 0, "age counts from the last good fetch")
fm.update("a", x=7)
check(fm.poll() == "a" and fm.get("a") == {"v": 7}, "update() fetches again at once")
fm.update("a", x=7)
check(fm.poll() is None, "update() with the same value does nothing")

state = {"fail": True}


def flaky():
    if state["fail"]:
        raise nf.FeedError("net down")
    return {"ok": 1}


fm2 = nf.Feeds(clock=lambda: clock[0])
fm2.add("f", flaky, every=60)
check(fm2.poll() is None and fm2.error("f") == "net down" and fm2.get("f") is None, "failure: no data, error kept")
t0 = clock[0]
check(fm2.poll() is None, "backoff: not retried at once")
clock[0] += 16
state["fail"] = False
check(fm2.poll() == "f" and fm2.get("f") == {"ok": 1}, "retry after 15 s works")
state["fail"] = True
clock[0] += 61
fm2.poll()
check(fm2.get("f") == {"ok": 1} and fm2.error("f") == "net down", "later failure keeps the last good data")


def buggy():
    raise ValueError("boom")


fm3 = nf.Feeds(clock=lambda: clock[0])
fm3.add("b", buggy, every=30)
check(fm3.poll() is None and fm3.error("b").startswith("bug"), "a bug in a provider never raises into the product")
fm4 = nf.Feeds(clock=lambda: clock[0])
fm4.add("one", good, every=30, x=1)
fm4.add("two", good, every=30, x=2)
got = [fm4.poll(), fm4.poll(), fm4.poll()]
check(sorted(x for x in got[:2] if x) == ["one", "two"] and got[2] is None, "two feeds: one fetch per poll, round robin")
check(nf.attach(None).poll() is None, "attach() with nothing added is harmless")

print("\nFAILED: %d" % len(FAILS) if FAILS else "\nALL OK")
for f_ in FAILS:
    print(" -", f_)
sys.exit(1 if FAILS else 0)
