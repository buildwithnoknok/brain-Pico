# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# net_check.py --port PATH [--wait S] [--ping S] - runs on the HOST (DEV-349).
# After restore_brain.sh's final hard reset: does the brain stay reachable on the network once its product runs?
#
# On 7 Dec 2026 a restored brain ran Smart Lamp Maxi "deaf": it joined the WiFi, answered pings for a few seconds,
# and stopped answering (no ARP, no ping, no /rpc, no REPL) about 1 s after the product started - the DEV-335
# symptom. The restore printed RESTORE OK anyway, because nothing looked at the network after the product start.
#
# What it does (sends NOTHING to the brain's console, it only listens):
#   1. reads the console through resets/reloads until "[wifi] Connected - IP: x" and then
#      "[boot] product.py present - running ..." appear (at most --wait seconds),
#   2. pings the IP from the moment it is known until --ping seconds after the product started,
#   3. asks POST /rpc {"op": "hello"} once at the end.
# Verdict (last line, exit code):
#   NETCHECK OK       0  the brain answered pings after the product started, and hello answered
#   NETCHECK FAILED   1  it answered BEFORE the product started and not (enough) after it: deaf
#   NETCHECK SKIPPED  0  no product started (setup hotspot, offline, parked), or this host cannot reach the
#                        brain's network at all (no reply even before the product): nothing to judge here
import argparse, re, subprocess, sys, threading, time, json
try:
    import serial
except ImportError:
    print("NETCHECK SKIPPED (pyserial missing on this host)"); sys.exit(0)
try:
    from urllib.request import Request, urlopen
except ImportError:
    Request = urlopen = None

IP_RE    = re.compile(r"\[wifi\] Connected .*IP: *([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)")
START_RE = re.compile(r"\[boot\] product\.py present .* running")
END_RE   = re.compile(r"\[crash\] product parked|safe idle|setup hotspot up|noknok-setup-")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True, help="the brain's serial port (/dev/serial/by-id/...)")
    ap.add_argument("--wait", type=float, default=150, help="seconds to wait for the product start")
    ap.add_argument("--ping", type=float, default=25, help="seconds of pings after the product started")
    a = ap.parse_args()

    replies = []                       # host times of ping replies
    pinger = {"p": None}

    def ping_reader(proc):
        for raw in proc.stdout:
            if b"bytes from" in raw:
                replies.append(time.time())

    def start_ping(ip):
        if pinger["p"] is None:
            try:
                proc = subprocess.Popen(["ping", "-i", "1", "-W", "1", ip],
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError as e:
                print("  (cannot run ping: %r)" % (e,)); return
            pinger["p"] = proc
            threading.Thread(target=ping_reader, args=(proc,), daemon=True).start()

    ip = None; t_start = None; port = None; buf = b""; why_end = None
    deadline = time.time() + a.wait
    while True:
        now = time.time()
        if t_start is not None and now >= t_start + a.ping:
            break
        if t_start is None and now >= deadline:
            break
        try:
            if port is None:
                port = serial.Serial(a.port, 115200, timeout=0.2)
            buf += port.read(512)
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                s = line.decode("utf-8", "replace")
                m = IP_RE.search(s)
                if m:
                    ip = m.group(1); start_ping(ip)
                if t_start is None and START_RE.search(s):
                    t_start = time.time()
                    print("  product started (%s)" % s.strip()[-60:])
                if t_start is None and END_RE.search(s):
                    why_end = s.strip()[-70:]
        except Exception:
            try:
                if port is not None: port.close()
            except Exception:
                pass
            port = None
            time.sleep(0.3)
        if why_end and t_start is None:
            break
    try:
        if port is not None: port.close()
    except Exception:
        pass
    if pinger["p"] is not None:
        pinger["p"].terminate()
        time.sleep(0.3)

    if t_start is None:
        print("NETCHECK SKIPPED (no product started within %d s%s)"
              % (a.wait, (": " + why_end) if why_end else ""))
        return 0
    if ip is None:
        print("NETCHECK SKIPPED (product started but no WiFi IP on the console: offline product)")
        return 0
    pre  = sum(1 for t in replies if t < t_start)
    post = sum(1 for t in replies if t >= t_start + 3)     # the DEV-335 deafness starts ~1 s after the start
    want = max(1, int(a.ping - 3))
    hello = None
    if urlopen is not None:
        try:
            req = Request("http://%s/rpc" % ip, data=json.dumps({"id": 1, "op": "hello"}).encode(),
                          headers={"Content-Type": "application/json"})
            hello = urlopen(req, timeout=8).read(4000).decode("utf-8", "replace")
        except Exception as e:
            hello = None
    ok_hello = bool(hello) and '"code"' in hello
    print("  brain %s: %d ping replies before the product started, %d/%d in the %d s after it; /rpc hello: %s"
          % (ip, pre, post, want, int(a.ping), "answered" if ok_hello else "no answer"))
    if pre == 0 and post == 0 and not ok_hello:
        print("NETCHECK SKIPPED (this host gets no answer from %s at all - not on the brain's network?)" % ip)
        return 0
    if post >= int(want * 0.8) and ok_hello:
        print("NETCHECK OK")
        return 0
    print("NETCHECK FAILED (the brain stops answering on the network after its product started - DEV-335/DEV-349)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
