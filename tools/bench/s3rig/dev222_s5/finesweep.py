# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-222 S5 fine sweep with otadata forensics.
# Each cut = RTC watchdog SYSTEM reset MS after starting one dualbank switch, with ROM force-download set
# (s5 build, _cuttest mode 2). The chip wakes in download mode: esptool dumps otadata (2 x 4 KB at 0xe000)
# exactly as the cut left it, then a watchdog reset boots normally; we record which slot booted and confirm
# a pending image so the next cut starts stable. Usage: python finesweep.py FROM TO STEP
import json, struct, subprocess, sys, time, zlib
import zs

PY = sys.executable
ST = {0: "NEW", 1: "PEND", 2: "VALID", 3: "INVALID", 4: "ABORTED", 0xFFFFFFFF: "UNDEF"}


def sector(b):
    if b == b"\xff" * len(b):
        return "erased"
    seq, label, state, crc = struct.unpack("<I20sII", b[:32])
    ok = zlib.crc32(struct.pack("<I", seq), 0xFFFFFFFF) == crc
    rest_ff = b[32:] == b"\xff" * (len(b) - 32)
    return "seq%d:%s:%s%s" % (seq, ST.get(state, hex(state)), "crc_ok" if ok else "CRC_BAD", "" if rest_ff else ":JUNK")


def s5(*a):
    out = subprocess.run([PY, "s5run.py"] + list(a), capture_output=True, text=True, encoding="utf-8").stdout.strip().splitlines()
    return json.loads(out[-1]) if out and out[-1].startswith("{") else {"raw": out}


def entry(seq, state):
    e = struct.pack("<I20sII", seq, b"\xff" * 20, state, zlib.crc32(struct.pack("<I", seq), 0xFFFFFFFF))
    return e + b"\xff" * (4096 - len(e))


def prime():
    """Make both otadata sectors hold entries: keep the newest (seq S), put seq S-1 (VALID) in the other sector,
    so the next cut's dump shows whether the erase of that sector had started. Returns the S-1 marker."""
    E = [PY, "-m", "esptool", "--chip", "esp32s3", "-p", "COM30", "-b", "115200", "--before", "no-reset"]
    subprocess.run([PY, "zs.py", "dl"], capture_output=True, text=True)
    subprocess.run(E + ["--after", "no-reset", "read-flash", "0xe000", "0x2000", "ota_pre.bin"], capture_output=True, text=True)
    d = bytearray(open("ota_pre.bin", "rb").read())
    best = None
    for i in (0, 1):
        seq, _, state, crc = struct.unpack("<I20sII", bytes(d[i * 4096:i * 4096 + 32]))
        if seq != 0xFFFFFFFF and zlib.crc32(struct.pack("<I", seq), 0xFFFFFFFF) == crc and (best is None or seq > best[0]):
            best = (seq, i)
    seq, i = best
    d[(1 - i) * 4096:(2 - i) * 4096] = entry(seq - 1, 2)
    open("ota_prime.bin", "wb").write(d)
    subprocess.run(E + ["--after", "watchdog-reset", "write-flash", "0xe000", "ota_prime.bin"], capture_output=True, text=True)
    time.sleep(6)
    return "seq%d" % (seq - 1)


a, b, step = (int(x) for x in sys.argv[1:4])
counts = {}
for ms in range(a, b + 1, step):
    marker = prime()
    before = s5("info")["running"]
    with zs.opn() as s:
        zs.raw_enter(s)
        s.write(("import dualbank\ndualbank._cuttest(%d,2)\n\x04" % ms).encode())
        time.sleep(1.5)
    u = subprocess.run([PY, "unstick.py", "60"], capture_output=True, text=True)
    if u.returncode != 0:
        print(ms, "UNSTICK FAILED", u.stdout[-300:]); break
    E = [PY, "-m", "esptool", "--chip", "esp32s3", "-p", "COM30", "-b", "115200", "--before", "no-reset"]
    r = subprocess.run(E + ["--after", "no-reset", "read-flash", "0xe000", "0x2000", "ota_cut.bin"], capture_output=True, text=True)
    if r.returncode != 0:
        print(ms, "READ FAILED", r.stdout[-300:]); break
    d = open("ota_cut.bin", "rb").read()
    s0, s1 = sector(d[:4096]), sector(d[4096:])
    subprocess.run(E + ["--after", "watchdog-reset", "write-mem", "0x6000812C", "0"], capture_output=True, text=True)
    time.sleep(6)
    try:
        info = s5("info")
        if "running" not in info:
            info = {"running": "DEAD %r" % info}
    except Exception as ex:
        info = {"running": "DEAD " + str(ex)}
    if info["running"].startswith("DEAD"):
        print(ms, "DEAD", s0, s1)
        break
    same = info["running"].split(":")[0] == before.split(":")[0]
    k = "old" if same else "new"
    if not same and "PENDING" not in info["running"]:
        k = "new_not_pending"
    if "PENDING" in info["running"]:
        s5("confirm")
    if "erased" in (s0, s1):
        where = "inside_window(sector_erased)"
    elif s0.startswith(marker + ":") or s1.startswith(marker + ":"):
        where = "before_erase"
    else:
        where = "after_write"
    tag = k + "/" + where
    counts[tag] = counts.get(tag, 0) + 1
    line = {"ms": ms, "before": before, "after": info["running"], "otadata0": s0, "otadata1": s1, "class": tag, "marker": marker,
            "t": time.strftime("%H:%M:%S")}
    with open("s5_finesweep.jsonl", "a") as f:
        f.write(json.dumps(line) + "\n")
    print(json.dumps(line), flush=True)
print("SUMMARY", json.dumps(counts))
