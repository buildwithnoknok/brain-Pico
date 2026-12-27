#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev444_flash_board.py - DEV-444 host test (no board): tools/image/bench_flash_image.sh flashes and reads
# ONE named Pico. It runs the real script with the real pico.py / usbdrive.py board rules against made-up lists
# of consoles and drives; only the REPL, sudo, sleep and the serial port are fakes. Each fake writes down which
# board it touched. Needs bash (Linux, or Git for Windows).
# Run: python -I tools/test_dev444_flash_board.py
import json, os, shutil, subprocess, sys, tempfile

TOOLS = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(TOOLS, "image", "bench_flash_image.sh")
BYID = "/dev/serial/by-id/"
A = {"serial": "AAAA1111", "port": BYID + "usb-Raspberry_Pi_Pico_2_W_AAAA1111-if00", "usb": "/sys/devices/usb1/1-1", "disk": "sda"}
B = {"serial": "BBBB2222", "port": BYID + "usb-Raspberry_Pi_Pico_2_W_BBBB2222-if00", "usb": "/sys/devices/usb1/1-2", "disk": "sdb"}
UART = {"serial": "CCCC", "port": BYID + "usb-1a86_USB_Serial-if00-port0", "usb": "/sys/devices/usb1/1-3", "disk": "sdc"}
FAILS = []

# The made-up USB world, loaded into the real modules. A board is in mode "run" (console), "uf2" (RP2350
# drive) or "gone".
WORLD = r'''
import fnmatch, json, os, time
F = os.environ["FAKE_WORLD"]
def load():
    with open(F) as f: return json.load(f)
def save(w):
    with open(F, "w") as f: json.dump(w, f)
def note(what, who):
    w = load(); w["log"].append([what, who]); save(w)
def by_port(p): return next((b for b in load()["boards"] if b["port"] == p and b["mode"] == "run"), None)
def ports(pat): return [b["port"] for b in load()["boards"] if b["mode"] == "run" and fnmatch.fnmatchcase(b["port"], pat)]
_real_exists = os.path.exists
def exists(p): return by_port(p) is not None if str(p).startswith("/dev/") else _real_exists(p)
def blockdevs():
    return [("/dev/%s%d" % (b["disk"], i + 1), "RP2350", b["usb"] + "/host/block")
            for b in load()["boards"] if b["mode"] == "uf2" for i in range(b.get("drives", 1))]
'''
FAKE_USBDRIVE = r'''
import importlib.util, os, sys
sys.path.insert(0, os.environ["FAKE_DIR"]); import world
sp = importlib.util.spec_from_file_location("real_usbdrive", os.environ["REAL_TOOLS"] + "/usbdrive.py")
u = importlib.util.module_from_spec(sp); sp.loader.exec_module(u)
u.glob.glob = world.ports; u.os.path.exists = world.exists; u.blockdevs = world.blockdevs
u.os.path.realpath = lambda p: p
def usbpath(port):
    b = world.by_port(port)
    if not b: u.die(1, "no sysfs device for %s" % port)
    return b["usb"]
u.usb_device_path = usbpath
sys.exit(u.main(sys.argv))
'''
FAKE_PICO = r'''
import importlib.util, os, sys
sys.path.insert(0, os.environ["FAKE_DIR"]); import world, serial
sp = importlib.util.spec_from_file_location("real_pico", os.environ["REAL_TOOLS"] + "/pico.py")
p = importlib.util.module_from_spec(sp); sp.loader.exec_module(p)
p.glob.glob = world.ports; p.os.path.exists = world.exists
brain_port = p.brain_port
if __name__ == "__main__":
    if sys.argv[1] == "serial": sys.exit(p.main(sys.argv))
    b = world.by_port(p.find_port())
    what = " ".join(os.path.basename(a) for a in sys.argv[1:])
    world.note(what, b["serial"])
    if what == "run probe.py": print("NVM_SHA %s\nNVM_UIDS 1\nFILE /code.py" % b["serial"])
    if what == "run bootsel.py":
        w = world.load()
        for x in w["boards"]:
            if x["serial"] == b["serial"]: x["mode"] = w["after_reset"]
        world.save(w)
'''
# Fake serial port: the console says which board it belongs to. Fake time: a sleep costs nothing.
FAKE_SERIAL = r'''
import time, world
_t, _skip = time.time, [0.0]
time.time = lambda: _t() + _skip[0]
def _sleep(s): _skip[0] += s
time.sleep = _sleep
class Serial:
    def __init__(self, port, *a, **k): self.b = world.by_port(port); world.note("console", self.b["serial"])
    def readline(self): time.sleep(0.5); return b"[boot] " + self.b["serial"].encode()
'''
FAKE_SUDO = r'''
import os, sys
sys.path.insert(0, os.environ["FAKE_DIR"]); import world
a = [x for x in sys.argv[1:] if x != "-S"]; w = world.load()
if a[0] == "mount":
    w["mounted"] = os.path.basename(a[1]); world.save(w)
if a[0] == "cp":
    b = next(x for x in w["boards"] if w["mounted"].startswith(x["disk"]))
    w["log"].append(["copy", b["serial"]]); b["mode"] = w["after_copy"]; world.save(w)
'''


def find_bash():
    if os.name != "nt":
        return shutil.which("bash")
    # not `bash` from the PATH: on Windows that can be WSL
    git = shutil.which("git")
    for up in (1, 2, 3):
        d = git
        for _ in range(up + 1):
            d = os.path.dirname(d or "")
        if os.path.exists(os.path.join(d, "bin", "bash.exe")):
            return os.path.join(d, "bin", "bash.exe")
    return None


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  <- %s" % (detail,)))
    if not ok:
        FAILS.append(name)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def flash(boards, after_reset="uf2", after_copy="run", **env):
    """Runs the real script in a fake tools folder. Returns (exit code, output, what was touched)."""
    with tempfile.TemporaryDirectory() as tmp:
        d = tmp.replace("\\", "/")
        world = {"boards": [dict({"mode": "run"}, **b) for b in boards], "log": [], "mounted": "",
                 "after_reset": after_reset, "after_copy": after_copy}
        write(d + "/world.json", json.dumps(world))
        for name, text in (("world", WORLD), ("serial", FAKE_SERIAL), ("sudo", FAKE_SUDO)):
            write("%s/fake/%s.py" % (d, name), text)
        write(d + "/tools/pico.py", FAKE_PICO)
        write(d + "/tools/usbdrive.py", FAKE_USBDRIVE)
        os.makedirs(d + "/tools/image")
        shutil.copy(SCRIPT, d + "/tools/image/bench_flash_image.sh")
        write(d + "/image.uf2", "uf2")
        py = sys.executable.replace("\\", "/")
        write(d + "/bin/python3", '#!/bin/bash\nexec "%s" "$@"\n' % py)
        write(d + "/bin/sudo", '#!/bin/bash\nexec "%s" "%s/fake/sudo.py" "$@"\n' % (py, d))
        for n in ("sleep", "sync"):
            write(d + "/bin/" + n, "#!/bin/bash\nexit 0\n")
        for n in ("python3", "sudo", "sleep", "sync"):
            os.chmod(d + "/bin/" + n, 0o755)
        e = {k: v for k, v in os.environ.items() if k not in ("PICO_SERIAL", "PICO_PORT", "PICO_PY")}
        e.update(FAKE_WORLD=d + "/world.json", FAKE_DIR=d + "/fake", REAL_TOOLS=TOOLS.replace("\\", "/"),
                 PYTHONPATH=d + "/fake", BENCH_SUDO_PW="x", MSYS2_ARG_CONV_EXCL="/dev;/sys;/mnt",
                 MSYS2_ENV_CONV_EXCL="PICO_PORT;PICO_SERIAL", **env)
        # the fakes first on the PATH, set inside bash so that it works on Windows as well
        run = ('b="$1"; command -v cygpath >/dev/null && b=$(cygpath -u "$1"); PATH="$b/bin:$PATH"; '
               'exec bash "$b/tools/image/bench_flash_image.sh" "$1/image.uf2" 1 "$b/out"')
        r = subprocess.run([BASH, "-c", run, "x", d], env=e, capture_output=True, text=True, timeout=300)
        with open(d + "/world.json") as f:
            log = json.load(f)["log"]
        return r.returncode, r.stdout + r.stderr, log


def only(log, serial):
    return bool(log) and all(who == serial for _, who in log)


def done(log):
    return [w for w, _ in log]


BASH = find_bash()
if not BASH:
    print("RESULT SKIPPED (no bash on this host)")
    sys.exit(0)

FULL = ["run probe.py", "run bootsel.py", "copy", "console", "run probe.py", "reset"]

rc, out, log = flash([A])
check("one Pico, no name: flashed and read, PASS", "VERDICT PASS" in out and only(log, "AAAA1111") and done(log) == FULL, (out, log))

rc, out, log = flash([A, B])
check("two Picos, no name: stop", rc == 2 and "VERDICT FAIL" in out, (rc, out))
check("... nothing was touched", log == [], log)
check("... the message names both and PICO_SERIAL", all(x in out for x in ("AAAA1111", "BBBB2222", "PICO_SERIAL")), out)

for me, other in ((A, B), (B, A)):
    s = me["serial"]
    rc, out, log = flash([A, B], PICO_SERIAL=s)
    check("two Picos, PICO_SERIAL=%s: only that one, all steps" % s, "VERDICT PASS" in out and only(log, s) and done(log) == FULL, (out, log))
    rc, out, log = flash([me, dict(other, mode="uf2")], PICO_SERIAL=s)
    check("... the other one shows a RP2350 drive too: still only %s" % s, "VERDICT PASS" in out and only(log, s) and "copy" in done(log), (out, log))

rc, out, log = flash([A, B], PICO_PORT=B["port"])
check("PICO_PORT by-id names the board as well", "VERDICT PASS" in out and only(log, "BBBB2222"), (out, log))

rc, out, log = flash([A, dict(B, mode="uf2")], after_reset="gone")
check("own drive never appears, another board's does: stop, nothing copied", rc == 1 and "copy" not in done(log) and only(log, "AAAA1111"), (rc, out, log))
rc, out, log = flash([dict(A, drives=2)])
check("two RP2350 drives on the own board: stop, nothing copied", rc == 1 and "several" in out and "copy" not in done(log), (rc, out, log))
rc, out, log = flash([A, B], after_copy="gone", PICO_SERIAL="AAAA1111")
check("own board stays away after the copy: FAIL, the other one is not read", "VERDICT FAIL" in out and only(log, "AAAA1111") and "console" not in done(log), (out, log))

rc, out, log = flash([])
check("no Pico: stop", rc == 2 and log == [], (rc, out))
rc, out, log = flash([A], PICO_SERIAL="BBBB2222")
check("the named Pico is not there: stop, the other one is not used", rc == 2 and log == [], (rc, out, log))
rc, out, log = flash([A, UART], PICO_PORT=UART["port"])
check("a USB-UART adapter is not a Pico: stop", rc == 2 and log == [], (rc, out, log))
rc, out, log = flash([A], PICO_PORT="/dev/ttyACM0")
check("a ttyACM number is refused", rc == 2 and log == [], (rc, out, log))

print("RESULT %s" % ("FAIL (%d)" % len(FAILS) if FAILS else "PASS"))
sys.exit(1 if FAILS else 0)
