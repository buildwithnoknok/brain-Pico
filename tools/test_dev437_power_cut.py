#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev437_power_cut.py - DEV-437, host simulation (no hardware): a power cut while a product is installed.
#   python -I tools/test_dev437_power_cut.py
#
# CircuitPython's drive on RP2 changes a 512-byte block by erasing and writing back the whole 4 KB
# flash sector around it, so a power cut damages the 7 neighbours too, whoever owns them. This test
# builds a real FAT image, replays the writes of an install and cuts the power in every one of them,
# in four ways:
#   early   the erase had just begun: bits fall to 0 from the start of the sector, fading out
#           (the pattern measured on the damaged bench brain)
#   zeros   the whole sector is 0, before the erase itself
#   erased  the sector is erased, nothing written back
#   half    the first half is written back
# 1. brain software on the drive: shows that files the install never touches get damaged
# 2. brain software in the image: after every cut the brain either has its product and settings intact,
#    or NOTICES the damage (boot.py, noknok_install.damaged(), CircuitPython's own format)
# 3. the repairs themselves: product missing -> download, broken drive -> made new once
# It is a model of FatFs (next free cluster, one FAT copy), not FatFs itself; the bench run on a real
# brain is a test of the QA catalog.
import os
import random
import struct
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path[:0] = [SW, os.path.join(HERE, "image")]
import build_brain_uf2 as uf2      # noqa: E402
import freeze_set                  # noqa: E402

SEC, BLK = 4096, 512
MODES = ("early", "zeros", "erased", "half")
bad = 0


def check(what, ok, extra=""):
    global bad
    print("  %-92s %s %s" % (what, "PASS" if ok else "FAIL", "" if ok else extra))
    bad += not ok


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


def text(seed, n):
    r = random.Random(seed)
    return ("# product file %d\n" % seed + "".join(r.choice("abcdefgh =()\n") for _ in range(n))).encode()[:n]


P0 = {"product.py": text(1, 9000), "helper.py": text(2, 3100), "data.json": b'{"stops": [1, 2, 3]}\n'}
P1 = {"product.py": text(3, 8000), "colors.py": text(4, 2900)}
WIFI = b'{"ssid": "test", "password": "sealed"}'


def install(d):
    """What noknok_install does to the drive: slot p1 is filled, file by file."""
    for name in P1:
        d.save("/data/p1/" + name, P1[name])


# -- 1. brain software on the drive --------------------------------------------------------
print("1. brain software on the drive")
prog = {f: open(os.path.join(SW, f), "rb").read()[:12000] for f in sorted(os.listdir(SW))
        if f.startswith("noknok") and f.endswith(".py")}
start = Drive(image(2560 * 1024 - SEC, dict(prog, data={"p0": P0, "p1": {n: b"" for n in P1}})))
lost, cuts, pairs, whole_img = {}, 0, 0, bytes(start.f)
for hole in sorted(prog, key=lambda n: len(prog[n]))[:12]:   # an earlier update replaced this file: a hole
    start = Drive(whole_img)
    start.free("/" + hole)
    base = start.files()
    probe = Drive(start.f)
    install(probe)
    cuts += probe.writes
    for n in range(1, probe.writes + 1):
        d = Drive(start.f, (n, "early"))
        try:
            install(d)
        except Cut:
            pass
        now = d.files()
        hurt = [p for p in base if p.startswith("/noknok") and base[p] != now.get(p)]
        pairs += len(hurt) > 1
        for p in hurt:
            lost.setdefault(p, []).append((hole, n))
check("cuts during an install damage program files the install never writes: %d of %d cuts, %s"
      % (len({n for v in lost.values() for n in v}), cuts, ", ".join(sorted(lost))[:60]), lost)
check("...also two files that lie next to each other in ONE cut (as measured)",
      pairs > 0)

# -- the brain's own code on a folder ------------------------------------------------------
class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


def stub(name, **kw):
    m = types.ModuleType(name)
    m.__dict__.update(kw)
    sys.modules[name] = m
    return m


for n in ("busio", "board", "digitalio", "socketpool", "ssl"):
    stub(n)
nvm = bytearray(4096)
stub("microcontroller", nvm=nvm, cpu=types.SimpleNamespace(uid=bytes(4)))
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=_Any())
stub("adafruit_requests", Session=_Any)
stub("adafruit_connection_manager", get_radio_socketpool=_Any, get_radio_ssl_context=_Any,
     connection_manager_close_all=_Any)
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")
import noknok as nk                # noqa: E402
import noknok_install as ni        # noqa: E402
if not hasattr(os, "statvfs"):     # Windows
    os.statvfs = lambda p: (512, 512, 700, 400)

nk._print = lambda *a, **k: None
tmp = tempfile.TemporaryDirectory()
IMAGE = {}
for board in ("pico2w", "zero"):
    frozen = os.path.join(tmp.name, board)
    freeze_set.make(board, frozen)
    IMAGE[board] = types.ModuleType("noknok_image")
    exec(open(os.path.join(frozen, "noknok_image.py")).read(), IMAGE[board].__dict__)
im = SETTINGS = None
BOOT = compile(open(os.path.join(SW, "boot.py"), encoding="utf-8").read(), "boot.py", "exec")


def boot(settings, unreadable=False, locked=False, old_copy=None):
    """Run the real boot.py; the settings file afterwards. unreadable: the file is there, reading fails.
    locked: nothing can be written; returns whether the drive was hidden."""
    old, real = os.getcwd(), os.getenv
    with tempfile.TemporaryDirectory() as t:
        os.chdir(t)
        try:
            if settings is not None:
                open("settings.toml", "wb").write(settings)
            if old_copy is not None:
                open("settings.old", "wb").write(old_copy)

            def getenv(k, default=None):
                for ln in open("settings.toml", "rb").read().split(b"\n") if os.path.exists("settings.toml") else ():
                    a, eq, b = ln.partition(b"=")
                    if eq and a.strip() == k.encode():
                        return b.strip().strip(b'"').decode()
                return default
            stub("storage", disable_usb_drive=lambda: None, remount=lambda *a, **k: None)
            stub("noknok_board", usb_host_at_boot=lambda: None)
            calls = []
            sys.modules["storage"].disable_usb_drive = lambda: calls.append("hide")
            sys.modules["noknok_image"] = im
            os.getenv = getenv
            env = {"__name__": "__main__"}
            if locked:
                def refuse(path, mode="r"):
                    if "w" in mode:
                        raise OSError(5)
                    return open(path, mode)
                env["open"] = refuse
            if unreadable:
                def broken(path, mode="r"):
                    if "r" in mode:
                        raise OSError(5)
                    return open(path, mode)
                env["open"] = broken
            out, sys.stdout = sys.stdout, open(os.devnull, "w")
            try:
                exec(BOOT, env)
            finally:
                sys.stdout.close()
                sys.stdout = out
            if locked:
                return bool(calls)
            if old_copy is not None:
                return open("settings.old", "rb").read()
            return open("settings.toml", "rb").read().replace(b"\r\n", b"\n")   # Windows writes CRLF
        finally:
            os.getenv = real
            os.chdir(old)


# -- 2. brain software in the image --------------------------------------------------------


def crc_of(files):
    return {n: ni._crc(files[n]) for n in files}


def slot_says(d):
    """noknok_install.damaged() on the slot as this drive holds it."""
    with tempfile.TemporaryDirectory() as t:
        for p, body in d.files().items():
            if p.startswith("/data/p0/") and all(c.isalnum() or c in "._" for c in p[9:]):
                if body is None:
                    return "unreadable"
                open(os.path.join(t, p[9:]), "wb").write(body)
        ni.SLOTS = (t, t)
        return ni.damaged({"n": 0, "crc": crc_of(P0)})


# The ESP32-S3 port does the same with every block (ports/espressif/supervisor/internal_flash.c: read 4 KB, erase, write).
for board, title, size_kb in (("pico2w", "Pico 2 W", 372), ("zero", "ESP32-S3-Zero", 320)):
    print("2. brain software in the image: %s, drive %d KB" % (title, size_kb))
    im = IMAGE[board]
    SETTINGS = im.SETTINGS.encode()
    start = Drive(image(size_kb * 1024, {"settings.toml": SETTINGS, "boot_out.txt": b"x" * 200, "data": {
        "wifi.json": WIFI, "p0": P0, "p1": {n: b"" for n in P1}, "fw": {"knob.bin": bytes(range(256)) * 40}}}))
    check("the untouched drive: slot in order, settings kept", slot_says(start) is None
          and boot(start.read("/settings.toml")) == SETTINGS)
    probe = Drive(start.f)
    install(probe)
    seen = {"format": 0, "slot": 0, "settings": 0, "nothing": 0}
    missed = []
    for mode in MODES:
        for n in range(1, probe.writes + 1):
            d = Drive(start.f, (n, mode), seed=n)
            try:
                install(d)
            except Cut:
                pass
            if not d.mounts():
                seen["format"] += 1
                continue
            whole = all(d.read("/data/p0/" + f) == P0[f] for f in P0)
            found = slot_says(d) is not None
            s = d.read("/settings.toml")
            fixed = boot(s)
            seen["slot"] += found
            seen["settings"] += s != SETTINGS
            seen["nothing"] += whole and s == SETTINGS
            if found == whole or fixed != SETTINGS:
                missed.append((mode, n, whole, found, fixed == SETTINGS))
    print("     %d cuts: %s" % (len(MODES) * probe.writes, seen))
    check("no cut leaves a damaged product or damaged settings unnoticed", not missed, missed[:5])
    miss = [(o, b) for o in range(0, len(SETTINGS), 256) for b in (b"\0", b"\xff")
            if boot(SETTINGS[:o] + b * len(SETTINGS[o:o + 256]) + SETTINGS[o + 256:]) != SETTINGS]
    check("settings.toml is there but cannot be read (broken FAT): replaced", boot(b"X = 1\n" + SETTINGS, True) == SETTINGS)
    check("settings.toml damaged in one place, the rest readable: replaced", not miss, miss)
    for name in ("settings.toml", "data/p0/product.py", "data/p0/helper.py", "data/p0/data.json"):
        c, size, _ = start.tree()["/" + name]
        first = {start.block(x) * BLK // SEC for x in start.chain(c, size)}
        miss = []
        for sector in sorted(first):                    # also sectors this install did not happen to touch
            for mode in MODES:
                d = Drive(start.f)
                o = sector * SEC
                d.f[o:o + SEC] = d.broken(d.f[o:o + SEC], d.f[o:o + SEC], mode)
                s = d.read("/settings.toml")
                whole = all(d.read("/data/p0/" + f) == P0[f] for f in P0)
                if boot(s) != SETTINGS or (slot_says(d) is None) != whole:
                    miss.append((sector, mode))
        check("every sector of %s broken, 4 ways: noticed" % name, not miss, miss)

# -- 3. the repairs ------------------------------------------------------------------------
print("3. the repairs")
code = compile(open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read(), "noknok_main.py", "exec")
env = {"__name__": "code_under_test"}
exec(code, env)
lines, erased, order = [], [], []
env["log"] = env["event"] = lines.append
env["_release_conductor"] = lambda: None
root = tempfile.mkdtemp(dir=tmp.name).replace("\\", "/")
nk.DATA_DIR = root
env["WIFI_CREDENTIALS_FILE"], env["_LEGACY_WIFI_FILE"] = root + "/wifi.json", root + "/old_wifi.json"   # not the PC's own /data
ni.SLOTS = (root + "/p0", root + "/p1")
os.mkdir(root + "/p0")
for f in P0:
    open(root + "/p0/" + f, "wb").write(P0[f])
URL = "https://example.invalid/m.json"
creds = {"ssid": "x", "manifest_url": URL}
own = [True]
nk.own_image = lambda: own[0]
nk.usb_drive_visible = lambda: False
settings = {}
nk.env = lambda k, default=None: settings.get(k, default)


def script(crc=crc_of(P0)):
    env["_slot_seen"] = None                        # a new start
    nk.store().set("pslot", dict({"n": 0, "src": URL}, **({"crc": crc} if crc else {})))
    return env["product_script_path"](creds)


check("product in order: runs", script() == root + "/p0/product.py")
with open(root + "/p0/helper.py", "r+b") as fh:
    fh.seek(2048)
    fh.write(b"\0" * 300)
check("a helper file is damaged: the product counts as missing (= downloaded again)", script() is None)
check("...one line in the log", sum("downloaded again" in x for x in lines) == 1, lines)
settings["NOKNOK_SLOT_CHECK"] = "0"
check("NOKNOK_SLOT_CHECK = 0: runs (bench, edited files)", script() is not None)
settings.clear()
check("installed by older software, no checksum: runs", script(None) is not None)
own[0] = False
check("brain software on the drive: not checked, as before", script() is not None)
own[0] = True

own_file = b"# my brain\nNOKNOK_USB_DRIVE = 1\nNOKNOK_I2C_SDA = \"GP8\"\n"
for what, extra in (("plain", b""), ("umlaut in UTF-8", "# K\u00fcche\n".encode()), ("umlaut in ANSI", b"# K\xfcche\n"),
                    ("form feed", b"# a\x0cb\n"), ("Windows line ends", b"# a\r\n")):
    check("a maker's settings.toml stays: %s" % what, boot(own_file + extra) == (own_file + extra).replace(b"\r\n", b"\n"))
check("the first settings.old is never overwritten", boot(own_file + bytes(9), old_copy=b"mine") == b"mine")
check("no settings and none can be written: the drive is hidden all the same", boot(None, locked=True) is True)

# a maker's changes in the slot
for f in P0:
    open(root + "/p0/" + f, "wb").write(P0[f])
open(root + "/p0/notes.txt", "w").write("x")
os.mkdir(root + "/p0/sub")
check("one more file and a folder in the slot: runs", script() is not None)
os.mkdir(root + "/p1")
os.mkdir(root + "/p1/lib")
open(root + "/p1/lib/a.py", "w").write("x")
ni._wipe(root + "/p1")
check("a maker's folder in the free slot is removed", os.listdir(root + "/p1") == [])
open(root + "/p0/product.py", "ab").write(b"# mine\n")
nk.usb_drive_visible = lambda: True
check("product.py edited, drive visible to a PC: runs", script() is not None)
nk.usb_drive_visible = lambda: False
check("...drive hidden: damaged", script() is None)

# the drive is made new
stub("storage", erase_filesystem=lambda: erased.append(1))
sealed = {"ssid": "x", "password": "p", "manifest_url": URL}
env["sec"] = types.SimpleNamespace(opened=lambda s: s, is_plain=lambda s: False)
real_renew = env["_renew_drive"]
WIFI_KEY = env["WIFI_STORE_KEY"]
nvm[28] = 0xFF                                      # an unused byte


def restart():
    env["_drive_seen_now"] = False
    env["_slot_seen"] = None
    env["_drive_boot"]()


def renew():
    return real_renew("drive fault", lambda: order.append(len(erased)))


nk.store().delete(WIFI_KEY)
nk.remove(root + "/wifi.json")
renew(), restart(), renew()
check("broken drive, WiFi data only on the drive: not made new", not erased and nvm[28] == 0xFF)
nk.store().set(WIFI_KEY, sealed)
own[0] = False
renew(), restart(), renew()
check("broken drive, brain software on it: not made new", not erased)
own[0] = True
for f in P0:
    open(root + "/p0/" + f, "wb").write(P0[f])
restart(), renew(), restart(), renew()
check("broken drive, but the installed product is in order: not made new", not erased and nvm[28] == 0xFF)
open(root + "/p0/product.py", "ab").write(b"\0")
restart(), renew(), renew()
check("fault seen in one start only: not made new", not erased and nvm[28] == env["DRIVE_SEEN"])
restart(), renew()
check("seen again after a restart: made new, the attempt given back before", erased == [1] and order == [0])
restart()                                           # /data is still there: the power went before the format
check("a power cut before the format does not use up the one try", nvm[28] == env["DRIVE_SEEN_2"])
renew()
keep, nk.DATA_DIR = nk.DATA_DIR, root + "/gone"      # now the drive is new
restart()
nk.DATA_DIR = keep
renew(), restart(), renew()
check("...once it is new: not a second time", erased == [1, 1] and nvm[28] == env["DRIVE_RENEWED"])
env["_drive_ok"]()
renew(), restart(), renew()
check("...again possible after an install that worked", erased == [1, 1, 1])
env["_drive_ok"]()
for _ in range(8):                                  # worn-out flash: the format changes nothing
    restart(), renew()
check("a format without effect: two times, then never again", len(erased) == 5 and nvm[28] == env["DRIVE_RENEWED"], (len(erased), nvm[28]))
env["_drive_ok"]()
nvm[29] = 0xFF
check("failed downloads: 1, 2, 4, 8, 16 h, then once a day", [env["_failed_wait_s"]() // 3600 for _ in range(7)] == [1, 2, 4, 8, 16, 24, 24])
env["_drive_ok"]()
check("...from the start after an install", env["_failed_wait_s"]() == 3600)

# too little room: the firmware cache goes first
for n in ("fw_knob.bin", "fw_knob.json"):
    open(root + "/" + n, "w").write("x")
ni._make_room(1000, lambda *a: None)
kept = os.path.exists(root + "/fw_knob.bin")
ni._make_room(400 * 512, lambda *a: None)
check("little room: the module firmware cache is deleted, only then", kept and not os.path.exists(root + "/fw_knob.bin")
      and os.path.exists(root + "/p0/product.py"))

import noknok_update as nu         # noqa: E402
env.update(_heal_writes=lambda **k: True, install_product=lambda *a: False,
           _install_why=("product.py: %s, cannot write: OSError(28,)" % ni.DRIVE, None, None))
nk.store().set("inst", {"src": URL, "n": 2})
tries = []
env["_renew_drive"] = lambda why, before: (before(), tries.append(nk.store().get("inst")["n"]))
nu.attempt(env, URL)
check("a drive fault in the third attempt: made new, one attempt is left after the restart", tries == [2], tries)

# the drive is asked, never the error of a download
class FakeOs:
    """os with the brain's drive: root = `root`; full = free blocks, fault = errno of every write."""
    def __init__(self, free=400, extra=0, fault=None, loop=False):
        self.free, self.extra, self.fault, self.loop = free, extra, fault, loop
    def __getattr__(self, n): return getattr(os, n)
    def path(self, p): return p if p.startswith(root) else root + p
    def listdir(self, p): return ["again"] if self.loop else os.listdir(self.path(p))
    def stat(self, p): return (0x4000,) + (0,) * 6 if self.loop else os.stat(self.path(p))
    def statvfs(self, p):
        used = sum(-(-os.path.getsize(os.path.join(a, f)) // 512) for a, _, fs in os.walk(root) for f in fs)
        return (512, 512, used + self.extra + self.free, self.free)


def broken(**kw):
    ni.os = FakeOs(**kw)
    def op(path, mode="r"):
        if kw.get("fault") and "w" in mode:
            raise OSError(kw["fault"])
        return open(path, mode)
    ni.open = op
    try:
        return ni.drive_broken()
    finally:
        ni.os = os
        del ni.open


nk.writable = type("W", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: False})
check("a good drive is not broken (so errno 5 / 28 of a lost TLS connection never formats)", broken() is None, broken())
check("really full: not broken", broken(free=0, fault=28) is None)
check("read-only: not broken", broken(fault=30) is None)
check("full although 20 KB belong to no file: broken", "no file" in str(broken(free=10, extra=40)))
check("...with plenty of room left: not broken", broken(extra=40) is None)
check("writing fails with errno 5: broken", broken(fault=5) is not None)
for n in (2, 12, 13, 16, 22):
    check("errno %d: not broken" % n, broken(fault=n) is None)
check("folders that contain themselves: broken", broken(loop=True) is not None)
os.makedirs(root + "/deep" + "/d" * 20)
check("a maker's 20 folders in each other: not broken", broken() is None)
os.mkdir(root + "/many")
for i in range(420):
    open(root + "/many/f%d.txt" % i, "w").write("x")
check("a maker's 420 small files, also on a nearly full drive: not broken", broken() is None and broken(free=10) is None)
check("...a write error is still found", broken(fault=5) is not None)
check("the test file is gone afterwards", not os.path.exists(root + "/drive.tmp"))

ni.drive_broken = lambda: None
check("install: errno 5 with a good drive is no drive fault", ni.DRIVE not in ni._fs_reason(OSError(5)))


class Tls:
    n = 0
    def get(self, url, timeout=0):
        Tls.n += 1
        raise OSError(5)


import time                        # noqa: E402
real_sleep, time.sleep = time.sleep, lambda s: None
ok, why = ni._fetch_one(Tls(), {"dest": "a.py", "url": URL}, root, lambda *a: None)
check("a lost connection (errno 5) is tried 3 times and is no drive fault", not ok and Tls.n == 3 and ni.DRIVE not in why, why)
ni.drive_broken = lambda: "test"
Tls.n = 0
ok, why = ni._fetch_one(Tls(), {"dest": "a.py", "url": URL}, root, lambda *a: None)
check("...with a broken drive: drive fault at once", not ok and Tls.n == 1 and ni.DRIVE in why, why)

# the same for module firmware and the release record
renewed = []
env["_renew_drive"] = lambda why, before=None: renewed.append(why)
env["_cache_meta"] = lambda t: None
spec = {"knob": {"version": "1", "url": URL, "crc32": "0"}}
check("module firmware not saved, broken drive: made new", env["_refresh_cache"](Tls(), spec, {}) == ["knob"]
      and len(renewed) == 1 and "knob" in renewed[0], renewed)
ni.drive_broken = lambda: None
env["_refresh_cache"](Tls(), spec, {})
check("...good drive: only reported as failed", len(renewed) == 1)
class Slow:
    def get(self, url, timeout=0):
        raise OSError(116)
ni.drive_broken = lambda: "20 KB belong to no file"
env["_refresh_cache"](Slow(), spec, {})
check("...a timeout does not even ask the drive", len(renewed) == 1)
for f in P0:
    open(root + "/p0/" + f, "wb").write(P0[f])
own[0] = True
env["_renew_drive"], n = real_renew, len(erased)
for _ in range(3):
    restart()
    env["_refresh_cache"](Tls(), spec, {})
check("...lost space, but the installed product is in order: never made new", len(erased) == n and nvm[28] == 0)
env["_renew_drive"] = lambda why, before=None: renewed.append(why)
own[0], ni.drive_broken = False, lambda: "test"
env["_refresh_cache"](Tls(), spec, {})
check("...brain software on the drive: never made new", len(renewed) == 1)
time.sleep = real_sleep

print("RESULT", "FAIL %d" % bad if bad else "PASS")
sys.exit(bool(bad))
