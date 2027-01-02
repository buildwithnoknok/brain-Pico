#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# build_brain_pico_slots.py - DEV-223: the files to install on a Pico 2 W brain with two slots.
#
#   python3 -I tools/image/build_brain_pico_slots.py --fw WORKDIR/out/firmware.bin [--version 0.99.1] [--out DIR]
#
# Input = tools/cpbuild/build_pico.sh. Output:
#   noknok-brain-pico2w-<v>-app.bin    one slot = what an update installs (dualbank.flash)
#   noknok-brain-pico2w-<v>.uf2        recovery: BOOTSEL + drag. Partition table, slot B, new drive; the
#                                      Store (WiFi, settings) stays, also from a brain with one copy
#   noknok-brain-pico2w-<v>-wipe.uf2   the same with an empty Store. The setup code of the label stays (DEV-507)
#   release-entry.json, <name>.json (manifest), SHA256SUMS
#
# The image goes into slot B because an old brain has its Store inside today's slot A
# (tools/cpbuild/boards/noknok_pico2w/board.c moves it at the first start).
import argparse
import hashlib
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_brain_uf2 as pico                # noqa: E402

SECTOR = 4096
SLOT_SIZE = 1856 * 1024                       # in the partition table; brains in use keep theirs
IMAGE_MAX = 1852 * 1024                       # what an image may use: KEEP is the last sector of slot B
KEEP = 0x3A1000                               # the setup code (DEV-507). No file may write here
FRESH, SLOT_A, SLOT_B = 0x001000, 0x002000, 0x1D2000
NVM, DRIVE, OLD_NVM = 0x3A2000, 0x3A3000, 0x180000
FRESH_MARK = b"NKFRESH1"
DESC_MAGIC = b"CPSLOTv1"                      # common-hal/dualbank/__init__.h
ABSOLUTE = 0xE48BFF57                         # UF2 family: write at exactly these addresses
MIN_FREE = 100 * 1024

# RP2350 datasheet 5.9 (blocks), 5.9.4.2 (partition table); names as in the SDK's picobin.h
BLOCK_START, BLOCK_END = 0xFFFFDED3, 0xAB123579
IMAGE_TYPE, VERSION, PARTITION_TABLE, LAST = 0x42, 0x48, 0x0A, 0xFF
HASH_DEF, HASH_VALUE = 0x47, 0x4B
TBYB = 0x8000
RW_ALL = 0xFC000000
F_NAME, F_NO_ARM, F_NO_RISCV, F_LINK_A = 0x1000, 0x200, 0x400, 1 << 1
FAM_ABSOLUTE = 0x8000


def partition(first, size, flags, name):
    a, b = first // SECTOR, (first + size) // SECTOR - 1
    n = bytes([len(name)]) + name.encode()
    n += b"\0" * (-len(n) % 4)
    return struct.pack("<2I", RW_ALL | b << 13 | a, RW_ALL | F_NAME | flags) + n


def partition_table():
    """Two slots as an A/B pair, the shared part is never started. No partition takes a dragged UF2 of a
    normal family, so a stock CircuitPython file cannot land in a slot; ours are 'absolute'."""
    parts = (partition(SLOT_A, SLOT_SIZE, 0, "slot_a")
             + partition(SLOT_B, SLOT_SIZE, F_LINK_A, "slot_b")      # B of partition 0
             + partition(NVM, pico.FLASH_SIZE - NVM, F_NO_ARM | F_NO_RISCV, "shared"))
    block = struct.pack("<IBBBBI", BLOCK_START, PARTITION_TABLE, 2 + len(parts) // 4, 0, 3, RW_ALL | FAM_ABSOLUTE) + parts
    # the boot ROM checks a SHA-256 over everything up to here, as in picotool's tables
    block += struct.pack("<BBBBI", HASH_DEF, 2, 0, 1, len(block) // 4 + 2)
    block += struct.pack("<BBH", HASH_VALUE, 9, 0) + hashlib.sha256(block).digest()
    return block + struct.pack("<BHBiI", LAST, len(block) // 4 - 1, 0, 0, BLOCK_END)


def image_def(img):
    """(offset of the IMAGE_TYPE item, (major, minor)) of the first block, which must be in the first 4 KB."""
    for o in range(0, SECTOR - 8, 4):
        if struct.unpack_from("<I", img, o)[0] == BLOCK_START and img[o + 4] == IMAGE_TYPE:
            v = None
            if img[o + 8] == VERSION:
                minor, major = struct.unpack_from("<HH", img, o + 12)
                v = (major, minor)
            return o + 4, v
    raise SystemExit("no IMAGE_DEF in the first 4 KB - not an RP2350 image?")


def rom_version(text):
    v = [int(x) for x in text.split(".")] + [0, 0]
    return v[0], v[1] * 256 + v[2]


def slot_images(fw, version):
    """(update image, image for the recovery file). They differ in one bit: an update is on trial until
    it confirms itself, the recovery image starts right away."""
    img = bytearray(fw + b"\0" * (-len(fw) % 4))
    at = img.find(DESC_MAGIC, 0, SECTOR)
    if at < 0:
        raise SystemExit("no version block in the first 4 KB - is this a build_pico.sh image?")
    have = bytes(img[at + 12:at + 44]).rstrip(b"\0").decode()
    if have != "noknok-" + version:
        raise SystemExit("the image says %r, not noknok-%s" % (have, version))
    item, rom = image_def(img)
    if rom != rom_version(version):
        raise SystemExit("version for the boot ROM is %s, expected %s" % (rom, rom_version(version)))
    if len(img) + 32 > IMAGE_MAX - MIN_FREE:
        raise SystemExit("less than 100 KB free in the slot")
    struct.pack_into("<I", img, at + 8, len(img))
    flags = struct.unpack_from("<H", img, item + 2)[0]
    out = []
    for f in (flags | TBYB, flags & ~TBYB):
        struct.pack_into("<H", img, item + 2, f)
        out.append(bytes(img) + bytes.fromhex(pico.sha256(bytes(img))))
    return out


def recovery(image, drive, wipe):
    """UF2 of the whole flash, except: slot A after its first sector, the setup code
    (KEEP), and the Store (without `wipe`)."""
    blank = b"\xFF" * SECTOR
    pad = lambda b: b + b"\xFF" * (-len(b) % 256)
    parts = [(0, pad(partition_table())), (FRESH, pad(FRESH_MARK)), (SLOT_A, blank)]
    if wipe:
        parts.append((OLD_NVM, blank))
    parts.append((SLOT_B, pad(image)))
    if wipe:
        parts.append((NVM, blank))
    parts.append((DRIVE, drive))
    if any(off < KEEP + SECTOR and off + len(data) > KEEP for off, data in parts):
        raise SystemExit("the file would write over the setup code (0x%X)" % KEEP)
    blocks = []
    for off, data in parts:
        blocks += pico.data_blocks(pico.XIP_BASE + off, data, ABSOLUTE)
    return pico.uf2_write(blocks)


def drive_image(epoch):
    """The new drive: settings.toml only, the program is in the image."""
    settings = open(os.path.join(pico.SW, "settings.toml"), "rb").read().replace(b"\r\n", b"\n")
    fs = pico.Fat16(pico.FLASH_SIZE - DRIVE, "CIRCUITPY", pico.fat_stamp(epoch),
                    int(pico.sha256(settings)[:8], 16))
    fs.add_tree({"settings.toml": settings, ".fseventsd": {"no_log": b""}})
    img = fs.image()
    return img[:-(-fs.used_bytes() // SECTOR) * SECTOR]


def build(fw_path, out_dir, version=None):
    version = version or pico.code_version()
    epoch = int(pico.git("log", "-1", "--format=%ct") or "1767225600")
    update, first = slot_images(open(fw_path, "rb").read(), version)
    drive = drive_image(epoch)
    name = "noknok-brain-pico2w-" + version
    url = "https://github.com/buildwithnoknok/brain-Pico/releases/download/brain-%s/%s-app.bin" % (version, name)
    files = {
        name + "-app.bin": update,
        name + ".uf2": recovery(first, drive, False),
        name + "-wipe.uf2": recovery(first, drive, True),
        "release-entry.json": (json.dumps({"pico2w": {
            "version": version, "size": len(update), "sha256": pico.sha256(update), "url": url}},
            indent=2) + "\n").encode(),
    }
    files[name + ".json"] = (json.dumps({
        "image": name, "code_version": version, "brain_pico_commit": pico.git("rev-parse", "HEAD"),
        "built_from_commit_time": epoch, "circuitpython": "11.0.0 + tools/cpbuild/patches",
        "slot_bytes": len(update), "slot_free": IMAGE_MAX - len(update),
        "layout": {"slot_a": hex(SLOT_A), "slot_b": hex(SLOT_B), "slot_size": SLOT_SIZE,
                   "image_max": IMAGE_MAX, "setup_code": hex(KEEP),
                   "store": hex(NVM), "drive": hex(DRIVE)},
        "sha256": {n: pico.sha256(d) for n, d in files.items()}}, indent=2) + "\n").encode()
    os.makedirs(out_dir, exist_ok=True)
    for n, d in files.items():
        open(os.path.join(out_dir, n), "wb").write(d)
    open(os.path.join(out_dir, "SHA256SUMS"), "w", newline="\n").write(
        "".join("%s  %s\n" % (pico.sha256(d), n) for n, d in sorted(files.items())))
    print("%s: slot image %d bytes, %d free" % (name, len(update), IMAGE_MAX - len(update)))
    return files


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Pico 2 W brain image for two slots (DEV-223).")
    ap.add_argument("--fw", required=True)
    ap.add_argument("--version", help="for a test image (freeze_set.py --test-version)")
    ap.add_argument("--out", default=os.path.join(pico.REPO, "build", "pico-slots"))
    ap.add_argument("--table", help="only write the partition table to this file")
    a = ap.parse_args()
    if a.table:
        open(a.table, "wb").write(partition_table())
    else:
        build(a.fw, a.out, a.version)
