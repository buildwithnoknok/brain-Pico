# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# fat_model.py - the CircuitPython drive on a computer, for test_dev437_power_cut.py and
# test_dev443_drive_repair.py: a real FAT image whose writes can be cut (the four ways are described
# in test_dev437_power_cut.py). Not a test itself.
import os
import random
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "image"))
import build_brain_uf2 as uf2      # noqa: E402

SEC, BLK = 4096, 512
MODES = ("early", "zeros", "erased", "half")


class Cut(Exception):
    pass


class Drive:
    """The flash behind the FAT drive. `cut` = (number of the write, mode)."""

    def __init__(self, img, cut=None, seed=1):
        self.f, self.cut, self.writes, self.hit = bytearray(img), cut, 0, None
        self.rnd = random.Random(seed)
        b = self.f
        self.total, self.fat_secs = struct.unpack_from("<H", b, 19)[0], struct.unpack_from("<H", b, 22)[0]
        self.root = 1 + self.fat_secs
        self.data = self.root + 32
        self.clusters = self.total - self.data
        self.bits = 16 if self.clusters >= 4085 else 12
        self.last = 1

    # -- flash
    def write(self, block, data):
        s = block * BLK // SEC * SEC
        new = bytearray(self.f[s:s + SEC])
        o = block * BLK - s
        new[o:o + BLK] = bytes(data).ljust(BLK, b"\0")
        self.writes += 1
        if self.cut and self.writes == self.cut[0]:
            self.hit = s // SEC
            self.f[s:s + SEC] = self.broken(self.f[s:s + SEC], new, self.cut[1])
            raise Cut
        self.f[s:s + SEC] = new

    def broken(self, old, new, mode):
        if mode == "zeros":
            return bytes(SEC)
        if mode == "erased":
            return b"\xff" * SEC
        if mode == "half":
            return new[:SEC // 2] + b"\xff" * (SEC // 2)
        out, solid, end = bytearray(old), 301, 1135         # measured lengths
        for i in range(end):
            keep = max(0, i - solid) / (end - solid)
            for bit in range(8):
                if self.rnd.random() > keep:
                    out[i] &= ~(1 << bit)
        return out

    # -- FAT
    def get(self, c):
        f = BLK
        if self.bits == 16:
            return struct.unpack_from("<H", self.f, f + 2 * c)[0]
        v = struct.unpack_from("<H", self.f, f + c * 3 // 2)[0]
        return v >> 4 if c & 1 else v & 0xFFF

    def link(self, pairs):
        """Set FAT entries, one write per FAT block."""
        fat = bytearray(self.f[BLK:BLK * (1 + self.fat_secs)])
        old = bytes(fat)
        for c, v in pairs:
            if self.bits == 16:
                struct.pack_into("<H", fat, 2 * c, v)
            else:
                o = c * 3 // 2
                w = struct.unpack_from("<H", fat, o)[0]
                struct.pack_into("<H", fat, o, (w & 0xF) | v << 4 if c & 1 else (w & 0xF000) | v)
        for i in range(self.fat_secs):
            if fat[i * BLK:(i + 1) * BLK] != old[i * BLK:(i + 1) * BLK]:
                self.write(1 + i, fat[i * BLK:(i + 1) * BLK])

    def chain(self, c, size=None):
        eoc, out = (0xFFF8 if self.bits == 16 else 0xFF8), []
        while c < eoc:
            if not 2 <= c < self.clusters + 2 or len(out) > self.clusters:
                raise OSError(5, "broken chain")
            out.append(c)
            if size is not None and len(out) * BLK >= size:   # reading stops at the file size
                break
            c = self.get(c)
        if size is not None and len(out) * BLK < size:
            raise OSError(5, "chain too short")
        return out

    def block(self, c):
        return self.data + c - 2

    def mounts(self):
        """FatFs' own test of the boot sector: else CircuitPython formats the drive."""
        b = self.f
        return (b[510:512] == b"\x55\xaa" and b[0] in (0xEB, 0xE9) and struct.unpack_from("<H", b, 11)[0] == BLK
                and b[13] == 1 and b[16] == 1)

    def entries(self, blocks):
        long = ""
        for bl in blocks:
            for o in range(bl * BLK, (bl + 1) * BLK, 32):
                e = self.f[o:o + 32]
                if e[0] == 0:
                    return
                if e[0] == 0xE5 or e[11] & 0x3F == 0x08:
                    continue
                if e[11] == 0x0F:
                    long = (e[1:11] + e[14:26] + e[28:32]).decode("utf-16-le", "replace").split("\0")[0] + long
                    continue
                name, long = long or e[:11].decode("latin-1"), ""
                if name[0] != "." or name[1:2].isalpha():
                    yield name, e[11] & 0x10, struct.unpack_from("<H", e, 26)[0], struct.unpack_from("<I", e, 28)[0], o

    def tree(self, blocks=None, base="", seen=()):
        """{path: (cluster, size, offset of its entry)}; a folder that cannot be read is left out."""
        out, seen = {}, seen if seen else set()
        for name, folder, c, size, o in self.entries(blocks or range(self.root, self.data)):
            if folder:
                if c not in seen:               # a damaged folder can point back to itself
                    seen.add(c)
                    try:
                        out.update(self.tree([self.block(x) for x in self.chain(c)], base + "/" + name, seen))
                    except OSError:
                        pass
            else:
                out[base + "/" + name] = (c, size, o)
        return out

    def read(self, path):
        """Bytes, or None when the file cannot be read."""
        t = self.tree().get(path)
        if t is None:
            return None
        try:
            return b"".join(bytes(self.f[self.block(c) * BLK:(self.block(c) + 1) * BLK])
                            for c in (self.chain(t[0], t[1]) if t[1] else []))[:t[1]]
        except OSError:
            return None

    def files(self):
        return {p: self.read(p) for p in self.tree()}

    def entry(self, path, c, size):
        o = self.tree()[path][2]
        b = o // BLK
        new = bytearray(self.f[b * BLK:(b + 1) * BLK])
        struct.pack_into("<HI", new, o - b * BLK + 26, c, size)
        self.write(b, new)

    def free(self, path):
        c, size, _ = self.tree()[path]
        cl = self.chain(c) if size else []
        self.entry(path, 0, 0)
        self.link([(x, 0) for x in cl])

    def save(self, path, data):
        """Fill an (existing, empty) entry: data into the next free clusters, then FAT, then the entry."""
        n, cl, c = -(-len(data) // BLK), [], self.last
        for _ in range(self.clusters):
            c = c + 1 if c < self.clusters + 1 else 2
            if self.get(c) == 0:
                cl.append(c)
                if len(cl) == n:
                    break
        self.last = cl[-1]
        for i, c in enumerate(cl):
            self.write(self.block(c), data[i * BLK:(i + 1) * BLK])
        self.link(list(zip(cl, cl[1:] + [0xFFFF if self.bits == 16 else 0xFFF])))
        self.entry(path, cl[0], len(data))


def image(size, tree):
    fs = uf2.Fat16(size, "CIRCUITPY", (0x5C00, 0), 0x4E4F4B31)
    fs.add_tree(tree)
    return fs.image()
