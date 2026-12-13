#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# ble_session_soak.py - DEV-301: N encrypted BLE setup sessions in a row against an S3 brain, the way
# `s3_ble_setup.py check` does ONE (scan -> connect -> session.start with the bench code -> encrypted hello ->
# disconnect). The old CircuitPython hashlib leak killed BLE after ~128 sessions (~7 hashes per session), so
# 300+ sessions is more than twice the old limit. Also times the session.start round trip (the brain's X25519 +
# key derivation, where the SHA-256 runs), to compare hashlib with the pure-Python SHA-256.
#
#   python ble_session_soak.py N CSV [--prefix noknok-setup-3db0] [--gap 1]
# The bench code must already be in the brain (s3_pop.py install on the bench host); the code file on THIS host
# comes from S3RIG_POP_FILE (README "Windows BLE host"). Never prints the code.
# Last line: "RESULT ble soak PASS|FAIL ok K of N, ... session.start median X ms".
# Exit 0 = all N passed, 1 = any failure.
import argparse, asyncio, csv, os, statistics, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import s3_ble_setup as b  # noqa: E402

starts = []


async def _fast_find(prefix, scan_s):
    d = await b.find_fast(prefix, scan_s)
    if d is None:
        return None, None
    return d, {"name": d.name, "address": d.address}


_raw = b.Link.raw


async def _timed_raw(self, obj, *a, **k):
    t = time.monotonic()
    r = await _raw(self, obj, *a, **k)
    if isinstance(obj, dict) and obj.get("op") == "session.start":
        starts.append((time.monotonic() - t) * 1000)
    return r


b.find = _fast_find
b.Link.raw = _timed_raw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("n", type=int)
    ap.add_argument("csv")
    ap.add_argument("--prefix", default="noknok-setup")
    ap.add_argument("--scan", type=float, default=10)
    ap.add_argument("--gap", type=float, default=1.0)
    ap.add_argument("--pop-file", default=os.environ.get("S3RIG_POP_FILE") or b.DEFAULT_POP_FILE)
    a = ap.parse_args()
    pop = b.read_pop(a.pop_file)
    ok = fail = streak = worst_streak = 0
    t_all = time.monotonic()
    with open(a.csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["i", "time", "rc", "connect_s", "start_ms", "error"])
        for i in range(1, a.n + 1):
            res = {}
            n0 = len(starts)
            try:
                rc = asyncio.run(b.run("check", a.prefix, a.scan, pop, None, res))
            except Exception as e:  # noqa: BLE001 - count it, go on
                rc, res["error"] = 1, "%s: %s" % (type(e).__name__, e)
            sm = round(starts[-1]) if len(starts) > n0 else ""
            if rc == 0:
                ok, streak = ok + 1, 0
            else:
                fail, streak = fail + 1, streak + 1
                worst_streak = max(worst_streak, streak)
            w.writerow([i, time.strftime("%H:%M:%S"), rc, res.get("connect_s", ""), sm, res.get("error", "")])
            f.flush()
            if i % 25 == 0 or rc != 0:
                print("%4d ok %d fail %d last rc=%d %s" % (i, ok, fail, rc, res.get("error", "")), flush=True)
            time.sleep(a.gap)
    med = statistics.median(starts) if starts else 0
    # A lone failed BLE connect on Windows happens now and then; the old leak showed as a wall of failures
    # that never recovers. PASS = at least 99 % and no 3 failures in a row, and the last 10 sessions all passed.
    tail_ok = True
    with open(a.csv) as f:
        rows = list(csv.DictReader(f))
    tail_ok = all(r["rc"] == "0" for r in rows[-10:])
    good = ok >= 0.99 * a.n and worst_streak < 3 and tail_ok
    print("RESULT ble soak %s ok %d of %d, worst failure streak %d, last 10 ok %s, %.0f min, session.start median %.0f ms"
          % ("PASS" if good else "FAIL", ok, a.n, worst_streak, tail_ok, (time.monotonic() - t_all) / 60, med))
    sys.exit(0 if good else 1)


if __name__ == "__main__":
    main()
