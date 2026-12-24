#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# pico_flash_backup.py - DEV-223: the whole 4 MB flash of a Pico 2 W into a file, and back.
#
#   PICOTOOL="sudo picotool" python3 pico_flash_backup.py save FILE.bin
#   PICOTOOL="sudo picotool" python3 pico_flash_backup.py restore FILE.bin
#
# The Pico must be in BOOTSEL mode (hold BOOTSEL while plugging in USB) and be the only one there.
# After a restore the Pico is exactly as it was at the backup: program, drive, Store, pairing.
# THE FILE HOLDS THE WIFI PASSWORD: keep it on the bench host, never in a repo, delete it after the test.
# An interrupted restore is harmless: BOOTSEL lives in the chip, start the restore again.
import hashlib
import os
import shlex
import subprocess
import sys

FLASH = 4 * 1024 * 1024
TOOL = shlex.split(os.environ.get("PICOTOOL", "picotool"))


def tool(*args):
    print("+", " ".join(args), flush=True)
    if subprocess.run(TOOL + list(args)).returncode:
        raise SystemExit("RESULT FAIL picotool %s" % args[0])


def sha(path):
    with open(path, "rb") as f:
        data = f.read()
    if len(data) != FLASH:
        raise SystemExit("RESULT FAIL %s has %d bytes, not %d" % (path, len(data), FLASH))
    if data.count(data[:1]) == FLASH:
        raise SystemExit("RESULT FAIL %s holds one single value: not a flash" % path)
    return hashlib.sha256(data).hexdigest()


def save(path):
    if os.path.exists(path):
        raise SystemExit("RESULT FAIL %s exists: never overwrite a backup" % path)
    os.umask(0o077)
    sums = []
    for name in (path + ".1.bin", path + ".2.bin"):      # read twice: a bad cable must not spoil it
        open(name, "wb").close()                         # ours, also when picotool runs as root
        tool("save", "-r", "0x10000000", "0x10400000", name)
        sums.append(sha(name))
    if sums[0] != sums[1]:
        raise SystemExit("RESULT FAIL two reads differ")
    os.remove(path + ".2.bin")
    with open(path + ".sha256", "w") as f:
        f.write("%s  %s\n" % (sums[0], os.path.basename(path)))
    os.rename(path + ".1.bin", path)
    print("RESULT PASS backup %s %s" % (path, sums[0]))


def restore(path):
    with open(path + ".sha256") as f:
        want = f.read().split()[0]
    if sha(path) != want:
        raise SystemExit("RESULT FAIL the backup is damaged: nothing written")
    # Raw addresses: a two-slot brain has a partition table, which must not redirect this.
    tool("load", "--ignore-partitions", "-v", path, "-o", "0x10000000")
    tool("reboot")
    print("RESULT PASS restored and read back %s" % want)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("save", "restore") or not sys.argv[2].endswith(".bin"):
        raise SystemExit("usage: pico_flash_backup.py save|restore FILE.bin")
    {"save": save, "restore": restore}[sys.argv[1]](sys.argv[2])
