# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-222 S5 cut sweep: RTC-watchdog hardware reset at swept times inside dualbank switch
# (esp_ota_set_boot_partition: image verify (read only) + otadata sector erase + write).
# Precondition: both slots hold valid, different images, running image confirmed.
# After each cut: record which slot booted; if it booted the new image (PENDING_VERIFY), confirm it so the
# next cut starts from a stable state again. A cut that leaves the board unbootable stops the sweep.
import json, random, subprocess, sys

PY = [sys.executable, "s5run.py"]


def run(*a):
    out = subprocess.run(PY + list(a), capture_output=True, text=True, encoding="utf-8").stdout.strip().splitlines()
    return json.loads(out[-1]) if out and out[-1].startswith("{") else {"raw": out}


mode = int(sys.argv[1])
if mode == 0:
    times = [1, 20, 50, 80, 100] + list(range(120, 262, 6)) + [300, 400]
else:
    random.seed(222)
    times = [random.randint(300, 3000) for _ in range(12)]
res = {"old": 0, "new_pending": 0, "other": 0, "dead": 0}
for ms in times:
    r = run("cut", str(ms), str(mode))
    if not r.get("booted"):
        res["dead"] += 1
        print("DEAD at", ms, r)
        break
    before = r["before_running"].split(":")[0]
    now = r["running"].split(":")[0]
    st = r["running"].split(":")[2]
    if now == before:
        k = "old"
    elif st == "PENDING_VERIFY":
        k = "new_pending"
    else:
        k = "other"
    if st == "PENDING_VERIFY":  # also possible on the same slot in toggle mode (it was re-marked NEW)
        run("confirm")
    res[k] += 1
    print(ms, k, r["running"], r.get("bootlog", [""])[:1], flush=True)
print("SUMMARY mode", mode, json.dumps(res))
