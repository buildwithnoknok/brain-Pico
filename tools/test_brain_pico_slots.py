# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_brain_pico_slots.py - DEV-223, tier S (host Python): the two-slot image of the Pico 2 W.
#   python -I tools/test_brain_pico_slots.py [WORKDIR/out/firmware.bin [picotool]]
# Without a firmware.bin a made-up one is used. With picotool the partition table is compared with
# picotool's own, and picotool must read the images.
import json
import os
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "image"))
import build_brain_pico_slots as b     # noqa: E402
import build_brain_uf2 as pico         # noqa: E402
import freeze_set                      # noqa: E402

N = [0]


def ok(cond, what):
    N[0] += 1
    if not cond:
        print("FAIL", what)
        sys.exit(1)


def fake(version):
    major, minor = b.rom_version(version)
    fw = bytearray(os.urandom(700 * 1024))
    fw[0:4096] = bytes(4096)
    struct.pack_into("<IBBHBBHHHBHBiI", fw, 0x138, b.BLOCK_START, 0x42, 1, 0x1021, 0x48, 2, 0, minor, major,
                     0xFF, 3, 0, 0, b.BLOCK_END)
    fw[0x200:0x200 + 44] = b.DESC_MAGIC + bytes(4) + ("noknok-" + version).encode().ljust(32, b"\0")
    return bytes(fw)


def flash_after(uf2, before):
    """What BOOTSEL does with the file: erase each 4 KB sector it touches, write the blocks."""
    f, erased = bytearray(before), set()
    blocks = pico.uf2_parse(uf2)
    for i, (flags, addr, data, fam) in enumerate(blocks):
        ok(fam == b.ABSOLUTE and len(data) == 256 and addr % 256 == 0, "block %d" % i)
        ok(struct.unpack_from("<2I", uf2, i * 512 + 20) == (i, len(blocks)), "block numbers")
        o = addr - pico.XIP_BASE
        if o // 4096 not in erased:
            erased.add(o // 4096)
            f[o // 4096 * 4096:(o // 4096 + 1) * 4096] = b"\xFF" * 4096
        ok(f[o:o + 256] == b"\xFF" * 256, "written twice at 0x%x" % o)
        f[o:o + 256] = data
    return bytes(f), erased


fw_path = sys.argv[1] if len(sys.argv) > 1 else None
version = pico.code_version()
if fw_path:
    vt = os.path.join(os.path.dirname(fw_path), "version.txt")
    version = open(vt).read().strip() if os.path.exists(vt) else version
fw = open(fw_path, "rb").read() if fw_path else fake(version)

# layout: no gaps, no overlaps, the same numbers in the board files
ok(b.SLOT_A == 0x2000 and b.SLOT_B == b.SLOT_A + b.SLOT_SIZE and b.NVM == b.SLOT_B + b.SLOT_SIZE
   and b.DRIVE == b.NVM + 4096, "layout")
board = os.path.join(HERE, "cpbuild", "boards", "noknok_pico2w")
h = open(os.path.join(board, "mpconfigboard.h")).read()
c = open(os.path.join(board, "board.c")).read()
mk = open(os.path.join(board, "mpconfigboard.mk")).read()
for text, name, value in ((h, "CIRCUITPY_DUALBANK_SLOT_A", b.SLOT_A), (h, "CIRCUITPY_DUALBANK_SLOT_B", b.SLOT_B),
                          (mk, "CIRCUITPY_INTERNAL_NVM_OFFSET", b.NVM), (c, "FRESH_OFFSET", b.FRESH),
                          (c, "OLD_NVM_OFFSET", b.OLD_NVM)):
    ok(int(re.search(r"(?:#define |-D)%s[ =]\(?(\w+)" % name, text).group(1), 16) == value, name)
ok(b.OLD_NVM == pico.NVM_OFFSET, "old Store address")
ok(b.FRESH_MARK.decode() in c, "fresh mark")
nk = open(os.path.join(pico.SW, "noknok.py"), encoding="utf-8").read()
ok('STORE_MAGIC      = b"NKS1"' in nk and "STORE_NVM_OFFSET = 64" in nk
   and '"NKS1"' in c and "STORE_AT (64)" in c, "Store magic in board.c = noknok.py")
k = open(os.path.join(board, "keep.c")).read()
sh = open(os.path.join(HERE, "cpbuild", "build_pico.sh")).read()
ok(b.KEEP == b.SLOT_B + b.IMAGE_MAX == b.NVM - 4096 and "#define KEEP_OFFSET (0x%X)" % b.KEEP in k
   and "boards/$(BOARD)/keep.c" in mk, "setup code: last sector of slot B (DEV-507)")
ok("SLOT=$((%d * 1024))" % (b.IMAGE_MAX // 1024) in sh, "image limit in build_pico.sh")
ok("(%d * 1024)" % (b.IMAGE_MAX // 1024) in mk
   and "%dk;" % (b.IMAGE_MAX // 1024) in open(os.path.join(board, "link.ld")).read(), "image limit")

# slot images
update, first = b.slot_images(fw, version)
item, _v = b.image_def(update)
ok(update[item + 3] & 0x80 and not first[item + 3] & 0x80, "trial flag")
ok(sum(x != y for x, y in zip(update[:-32], first[:-32])) == 1, "only the flag differs")
import hashlib                                       # noqa: E402
sys.path.insert(0, pico.SW)
src = open(os.path.join(pico.SW, "noknok_image_step.py"), encoding="utf-8").read()
ns = {}
exec(src[src.index("def image_version"):src.index("def possible")]
     + src[src.index("def _text"):src.index("def run(")], ns)
for img in (update, first):
    size = struct.unpack_from("<I", img, img.find(b.DESC_MAGIC) + 8)[0]
    ok(size == len(img) - 32 and hashlib.sha256(img[:size]).digest() == img[size:], "sha256 at the end")
    ok(ns["image_version"](img[:4096]) == "noknok-" + version, "the brain reads the version")
for bad in ("9.9.9", "0.1"):
    try:
        b.slot_images(fw, bad)
        ok(False, "wrong version accepted")
    except SystemExit:
        ok(True, "")
for size, good in ((b.IMAGE_MAX - b.MIN_FREE - 32, True), (b.IMAGE_MAX - b.MIN_FREE - 28, False)):
    big = fake(version)
    big += b"\x55" * (size - len(big))
    try:
        b.slot_images(big, version)
        ok(good, "an image that is too large was accepted")
    except SystemExit:
        ok(not good, "an image of the largest size was refused")
ok(b.rom_version("0.99.1") > b.rom_version("0.99") and b.rom_version("1.0") > b.rom_version("0.200.9"), "order")

# recovery files, on an old one-copy brain and on a two-slot brain
drive = b.drive_image(1767225600)
store = (bytes(64) + b"NKS1" + os.urandom(1000)).ljust(4096, b"\xFF")
old = bytearray(os.urandom(pico.FLASH_SIZE))
old[b.OLD_NVM:b.OLD_NVM + 4096] = store
two = bytearray(os.urandom(pico.FLASH_SIZE))
two[b.NVM:b.NVM + 4096] = store
for name, before, at in (("old brain", old, b.OLD_NVM), ("two-slot brain", two, b.NVM)):
    f, _e = flash_after(b.recovery(first, drive, False), before)
    ok(f[at:at + 4096] == store, name + ": Store kept")
    ok(f[b.SLOT_A:b.SLOT_A + 4096] == b"\xFF" * 4096, name + ": slot A cannot start")
    ok(f[b.SLOT_B:b.SLOT_B + len(first)] == first, name + ": slot B")
    ok(f[b.FRESH:b.FRESH + 8] == b.FRESH_MARK and f[:len(b.partition_table())] == b.partition_table(), name)
    ok(f[b.DRIVE:b.DRIVE + len(drive)] == drive, name + ": drive")
    ok(b.KEEP // 4096 not in _e, name + ": setup code not touched")
    f, _e = flash_after(b.recovery(first, drive, True), before)
    ok(b.KEEP // 4096 not in _e and f[b.KEEP:b.KEEP + 4096] == before[b.KEEP:b.KEEP + 4096], name + ": wipe keeps the setup code")
    ok(store[64:1068] not in f, name + ": wipe leaves no Store")
    ok(f[b.NVM:b.NVM + 4096] == f[b.OLD_NVM:b.OLD_NVM + 4096] == b"\xFF" * 4096, name + ": wipe")

try:
    b.recovery(first + bytes(b.IMAGE_MAX - len(first) + 1), drive, False)
    ok(False, "a file over the setup code was made")
except SystemExit:
    ok(True, "")

# what gets frozen
with tempfile.TemporaryDirectory() as t:
    v, names = freeze_set.make("pico2w", os.path.join(t, "f"))
    ok(v == pico.code_version() and "noknok_image_step" in names and "noknok_ble" not in names, "frozen set")
    ok("NOKNOK_I2C_SDA = \"GP10\"" in open(os.path.join(t, "f", "noknok_image.py")).read().replace("\\n", "\n"),
       "Pico settings")
    if len(sys.argv) > 2:
        tool = sys.argv[2]
        pj, pb = os.path.join(t, "pt.json"), os.path.join(t, "pt.bin")
        perm = {"secure": "rw", "nonsecure": "rw", "bootloader": "rw"}
        json.dump({"version": None, "unpartitioned": {"families": ["absolute"], "permissions": perm}, "partitions": [
            {"name": "slot_a", "start": "8K", "size": "1856K", "families": [], "permissions": perm},
            {"name": "slot_b", "start": "1864K", "size": "1856K", "families": [], "permissions": perm, "link": ["a", 0]},
            {"name": "shared", "start": "3720K", "size": "376K", "families": [], "permissions": perm,
             "ignored_during_arm_boot": True, "ignored_during_riscv_boot": True}]}, open(pj, "w"))
        s = json.load(open(pj))
        del s["version"]
        json.dump(s, open(pj, "w"))
        subprocess.run([tool, "partition", "create", pj, pb], check=True)
        ok(open(pb, "rb").read() == b.partition_table(), "partition table = picotool's\n%s\n%s" % (
            open(pb, "rb").read().hex(), b.partition_table().hex()))
        for img, word in ((update, True), (first, False)):
            p = os.path.join(t, "i.bin")
            open(p, "wb").write(img)
            r = subprocess.run([tool, "info", "-a", p], capture_output=True, text=True)
            print(r.stdout)
            ok(r.returncode == 0 and ("not bought" in r.stdout) == word, "picotool reads the image")
print("PASS test_brain_pico_slots: %d checks, version %s, %s" % (N[0], version, "real image" if fw_path else "made-up image"))
