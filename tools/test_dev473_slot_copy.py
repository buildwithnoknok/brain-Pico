# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev473_slot_copy.py - DEV-473, tier S (host Python, no hardware).
#
# The second copy of the installed product's record, in its slot folder. Real noknok_install, noknok_main
# and noknok on a simulated nvm and drive. A power cut at an nvm write leaves the whole nvm empty (Pico 2 W:
# erase, then write); on the drive it comes before one write window, rename or delete.
#   1 Store lost: the product runs from its folder, the record is the same, nothing is written at the next start
#   2 Store lost and a file (or the copy) damaged or missing: not run; also with NOKNOK_SLOT_CHECK = 0
#   3 factory reset, also after an emptied Store: forgotten, with a cut at every write too
#   4 cut at every write of a first install, an update and a switch, then the Store lost as well: what runs is
#     a complete version, old or new, never a mix
#   5 two folders with the same product: the later install counts
#
# Run from the repo root:   python -I tools/test_dev473_slot_copy.py

import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, HERE)
import hostfs                   # DEV-441: never the PC's own /data or /wifi.json
ROOT = hostfs.sandbox()
sys.path.insert(0, SW)
sys.dont_write_bytecode = True
import gc
gc.mem_free = lambda: 100000
gc.mem_alloc = lambda: 50000
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-88s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    fails += not cond


class PowerCut(BaseException):
    pass


CUT = {"n": 0, "at": None}


def tick():
    CUT["n"] += 1
    return CUT["at"] == CUT["n"]


class Nvm(bytearray):
    def __setitem__(self, i, v):
        if tick():
            bytearray.__setitem__(self, slice(0, 4096), b"\xff" * 4096)
            raise PowerCut()
        bytearray.__setitem__(self, i, v)


NVM = Nvm(b"\xff" * 4096)


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m


def cutting(fn):
    def call(*a):
        if tick():
            raise PowerCut()
        return fn(*a)
    return call


os.rename, os.remove = cutting(os.replace), cutting(os.remove)
SRC = compile(open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read(), "noknok_main.py", "exec")
ENV, EVENTS = {}, []


class Window:
    def __enter__(self):
        if tick():
            raise PowerCut()
    def __exit__(self, *a): return False


def start(image=True):
    """One start of the brain: (noknok_main's names, noknok, noknok_install)."""
    for m in [m for m in sys.modules if m.startswith("noknok")]:
        del sys.modules[m]
    for name in ("busio", "board", "digitalio", "socketpool", "ssl", "adafruit_requests",
                 "adafruit_connection_manager", "mdns"):
        stub(name)
    stub("microcontroller", nvm=NVM, reset=lambda: None, cpu=types.SimpleNamespace(uid=b"\x01\x02\x03\x04"))
    stub("supervisor", reload=lambda: None, runtime=_Any())
    stub("wifi", radio=types.SimpleNamespace(ap_active=False, connected=False))
    stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")
    ns = {"__name__": "code_under_test"}
    with contextlib.redirect_stdout(io.StringIO()):
        exec(SRC, ns)
    nk = ns["nk"]
    nk.env = lambda k, d=None: ENV.get(k, d)
    nk.writable, nk.hard_reset = Window, lambda *a: None
    nk.own_image, nk.usb_drive_visible = lambda: image, lambda: False
    nk.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: 12.0)
    ns["log"], ns["event"] = lambda *a: None, EVENTS.append
    import noknok_install as ni
    ni.drive_broken, ni._make_room = lambda: None, lambda *a: None
    return ns, nk, ni


POC = "https://raw.githubusercontent.com/buildwithnoknok/poc/main/"
URL = {"lamp": POC + "manifests/lamp.json", "bus": POC + "manifests/bus.json"}


def files(product, ver):
    return {"product.py": ("import helper\nNAME = '%s %d'\n" % (product, ver)).encode() * 40,
            "helper.py": ("VERSION = %d\n" % ver).encode() * 300}


class Session:
    def __init__(self, body): self.body = body

    def get(self, url, timeout=None):
        body = self.body[url.rsplit("/", 1)[-1]]
        return types.SimpleNamespace(status_code=200, headers={"content-length": str(len(body))}, close=lambda: None,
                                     iter_content=lambda chunk_size=1: [body[i:i + 1024] for i in range(0, len(body), 1024)])


def install(product, ver):
    ns, nk, ni = start()
    body = files(product, ver)
    plan = ni.plan_manifest({"id": product, "version": "1.0.%d" % ver, "files": [
        {"dest": d, "url": POC + "scripts/" + d, "size": len(b), "sha256": hashlib.new("sha256", b).hexdigest()}
        for d, b in body.items()],
        "modules_optional": [{"type": "soldered_pir", "count": 1, "thirdparty": True, "address": "0x30"}]})
    return ni.install(Session(body), plan, URL[product], lambda *a: None)


def creds(product):
    with open("/data/wifi.json", "w") as fh:
        json.dump({"ssid": "Home", "password": "", "manifest_url": URL[product]}, fh)


def runs(image=True):
    """(product, version) a start would run, None = it would have to download. Checks that it is complete."""
    ns, nk, ni = start(image)
    path = ns["product_script_path"]()
    if path is None:
        return None
    folder = path.rsplit("/", 1)[0]
    got = {d: open(folder + "/" + d, "rb").read() for d in ("product.py", "helper.py")}
    for p in URL:
        for v in range(1, 5):
            if got == files(p, v):
                return p, v
    return "MIX"


def wipe():
    CUT["at"] = None
    shutil.rmtree(ROOT + "/data")
    os.mkdir(ROOT + "/data")
    lost()
    ENV.clear()
    del EVENTS[:]


def lost():
    bytearray.__setitem__(NVM, slice(0, 4096), b"\xff" * 4096)


def record():
    return start()[1].store().get("pslot")


def keep():
    """Everything that survives a restart."""
    return bytes(NVM), {os.path.join(d, f): open(os.path.join(d, f), "rb").read()
                        for d, _, fs in os.walk(ROOT + "/data") for f in fs}


def back(k):
    CUT["at"] = None
    bytearray.__setitem__(NVM, slice(0, 4096), k[0])
    shutil.rmtree(ROOT + "/data")
    os.mkdir(ROOT + "/data")
    for p, b in k[1].items():
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").write(b)


def every_cut(action):
    """action() again and again from the same state, the plug pulled at write 1, 2, 3 ..."""
    first, n = keep(), 0
    while True:
        back(first)
        CUT["n"], CUT["at"] = 0, n + 1
        try:
            action()
            CUT["at"] = None
            return
        except PowerCut:
            n += 1
        CUT["at"] = None
        yield n


print("1 Store lost")
install("lamp", 1)
creds("lamp")
rec = record()
check("before: the product runs", runs() == ("lamp", 1))
lost()
check("the product runs from its folder", runs() == ("lamp", 1))
check("the record is back, the same (addresses of third-party boards, version, checksums)", record() == rec and rec["boards"], record())
check("the history says so, once", sum("restored from the drive" in e for e in EVENTS) == 1, EVENTS)
CUT["n"] = 0
check("the start after that writes nothing", runs() == ("lamp", 1) and CUT["n"] == 0, CUT)
lost()
bad = [n for n in every_cut(runs) if runs() != ("lamp", 1)]
check("a cut in the start that puts it back: runs at the next start", not bad and CUT["n"], bad)
creds("bus")
lost()
check("another product in the WiFi data: this folder is not run", runs() is None)

print("2 damaged")
creds("lamp")
good = keep()
for what, name, change in (
        ("helper.py, one byte", "helper.py", lambda b: b[:700] + b"#" + b[701:]),
        ("product.py half empty", "product.py", lambda b: b[:512] + bytes(len(b) - 512)),
        ("helper.py missing", "helper.py", None),
        ("the copy, one digit", "noknok_slot.json", lambda b: b[:-3] + b"1" + b[-2:]),
        ("the copy empty", "noknok_slot.json", lambda b: b""),
        ("the copy is garbage", "noknok_slot.json", lambda b: b"\xff" * 300),
        ("the copy is half there", "noknok_slot.json", lambda b: b[:60]),
        ("the copy is missing", "noknok_slot.json", None)):
    back(good)
    lost()
    p = "/data/p0/" + name
    b = open(p, "rb").read()
    os.unlink(p)
    if change:
        open(p, "wb").write(change(b))
    for image, env in ((True, {}), (True, {"NOKNOK_SLOT_CHECK": "0"}), (False, {})):
        ENV.clear()
        ENV.update(env)
        check("%s: not run%s" % (what, "" if image and not env else " (%s)" % (env or "program on the drive")), runs(image) is None)
    ENV.clear()
back(good)
lost()
open("/data/p0/helper.py", "ab").write(b"#")
runs()
check("...and the download repairs it", install("lamp", 1)[0] and runs() == ("lamp", 1))

print("3 factory reset")


def reset():
    nk = start()[1]
    with contextlib.redirect_stdout(io.StringIO()):
        nk.factory_reset()


for name, empty in (("Store in order", False), ("Store emptied before", True)):
    back(good)
    if empty:
        lost()
    first = keep()
    reset()
    check("%s: no copy left" % name, not [p for p in keep()[1] if "noknok_slot" in p], keep()[1].keys())
    creds("lamp")
    check("%s: the same product set up again is downloaded, not taken from the folder" % name, runs() is None)
    back(first)
    bad = []
    for n in every_cut(reset):
        if os.path.exists(ROOT + "/data/wifi.json"):
            if runs() not in (None, ("lamp", 1)):
                bad.append((n, runs()))
        else:
            creds("lamp")
            if runs() is not None:
                bad.append((n, "product there after the reset"))
    check("%s: cut at each of %d writes: as before, or forgotten" % (name, CUT["n"]), not bad, bad)

print("4 a cut during an install")
for name, before, new, allowed in (("first install", [], ("lamp", 1), (None, ("lamp", 1))),
                                   ("update", [("lamp", 1)], ("lamp", 2), (("lamp", 1), ("lamp", 2))),
                                   ("second update", [("lamp", 1), ("lamp", 2)], ("lamp", 3), (("lamp", 2), ("lamp", 3))),
                                   ("switch", [("lamp", 1)], ("bus", 1), (("lamp", 1),))):
    wipe()
    for p in before:
        install(*p)
    creds(before[-1][0] if before else new[0])
    bad, seen = [], set()
    for n in every_cut(lambda: install(*new)):
        k = keep()
        got = runs()                            # a switch: the record can name the new product, then it is downloaded
        if got not in allowed and not (name == "switch" and got is None):
            bad.append((n, got))
        back(k)
        lost()                                  # the next cut, in a save
        got = runs()
        seen.add(got)
        if got not in allowed:
            bad.append((n, "Store lost", got))
    check("%s: cut at each of %d writes, then the Store lost: a complete version (%s)" % (name, n, seen), n > 8 and not bad, bad)

print("5 the later install counts")
wipe()
creds("lamp")
for v in (1, 2, 3, 4):
    install("lamp", v)
    lost()
    check("version %d installed, Store lost: version %d runs" % (v, v), runs() == ("lamp", v), runs())
k = [json.loads(open("/data/p%d/noknok_slot.json" % n).read().split("\n")[1])[0] for n in (0, 1)]
check("numbers go up", sorted(k) == [3, 4], k)
s, nk, ni = start()
check("no product file can have the name of the copy", ni.dest_problem(ni.KEPT) is not None)
check("a reset deletes both copies", {s_ + "/" + ni.KEPT for s_ in ni.SLOTS} <= set(nk.Conductor._RESET_FILES))

print("\nALL PASS" if not fails else "\nFAIL (%d)" % fails)
sys.exit(1 if fails else 0)
