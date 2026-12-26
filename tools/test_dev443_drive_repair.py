#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev443_drive_repair.py - DEV-443, host simulation (no hardware): a drive with damaged tables is repaired.
#   python -I tools/test_dev443_drive_repair.py [pico2w|zero]      (no argument: both boards)
#
# The real boot.py, noknok_main, noknok_install and noknok run on the drive model of fat_model.py.
# 1. drive_damaged(): against the model's own look at the tables, after a cut in every write of an install
# 2. the whole repair, start after start, with the power cut at every step of it (every flash write of
#    the format in four ways, every file write, every nvm write, every restart)
# 3. what must never make the drive new
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path[:0] = [SW, os.path.join(HERE, "image"), HERE]
import tempfile                    # noqa: E402
import freeze_set                  # noqa: E402
from fat_model import BLK, MODES, SEC, Cut, Drive, image      # noqa: E402

bad = 0


def check(what, ok, extra=""):
    global bad
    print("  %-96s %s %s" % (what, "PASS" if ok else "FAIL", "" if ok else extra))
    bad += not ok


class Power(BaseException):         # not an Exception: no "except Exception" of the brain may survive it
    """The plug is pulled."""


class Restart(BaseException):
    pass


class World:
    """The brain's flash and the counter of steps at which the power can go."""
    d = None                       # the Drive (tables and files of the damaged image)
    new = {}                       # files written since: {path: bytes}; folders: None
    cut = mode = None              # step number, way of the cut
    step = formats = own_formats = 0
    formatting = False


W = World()


def tick(what):
    W.step += 1
    if W.step == W.cut:
        W.cut = None
        raise Power(what)


class Nvm(bytearray):
    def __setitem__(self, i, v):
        tick("nvm")
        bytearray.__setitem__(self, i, v)


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


def stub(name, **kw):
    m = types.ModuleType(name)
    m.__dict__.update(kw)
    sys.modules[name] = m
    return m


# -- the drive as os / open of the brain
class FatOs:
    fail_once = fail_always = None             # path whose reading fails

    def __getattr__(self, n):
        return getattr(os, n)

    @staticmethod
    def norm(p):
        return "/" + p.strip("/")

    def folder(self, p):
        """{name: (is folder, cluster, size)} as the tables say."""
        d, blocks = W.d, range(W.d.root, W.d.data)
        for part in [x for x in p.split("/") if x]:
            hit = [e for e in d.entries(blocks) if e[0] == part and e[1]]
            if not hit:
                raise OSError(2)
            if not 2 <= hit[0][2] < d.clusters + 2:        # as FatFs does
                raise OSError(5)
            blocks = [d.block(c) for c in d.chain(hit[0][2])]
        return {n: (bool(f), c, size) for n, f, c, size, _ in d.entries(blocks)}

    def look(self, p):
        p = self.norm(p)
        if p == "/":
            return True, 0, 0
        if p in W.new:
            return W.new[p] is None, 0, len(W.new[p] or b"")
        up, _, name = p.rpartition("/")
        return self.folder(up)[name] if name in self.folder(up) else self.gone()

    @staticmethod
    def gone():
        raise OSError(2)

    def stat(self, p):
        f, _, size = self.look(p)
        return (0x4000 if f else 0x8000, 0, 0, 0, 0, 0, size)

    def listdir(self, p):
        p = self.norm(p)
        try:
            names = list(self.folder(p))
        except OSError:
            if p not in W.new:
                raise
            names = []
        up = p.rstrip("/") + "/"
        return names + [n[len(up):] for n in W.new if n.startswith(up) and "/" not in n[len(up):] and n[len(up):] not in names]

    def statvfs(self, p):
        d = W.d
        free = sum(d.get(c) == 0 for c in range(2, d.clusters + 2))
        return (BLK, BLK, d.clusters, free - sum(-(-len(b or b"") // BLK) for b in W.new.values()))

    def rename(self, a, b):
        tick("rename")
        W.new[self.norm(b)] = self.bytes(a)
        W.new.pop(self.norm(a), None)

    def remove(self, p):
        self.look(p)
        W.new.pop(self.norm(p), None)

    def mkdir(self, p):
        W.new[self.norm(p)] = None

    def sync(self):
        pass

    def getenv(self, k, default=None):
        try:
            data = self.bytes("settings.toml")
        except OSError:
            return default
        for ln in data.split(b"\n"):
            a, eq, b = ln.partition(b"=")
            if eq and a.strip() == k.encode():
                return b.strip().strip(b'"').decode("latin-1")
        return default

    def bytes(self, p):
        p = self.norm(p)
        if p == self.fail_always or p == self.fail_once:
            self.fail_once = None
            raise OSError(5)
        f, c, size = self.look(p)
        if f:
            raise OSError(21)
        if p in W.new:
            return W.new[p]
        d = W.d
        return b"".join(bytes(d.f[d.block(x) * BLK:(d.block(x) + 1) * BLK])
                        for x in (d.chain(c, size) if size else []))[:size]

    def open(self, p, mode="r"):
        import io
        if "w" not in mode and "a" not in mode:
            data = self.bytes(p)
            return io.BytesIO(data) if "b" in mode else io.StringIO(data.decode())
        old = self.bytes(p) if "a" in mode else b""
        fs, path = self, self.norm(p)

        class File(io.BytesIO):
            def __exit__(self, *a):
                fs.put(path, old + self.getvalue())

            def write(self, data):
                return io.BytesIO.write(self, data if isinstance(data, (bytes, bytearray)) else data.encode())
        return File()

    def put(self, path, data):
        try:
            tick("write " + path)
        except Power:                          # FatFs enters the size when it closes the file: an empty file.
            W.new[path] = b""                  # And the neighbours in one sector of the tables
            s = {"early": None, "zeros": None, "erased": 1, "half": 2}[W.mode]
            if s is not None:
                o = s * SEC
                W.d.f[o:o + SEC] = W.d.broken(W.d.f[o:o + SEC], W.d.f[o:o + SEC], W.mode)
            raise
        W.new[path] = data


fs = FatOs()
EMPTY = {}


def make_new(size, cuttable):
    """storage.erase_filesystem(): boot sector, FAT, root folder, then the first files."""
    W.formats += 1
    if size not in EMPTY:
        EMPTY[size] = bytes(image(size, {"boot_out.txt": b"", "code.py": b"", "settings.toml": b""}))
    new = EMPTY[size]
    if cuttable:
        for bl in range(W.d.data):
            if W.step + 1 == W.cut:
                W.d.cut, W.d.writes = (1, W.mode), 0
            W.step += 1
            try:
                W.d.write(bl, new[bl * BLK:(bl + 1) * BLK])
            except Cut:
                W.cut = W.d.cut = None
                W.new = {}
                raise Power("format, block %d" % bl)
    W.d, W.new = Drive(new), {}


def erase():
    tick("erase")
    W.own_formats += 1
    make_new(len(W.d.f), True)
    raise Restart


nvm = Nvm(4096)
for n in ("busio", "board", "digitalio", "socketpool", "ssl"):
    stub(n)
stub("microcontroller", nvm=nvm, cpu=types.SimpleNamespace(uid=bytes(4)), Pin=type("Pin", (), {}))
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=_Any())
stub("adafruit_requests", Session=_Any)
stub("adafruit_connection_manager", get_radio_socketpool=_Any, get_radio_ssl_context=_Any,
     connection_manager_close_all=_Any)
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")
import noknok as nk                # noqa: E402
import noknok_install as ni        # noqa: E402
nk._print = lambda *a, **k: None
nk.writable = type("Window", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: False})
stub("storage", erase_filesystem=erase, disable_usb_drive=lambda: None, remount=lambda *a, **k: None)
stub("noknok_board", usb_host_at_boot=lambda: None)
own, visible = [True], [False]
nk.own_image = lambda: own[0]
nk.usb_drive_visible = lambda: visible[0]
nk.hard_reset = lambda *a: restart()
env = {"__name__": "code_under_test"}
exec(compile(open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read(), "noknok_main.py", "exec"), env)
nk.env = lambda k, default=None: fs.getenv(k, default)
BOOT = compile(open(os.path.join(SW, "boot.py"), encoding="utf-8").read(), "boot.py", "exec")
log = []
env.update(log=log.append, event=log.append, _release_conductor=lambda: None, time=types.SimpleNamespace(sleep=lambda s: None),
           os=fs, open=fs.open, sec=types.SimpleNamespace(seal=lambda t: t, unseal=lambda t: t, opened=lambda s: s, is_plain=lambda s: False))
for m in (nk, ni):
    m.os, m.open = fs, fs.open


def restart():
    tick("restart")
    raise Restart


URL = "https://example.invalid/m.json"
WIFI = {"ssid": "x", "password": "sealed", "manifest_url": URL}
P0 = {"product.py": b"# product\n" * 900, "helper.py": b"# helper\n" * 300, "data.json": b"{}\n"}
CRC = {n: ni._crc(b) for n, b in P0.items()}
MAKER = b"# mine\nNOKNOK_USB_DRIVE = 0\nNOKNOK_I2C_SDA = \"GP8\"\nMY_PASSWORD = \"open-sesame\"\n"
MAKER_LINES = b"\n".join(MAKER.split(b"\n")[1:])


def start_image(size, settings):
    return image(size, {"settings.toml": settings, "boot_out.txt": b"x" * 200, "data": {
        "wifi.json": b'{"ssid": "x", "password": "sealed", "manifest_url": "%s"}' % URL.encode(), "p0": P0,
        "p1": {"old.py": b""}, "fw_knob.bin": bytes(range(256)) * 40}})


def begin(img, cut=None, mode="zeros", wifi=True):
    """A brain with this drive, its Store filled, nothing noticed yet."""
    W.d, W.new, W.cut, W.mode = Drive(img), {}, None, mode
    fs.fail_once = fs.fail_always = None
    own[0], visible[0] = True, False
    bytearray.__setitem__(nvm, slice(0, 4096), bytes(4096))
    nk._store = None
    for k, v in (("wifi", WIFI if wifi else None), ("pair", {"phone": 1}), ("pslot", {"n": 0, "src": URL, "crc": CRC})):
        if v is not None:
            nk.store().set(env["WIFI_STORE_KEY"] if k == "wifi" else k, v)
    W.step = W.formats = W.own_formats = 0
    W.cut = cut
    del log[:]


def one_start(install=True):
    """One start of the brain, online. True when the product is there and nothing is left to do."""
    if not W.d.mounts():
        make_new(len(W.d.f), False)            # CircuitPython does this by itself
    env.update(_drive_seen_now=False, _slot_seen=None, _seal_tried=False, _legacy_checked=False)
    nk._store = None                           # RAM is empty after a restart
    real = sys.modules["os"]
    sys.modules["os"], sys.modules["noknok_image"] = fs, im
    out, sys.stdout = sys.stdout, NULL
    try:
        exec(BOOT, {"__name__": "__main__", "open": fs.open})
    finally:
        sys.modules["os"], sys.stdout = real, out
    env["_drive_boot"]()
    nk.clean_tmp()
    env["_settings_back"]()
    creds = env["load_wifi_credentials"]()
    if creds is None:
        return False
    env["_check_damage"]()
    if env["product_script_exists"]():
        return True
    if install:
        for n, b in P0.items():
            nk.write_atomic("/data/p1/" + n, b)
        nk.store().set("pslot", {"n": 1, "src": URL, "crc": CRC})
        env["_drive_ok"]()
        restart()
    return False


def live(starts=16):
    """Starts until all is well: the number of starts, or None."""
    for n in range(1, starts + 1):
        try:
            if one_start():
                return n
        except (Restart, Power):
            pass
    return None


def lost_chain(d):
    """The model's own look: a listed file or folder whose chain is broken, or two files on one cluster."""
    used, todo = set(), [range(d.root, d.data)]
    seen = set()
    while todo:
        for name, folder, c, size, _ in d.entries(todo.pop()):
            try:
                if folder and not 2 <= c < d.clusters + 2:
                    return "chain"
                cl = d.chain(c, None if folder else size) if folder or size else []
            except OSError:
                return "chain"
            if folder:
                if c in seen:
                    return "shared"
                seen.add(c)
                todo.append([d.block(x) for x in cl])
            if used & set(cl):
                return "shared"
            used |= set(cl)
    return None


NULL = open(os.devnull, "w")
tmp = tempfile.TemporaryDirectory()
BOARDS = {"pico2w": ("Pico 2 W", 372), "zero": ("ESP32-S3-Zero", 320)}
for board in sys.argv[1:] or sorted(BOARDS):
    title, size_kb = BOARDS[board]
    frozen = os.path.join(tmp.name, board)
    freeze_set.make(board, frozen)
    im = types.ModuleType("noknok_image")
    exec(open(os.path.join(frozen, "noknok_image.py")).read(), im.__dict__)
    sys.modules["noknok_image"] = im
    DEFAULT = im.SETTINGS.encode()
    plain, maker = bytes(start_image(size_kb * 1024, DEFAULT)), bytes(start_image(size_kb * 1024, MAKER))

    print("1. is the drive damaged? %s, drive %d KB" % (title, size_kb))
    begin(plain)
    check("a good drive is not", ni.drive_damaged() is None, ni.drive_damaged())
    probe = Drive(plain)
    probe.link([(probe.tree()["/data/p1/old.py"][0], 0)] if probe.tree()["/data/p1/old.py"][1] else [])

    def install(d):
        d.save("/data/p1/old.py", P0["product.py"])
    install(probe)
    wrong, missed, count = [], [], {None: 0, "chain": 0, "shared": 0}
    for mode in MODES:
        for sector in range(len(plain) // SEC):            # every sector a cut can hit, not only this install's
            d = Drive(plain, seed=sector)
            d.f[sector * SEC:(sector + 1) * SEC] = d.broken(plain[sector * SEC:(sector + 1) * SEC], plain[sector * SEC:(sector + 1) * SEC], mode)
            if not d.mounts():
                continue
            W.d, W.new = d, {}
            truth, said = lost_chain(d), ni.drive_damaged()
            count[truth] += 1
            if truth is None and said:
                wrong.append((mode, sector, said))
            if truth == "chain" and not said:
                missed.append((mode, sector))
    print("     %d damaged sectors: %s" % (sum(count.values()), count))
    check("no false alarm when all chains are in order", not wrong and count[None], wrong[:4])
    check("every broken chain is found", not missed and count["chain"], missed[:4])

    # -- 2. the repair
    print("2. the repair, power cut at every step: %s" % title)

    def hurt(img, how):
        d = Drive(img)
        if how == "fat":                                   # chains of the product and more are gone
            c = d.tree()["/data/p0/product.py"][0]
            o = BLK + (2 * c if d.bits == 16 else c * 3 // 2) + 4
            d.f[o:o + 300] = bytes(300)
        elif how == "table":                               # all of it, as pico_flash_backup.py damage fat
            d.f[BLK:BLK * d.root] = bytes(BLK * (d.root - 1))
        elif how == "cross":                               # two files on one cluster, no chain broken
            a, b = d.tree()["/data/p0/product.py"], d.tree()["/data/fw_knob.bin"]
            d.entry("/data/p0/product.py", b[0], min(a[1], b[1]))
            for c in d.chain(a[0], a[1]):
                d.link([(c, 0)])
        elif how == "folder":                              # /data points into nowhere
            c = [e for e in d.entries(range(d.root, d.data)) if e[0].lower().startswith("data")][0][2]
            d.link([(c, 1)])
        return bytes(d.f)

    def good(settings):
        s = fs.bytes("settings.toml")
        return (ni.drive_damaged() is None and s == settings and nk.store().get("pair") == {"phone": 1}
                and nk.store().get(env["WIFI_STORE_KEY"]) == WIFI and nk.store().get(nk.OWN_SETTINGS_KEY) is None
                and b"open-sesame" not in bytes(nvm))

    for how in ("table", "fat", "cross", "folder"):
        for what, img, settings in (("default settings", plain, DEFAULT), ("own settings", maker, MAKER_LINES)):
            if how in ("table", "fat"):
                d = Drive(hurt(img, how))
                if d.read("/settings.toml") not in (DEFAULT, MAKER):
                    settings = DEFAULT                     # they were lost with the tables, before the repair
            broken = hurt(img, how)
            begin(broken)
            n = live()
            check("damaged by '%s', %s: repaired, made new once, nothing lost (%s starts)" % (how, what, n),
                  n and good(settings) and W.own_formats == 1, (n, W.own_formats, log[-4:]))
            steps, fails, most = W.step, [], 0
            for mode in MODES:
                for cut in range(1, steps + 1):
                    begin(broken, cut, mode)
                    n = live()
                    most = max(most, W.own_formats)
                    if not n or not good(settings) or W.own_formats > 2:
                        fails.append((mode, cut, n, W.own_formats, ni.drive_damaged(), fs.bytes("settings.toml")[:30], log[-3:]))
            check("...the same with a cut at each of %d steps, 4 ways (made new %d times at most)" % (steps, most),
                  not fails, (len(fails), fails[:3]))

    # -- 3. never
    print("3. never made new: %s" % title)

    def tries(prepare, n=6, img=None, install=False, **kw):
        begin(img or hurt(plain, "fat"), **kw)
        prepare()
        for _ in range(n):
            try:
                one_start(install)
            except (Restart, Power):
                pass
        return W.own_formats

    cross = hurt(plain, "cross")
    check("control: this damage is made new when nothing forbids it", tries(lambda: None) >= 1)
    store_creds, env["_store_creds"] = env["_store_creds"], lambda saved: False
    check("no WiFi copy in the Store, and it cannot be saved there", tries(lambda: None, wifi=False) == 0)
    env["_store_creds"] = store_creds
    check("brain software on the drive", tries(lambda: own.__setitem__(0, False)) == 0)
    check("drive visible to a PC", tries(lambda: visible.__setitem__(0, True)) == 0)
    big = b"NOKNOK_USB_DRIVE = 0\nNOKNOK_I2C_SDA = \"GP8\"\nX = \"" + b"x" * 1100 + b"\"\n"
    check("own settings that are too long to keep", tries(lambda: None, img=hurt(bytes(start_image(size_kb * 1024, big)), "cross")) == 0
          and nk.store().get(nk.OWN_SETTINGS_KEY) is None)
    ansi = MAKER.replace(b"open-sesame", b"K\xfcche")
    check("own settings that are not UTF-8", tries(lambda: None, img=hurt(bytes(start_image(size_kb * 1024, ansi)), "cross")) == 0)

    def content():                                         # wrong bytes in the product, tables in order
        W.new["/data/p0/product.py"] = b"x" * 9000
    check("only wrong content in a product file", tries(content, img=plain) == 0 and nvm[28] == 0)

    begin(plain)
    fs.fail_once = "/boot_out.txt"
    check("one failed read", ni.drive_damaged() is None)
    lost = Drive(plain)
    free = [c for c in range(2, lost.clusters + 2) if lost.get(c) == 0][:60]
    lost.link([(c, 0xFFFF if lost.bits == 16 else 0xFFF) for c in free])
    check("only lost space", tries(content, img=bytes(lost.f)) == 0 and nvm[28] == 0)
    full = Drive(plain)
    big_file = bytes((sum(full.get(c) == 0 for c in range(2, full.clusters + 2))) * BLK)
    full.save("/data/p1/old.py", big_file)
    begin(bytes(full.f))
    check("a full drive", fs.statvfs("/")[3] == 0 and ni.drive_damaged() is None, ni.drive_damaged())
    begin(cross)
    W.new["/data/p0/product.py"] = P0["product.py"]        # damaged elsewhere, the product is in order
    for _ in range(4):
        one_start(False)
    check("damaged, but the installed product is in order", W.own_formats == 0 and nvm[28] == 0)
    begin(cross)
    set_real = Nvm.__setitem__
    Nvm.__setitem__ = lambda s, i, v: None if i == 28 else set_real(s, i, v)
    ends = []
    for _ in range(4):
        try:
            one_start(False)
        except Restart:
            ends.append(1)
    Nvm.__setitem__ = set_real
    check("the mark cannot be saved: no format and no restart loop", W.own_formats == 0 and not ends)

    # worn-out flash: the format changes nothing
    begin(cross)

    def no_effect():
        W.own_formats += 1
        raise Restart
    sys.modules["storage"].erase_filesystem = no_effect
    restarts = 0
    for _ in range(12):
        try:
            one_start(False)
        except Restart:
            restarts += 1
    sys.modules["storage"].erase_filesystem = erase
    check("a format without effect: two times, then never again, no restart loop", W.own_formats == 2 and restarts == 3,
          (W.own_formats, restarts))

print("RESULT", "FAIL %d" % bad if bad else "PASS")
sys.exit(bool(bad))
