# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-222 S5: derive test variants from one ESP32 app image by rewriting esp_app_desc_t.version
# (CP's dualbank refuses an image whose version equals the running one, so each test step needs its own).
# Recomputes the XOR checksum byte and the appended SHA-256, so the result is a fully valid image.
# Usage: python mkvariant.py in.bin out.bin NEWVERSION [corrupt]
#   corrupt -> additionally flip one byte in the middle of the image WITHOUT fixing checksum/hash.
import hashlib, sys

src, dst, ver = sys.argv[1], sys.argv[2], sys.argv[3].encode()
corrupt = len(sys.argv) > 4 and sys.argv[4] == "corrupt"
b = bytearray(open(src, "rb").read())
assert b[0] == 0xE9, "not an ESP image"
nseg = b[1]
hash_appended = b[23] == 1
pos = 24
xor_old = 0xEF
seg0_data = None
for i in range(nseg):
    addr = int.from_bytes(b[pos:pos + 4], "little")
    ln = int.from_bytes(b[pos + 4:pos + 8], "little")
    if i == 0:
        seg0_data = pos + 8
    pos += 8 + ln
# checksum byte sits at the end of a 16-byte aligned block after the segments
pad_end = (pos + 16) & ~15
cks_pos = pad_end - 1
desc = seg0_data
assert int.from_bytes(b[desc:desc + 4], "little") == 0xABCD5432, "no app desc magic"
vo = desc + 16
old = bytes(b[vo:vo + 32])
new = ver[:31].ljust(32, b"\0")
x = 0
for o, n in zip(old, new):
    x ^= o ^ n
b[vo:vo + 32] = new
b[cks_pos] ^= x
if hash_appended:
    assert len(b) == pad_end + 32, (len(b), pad_end)
    b[pad_end:pad_end + 32] = hashlib.sha256(bytes(b[:pad_end])).digest()
if corrupt:
    mid = len(b) // 2
    b[mid] ^= 0x01
open(dst, "wb").write(b)
print(dst, "version", old.rstrip(b"\0").decode(), "->", ver.decode(), "corrupt" if corrupt else "valid", len(b))
