#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev443_s3_drive.py - DEV-443: an ESP32-S3 brain makes a drive with a destroyed file table new by itself.
# Runs on the bench host, brain on a UART adapter, nobody needed (install mode is asked for by software):
#   PICO_PORT=/dev/serial/by-id/<adapter> python3 bench_dev443_s3_drive.py <brain ip> [rounds, default 3 | own]
#
# Each round: read the first 4 KB of the drive, fill its file table with zeros, write it back, watch the console until
# the product runs, then compare. PASS = seen twice, made new once, drive clean, product back with the same files, every
# other entry of the Store unchanged (WiFi, pairing, app settings), no parking.
# DESTROYS the files on the drive. settings.toml is a default one afterwards ("damage" takes it before the repair can).
# "own" = the other half, one round each, with a line of the maker's own in settings.toml:
#   content  one byte of a product file changed, the table in order  -> downloaded again, drive NOT made new, line kept
#   entry    only the product file's entry in the table destroyed    -> drive made new once, line written back
#   The line is taken out again at the end.
# Refuses a brain whose install record has no checksums: there the brain cannot tell that its product is damaged and
# parks after three crashes (found with this script, 26 Dec 2026).
# The read-back of the drive's first blocks holds no WiFi data; it is deleted anyway.
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import serial                                                                            # noqa: E402
import pico                                                                              # noqa: E402

PORT = os.environ["PICO_PORT"]
DRIVE = 0x3B0000                    # start of the drive in the 4 MB layout of the S3-Zero image
ESPTOOL = os.environ.get("ESPTOOL", os.path.expanduser("~/.local/bin/esptool"))
WAIT_S = 600

LOOK = """import json, binascii, noknok as nk, noknok_install as ni
s = nk.store()
keys = %r
def flat(v):                                    # a dict can come back in another order
    return sorted([k, flat(x)] for k, x in v.items()) if isinstance(v, dict) else v
print("LOOK " + json.dumps({"rec": s.get("pslot"), "damaged": ni.drive_damaged(),
    "keep": {k: "%%08x" %% binascii.crc32(json.dumps(flat(s.get(k))).encode()) for k in keys if s.get(k) is not None}}))
"""
KNOWN = ("wifi", "pair", "setup_code", "settings", "device_settings", "roles", "active", "pins", "clock_offset",
         "auto_update", "unsigned_ok", "thirdparty", "own_set")


def raw(code, timeout=60):
    p = pico.Pico(PORT)
    try:
        p.enter_raw()
        out, err = p.exec_raw(code, echo=False, timeout=timeout)
        return out.decode("utf-8", "replace") + err.decode("utf-8", "replace")[-400:]
    finally:
        p.ser.close()


def send(code):
    """For code that restarts the brain: no answer comes back."""
    try:
        raw(code, 3)
    except Exception:
        pass


def look():
    text = raw(LOOK % (KNOWN,))
    m = re.search(r"LOOK (\{.*\})", text)
    if not m:
        sys.exit("RESULT SETUP: cannot read the brain: " + text[-300:])
    return json.loads(m.group(1))


def esptool(after, *args):
    r = subprocess.run([ESPTOOL, "--chip", "esp32s3", "-p", PORT, "-b", "115200", "--before", "no-reset",
                        "--after", after] + list(args), capture_output=True, text=True, timeout=180)
    if r.returncode:
        sys.exit("RESULT SETUP: esptool %s: %s" % (args[0], r.stdout[-400:]))
    return r.stdout


def entries(img, first, count):
    """{name: (first cluster, size)} of one folder (long names ignored)."""
    out = {}
    raw_dir = img[first:first + count]
    for k in range(0, len(raw_dir), 32):
        e = raw_dir[k:k + 32]
        if e[0] == 0:
            break
        if e[0] != 0xE5 and e[11] != 0x0F:
            out[bytes(e[:11]).decode("latin-1").replace(" ", "")] = struct.unpack_from("<HI", e, 26)
    return out


def break_entry(img, slot):
    """Zero the table entry of the largest file in /data/p<slot>. FAT12, or FAT16 on a larger drive."""
    size, spc, reserved, fats, root_n, total = struct.unpack_from("<HBHBHH", img, 11)
    total = total or struct.unpack_from("<I", img, 32)[0]
    fat_n = struct.unpack_from("<H", img, 22)[0]
    root = (reserved + fats * fat_n) * size
    data = root + root_n * 32
    at = lambda c: data + (c - 2) * spc * size                                           # noqa: E731
    small = (total - data // size) // spc < 4085
    folder = entries(img, at(entries(img, root, root_n * 32)["DATA"][0]), spc * size)["P%d" % slot][0]
    name, (cluster, length) = max(((n, v) for n, v in entries(img, at(folder), spc * size).items() if n[0] != "."),
                                  key=lambda x: x[1][1])
    if length <= spc * size:
        sys.exit("RESULT SETUP: %s has only one block, its entry does not matter" % name)
    for f in range(fats):
        base = (reserved + f * fat_n) * size
        if small:
            o = base + cluster * 3 // 2
            v = struct.unpack_from("<H", img, o)[0]
            struct.pack_into("<H", img, o, v & 0x000F if cluster & 1 else v & 0xF000)
        else:
            struct.pack_into("<H", img, base + cluster * 2, 0)
    print("   table entry %d of %s destroyed" % (cluster, name))


def watch(name, done, wait=WAIT_S):
    s = serial.Serial(None, 115200, timeout=0.3)
    s.port, s.dtr, s.rts = PORT, False, False           # opening must not reset the brain
    s.open()
    start, buf, up = time.time(), b"", None
    while time.time() - start < wait and not (up and time.time() - up > 10):
        buf += s.read(4096)
        if up is None and done(buf):
            up = time.time()
    s.close()
    text = buf.decode("utf-8", "replace")
    open("dev443_s3_%s.log" % name, "w").write(text)
    for line in text.splitlines():
        if re.search(r"\[FS\]|\[fs\] the drive|made new|own settings|now runs|CRASH", line):
            print("   " + line.strip()[:170])
    return text, up is not None


MINE = 'NOKNOK_MY_TEST = "keep me"'
HAS = "print('MINE', %r in open('/settings.toml').read())" % MINE
RESET = "import microcontroller as m\nm.reset()"


def own():
    before = look()
    if before["damaged"] or not (before["rec"] or {}).get("crc"):
        sys.exit("RESULT SETUP: needs a clean drive and an install record with checksums: %s" % before)
    raw("import noknok as nk\nt=open('/settings.toml').read()\nnk.write_atomic('settings.toml', t.rstrip()+'\\n%s\\n')" % MINE)
    ok = "MINE True" in raw(HAS)
    print("own line written: %s" % ok)
    # content: change one byte in place, the table stays in order
    raw("import noknok as nk\nr=nk.store().get('pslot')\nn=max(r['crc'],key=len)\np='/data/p%d/'%r['n']+n\n"
        "b=bytearray(open(p,'rb').read())\nb[len(b)//2]^=0xFF\nnk.write_atomic(p,b)\nprint(p)")
    send(RESET)
    text, up = watch("content", lambda b: b"now runs" in b and b"product start:" in b.split(b"now runs")[-1])
    a = {"product back": up, "no format": "made new" not in text, "no parking": "parked" not in text,
         "line kept": "MINE True" in raw(HAS), "drive clean": look()["damaged"] is None}
    print("content: %s %s" % ("PASS" if all(a.values()) else "FAIL", a), flush=True)
    # entry: the drive's table names no next block for the product file
    before = look()
    slot = before["rec"]["n"]
    send("import microcontroller as m\nm.on_next_reset(m.RunMode.BOOTLOADER)\nm.reset()")
    time.sleep(2)
    with tempfile.TemporaryDirectory() as folder:       # the read-back holds the drive's files: deleted with the folder
        path = os.path.join(folder, "drive.bin")
        esptool("no-reset", "read-flash", hex(DRIVE), hex(0x400000 - DRIVE), path)
        img = bytearray(open(path, "rb").read())
        break_entry(img, slot)
        open(path, "wb").write(img[:0x1000])
        if "verified" not in esptool("watchdog-reset", "write-flash", hex(DRIVE), path):
            sys.exit("RESULT SETUP: write not verified")
    text, up = watch("entry", lambda b: b"now runs" in b and b"product start:" in b.split(b"now runs")[-1])
    after = look()
    lost = [k for k, v in before["keep"].items() if after["keep"].get(k) != v]
    print("   Store entries compared: %s, changed: %s" % (",".join(before["keep"]), lost or "none"))
    b = {"product back": up, "made new once": text.count("drive made new") == 1, "no parking": "parked" not in text,
         "line kept": "MINE True" in raw(HAS), "drive clean": after["damaged"] is None,
         "copy in the Store gone": "own_set" not in after["keep"],
         "Store kept": not lost}
    print("entry: %s %s" % ("PASS" if all(b.values()) else "FAIL", b), flush=True)
    raw("import noknok as nk\nt=open('/settings.toml').read()\nnk.write_atomic('settings.toml', t.replace('%s\\n',''))" % MINE)
    print("own line taken out: %s" % ("MINE False" in raw(HAS)))
    send(RESET)
    print("RESULT " + ("PASS" if ok and all(a.values()) and all(b.values()) else "FAIL"))


def one_round(n, ip, folder):
    before = look()
    if before["damaged"] or not (before["rec"] or {}).get("crc"):
        sys.exit("RESULT SETUP: needs a clean drive and an install record with checksums: %s" % before)
    send("import microcontroller as m\nm.on_next_reset(m.RunMode.BOOTLOADER)\nm.reset()")
    time.sleep(2)
    path = os.path.join(folder, "drive.bin")
    esptool("no-reset", "read-flash", hex(DRIVE), "0x1000", path)
    data = bytearray(open(path, "rb").read())
    blocks = struct.unpack_from("<H", data, 22)[0]
    if data[510:512] != b"\x55\xaa" or not 1 <= blocks <= 7:
        esptool("watchdog-reset", "flash-id")
        sys.exit("RESULT SETUP: no drive at 0x%x" % DRIVE)
    data[512:512 + blocks * 512] = bytes(blocks * 512)
    open(path, "wb").write(data)
    if "verified" not in esptool("watchdog-reset", "write-flash", hex(DRIVE), path):
        sys.exit("RESULT SETUP: write not verified")
    s = serial.Serial(None, 115200, timeout=0.3)
    s.port, s.dtr, s.rts = PORT, False, False           # opening must not reset the brain
    s.open()
    start, buf, up = time.time(), b"", None
    while time.time() - start < WAIT_S and not (up and time.time() - up > 10):
        buf += s.read(4096)
        if up is None and b"drive made new" in buf and b"product start:" in buf.split(b"drive made new")[-1]:
            up = time.time()
    s.close()
    text = buf.decode("utf-8", "replace")
    open("dev443_s3_round%d.log" % n, "w").write(text)
    for line in text.splitlines():
        if re.search(r"\[FS\]|\[fs\] the drive|made new|downloaded again|now runs|CRASH", line):
            print("   " + line.strip()[:170])
    after = look()
    lost = [k for k in before["keep"] if before["keep"][k] != after["keep"].get(k)]
    good = {"product back": up is not None, "seen twice": text.count("looking again after a restart") == 1,
            "made new once": text.count("drive made new") == 1, "not parked": "parked" not in text,
            "drive clean": after["damaged"] is None, "Store kept": not lost,
            "same product files": (after["rec"] or {}).get("crc") == before["rec"]["crc"]}
    send("import microcontroller as m\nm.reset()")      # the look stopped the product
    time.sleep(12)
    try:
        ask = urllib.request.Request("http://%s/rpc" % ip, data=b'{"id":1,"op":"hello"}',
                                     headers={"Content-Type": "application/json"})
        hello = json.load(urllib.request.urlopen(ask, timeout=10))
        print("   hello: state %s, alerts %s" % (hello.get("state"), hello.get("alerts")))
        good["runs"] = hello.get("state") == "provisioned" and not hello.get("alerts")
    except Exception as err:
        print("   hello: %r" % err)
        good["runs"] = False
    print("round %d: %s, product back after %s s, Store entries compared: %s, changed: %s, not good: %s" % (
        n, "PASS" if all(good.values()) else "FAIL", "%.0f" % (up - start) if up else "-",
        ",".join(before["keep"]), lost or "none",
        [k for k in good if not good[k]] or "none"), flush=True)
    return all(good.values())


def main():
    if sys.argv[2:] == ["own"]:
        return own()
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    with tempfile.TemporaryDirectory() as folder:
        for n in range(1, rounds + 1):
            if not one_round(n, sys.argv[1], folder):
                sys.exit("RESULT FAIL (round %d, stopped: the evidence stays on the brain)" % n)
    print("RESULT PASS (%d rounds)" % rounds)


if __name__ == "__main__":
    main()
