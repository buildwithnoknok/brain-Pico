#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# DEV-415 / T-BRAIN-190: power cuts on an ESP32-S3 brain by a Shelly plug, no hands. The console comes over a UART adapter.
#   python3 -u bench_dev415_s3_plug.py N --port <UART adapter> --plug IP --plug-id shellyplugmg3-... [--off S] [--off-max S] [--gap S | --single]
#   default   off, on, off, on; the gap between is spread over 0.2 to 1.4 s (--gap = fixed)
#   --single  one cut per try; with --off-max the time without power is spread from --off to --off-max
# Good = the chip started, no safe mode, the product runs after the last start. Only reads the console, writes nothing to the brain.
# One cut often gives two starts: the falling voltage starts the chip once, the returning power again (see "starts at").
import argparse, json, re, sys, time, urllib.request


def judge(b):
    """Console bytes of one try -> (good, number of starts, reset reasons)."""
    n = b.count(b"ESP-ROM:")
    run = re.search(rb"product\.py|Enumeration done", b.split(b"ESP-ROM:")[-1])
    return bool(n and run and not re.search(rb"safe mode", b, re.I)), n, [x.decode() for x in re.findall(rb"rst:0x\w+ \((\w+)\)", b)]


class Plug:
    def __init__(self, ip, pid): self.url, self.pid = "http://%s/rpc/" % ip, pid
    def rpc(self, m):
        for k in range(6):
            try: return json.load(urllib.request.urlopen(self.url + m, timeout=5))
            except OSError as x: err = x; time.sleep(1)
        sys.exit("STOP: plug does not answer: %r" % (err,))
    def switch(self, on): self.rpc("Switch.Set?id=0&on=" + ("true" if on else "false"))
    def check(self):
        if self.rpc("Shelly.GetDeviceInfo")["id"] != self.pid: sys.exit("STOP: wrong plug, nothing switched")


def main():
    a = argparse.ArgumentParser(); a.add_argument("n", type=int)
    for o in ("--port", "--plug", "--plug-id"): a.add_argument(o, required=True)
    a.add_argument("--off", type=float, default=1.0); a.add_argument("--off-max", type=float)
    a.add_argument("--gap", type=float); a.add_argument("--single", action="store_true"); a = a.parse_args()
    import serial
    plug = Plug(a.plug, a.plug_id); plug.check()
    p = serial.Serial(); p.port = a.port; p.baudrate = 115200; p.timeout = 0.05
    p.dtr = p.rts = False; p.open(); ok_n = twice = 0          # DTR/RTS would reset the board
    try:
        for i in range(1, a.n + 1):
            plug.check(); part = (i - 1) / max(a.n - 1, 1)
            on = a.gap if a.gap is not None else 0.2 + 1.2 * part
            off = a.off + (a.off_max - a.off) * part if a.off_max is not None else a.off
            p.reset_input_buffer(); t = time.time(); buf, at = bytearray(), []

            def read(s):
                e = time.time() + s
                while time.time() < e:
                    buf.extend(p.read(4096))
                    while len(at) < buf.count(b"ESP-ROM:"): at.append(round(time.time() - t, 2))
            plug.switch(False); read(off); plug.switch(True)
            if not a.single: read(on); plug.switch(False); read(off); plug.switch(True)
            read(14); ok, n, rst = judge(bytes(buf)); ok_n += ok; twice += n >= 2
            print(time.strftime("%H:%M:%S"), i, "off %.2f" % off, "single" if a.single else "on %.2f" % on, "starts at", at, rst,
                  "normal start" if ok else "<== BAD " + repr(bytes(buf[-200:])), flush=True)
    finally: plug.check(); plug.switch(True)
    print("RESULT %d of %d good, %d with two starts" % (ok_n, a.n, twice)); return ok_n != a.n


if __name__ == "__main__": sys.exit(main())
