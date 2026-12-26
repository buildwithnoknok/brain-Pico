#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_hostfs.py - DEV-441: the helper that keeps host tests away from the PC's own /data and /wifi.json.
# Uses only a file name that does not exist, so a broken guard cannot show or change anything real.
# Run: python -I tools/test_hostfs.py
import os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hostfs

NONE = "/data/hostfs-selftest-does-not-exist"
FAILS = []


def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        FAILS.append(name)


root = hostfs.sandbox()
with open("/data/wifi.json", "w") as f:
    f.write("made up")
with open(root + "/data/wifi.json") as f:
    check("a brain path is written into the test's own folder", f.read() == "made up")
os.rename("/data/wifi.json", "/wifi.json")
check("... rename, stat and listdir follow", os.stat("/wifi.json")[6] == 7 and "wifi.json" in os.listdir("/")
      and os.listdir("/data") == [])
os.remove("/wifi.json")
check("... and remove", not os.listdir(root + "/data") and os.listdir(root) == ["data"])
check("nothing real was used", not hostfs.hits)

# a test that reaches the PC's own path fails, even when it catches the error and exits 0
CHILD = ("import os, sys; sys.path.insert(0, %r); import hostfs; hostfs.guard()\n"
         "try:\n    %s\nexcept Exception:\n    pass\nprint('PASS')\n")
for what in ("open(%r)" % NONE, "os.stat(%r)" % NONE, "open(%r, 'w')" % (NONE + "/x"), "os.remove(%r)" % NONE):
    r = subprocess.run([sys.executable, "-I", "-c", CHILD % (HERE, what)], capture_output=True, text=True)
    check("guarded: %s fails the test" % what.split("(")[0], r.returncode == 1 and "FAIL hostfs" in r.stdout)
r = subprocess.run([sys.executable, "-I", "-c", CHILD % (HERE, "open(os.__file__).close()")],
                   capture_output=True, text=True)
check("guarded: other files stay usable", r.returncode == 0 and "FAIL" not in r.stdout)

print("RESULT %s" % ("FAIL (%d)" % len(FAILS) if FAILS else "PASS"))
sys.exit(1 if FAILS else 0)
