# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""bench_dev489_s3client.py - DEV-489: an ESP32-S3 plays the phone at the OPEN setup hotspot of a Pico 2 W. Runs on the S3's console:

  PICO_PORT=<console of the S3> python3 tools/pico.py run tools/bench/bench_dev489_s3client.py 540      set AP first

20 x hello, then twice: a wrong password for NET, the hotspot's channel, 2 x 20 hello. About 7 minutes, run it detached. It shows the
fault more clearly than a phone. Bench 31 Dec 2026: 0.133 12 of 80 slow after a wrong password (up to 20.2 s) and channel 1 -> 11;
0.134 0 of 80, channel unchanged. No file on the S3 is changed; restart it afterwards.
"""
import wifi, socketpool, time, json
AP = "noknok-setup-1092"       # the brain under test
NET = "Agent24Ghz"               # a protected network that brain sees
def fresh():
    try: wifi.radio.stop_station()
    except Exception: pass
    time.sleep(2); wifi.radio.start_station()
def scans(tag, k=10):
    seen=0; ch=[]; rs=[]
    fresh()
    for i in range(k):
        r=[(n.channel,n.rssi) for n in wifi.radio.start_scanning_networks() if n.ssid==AP]
        wifi.radio.stop_scanning_networks()
        if r: seen+=1; ch.append(r[0][0]); rs.append(r[0][1])
    print(" ", tag, "hotspot seen in", seen, "of", k, "scans, channels", sorted(set(ch)), "rssi", (min(rs),max(rs)) if rs else None)
def join(tries=3):
    fresh(); t=time.monotonic()
    for i in range(tries):
        try: wifi.radio.connect(AP, timeout=12); break
        except Exception as ex: print("  join refused:", ex)
    else: return False
    while str(wifi.radio.ipv4_address) in ("None","0.0.0.0") and time.monotonic()-t<20: time.sleep(0.2)
    print("  joined after %.1f s" % (time.monotonic()-t)); return True
def http(path, body, ctype):
    p = socketpool.SocketPool(wifi.radio); s = p.socket(p.AF_INET, p.SOCK_STREAM); s.settimeout(20)
    s.connect(("192.168.4.1", 80))
    s.send(("POST %s HTTP/1.1\r\nHost: 192.168.4.1\r\nContent-Type: %s\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s" % (path, ctype, len(body), body)).encode())
    out=b""; buf=bytearray(1024)
    try:
        while True:
            n=s.recv_into(buf)
            if not n: break
            out+=bytes(buf[:n])
    except OSError: pass
    s.close(); return out.decode().split("\r\n\r\n",1)[-1]
def q(v): return "".join(c if c.isalpha() or c.isdigit() else "".join("%%%02X" % b for b in c.encode()) for c in v)
def connect(p):
    r=http("/connect", "ssid=%s&password=%s&manifest_url=%s" % (q(NET), q(p), q("https://raw.githubusercontent.com/buildwithnoknok/poc/main/manifests/button-light.json")), "application/x-www-form-urlencoded")
    print("  connect reply", len(r), "bytes")
def burst(tag):
    bad=0; ds=[]; fail=0
    for i in range(20):
        t=time.monotonic()
        try: r=http("/rpc", json.dumps({"id":1,"op":"hello"}), "application/json")
        except OSError as ex: r=""; fail+=1
        d=time.monotonic()-t; ds.append(d)
        if len(r)<500 or d>3: bad+=1
        time.sleep(1)
    ds.sort()
    print(" ", tag, "slow or empty:", bad, "of 20, median %.1f s, slowest %.1f s" % (ds[10], ds[-1]), "connect errors", fail, "up", int(time.monotonic()-T0))
T0=time.monotonic()
def fail_once(n):
    print("wrong password no.", n)
    for i in range(3):
        try: join(); connect("wrong-password-1"); break
        except OSError as ex: print("  send failed:", ex); time.sleep(5)
    time.sleep(45); scans("after it")
    if join(): burst("after wrong password %d" % n)

if join(): burst("before")
for n in (1,2):
    print("wrong password no.", n)
    connect("wrong-password-1"); time.sleep(40); scans("after it", 6)
    if join(): burst("after wrong password %d" % n)
    time.sleep(15); burst("later")
print("DONE")
