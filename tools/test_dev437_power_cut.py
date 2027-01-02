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
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path[:0] = [SW, os.path.join(HERE, "image")]
sys.path.insert(0, HERE)
import freeze_set                  # noqa: E402
from fat_model import BLK, MODES, SEC, Cut, Drive, image      # noqa: E402

bad = 0


def check(what, ok, extra=""):
    global bad
    print("  %-92s %s %s" % (what, "PASS" if ok else "FAIL", "" if ok else extra))
    bad += not ok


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
os.statvfs = lambda p: (512, 512, 700, 400)     # a small brain drive, the same on every PC (Windows has no statvfs)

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
env["PRODUCT_SCRIPT_FILE"], env["_LEGACY_PRODUCT_FILE"] = root + "/product.py", root + "/old_product.py"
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
env["sec"] = types.SimpleNamespace(seal=lambda t: t, unseal=lambda t: t, opened=lambda s: s, is_plain=lambda s: False)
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

# -- 4. the saved WiFi is there, but the first joins fail (DEV-454) -------------------------
print("4. no product, the first three joins fail")


class End(BaseException):
    pass


def brain(joins, nets, product=False):
    """One start of the real _main(). joins: result of each join (True or the error text, the last one repeats);
    nets: network names in range. Returns (how it ended, joins made, scans made, seconds spent)."""
    ns = {"__name__": "code_under_test"}
    exec(code, ns)
    made, scans, clock = [], [], [0.0]

    def ends(what):
        def f(*a, **k):
            raise End(what)
        return f

    def connect(ssid, password, timeout=None):
        r = joins[min(len(made), len(joins) - 1)]
        made.append((ssid, password))
        clock[0] += 15 if r == "Unknown failure 1" else 4
        if r is not True:
            raise ConnectionError(r)

    def scan():
        scans.append(len(made))
        clock[0] += 0.7
        return [{"ssid": n, "rssi": -70, "open": False} for n in nets]
    ns["time"] = types.SimpleNamespace(sleep=lambda s: clock.__setitem__(0, clock[0] + s), monotonic=lambda: clock[0], time=lambda: 0)
    ns["wifi"] = types.SimpleNamespace(radio=types.SimpleNamespace(connect=connect, ipv4_address="10.0.0.2", ap_active=False))
    ns["rpc"] = types.SimpleNamespace(fresh_join=lambda *a: None)
    ns["_scan_networks"] = scan
    for n in ("log", "event", "log_new_boot", "set_signal", "_report_pin_config", "_hold_tls_room", "_release_conductor", "_need_tls_run",
              "sync_time_ntp", "_log_link", "_rewifi_off", "_restart_after_hotspot", "_check_damage", "_sm_report", "_settings_back",
              "_release_got", "_orders_due", "_crash_count", "_rogue_lease", "_reload_for_clean_heap", "_back_to_fast_boot",
              "rescue_offline", "alert_customer", "_hard_reset_if_needed", "start_app_channel", "_is_fresh_start", "_fast_boot_wanted"):
        ns[n] = lambda *a, **k: 0
    ns["_heal_writes"] = lambda *a, **k: True
    ns["_board_line"], ns["_image_step"] = lambda: "host", lambda: None
    ns["_run_orders"] = lambda c: c
    ns["socketpool"] = _Any()
    ns["load_wifi_credentials"] = lambda: {"ssid": "home", "password": "pw", "manifest_url": URL}
    ns["product_script_exists"] = lambda: product
    ns["_attempt_install"], ns["run_product"] = ends("download"), ends("product")

    def hotspot(retry_s=None):
        ns["_scan_before_ap"]()                     # what run_ap_provisioning() does first
        raise End("hotspot, again in %s s" % retry_s)
    ns["run_ap_provisioning"] = hotspot
    try:
        ns["_main"]()
    except End as e:
        return e.args[0], len(made), scans, clock[0]
    return "returned", len(made), scans, clock[0]


nk.store().delete("switch")
F205 = "Unknown failure 205"
r = brain([F205] * 3 + [True], ["other", "home"])
check("WiFi in range: joined at the 4th try, download at once, no hotspot", r[0] == "download" and r[1] == 4, r)
r = brain([F205] * 7 + [True], ["home"])
check("...also at the 8th try, less than 70 s after the start", r[0] == "download" and r[1] == 8 and r[3] < 70, r)
r = brain([F205], ["home"])
check("...no luck at all: hotspot as before, 5 minutes, one network search", r[0] == "hotspot, again in 300 s" and r[1] == 8 and r[2] == [3] * 4
      and r[3] < 70, r)
r = brain([F205], ["other"])
check("WiFi not in range: as before, 3 joins and the hotspot", r[0] == "hotspot, again in 300 s" and r[1] == 3 and r[2] == [3] * 4, r)
r = brain(["Authentication failure"], ["home"])
check("wrong password (ESP32-S3): no more joins", r[0] == "hotspot, again in 300 s" and r[1] == 3, r)
r = brain(["Unknown failure 1"], ["home"])
check("wrong password (Pico, only time-outs): no more joins", r[0] == "hotspot, again in 300 s" and r[1] == 3, r)
r = brain([F205] * 3 + ["Unknown failure 1"], ["home"])
check("a time-out among the extra joins: hotspot", r[0] == "hotspot, again in 300 s" and r[1] == 4, r)
r = brain([True], ["home"])
check("first join works: no network search", r[0] == "download" and r[1] == 1 and not r[2], r)
r = brain([F205], ["home"], product=True)
check("product there: it starts offline as before, no more joins, no search", r[0] == "product" and r[1] == 3 and not r[2], r)

print("RESULT", "FAIL %d" % bad if bad else "PASS")
sys.exit(bool(bad))
