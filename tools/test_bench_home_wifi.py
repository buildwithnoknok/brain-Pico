# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_bench_home_wifi.py - checks tools/bench/bench_home_wifi.py on a PC: its brain code runs with the real noknok_rpc and
# noknok_feeds in simulated time, and its verdict finds a false "link DEAD", a restart, old data and a product without data.
#
#   python tools/test_bench_home_wifi.py      -> "PASS (0 failures)", exit 1 otherwise
import contextlib, importlib.util, io, os, sys, tempfile, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "bench"), os.path.join(HERE, "..", "software")]
sys.dont_write_bytecode = True
sys.modules.setdefault("serial", types.SimpleNamespace())
import bench_home_wifi as home

T = 1_800_000_000.0
now = [0.0]
clock = types.SimpleNamespace(monotonic=lambda: now[0], sleep=lambda s: None, time=lambda: T + now[0],
                              monotonic_ns=lambda: int(now[0] * 1e9), struct_time=tuple, localtime=lambda *a: (2026,) * 9)

def lines(hours=2.0, fetch=lambda t: True, dead=(), restart=None):
    """The console of a brain that runs the script's own code, with its time."""
    out = []
    radio = types.SimpleNamespace(connected=True, ipv4_address="192.0.2.5", ipv4_gateway="192.0.2.1", ping=lambda *a, **k: 0.004, ap_info=types.SimpleNamespace(rssi=-78),
                                  stop_station=lambda: None, start_station=lambda: None)
    old = {k: sys.modules.get(k) for k in ("time", "wifi", "gc", "noknok_rpc", "noknok_feeds", "noknok_main")}
    now[0] = 0.0
    try:
        sys.modules.update({"time": clock, "wifi": types.SimpleNamespace(radio=radio, PowerManagement=types.SimpleNamespace(NONE=0)),
                            "gc": types.SimpleNamespace(mem_free=lambda: 150000, collect=lambda: None, mem_alloc=lambda: 1)})
        mods = {}
        for n in ("noknok_rpc", "noknok_feeds"):
            spec = importlib.util.spec_from_file_location(n, os.path.join(HERE, "..", "software", n + ".py"))
            mods[n] = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mods[n])
        rpc, nf = mods["noknok_rpc"], mods["noknok_feeds"]
        rpc._restart_http = lambda: None
        say = lambda *a: out.extend((T + now[0], l) for l in " ".join(str(x) for x in a).split("\n") if l)
        rpc._logfn = say
        sys.modules["noknok_rpc"] = rpc
        sys.modules.pop("noknok_feeds", None)
        m = types.SimpleNamespace(service_tasks=[], nk=types.SimpleNamespace(store=dict), _last_ota_check=lambda: 0, _orders_due=lambda: None)
        def main():
            rpc.set_wifi_credentials("home", "secret-home-pw", 80)
            sys.modules["noknok_feeds"] = nf               # the product loads the library after the start
            feeds = nf.attach()
            def get(**k):
                if not fetch(now[0]): raise nf.FeedError("timeout")
                return 1
            feeds.add("deps", get, every=30)
            while now[0] < hours * 3600 + 30:
                now[0] += 0.5
                for f in m.service_tasks: f()
                rpc.service(force=True)
                feeds.poll()
        m.main = main
        sys.modules["noknok_main"] = m
        exec(home.START, {"print": say})
    finally:
        for k, v in old.items():
            sys.modules.pop(k, None) if v is None else sys.modules.__setitem__(k, v)
    out += [(T + t, "[wifi] link DEAD - no router reply") for t in dead]
    out.sort(key=lambda x: x[0])
    if restart:
        out = [(t, l if t < T + restart else home.re.sub(r"up=\d+", "up=%d" % (t - T - restart), l)) for t, l in out]
    return out

def verdict(hours=2.0, lost=(), **k):
    b = types.SimpleNamespace(name="pico", lines=lines(hours, **k), pump=lambda: None)
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
        run = home.bench.Run(None, [b], d)
        host = types.SimpleNamespace(lost=[T + t for t in lost], asked=1000)
        home.judge(run, b, host, {"pico": 0}, hours)
        assert "secret-home-pw" not in str(b.lines)
        return run.verdict(), run.rows

fails = 0
def check(name, ok, note=""):
    global fails
    fails += not ok
    print(("PASS " if ok else "FAIL ") + name + ("  " + note if note else ""))

res, rows = verdict()
check("a quiet night passes, data age and memory per hour are there", res == "RESULT PASS" and any("hour 2" in t for _, t in rows), res)
if "-v" in sys.argv: print("\n".join("     %s  %s" % x for x in rows))
res, rows = verdict(dead=(4000,))
check("found: a false 'link DEAD'", res.startswith("RESULT FAIL 1: no false"), res[:110])
check("the signal is there, for the night and before a dead link", any("signal: -78 to -78 dBm" in t and "100 %" in t for _, t in rows) and
      any("before the 'link DEAD'" in t and "-78 to -78" in t for _, t in rows))
res, rows = verdict(dead=(4000,), lost=(3930, 3935))
check("no failure: the router was away for this host, too", res == "RESULT PASS" and any("lost the router, too" in t for _, t in rows), res)
res, rows = verdict(restart=3000)
check("found: a restart in the middle", "without a restart" in res, res[:110])
res, rows = verdict(fetch=lambda t: t < 6000)
check("found: old data at the end", "fresh at the end" in res and any("timeout" in t for _, t in rows), res[:110])
res, rows = verdict(fetch=lambda t: False)
check("found: no data at all", res.startswith("RESULT FAIL"), res[:110])
b = types.SimpleNamespace(name="pico", lines=[(T, "[wifi] rejoin attempt 1 (kick): ConnectionError: Unknown failure 205 \u2014 next in 5 s"),
    (T + 5, "SIGNAL -81"), (T + 9, "[wifi] rejoin attempt 2 (kick): ConnectionError: Unknown failure 205 \u2014 next in 10 s"), (T + 20, "[wifi] joined (attempt 3)")])
with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
    run = home.bench.Run(None, [b], d)
    home.refused(run, b)
    text = open(os.path.join(d, "refused.txt"), encoding="utf-8").read()
check("failed joins are listed with error and signal", "failed joins: 2 (ConnectionError: Unknown failure 205: 2)" in run.rows[-1][1] and "-81 dBm, 4 s before" in text, run.rows[-1][1])

print("PASS (0 failures)" if not fails else "FAIL (%d failures)" % fails)
sys.exit(1 if fails else 0)
