#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# dev418_client.py - DEV-418 / DEV-427 with a real device on the hotspot: this Pi's WiFi joins the hotspot of a
# set-up brain and changes the brain's WiFi. bench_dev418_loop.py must be /code.py on the brain.
#   PICO_SERIAL=<serial> python3 dev418_client.py HOTSPOT RUNS [--wrong] [--refuse] [--s3]     run it DETACHED
# --s3: an ESP32-S3 brain (PICO_SERIAL = part of its console port name). No bench code on it: change its saved WiFi
# to a name that does not exist first. The script restarts it as if just plugged in (nvm[27] = armed), real 3 minutes,
# and it must NOT restart itself afterwards. Not with a USB power cut: a CH340 adapter that powers up sends noise that
# the S3 reads as Ctrl-C, and every second open of its port stays silent (24 Dec 2026).
# This Pi loses its WiFi for about 1 minute per run (everybody's ssh over it too). A systemd timer brings the
# home WiFi back even if this script dies. Codes come from ~/.bench-setup-code and ~/.bench-wifi, never printed.
# The new WiFi must be a network this Pi reaches on another port (eth0 on the bench router).
import glob
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time

import serial
# Which Pico is mine: the shared rule in tools/pico.py (DEV-442). Two Picos and no PICO_SERIAL: stop.
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), d) for d in (".", "..", "../..")] + [
    os.path.expanduser("~/dev/pico")]
import pico as picoport  # noqa: E402

HOME_CON, IFACE, CON = "KK-MSK", "wlan0", "sam418"
AP_IP = "192.168.4.1"
PINGS = os.environ.get("PINGS", "192.168.8.1").split(",")     # others on the new WiFi, for comparison
ser_id = os.environ["PICO_SERIAL"]
hotspot, runs, flags = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
S3 = "--s3" in flags
code = open(os.path.expanduser("~/.bench-setup-code")).read().strip()
wifi = dict(ln.strip().split("=", 1) for ln in open(os.path.expanduser("~/.bench-wifi")) if "=" in ln and ln[0] != "#")
lines, lock = [], threading.Lock()


def out(*a):
    print("%.1f" % time.time(), *a, flush=True)


def sh(cmd, inp=None, t=60):
    r = subprocess.run(cmd, input=inp, capture_output=True, text=True, timeout=t)
    return r.returncode, (r.stdout + r.stderr).strip()


def reader(stop):
    """The brain's console, over its restarts."""
    while not stop.is_set():
        try:
            s = serial.Serial(None, 115200, timeout=0.5)
            if S3:                              # these lines reset an ESP32
                s.dtr = s.rts = False
            s.port = picoport.ports(any_device=True)[0]
            s.open()
            if S3:
                s.write(b"\x02"); time.sleep(0.5); s.write(b"\x03\x03"); time.sleep(3)
                s.reset_input_buffer(); s.write(b"\r\n"); time.sleep(0.5)
                if b">>>" not in s.read(200):
                    s.close(); time.sleep(1)
                    continue
                # S3_START = other lines to type, for example to run new files from a folder before they are in an image
                for ln in os.environ.get("S3_START", "import microcontroller as mc, noknok as nk\n"
                                         "mc.nvm[27] = 0xD1; nk.hard_reset()").split("\n"):
                    s.write(ln.encode() + b"\r\n"); time.sleep(2)
            while not stop.is_set():
                ln = s.readline().decode("utf-8", "replace").strip()
                if ln:
                    with lock:
                        lines.append((time.time(), ln))
            s.close()
        except (IndexError, OSError, serial.SerialException):
            time.sleep(0.1)


def wait(pat, since, t):
    end = time.time() + t
    while time.time() < end:
        with lock:
            for at, ln in lines:
                if at >= since and re.search(pat, ln):
                    return at, ln
        time.sleep(0.05)
    return None, None


def rpc(ip, op, args=None, t=6):
    c = http.client.HTTPConnection(ip, 80, timeout=t)
    c.request("POST", "/rpc", json.dumps({"v": 1, "id": "b1", "op": op, "args": args or {}}),
              {"Content-Type": "application/json"})
    r = json.loads(c.getresponse().read())
    c.close()
    return r


def retry(fn, t):
    end = time.time() + t
    while True:
        try:
            return fn()
        except Exception as e:
            if time.time() > end:
                raise
            time.sleep(0.3)


def pico(src):
    for _ in range(6):
        rc, o = sh(["python3", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pico.py"), "exec", src])
        if "ARMED" in o:
            return True
        time.sleep(4)
    out("ARM FAILED", o[-200:])
    return False


def on_hotspot():
    key = "[connection]\nid=%s\ntype=wifi\ninterface-name=%s\nautoconnect=false\n[wifi]\nssid=%s\n[wifi-security]\n" \
          "key-mgmt=wpa-psk\npsk=%s\n[ipv4]\nmethod=auto\nnever-default=true\n[ipv6]\nmethod=disabled\n" % (
              CON, IFACE, hotspot, code)
    path = "/etc/NetworkManager/system-connections/%s.nmconnection" % CON
    sh(["sudo", "-n", "install", "-m", "600", "/dev/stdin", path], key)
    sh(["sudo", "-n", "nmcli", "con", "load", path])
    for _ in range(4):
        sh(["sudo", "-n", "nmcli", "dev", "wifi", "rescan", "ssid", hotspot])
        time.sleep(1)
        rc, o = sh(["sudo", "-n", "nmcli", "con", "up", CON])
        if rc == 0:
            return True
    out("hotspot join failed:", o[-160:])
    return False


def home():
    sh(["sudo", "-n", "nmcli", "con", "up", HOME_CON])


def one(i):
    ok = {}
    t0 = time.time()
    if not S3 and not pico("import microcontroller as mc\nmc.nvm[28:36]=bytes((5,0,0,1,0,0,0,0)); mc.nvm[27]=0xD1\nprint('ARMED')"):
        return False
    stop = threading.Event()
    if not S3:
        sh(["timeout", "6", "python3", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pico.py"), "exec",
            "import noknok as nk; nk.hard_reset()"])
    th = threading.Thread(target=reader, args=(stop,), daemon=True)
    th.start()
    try:
        opened, _ = wait(r"\[rewifi\] open", t0, 400 if S3 else 90)
        out("run", i, "hotspot open:", bool(opened))
        if not opened or not on_hotspot():
            return False
        h = retry(lambda: rpc(AP_IP, "hello"), 15)
        res = h.get("result", h)
        su = res.get("setup", {})
        out("hello bytes", len(json.dumps(h)), "state", res.get("state"), "wifi_change", su.get("wifi_change"),
            "protected", su.get("protected"))
        ok["hello"] = res.get("state") == "provisioned" and bool(su.get("wifi_change"))
        if "--refuse" in flags:
            for op in ("status", "settings.get", "provision", "pair", "reboot", "factory_reset", "roles.assign", "report"):
                r = retry(lambda: rpc(AP_IP, op), 8)
                good = r.get("ok") is False and r.get("reason") == "wifi_change_only"
                ok["refuse " + op] = good
            c = http.client.HTTPConnection(AP_IP, 80, timeout=6)
            c.request("POST", "/connect", "ssid=x&password=y", {"Content-Type": "application/x-www-form-urlencoded"})
            st = c.getresponse().status
            ok["old form refused"] = st >= 400
            out("POST /connect ->", st)
        sc = retry(lambda: rpc(AP_IP, "wifi.scan"), 8)
        nets = [n["ssid"] for n in sc.get("result", sc).get("networks", [])]
        new = next((n for n in nets if n.lower().startswith("agent24") and "open" not in n.lower()), wifi["SSID"])
        out("networks", len(nets), "bench WiFi in list:", new in nets)
        if "--wrong" in flags:
            r = rpc(AP_IP, "wifi.change", {"ssid": new, "password": "wrong-password-1", "join_id": "w%d" % i})
            r = r.get("result", r)
            rpc(AP_IP, "hello", {"ack": r.get("join_id")})
            t1, lj = time.time(), None
            while time.time() < t1 + 70 and not lj:
                try:
                    x = rpc(AP_IP, "hello", t=4)
                    lj = x.get("result", x)["setup"].get("last_join")
                except Exception:
                    pass
                time.sleep(1)
            out("wrong password -> last_join", lj, "after %.0f s" % (time.time() - t1))
            ok["wrong password"] = bool(lj) and lj.get("ok") is False and lj.get("reason") == "auth"
        r = retry(lambda: rpc(AP_IP, "wifi.change", {"ssid": new, "password": wifi["PASSWORD"], "join_id": "c%d" % i}), 10)
        r = r.get("result", r)
        ok["accepted"] = r.get("accepted") is True
        try:
            rpc(AP_IP, "hello", {"ack": r.get("join_id")})
        except Exception as e:
            out("ack:", e)
        t2 = time.time()
        shut, _ = wait(r"\[rewifi\] hotspot closed", t2, 60)
        out("accepted", ok["accepted"], "hotspot closed after", shut and round(shut - t2, 1))
    finally:
        home()
    if not shut:
        stop.set()
        return False
    _, ln = wait(r"(joined|carrier restarted on|Connected).*192\.168\.\d+\.\d+", shut - 3, 40)
    ip = re.search(r"192\.168\.\d+\.\d+", ln or "")
    ok["no restart" if S3 else "restart"] = (wait(r"restarting once|\[boot\] board", shut - 3, 5)[0] is not None) != S3
    if ip:
        def net():
            x = rpc(ip[0], "hello", t=3)
            x = x.get("result", x)
            if x["time"]["source"] != "ntp":
                raise RuntimeError("no internet time yet")
            return x
        try:
            x = retry(net, 45)
            dt = time.time() - shut
            ok["online < 30 s"] = dt < 30
            ok["state"] = x["state"] == "provisioned"
            out("on the new WiFi, /rpc + internet time %.1f s after the hotspot closed, product %s" % (
                dt, x.get("product", {}).get("id")))
        except Exception as e:
            out("not reachable:", repr(e))
            ok["online < 30 s"] = False
            for _ in range(12):                 # is it the brain or the way to it?
                out("  ping", {a: "1 received" in sh(["ping", "-c1", "-W2", a])[1] for a in (ip[0], *PINGS)},
                    "arp", sh(["ip", "neigh", "show", ip[0]])[1][-40:])
                time.sleep(5)
    else:
        out("no address seen on the console")
        ok["online < 30 s"] = False
    time.sleep(3)
    with lock:
        n = sum(1 for at, ln in lines if at > shut + 1 and "restarting once" in ln)
    ok["no other restart"] = n == 0
    stop.set()
    th.join(3)
    out("run", i, "PASS" if all(ok.values()) else "FAIL", ok)
    return all(ok.values())


sh(["sudo", "-n", "systemd-run", "--unit=sam418-home", "--on-active=%d" % ((600 if S3 else 300) * runs), "nmcli", "con", "up", HOME_CON])
good = 0
try:
    for i in range(1, runs + 1):
        try:
            good += bool(one(i))
        except Exception as e:
            out("run", i, "ERROR", repr(e))
        time.sleep(3)
finally:
    home()
    sh(["sudo", "-n", "nmcli", "con", "delete", CON])
    sh(["sudo", "-n", "systemctl", "stop", "sam418-home.timer"])
    with open("client_console.txt", "a") as f:
        f.writelines("%.1f %s\n" % x for x in lines)
    out("DONE %d/%d" % (good, runs))
