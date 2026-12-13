#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# compare_uf2.py - DEV-182: compare two CircuitPython .uf2 images byte by byte and name what differs.
#
#   python3 compare_uf2.py OURS.uf2 OFFICIAL.uf2 [--elf firmware.elf] [--nm arm-none-eabi-nm] [--max 40]
#
# A UF2 file is 512-byte blocks, each carrying up to 476 bytes for one flash address. Both images are turned
# into address -> byte maps; the script prints every differing address range (merged when closer than 16 bytes),
# its size and, with --elf, the symbols it falls into (from `nm -n -S`; our own build's elf, so the names fit
# OUR addresses - where the layouts are the same, they fit the official image too).
# Last line: "RESULT IDENTICAL" or "RESULT DIFFERENT ranges=N bytes=M size ours/official=A/B symbols=..."
# Exit 0 identical, 1 different, 2 bad input. Stdlib only.
import argparse, bisect, struct, subprocess, sys

MAGIC0, MAGIC1, MAGIC_END = 0x0A324655, 0x9E5D5157, 0x0AB16F30


def load(path):
    data = open(path, "rb").read()
    if len(data) % 512:
        sys.exit("%s: not a UF2 file (size %d is not a multiple of 512)" % (path, len(data)))
    mem = {}
    for off in range(0, len(data), 512):
        b = data[off:off + 512]
        m0, m1, flags, addr, size, _bno, _nb, _fam = struct.unpack("<8I", b[:32])
        if m0 != MAGIC0 or m1 != MAGIC1 or struct.unpack("<I", b[508:512])[0] != MAGIC_END:
            sys.exit("%s: bad UF2 block at offset %d" % (path, off))
        if flags & 1:          # "not main flash": skip
            continue
        for i, v in enumerate(b[32:32 + size]):
            mem[addr + i] = v
    return mem


def ranges(a, b, gap=16):
    addrs = sorted(set(a) | set(b))
    diff = [x for x in addrs if a.get(x) != b.get(x)]
    out = []
    for x in diff:
        if out and x - out[-1][1] <= gap:
            out[-1][1] = x
        else:
            out.append([x, x])
    return out, len(diff)


def symbols(elf, nm):
    try:
        txt = subprocess.run([nm, "-n", "-S", "-C", elf], capture_output=True, text=True, check=True).stdout
    except Exception as e:  # noqa: BLE001
        print("warning: nm failed: %s" % e)
        return [], []
    starts, syms = [], []
    for line in txt.splitlines():
        p = line.split(None, 3)
        if len(p) == 4 and p[2] in "tTdDrRbB":
            starts.append(int(p[0], 16))
            syms.append((int(p[0], 16), int(p[1], 16), p[3]))
    return starts, syms


def names_for(lo, hi, starts, syms):
    if not starts:
        return []
    i = max(0, bisect.bisect_right(starts, lo) - 1)
    hit = []
    while i < len(syms) and syms[i][0] <= hi:
        s, size, name = syms[i]
        if s + max(size, 1) > lo:
            hit.append(name)
        i += 1
    return hit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ours")
    ap.add_argument("official")
    ap.add_argument("--elf")
    ap.add_argument("--nm", default="arm-none-eabi-nm")
    ap.add_argument("--max", type=int, default=40, help="print at most this many ranges")
    a = ap.parse_args()
    ours, off = load(a.ours), load(a.official)
    rs, nbytes = ranges(ours, off)
    starts, syms = symbols(a.elf, a.nm) if a.elf else ([], [])
    allnames = []
    for lo, hi in rs[:a.max]:
        names = names_for(lo, hi, starts, syms)
        allnames += [n for n in names if n not in allnames]
        print("0x%08x-0x%08x %6d B  %s" % (lo, hi, hi - lo + 1, ", ".join(names[:6]) + (" ..." if len(names) > 6 else "")))
    if len(rs) > a.max:
        print("... %d more ranges" % (len(rs) - a.max))
    if not rs:
        print("RESULT IDENTICAL size=%d" % len(ours))
        return 0
    print("RESULT DIFFERENT ranges=%d bytes=%d size ours/official=%d/%d symbols=%s"
          % (len(rs), nbytes, len(ours), len(off), ",".join(allnames[:12]) or "-"))
    return 1


if __name__ == "__main__":
    sys.exit(main())
