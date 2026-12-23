#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# setup_code.py - DEV-398: the bench setup code on a BENCH brain. Runs on the bench Pi.
#   python3 tools/bench/setup_code.py make      make the code file once (never overwrites one)
#   python3 tools/bench/setup_code.py install   write it into the brain's settings.toml, then reset the brain
#   python3 tools/bench/setup_code.py remove    NOKNOK_SETUP_CODE = "" (also removes the brain's stored copy)
#   python3 tools/bench/setup_code.py join SSID join that brain's hotspot with this Pi's WiFi (nmcli)
#
# All bench brains share ONE code, in ~/.bench-setup-code (mode 600; BENCH_SETUP_CODE_FILE = another
# file). It is in no repo and this tool never prints it. Copy the file to the other Pis with scp.
# 10 characters without look-alikes, about 50 bits (ADR-018 decision C).
import os
import re
import secrets
import subprocess
import sys
import tempfile

ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
FILE = os.path.expanduser(os.environ.get("BENCH_SETUP_CODE_FILE", "~/.bench-setup-code"))
PICO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pico.py")

ON_BRAIN = '''import noknok as nk
KEY = "NOKNOK_SETUP_CODE"
old = open("/settings.toml").read()
keep = [ln for ln in old.rstrip("\\n").split("\\n") if not ln.strip().startswith(KEY)]
new = "\\n".join(keep + ['%%s = "%%s"' %% (KEY, "%s")]) + "\\n"
if new != old:
    nk.write_atomic("/settings.toml", new)
print("RESULT", "PASS" if open("/settings.toml").read() == new else "FAIL")
'''


def read_code():
    try:
        code = open(FILE).read().strip()
    except OSError:
        sys.exit("no code file %s - run `make` once, or copy it from another bench Pi" % FILE)
    if not re.match(r"^[0-9A-Za-z]{8,63}$", code):
        sys.exit("%s does not hold 8 to 63 letters or digits" % FILE)
    return code


def make():
    try:
        fd = os.open(FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        sys.exit("%s exists - kept" % FILE)
    with os.fdopen(fd, "w") as f:
        f.write("".join(secrets.choice(ALPHABET) for _ in range(10)) + "\n")
    print("made", FILE)


def write(code):
    # the code goes to the brain in a private temp file, never on a command line or on the screen
    with tempfile.TemporaryDirectory() as d:
        script = os.path.join(d, "set.py")
        with os.fdopen(os.open(script, os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
            f.write(ON_BRAIN % code)
        r = subprocess.run([sys.executable, PICO, "run", script], capture_output=True, text=True)
    out = r.stdout + r.stderr
    if code:
        out = out.replace(code, "***")
    print(out.strip())
    if "RESULT PASS" not in out:
        sys.exit(1)
    print("reset the brain now")


def join(ssid):
    r = subprocess.run(["nmcli", "--ask", "device", "wifi", "connect", ssid],
                       input=read_code() + "\n", capture_output=True, text=True)
    print("joined" if r.returncode == 0 else "NOT joined (nmcli exit code %d)" % r.returncode, ssid)
    sys.exit(r.returncode)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["make"]:
        make()
    elif a == ["install"]:
        write(read_code())
    elif a == ["remove"]:
        write("")
    elif len(a) == 2 and a[0] == "join":
        join(a[1])
    else:
        sys.exit(__doc__ or "usage: setup_code.py make | install | remove | join SSID")
