#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# DEV-415 / T-BRAIN-190: two quick resets or power cuts on a Pico 2 W, no hands. Runs on the bench Pi.
#   PICO_SERIAL=<USB serial> python3 bench_dev415_pico.py resets N
#   PICO_SERIAL=<USB serial> python3 bench_dev415_pico.py cuts|cold N --plug IP --plug-id shellyplugmg3-...
#   resets  two chip resets over a Debug Probe (openocd)       cuts  Shelly plug off, on, off, on
#   cold    10 s off, then on; prints what the brain's own start says about its modules
#   --gap S  time between the two; default: spread over 0.2 to 1.4 s       --off S  time without power (2 s; a carrier board's
#            supply can carry the Pico over a shorter cut: 0.5 s never restarted one, 1 s not always)
# Good = no safe mode and a fresh start. NO RESTART = the cut did not reach the Pico, the try does not count. Writes nothing to the brain. The check stops the product: power-cycle the brain afterwards.
# The plug must be the brain's only real supply, and its id is checked before every try.
import argparse, json, os, re, subprocess, sys, time, urllib.request
TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def gap(i, n, fixed):
    """Seconds between the two resets of try i (1..n)."""
    return fixed if fixed is not None else 0.2 + 1.2 * (i - 1) / max(n - 1, 1)


def judge(answer, since):
    """answer = 'ST <safe mode reason> <reset reason> up <seconds>', since = seconds since the try began -> "", "NO RESTART" or "BAD"."""
    m = re.match(r"ST (\S+) \S+ up (\d+)$", answer)
    if not m or not m.group(1).endswith("NONE"): return "BAD"
    return "" if int(m.group(2)) <= since + 1 else "NO RESTART"


class Plug:
    def __init__(self, ip, pid): self.url, self.pid = "http://%s/rpc/" % ip, pid
    def rpc(self, m): return json.load(urllib.request.urlopen(self.url + m, timeout=8))
    def switch(self, on): self.rpc("Switch.Set?id=0&on=" + ("true" if on else "false"))
    def check(self):
        if self.rpc("Shelly.GetDeviceInfo")["id"] != self.pid: sys.exit("STOP: wrong plug, nothing switched")


def main():
    a = argparse.ArgumentParser(); a.add_argument("mode", choices=("resets", "cuts", "cold")); a.add_argument("n", type=int)
    a.add_argument("--plug"); a.add_argument("--plug-id"); a.add_argument("--gap", type=float); a.add_argument("--off", type=float, default=2.0)
    a = a.parse_args(); ser = os.environ.get("PICO_SERIAL")
    if not ser: sys.exit("STOP: set PICO_SERIAL to the brain's USB serial")
    if a.mode != "resets" and not (a.plug and a.plug_id): sys.exit("STOP: --plug and --plug-id are needed")
    import serial
    port = "/dev/serial/by-id/usb-Raspberry_Pi_Pico_2_W_%s-if00" % ser
    env = dict(os.environ, PICO_PORT=port)

    def probe(c):
        r = subprocess.run(["openocd", "-f", "interface/cmsis-dap.cfg", "-c", "adapter speed 2000", "-f", "target/rp2350.cfg", "-c", c],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=40)
        if r.returncode: sys.exit("STOP: openocd failed: " + r.stdout.decode("utf-8", "replace")[-300:])

    def up(t):
        e = time.time() + t
        while time.time() < e:
            if os.path.exists(port): return True
            time.sleep(0.1)
        return False

    def ask():
        c = "import supervisor, microcontroller, time; print('ST', supervisor.runtime.safe_mode_reason, microcontroller.cpu.reset_reason, 'up %.0f' % time.monotonic())"
        p = subprocess.run([sys.executable, os.path.join(TOOLS, "pico.py"), "exec", c], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        m = re.search(r"ST \S+ \S+ up \d+", p.stdout.decode("utf-8", "replace"))
        return m.group(0) if m else "no answer " + repr(p.stdout[-80:])

    def listen(s):
        e, b = time.time() + s, b""
        try:
            with serial.Serial(port, 115200, timeout=0.3) as p:
                while time.time() < e: b += p.read(4096)
        except (OSError, serial.SerialException) as x: b += b" [port: %s]" % str(x).encode()
        return b.decode("utf-8", "replace")

    plug, bad, void = None if a.mode == "resets" else Plug(a.plug, a.plug_id), 0, 0
    if plug: plug.check()
    try:
        for i in range(1, a.n + 1):
            on = gap(i, a.n, a.gap)
            if plug: plug.check()
            t = time.time()
            if a.mode == "resets": probe("init; reset run; sleep %d; reset run; shutdown" % int(on * 1000))
            elif a.mode == "cold": plug.switch(False); time.sleep(10); plug.switch(True)
            else:
                plug.switch(False); time.sleep(a.off); plug.switch(True); time.sleep(on)
                plug.switch(False); time.sleep(a.off); plug.switch(True)
            d = time.time() - t; time.sleep(1.5)
            if not up(40): print(i, "NOT ON USB"); bad += 1; time.sleep(5); continue
            text = listen(12) if a.mode == "cold" else time.sleep(6)
            s = ask(); v = judge(s, time.time() - t); bad += v == "BAD"; void += v == "NO RESTART"
            print(time.strftime("%H:%M:%S"), i, "%.1f s, gap %.2f" % (d, on), s, v and "<== " + v, flush=True)
            if text: print("   | " + "\n   | ".join(l for l in text.splitlines() if re.search(r"module|new|missing|expected|answered", l, re.I)), flush=True)
    finally:
        if plug: plug.check(); plug.switch(True)
    print("RESULT", a.mode, "%d of %d good, %d bad, %d did not count" % (a.n - bad - void, a.n, bad, void)); return bad + void != 0


if __name__ == "__main__": sys.exit(main())
