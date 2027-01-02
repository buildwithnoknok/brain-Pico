#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev512_damaged_slot.py - DEV-512, host simulation (no hardware): a power cut during an install damaged a
# product folder; the next product switch works all the same.
#   python -I tools/test_dev512_damaged_slot.py [layout ...]      (1 to 8; none: three of them, enough for every change)
#
# The real noknok_install.install() runs on a small FAT file system that behaves like CircuitPython's FatFs (long
# names, entries with broken names are listed but cannot be opened or deleted, a folder with such entries cannot be
# deleted) on the drive of fat_model.py, whose writes can be cut in four ways.
# 1. the folder as measured on a real brain: one "SMART_~1.MP]" and five "?"
# 2. a power cut in every write of an install, then two more installs
# 3. a folder that is in order is not put aside
# With --flash FILE: only an install on the drive inside a flash copy of a real brain (4 MB, pico_flash_backup.py). The
# file is only read. It holds a WiFi password: run this where the file is, it prints nothing but names in /data.
# With --hurt DRIVE.bin N OUT.bin: the 4 KB of that drive (dumped at 0x103A3000) in which folder pN has the measured
# damage, and the address to write them to (Debug Probe). For a real brain whose free folder is pN (T-BRAIN-235).
import hashlib
import io
import os
import struct
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "software"), HERE]
import hostfs                      # noqa: E402
hostfs.sandbox()
import fat_model                   # noqa: E402
from fat_model import BLK, MODES, SEC, Drive, image      # noqa: E402


class Cut(BaseException):          # not an Exception: no "except Exception" of the brain may survive it
    pass


fat_model.Cut = Cut

FLASH = sys.argv[2] if sys.argv[1:2] == ["--flash"] else None
HURT = sys.argv[2:5] if sys.argv[1:2] == ["--hurt"] else None
LAYOUTS = [int(x) for x in sys.argv[1:] if not (FLASH or HURT)] or [1, 5, 6]
bad = 0


def check(what, ok, extra=""):
    global bad
    print("  %-100s %s %s" % (what, "PASS" if ok else "FAIL", "" if ok else extra))
    bad += not ok


OK83 = set(b"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_~-!#$%&'()@^`{} ")
LFN_AT = (1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30)


class Fat:
    """os and open of the brain on a Drive."""
    def __init__(self, drive):
        self.d = drive

    def __getattr__(self, n):
        return getattr(os, n)

    # -- folders. A place = list of blocks; an entry = (name or "?", attribute, cluster, size, [offsets])
    def scan(self, blocks):
        f, long, at, want = self.d.f, "", [], None
        for b in blocks:
            for o in range(b * BLK, b * BLK + BLK, 32):
                e = f[o:o + 32]
                if e[0] == 0:
                    return
                if e[0] == 0xE5 or (e[11] & 0x3F) == 0x08:
                    long, at = "", []
                elif (e[11] & 0x3F) == 0x0F:
                    if e[0] & 0x40:
                        long, at, want = "", [], e[13]
                    if e[13] != want:
                        want = None
                    long = (e[1:11] + e[14:26] + e[28:32]).decode("utf-16-le", "replace") + long
                    at.append(o)
                else:
                    if e[0] != 0x2E:
                        total = 0
                        for c in e[:11]:
                            total = ((total >> 1) + (total << 7) + c) & 0xFF
                        if at and want == total:
                            name = long.split("\0")[0]
                        elif all(32 <= c < 127 for c in e[:11]) and e[0] != 32:
                            base, ext = e[:8].decode().rstrip(), e[8:11].decode().rstrip()
                            base, ext = base.lower() if e[12] & 8 else base, ext.lower() if e[12] & 16 else ext
                            name, at = base + ("." + ext if ext else ""), []
                            if not set(e[:11]) <= OK83:
                                name = "\1" + name        # listed like this, never found again
                        else:
                            name, at = "?", []
                        yield name, e[11], struct.unpack_from("<H", e, 26)[0], struct.unpack_from("<I", e, 28)[0], at + [o]
                    long, at = "", []

    def blocks(self, cluster):
        if not 2 <= cluster < self.d.clusters + 2:
            raise OSError(5)
        return [self.d.block(c) for c in self.d.chain(cluster)]

    def split(self, p):
        """(blocks of the folder, its cluster, last name)"""
        parts = [x for x in p.split("/") if x]
        place, cl = range(self.d.root, self.d.data), 0
        for x in parts[:-1]:
            e = self.find(place, x)
            if not e[1] & 0x10:
                raise OSError(2)
            cl = e[2]
            place = self.blocks(cl)
        return place, cl, parts[-1] if parts else ""

    def find(self, place, name):
        if "?" in name:
            raise OSError(22)
        for e in self.scan(place):
            if e[0].lower() == name.lower():
                return e
        raise OSError(2)

    def listdir(self, p):
        place, _, name = self.split(p)
        if name:
            e = self.find(place, name)
            if not e[1] & 0x10:
                raise OSError(2)
            place = self.blocks(e[2])
        return [e[0].replace("\1", "") for e in self.scan(place)]

    def stat(self, p):
        place, _, name = self.split(p)
        if not name:
            return (0x4000,) + (0,) * 6
        e = self.find(place, name)
        return (0x4000 if e[1] & 0x10 else 0x8000, 0, 0, 0, 0, 0, e[3])

    # -- changes, one block after the other
    def patch(self, changes):
        """{offset: bytes}, grouped by block."""
        for b in sorted({o // BLK for o in changes}):
            new = bytearray(self.d.f[b * BLK:b * BLK + BLK])
            for o, v in changes.items():
                if o // BLK == b:
                    new[o % BLK:o % BLK + len(v)] = v
            self.d.write(b, new)

    def take(self, n):
        cl, c = [], self.d.last
        for _ in range(self.d.clusters):
            c = c + 1 if c < self.d.clusters + 1 else 2
            if self.d.get(c) == 0:
                cl.append(c)
                if len(cl) == n:
                    self.d.last = c
                    return cl
        raise OSError(28)

    def tie(self, cl):
        self.d.link(list(zip(cl, cl[1:] + [0xFFFF if self.d.bits == 16 else 0xFFF])))

    def add(self, place, folder, name, attr, cluster, size):
        """A new entry; always with a long name, as FatFs does for names in small letters."""
        used = {bytes(self.d.f[e[4][-1]:e[4][-1] + 11]) for e in self.scan(place)}
        stem, _, ext = name.upper().partition(".")
        for i in range(1, 100):
            tail = "~%d" % i
            short = (stem[:8 - len(tail)] + tail).ljust(8).encode() + ext.replace(".", "")[:3].ljust(3).encode()
            if short not in used:
                break
        total = 0
        for c in short:
            total = ((total >> 1) + (total << 7) + c) & 0xFF
        rows, text = [], [ord(c) for c in name] + [0]
        text += [0xFFFF] * (-len(text) % 13)
        if len(name) % 13 == 0:
            text = text[:len(name)]
        for k in range(len(text) // 13):
            e = bytearray(32)
            e[0], e[11], e[13] = k + 1 | (0x40 if k == len(text) // 13 - 1 else 0), 0x0F, total
            for i, c in zip(LFN_AT, text[13 * k:]):
                struct.pack_into("<H", e, i, c)
            rows.insert(0, bytes(e))
        rows.append(short + bytes([attr]) + bytes(14) + struct.pack("<HI", cluster, size))
        free = []
        for b in place:
            for o in range(b * BLK, b * BLK + BLK, 32):
                free = free + [o] if self.d.f[o] in (0, 0xE5) else []
                if len(free) == len(rows):
                    return self.patch(dict(zip(free, rows)))
        if not folder:
            raise OSError(28)                     # the root folder has a fixed size
        new = self.take(1)[0]
        self.d.write(self.d.block(new), bytes(BLK))
        self.tie([self.d.chain(folder)[-1], new])
        self.add(self.blocks(folder), folder, name, attr, cluster, size)

    def drop(self, e, chain=True):
        self.patch({o: b"\xe5" for o in e[4]})
        if chain and e[2]:
            self.d.link([(c, 0) for c in self.d.chain(e[2])])

    def remove(self, p):
        place, _, name = self.split(p)
        e = self.find(place, name)
        if e[1] & 0x10:
            raise OSError(21)
        self.drop(e)

    def rmdir(self, p):
        place, _, name = self.split(p)
        e = self.find(place, name)
        if list(self.scan(self.blocks(e[2]))):
            raise OSError(13)
        self.drop(e)

    def mkdir(self, p):
        place, cl, name = self.split(p)
        new = self.take(1)[0]
        dots = b"".join(x.ljust(11).encode() + b"\x10" + bytes(14) + struct.pack("<HI", c, 0) for x, c in ((".", new), ("..", cl)))
        self.tie([new])
        self.d.write(self.d.block(new), dots)
        self.add(place, cl, name, 0x10, new, 0)

    def rename(self, a, b):
        place, cl, name = self.split(a)
        e = self.find(place, name)
        to, tcl, tname = self.split(b)
        try:
            old = self.find(to, tname)
            if old[1] & 0x10:
                raise OSError(17)
            self.drop(old)
        except OSError as err:
            if err.args[0] != 2:
                raise
        self.add(to, tcl, tname, e[1], e[2], e[3])
        self.drop(e, chain=False)

    def statvfs(self, p):
        return (BLK, BLK, self.d.clusters, sum(self.d.get(c) == 0 for c in range(2, self.d.clusters + 2)))

    def sync(self):
        pass

    def bytes(self, p):
        place, _, name = self.split(p)
        e = self.find(place, name)
        if e[1] & 0x10:
            raise OSError(21)
        return b"".join(bytes(self.d.f[self.d.block(c) * BLK:][:BLK]) for c in (self.d.chain(e[2], e[3]) if e[3] else []))[:e[3]]

    def open(self, p, mode="r"):
        if "w" not in mode:
            data = self.bytes(p)
            return io.BytesIO(data) if "b" in mode else io.StringIO(data.decode())
        place, cl, name = self.split(p)
        try:
            self.drop(self.find(place, name))
        except OSError as err:
            if err.args[0] != 2:
                raise
        self.add(place, cl, name, 0x20, 0, 0)
        fat = self

        class File(io.BytesIO):
            def write(self, data):
                return io.BytesIO.write(self, data if isinstance(data, (bytes, bytearray)) else data.encode())

            def __exit__(self, *exc):
                if exc[0] is not None:
                    return
                data = self.getvalue()
                if not data:
                    return
                chain = fat.take(-(-len(data) // BLK))
                for i, c in enumerate(chain):
                    fat.d.write(fat.d.block(c), data[i * BLK:(i + 1) * BLK])
                fat.tie(chain)
                fat.patch({fat.find(fat.split(p)[0], name)[4][-1] + 26: struct.pack("<HI", chain[0], len(data))})
        return File()


# -- the brain's own code on it
class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


for n in ("busio", "board", "digitalio"):
    sys.modules[n] = types.ModuleType(n)
sys.modules["microcontroller"] = types.ModuleType("microcontroller")
sys.modules["microcontroller"].__dict__.update(nvm=bytearray(4096), cpu=types.SimpleNamespace(uid=bytes(4)), Pin=type("Pin", (), {}))
import noknok as nk                # noqa: E402
import noknok_install as ni        # noqa: E402

nk._print = lambda *a, **k: None
nk.writable = type("Window", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: False})
ni._mpy_header = lambda: None
import time                        # noqa: E402
time.sleep = lambda s: None
import gc                          # noqa: E402
gc.collect = lambda *a: 0          # most of the test's time


def product(seed, n):
    """Files named like those of the Smart Alarm Maxi: long names, two .mpy, data."""
    files = {"product.py": (b"# product %d\n" % seed) * n, "smart_alarm_view.mpy": b"C\x06" + bytes([seed]) * 5000,
             "smart_alarm_data.json": b'{"n": %d}\n' % seed * 60, "helper.py": b"X = %d\n" % seed * 200}
    plan = [{"dest": d, "url": "https://x.invalid/%d/%s" % (seed, d), "size": len(b), "required": True,
             "sha256": hashlib.new("sha256", b).hexdigest()} for d, b in files.items()]
    return files, plan, "https://x.invalid/%d.json" % seed


A, B, C = product(1, 400), product(2, 500), product(3, 300)
SERVED = {e["url"]: p[0][e["dest"]] for p in (A, B, C) for e in p[1]}


class Session:
    def get(self, url, timeout=0):
        body = SERVED[url]
        return types.SimpleNamespace(status_code=200, headers={"content-length": str(len(body))}, close=lambda: None,
                                     iter_content=lambda chunk_size: [body[i:i + chunk_size] for i in range(0, len(body), chunk_size)])


log = []


def start(img, cut=None, seed=1):
    """A brain with this drive, just powered on."""
    fs = Fat(Drive(img, cut, seed))
    for m in (nk, ni):
        m.os, m.open = fs, fs.open
    del log[:]
    return fs


def install(p):
    return ni.install(Session(), [dict(e) for e in p[1]], p[2], log.append)


def whole(p):
    """Product p is the one that runs, every file as in its manifest."""
    rec = ni.record() or {}
    try:
        return rec.get("src") == p[2] and all(ni.os.bytes("%s/%s" % (ni.SLOTS[rec["n"]], f)) == b for f, b in p[0].items())
    except OSError:
        return False


WIFI = b'{"ssid": "x", "password": "sealed"}'


def wifi_kept(fs):
    try:
        return fs.bytes("/data/wifi.json") == WIFI
    except OSError:
        return False


def old_wipe(folder, log):
    """What install() did before DEV-512."""
    for x in ni.os.listdir(folder):
        ni.os.stat(folder + "/" + x)
    ni._wipe(folder)


def old_aside(folder, why, log):
    pass


new_empty, new_aside = ni._empty, ni._aside
def damage(img, folder):
    """The folder with one SMART_~1.MP] and five ?, as on the real brain. (drive, offset of its block)"""
    d = Drive(img)
    f = Fat(d)
    first = f.blocks(f.find(f.split(folder)[0], folder.rpartition("/")[2])[2])[0] * BLK
    d.f[first + 64:first + 96] = b"SMART_~1MP]\x20" + bytes(14) + struct.pack("<HI", 40, 5000)
    for i in range(5):
        d.f[first + 96 + 32 * i:first + 128 + 32 * i] = b"\xff" * 11 + b"\x20" + b"\xff" * 20
    d.f[first + 256:first + BLK] = bytes(BLK - 256)
    return bytes(d.f), first


if HURT:
    with open(HURT[0], "rb") as fh:
        hurt, first = damage(fh.read(), "/data/p" + HURT[1])
    first -= first % SEC
    with open(HURT[2], "wb") as fh:
        fh.write(hurt[first:first + SEC])
    print("write to 0x%X; p%s: %s" % (0x103A3000 + first, HURT[1], start(hurt).listdir("/data/p" + HURT[1])))
    sys.exit()


def real_brain(path):
    with open(path, "rb") as fh:
        flash = fh.read()
    at = [o for o in range(0, len(flash), SEC) if flash[o + 510:o + 512] == b"\x55\xaa" and flash[o] in (0xEB, 0xE9)
          and flash[o + 11:o + 14] == b"\x00\x02\x01" and flash[o + 16] == 1]
    print("drives found at", [hex(o) for o in at])
    img = flash[at[-1]:]

    def names(fs):
        return {f: fs.listdir("/data/" + f) for f in sorted(fs.listdir("/data")) if f[:2] in ("p0", "p1") or f.startswith("bad")}
    fs = start(img)
    print("before:", names(fs), "free KB", fs.statvfs("/")[3] // 2)
    hurt = [n for n in (0, 1) if any(x in "?" or not x.isascii() or "]" in x for x in fs.listdir(ni.SLOTS[n]))]
    other = 1 - hurt[0]
    running = {f: fs.bytes(ni.SLOTS[other] + "/" + f) for f in fs.listdir(ni.SLOTS[other])}
    wifi = fs.bytes("/data/wifi.json")
    for how, e, a_ in (("before the fix", old_wipe, old_aside), ("now", new_empty, new_aside)):
        ni._empty, ni._aside = e, a_
        nk.store().set(ni.SLOT_KEY, {"n": other, "src": "https://x.invalid/installed.json", "crc": {}})
        fs = start(img)
        r = install(C)
        print(how + ":", r, log[-1:] if r[0] else "")
    same = all(fs.bytes(ni.SLOTS[other] + "/" + f) == b for f, b in running.items())
    print("after:", names(fs), "free KB", fs.statvfs("/")[3] // 2)
    check("the real damaged drive: the install works", r[0] and whole(C))
    check("...WiFi file and the product in the other folder unchanged", same and fs.bytes("/data/wifi.json") == wifi)
    check("...two more switches", install(A)[0] and whole(A) and install(B)[0] and whole(B) and fs.bytes("/data/wifi.json") == wifi)
    print("RESULT", "FAIL %d" % bad if bad else "PASS")
    sys.exit(bool(bad))


if FLASH:
    real_brain(FLASH)


def ready(filler):
    """A in p0, B runs from p1. filler: blocks of another file before them, so that the folders lie elsewhere
    in their 4 KB sector."""
    nk.store().delete(ni.SLOT_KEY)
    fs = start(bytes(image(372 * 1024, {"settings.toml": b"X = 1\n", "data": {
        "wifi.json": WIFI, "fw_knob.bin": bytes(range(256)) * 40, "fw_x.bin": bytes(BLK * filler)}})))
    fs.mkdir("/data/p0")
    for i in range(4):                           # blocks nobody uses next to the folder
        fs.d.last += 1
    assert install(A)[0] and install(B)[0] and ni.record()["n"] == 1
    return bytes(fs.d.f)


READY = ready(1)
REC = dict(ni.record())

print("1. the folder as measured on a real brain")
hurt = damage(READY, "/data/p0")[0]
fs = start(hurt)
check("the model lists it as the brain did", ni.os.listdir("/data/p0") == ["SMART_~1.MP]"] + ["?"] * 5, ni.os.listdir("/data/p0"))
ni._empty, ni._aside = old_wipe, old_aside
results = [install(C) for _ in range(3)]
check("before: every install fails with the error of the real brain", all(r == (False, "cannot write: OSError(2,)") or
      (not r[0] and "cannot write" in r[1] and "2" in r[1]) for r in results) and whole(B), results)
ni._empty, ni._aside = new_empty, new_aside
fs = start(hurt)
r = install(C)
check("now: the first install works", r[0] and whole(C), (r, log))
check("...from a new, clean p0; the damaged folder is put aside", sorted(fs.listdir("/data/p0")) == sorted(list(C[0]) + [ni.KEPT])
      and "bad0" in fs.listdir("/data") and "?" in fs.listdir("/data/bad0"), fs.listdir("/data"))
check("...WiFi file kept, one line in the log", wifi_kept(fs) and sum("put aside" in x for x in log) == 1, log)
check("...the drive check knows: the drive is made new when no product is left", ni.drive_damaged() is not None)
check("...the next two installs as well, nothing more is put aside", install(A)[0] and whole(A) and install(B)[0] and whole(B)
      and "bad1" not in fs.listdir("/data"))
d = Drive(bytes(fs.d.f))
p = Fat(d)
first = p.blocks(p.find(p.split("/data/p1")[0], "p1")[2])[0] * BLK
d.f[first + 64:first + BLK] = b"\xff" * (BLK - 64)
nk.store().set(ni.SLOT_KEY, dict(ni.record(), n=0))
fs = start(bytes(d.f))
check("a second damaged folder gets the next name", install(C)[0] and whole(C) and {"bad0", "bad1"} <= set(fs.listdir("/data")), fs.listdir("/data"))

# the first entry is 0 (= end of the folder), damaged entries behind it
d = Drive(hurt)
c = Fat(d)
first = c.blocks(c.find(c.split("/data/p0")[0], "p0")[2])[0] * BLK
d.f[first:first + 32] = bytes(32)
nk.store().set(ni.SLOT_KEY, REC)
fs = start(bytes(d.f))
looks_empty = fs.listdir("/data/p0") == []
r = install(C)
check("a folder that looks empty, but new files vanish in it: put aside", looks_empty and not r[0] and ni.LOST in r[1]
      and whole(B) and fs.listdir("/data/p0") == [], (r, log))
check("...the next try (the brain makes three) works", install(C)[0] and whole(C) and wifi_kept(fs), log)

# the folder's own chain is gone: it is there, but cannot even be listed
d = Drive(READY)
c = Fat(d).find(Fat(d).split("/data/p0")[0], "p0")[2]
d.link([(c, 1)])
nk.store().set(ni.SLOT_KEY, REC)
fs = start(bytes(d.f))
r = install(C)
check("a folder that cannot be listed: put aside, the install works", r[0] and whole(C) and wifi_kept(fs), (r, log))

print("2. a power cut in every write of an install")
count, blocked, stuck, writes = {"cuts": 0, "other files hit": 0, "folder damaged": 0}, 0, [], 0
for filler in LAYOUTS:
    img0 = ready(filler)
    fs = start(img0)
    assert install(C)[0]
    writes = fs.d.writes
    for mode in MODES:
        for n in range(1, writes + 1):
            nk.store().set(ni.SLOT_KEY, REC)
            fs = start(img0, (n, mode), n)
            try:
                install(C)
                continue
            except Cut:
                count["cuts"] += 1
            img = bytes(fs.d.f)
            fs = start(img)
            if not fs.d.mounts():
                count["other files hit"] += 1
                continue
            try:
                fine = whole(B) and wifi_kept(fs) and {"p0", "p1"} <= set(fs.listdir("/data"))
            except OSError:
                fine = False
            if not fine:                              # the running product, /data or the WiFi: other repairs (DEV-437, DEV-443)
                count["other files hit"] += 1
                continue
            ni._empty, ni._aside = old_wipe, old_aside                      # control: the same drive before DEV-512
            try:
                blocked += not any(install(A)[0] for _ in range(3))
            except OSError:
                blocked += 1
            ni._empty, ni._aside = new_empty, new_aside
            nk.store().set(ni.SLOT_KEY, REC)
            fs = start(img)
            tries = 0
            try:
                while tries < 3 and not whole(A):     # noknok_update.attempt: three attempts
                    tries += 1
                    install(A)
                put = any("put aside" in x for x in log)
                count["folder damaged"] += put
                if not (whole(A) and install(C)[0] and whole(C) and wifi_kept(fs)):
                    stuck.append((filler, mode, n, tries, log[-3:]))
            except OSError as err:
                stuck.append((filler, mode, n, tries, repr(err)))
print("     layouts %s, %d writes each, %s, blocked before the fix: %d" % (LAYOUTS, writes, count, blocked))
check("the control: some of these cuts blocked every later install", blocked > 0)
check("now: after every cut the next product switches work, WiFi kept", not stuck, (len(stuck), stuck[:3]))

print("3. a folder in order")
nk.store().set(ni.SLOT_KEY, REC)
fs = start(READY)
with fs.open("/data/p0/notes.txt", "wb") as fh:
    fh.write(b"mine")
fs.mkdir("/data/p0/sub")
check("a maker's file and folder are deleted as before, nothing is put aside", install(C)[0] and whole(C)
      and sorted(fs.listdir("/data/p0")) == sorted(list(C[0]) + [ni.KEPT]) and "bad0" not in fs.listdir("/data"))
nk.store().set(ni.SLOT_KEY, REC)
fs = start(READY)
fs.rename("/data/p0", "/data/gone")
check("a missing folder is made", install(C)[0] and whole(C) and "bad0" not in fs.listdir("/data"))


def locked(*a):
    raise OSError(30)


nk.store().set(ni.SLOT_KEY, REC)
fs = start(READY)
fs.remove = fs.rename = fs.mkdir = locked
r = install(C)
check("drive read-only: said so, nothing changed", not r[0] and "read-only" in r[1] and bytes(fs.d.f) == READY and whole(B), r)

print("RESULT", "FAIL %d" % bad if bad else "PASS")
sys.exit(bool(bad))
