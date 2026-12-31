#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""bench_dev489_phone.py - DEV-489: does the setup hotspot answer as before after a wrong WiFi password?

  PHONE=<adb serial> AP=noknok-setup-1092 NET=<a WiFi in range that has a password> python3 bench_dev489_phone.py TAG [ROUNDS]

Runs on the bench host, with an Android 10+ phone on adb and a brain in setup mode WITHOUT a setup code. Start it
detached: a round takes about 3 minutes. The wrong password is a fixed text; no real one is needed. First, so that the phone stays
on a WiFi without internet:  adb shell settings put global captive_portal_mode 0   (afterwards: settings delete global ...).
Each line: slow (over 3 s) or missing answers of 20 `hello`, and the phone's view of the hotspot. An answer of 3.0 to
3.5 s is one lost first packet and also happens on a fresh hotspot; 5 s and more is the fault. 2412 MHz = channel 1.
"""
import os
import re
import subprocess
import sys
import time

AP, NET, PHONE = os.environ["AP"], os.environ["NET"], os.environ["PHONE"]


def nodes():
    """[(label, bounds)] of what is on the phone's screen."""
    adb("uiautomator dump /sdcard/ui.xml")
    out = []
    for n in re.findall(r"<node [^>]*>", adb("cat /sdcard/ui.xml")):
        t = re.search(r' text="([^"]+)"', n) or re.search(r' content-desc="([^"]+)"', n)
        b = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', n)
        if t and b:
            out.append((t[1], tuple(map(int, b.groups()))))
    return out




def adb(c, t=60):
    return subprocess.run(["adb", "-s", PHONE, "shell", c], capture_output=True, text=True, timeout=t).stdout


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def ip():
    m = re.search(r"inet ([\d.]+)", adb("ip -4 addr show wlan0")); return m[1] if m else ""


def link():
    s = adb("dumpsys wifi | grep -m1 'mWifiInfo'")
    g = lambda p: (re.search(p, s) or [0, "?"])[1]
    return "rssi %s, %s MHz" % (g(r"RSSI: (-?\d+)"), g(r"Frequency: (\d+)"))


def tap(b):
    adb("input tap %d %d" % ((b[0] + b[2]) // 2, (b[1] + b[3]) // 2))


def join(limit=90):
    t = time.time(); last = 0
    while time.time() - t < limit:
        if ip().startswith("192.168.4."):
            say("  joined after %.0f s, %s" % (time.time() - t, link())); return True
        if time.time() - last > 14:
            adb("input keyevent WAKEUP; wm dismiss-keyguard; am start -a android.settings.WIFI_SETTINGS"); time.sleep(1.5)
            for lab, b in nodes():
                if lab.startswith(AP): tap(b); last = time.time(); break
        for lab, b in nodes():
            if lab.upper() in ("YES", "CONNECT", "STAY CONNECTED"): tap(b)
        time.sleep(1)
    say("  NOT joined"); return False


def curl(path, extra):
    t = time.time()
    r = adb("curl -s -m 20 --interface wlan0 -o /dev/null -w '%%{http_code} %%{time_connect} %%{time_total} %%{size_download}' %s http://192.168.4.1%s" % (extra, path), 40)
    return (r.split() + ["0"] * 4)[:4]


def burst(tag):
    d, bad = [], 0
    for i in range(20):
        r = curl("/rpc", "-H 'Content-Type: application/json' -d '{\"id\":1,\"op\":\"hello\"}'")
        s = float(r[2]); d.append(s); bad += r[0] != "200" or s > 3 or int(r[3]) < 500
        time.sleep(1)
    say("  %-22s slow or empty %2d of 20, median %.2f, slowest %.1f s, over 5 s: %d | %s" % (
        tag, bad, sorted(d)[10], max(d), sum(x > 5 for x in d), link()))


def wrong():
    r = curl("/connect", "-d 'ssid=%s&password=wrong-password-1&manifest_url=https%%3A%%2F%%2Fraw.githubusercontent.com%%2Fbuildwithnoknok%%2Fpoc%%2Fmain%%2Fmanifests%%2Fbutton-light.json'" % NET)
    say("  wrong password sent:", r[0]); time.sleep(50)

say("==", sys.argv[1])
if join(): burst("fresh hotspot")
for i in range(int(sys.argv[2]) if len(sys.argv) > 2 else 1):
    wrong()
    if join(): burst("after failed join %d" % (i + 1)); time.sleep(20); burst("later")
say("DONE")
