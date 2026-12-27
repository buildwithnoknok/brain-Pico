#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_home_wifi.py - DEV-387 (QA T-BRAIN-197 step 10): a brain on its usual WiFi for hours, with a product that fetches
# data. Does the link watch leave a WiFi that works? Free memory, age of the data and pauses are recorded all the time.
#
#   python3 bench_home_wifi.py --brain pico=PORT --ip BRAIN-IP --router ROUTER-IP --hours 9 --out DIR   (detached, no power cuts)
#       [--image APP.bin [--lost 4096]]   install this brain software first and compare the free memory at the product's start
#       [--back OLDAPP.bin]               write the old software again at the end (without it the new one stays)
#       [--product MANIFEST-URL]          switch to this product first, and back to the old one at the end
#
# The brain's normal program and its saved WiFi, started from the console, so that it can report every 10 s ("B197", "FEED").
# Only its update check is off: that would restart it. Nobody asks it anything meanwhile, because an answered request counts as
# a working link. The WiFi signal is written down, too, so that a lost link can be judged. This host pings the router itself: a "link DEAD" while the router was away for the host, too, is no failure.
# Result: DIR/verdict.txt (last line RESULT), DIR/run.log, DIR/<name>.console.log. Stop with SIGTERM: it still tidies up.
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..")]
import bench_dev387_router as bench     # noqa: E402

FEED = '''
import sys
_seen = []
def _feed():
    F = sys.modules.get("noknok_feeds")
    if F is not None and "poll" not in _b:                      # the product has loaded the library: note its feeds
        _b["poll"] = _p = F.Feeds.poll
        def poll(self):
            if self not in _seen: _seen.append(self)
            return _p(self)
        F.Feeds.poll = poll
    if time.monotonic() >= _b.get("feed", 0):
        _b["feed"] = time.monotonic() + 10
        for s in _seen:
            for n in s.feeds: print("\\nFEED %s age=%s error=%s" % (n, s.age(n), s.error(n)))
        try:
            import wifi
            print("\\nSIGNAL %d" % wifi.radio.ap_info.rssi)
        except Exception: pass                                  # not linked, or this board cannot read it
'''
START = '''
import gc, time
import noknok_main as m, noknok_rpc as rpc
''' + (bench.REPORT % ()).replace("m.service_tasks.append(_rep)\n", FEED + "m.service_tasks.append(_rep)\nm.service_tasks.append(_feed)\n")
AGE = re.compile(r"FEED (\S+) age=(\S+) error=(.*)")
SIGNAL = re.compile(r"SIGNAL (-\d+)")
REFUSED = re.compile(r"(?:rejoin attempt \d+[^:]*|\[wifi\] Failed): (.*?)(?: \S+ next in .*)?$")
WEAK = -75                  # below this the brain itself warns (alert E40)
STALE_S = 150               # the products show older data in grey
PRODUCT = '''
import noknok_main as m, json
c = m.load_wifi_credentials() or {}
print("PRODUCT", json.dumps({"script_url": c.get("script_url"), "product_id": c.get("product_id"), "manifest_url": c.get("manifest_url"),
      "module_firmware": c.get("module_firmware"), "approve": m.nk.store().get("unsigned_ok")}))
'''


def ping(ip):
    return subprocess.call(["ping", "-c", "1", "-W", "2", ip], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0


class Host(threading.Thread):
    """This host's own view of the router: the times when it did not answer."""
    def __init__(self, ip):
        super().__init__(daemon=True)
        self.ip, self.asked, self.lost, self.end = ip, 0, [], False

    def run(self):
        while not self.end:
            self.asked += 1
            if not ping(self.ip):
                self.lost.append(time.time())
            time.sleep(5)


def hello(ip):
    try:
        q = urllib.request.Request("http://%s/rpc" % ip, b'{"id":1,"op":"hello"}', {"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(q, timeout=8))
    except Exception:
        return {}


def order(manifest_url):
    d = json.load(urllib.request.urlopen(manifest_url, timeout=20))
    return {"script_url": next(f["url"] for f in d["files"] if f["dest"] == "product.py"), "product_id": d["id"],
            "manifest_url": manifest_url, "module_firmware": d.get("module_firmware")}


def product(run, b):
    b.repl()
    return json.loads(b.ex(PRODUCT).split("PRODUCT", 1)[1])


def switch(run, b, ip, want):
    """The brain installs the product itself at the next start, as after a switch in the app."""
    if product(run, b)["product_id"] != want["product_id"]:
        if "True" not in b.ex("import noknok as nk; print(nk.store().set('switch', %r))" % (want,)):
            raise bench.Setup("the product switch was not saved")
    b.reset()
    if not run.wait(600, lambda: (hello(ip).get("product") or {}).get("id") == want["product_id"]):
        raise bench.Setup("the product %s is not there after 10 min" % want["product_id"])
    run.log("product: %s" % want["product_id"])


def judge(run, b, host, since, hours):
    k = run.reps(b, since)
    if len(k) < 20:
        return run.check(False, "the brain hardly reported (%d lines)" % len(k))
    lines = b.lines[since[b.name]:]
    dead = [t for t, l in lines if "link DEAD" in l]
    alone = [t for t in dead if not any(-300 < x - t < 60 for x in host.lost)]
    at = lambda ts: ", ".join(time.strftime("%H:%M:%S", time.localtime(t)) for t in ts)
    run.check(not alone, "no false 'link DEAD' in %.1f h (%d%s)" % ((k[-1]["up"] - k[0]["up"]) / 3600, len(alone), ": " + at(alone) if alone else ""))
    if len(dead) > len(alone):
        run.note("'link DEAD' while this host lost the router, too: %s" % at([t for t in dead if t not in alone]))
    run.check(k[-1]["up"] - k[0]["up"] >= hours * 3600 * 0.95 and all(y["up"] >= x["up"] for x, y in zip(k, k[1:])) and
              not any("Traceback" in l for _, l in lines), "ran through without a restart or an error")
    run.check(k[-1]["link"] == 1 and k[-1]["ok"] > k[0]["ok"], "online at the end, %d pings answered, %d lost, %d drops" % (
        k[-1]["ok"] - k[0]["ok"], k[-1]["miss"] - k[0]["miss"], k[-1]["drops"] - k[0]["drops"]))
    run.note("this host: router did not answer %d of %d pings" % (len(host.lost), host.asked))
    feed = [(t, m.group(2), m.group(3)) for t, l in lines for m in [AGE.search(l)] if m]
    if feed:
        old = [f for f in feed if f[1] != "None" and float(f[1]) > STALE_S]
        run.check(feed[-1][1] != "None" and float(feed[-1][1]) <= STALE_S, "the data is fresh at the end (%s s old, limit %d)" % (feed[-1][1], STALE_S))
        run.note("data older than %d s in %d of %d reports; errors seen: %s" % (
            STALE_S, len(old), len(feed), ", ".join(sorted({f[2] for f in feed if f[2] != "None"})) or "none"))
    else:
        run.check(False, "the product fetched no data")
    air = [(t, int(m.group(1))) for t, l in lines for m in [SIGNAL.search(l)] if m]
    if air:
        v = sorted(x for _, x in air)
        run.note("signal: %d to %d dBm, middle %d, weaker than %d in %d %% of the reports" % (
            v[0], v[-1], v[len(v) // 2], WEAK, 100 * sum(x < WEAK for x in v) // len(v)))
        for t in dead:
            x = [y for u, y in air if t - 180 <= u <= t]
            run.note("signal in the 3 min before the 'link DEAD' at %s: %s" % (at([t]), "%d to %d dBm" % (min(x), max(x)) if x else "not readable"))
    else:
        run.note("signal: this board cannot read it")
    for h in range(int((k[-1]["up"] - k[0]["up"]) / 3600) + 1):
        x = [r for r in k if h * 3600 <= r["up"] - k[0]["up"] < (h + 1) * 3600]
        if x:
            run.note("hour %d: free memory %d to %d, longest pause of the product %.2f s" % (
                h + 1, min(r["free"] for r in x), max(r["free"] for r in x), max(r["gap"] for r in x)))


def refused(run, b):
    """Every join that failed, with its error and the last signal known before it -> DIR/refused.txt, a summary in the verdict."""
    rows, last, kinds = [], None, {}
    for t, l in b.lines:
        m = SIGNAL.search(l)
        if m:
            last = (t, m.group(1))
        m = REFUSED.search(l)
        if m:
            kinds[m.group(1)] = kinds.get(m.group(1), 0) + 1
            rows.append("%s  %s  | signal: %s" % (time.strftime("%d %b %H:%M:%S", time.localtime(t)), l.strip(),
                        "%s dBm, %d s before" % (last[1], t - last[0]) if last else "not known yet"))
    with open(os.path.join(run.out, "refused.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")
    run.note("failed joins: %d%s" % (len(rows), " (%s), first %s, last %s, all in refused.txt" % (
        ", ".join("%s: %d" % x for x in sorted(kinds.items())), rows[0][:15], rows[-1][:15]) if rows else ""))


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--brain", type=lambda t: tuple(t.split("=", 1)), required=True)
    for n in ("--ip", "--router", "--out"):
        a.add_argument(n, required=True)
    for n in ("--image", "--back", "--product"):
        a.add_argument(n)
    a.add_argument("--hours", type=float, default=2)
    a.add_argument("--lost", type=int, default=1024)
    a = a.parse_args()
    for f in (a.brain[1], a.image, a.back):
        if f and not os.path.exists(f):
            sys.exit("RESULT SETUP not there: " + f)
    os.makedirs(a.out, exist_ok=True)
    b = bench.Board(a.brain[0], a.brain[1], a.out)
    run = bench.Run(None, [b], a.out)
    signal.signal(signal.SIGTERM, lambda *x: setattr(run, "stop", True))
    host, was, trouble = Host(a.router), None, None
    try:
        if a.image:
            run.log("software: %s" % bench.install(run, b, a.image, limit=a.lost))
        if a.product:
            want, was = order(a.product), product(run, b)
            switch(run, b, a.ip, want)
        b.reset()                               # a fresh start, then at once the same program from the console
        run.wait(15)
        b.start(START)
        since = {b.name: 0}
        if not run.wait(3600, lambda: (run.reps(b) or [{"link": 0}])[-1]["link"] == 1):
            raise bench.Setup("not on its WiFi after an hour")
        run.log("on its WiFi, %.1f h from now" % a.hours)
        host.start()
        since = run.mark()
        try:
            run.wait(a.hours * 3600)
        finally:
            host.end = True
            judge(run, b, host, since, a.hours)
    except bench.Setup as e:
        trouble = str(e)
    except Exception as e:
        trouble = "script error %r" % (e,)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)       # a second stop must not cut off the way back
    run.stop = False
    try:
        b.reset()
        if was:
            switch(run, b, a.ip, was)
        if a.back:
            run.note("back on %s (confirmed)" % bench.install(run, b, a.back, compare=False))
            b.reset()
    except Exception as e:
        run.note("NOT all put back: %s" % e)
    refused(run, b)
    res = run.verdict(trouble)
    b.close()
    sys.exit(0 if res == "RESULT PASS" else 1)


if __name__ == "__main__":
    main()
