# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev209_cache_paged.py - DEV-209, tier S (host Python, no hardware).
#
# The parked-module rescue (_cached_image) and USB app images (_cached_usb_image,
# and the OTA pass's get_image for USB) used to read the cached image with ONE
# fh.read() of the whole file. On a booted, fragmented brain that single ~16 KB
# allocation fails with MemoryError although enough memory is free in total.
# Since code.py 0.57 they open the cache as a noknok_fetch.CachedImage, read page
# by page. This test proves, with a real 20 KB cache file:
#   1. _cached_image / _cached_usb_image never read more than one page at a time
#      (the old _cache_read reads all 20 KB at once - shown as the A/B control);
#   2. the integrity rules still hold (size/crc32 against the sidecar, layout gate,
#      missing sidecar) and the bytes handed to a flasher are exactly the file;
#   3. the REAL noknok_usb.UsbModuleFlasher flashes such an image: every chunk on
#      the wire, VERIFY carries the right CRC32 (noknok_usb 1.5 crc32() takes
#      known_crc32; a CachedImage cannot be iterated byte by byte).
#
# Run from the repo root:   python -I tools/test_dev209_cache_paged.py

import builtins
import json
import os
import sys
import tempfile
import types
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)

fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-66s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    if not cond:
        fails += 1


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


# ── a USB bootloader at the CDC level (same wire model as test_usb_stage1.py) ──
class BlDev:
    def __init__(self, serial):
        self.idVendor, self.idProduct = 0x1209, 0x4E42
        self.serial_number = serial
        self.writes, self.q = [], b""

    def set_configuration(self):
        pass

    def write(self, ep, data, timeout=None):
        d = bytes(data)
        self.writes.append(d)
        if d[0] in (0x01, 0x02, 0x03):          # 0x03 STATUS: answered by every bootloader
            self.q += bytes((0, 0))
        elif d[0] == 0x04:
            self.q += bytes((2, 0))

    def read(self, ep, buf, timeout=None):
        if not self.q:
            raise OSError("timeout")
        n = min(len(buf), len(self.q))
        buf[:n] = self.q[:n]
        self.q = self.q[n:]
        return n


BUS = []
usb = types.ModuleType("usb")
usb_core = types.ModuleType("usb.core")
usb_core.find = lambda find_all=False, **k: list(BUS)
usb.core = usb_core
sys.modules.update({"usb": usb, "usb.core": usb_core})
stub("usb_host", Port=lambda dp, dm: object())
board = stub("board")
for n in range(29):
    setattr(board, "GP%d" % n, "GP%d" % n)
for name in ("busio", "digitalio", "socketpool", "ssl", "adafruit_requests"):
    stub(name)
stub("microcontroller", nvm=bytearray(4096), cpu=types.SimpleNamespace(uid=bytes(range(8)), temperature=25.0))
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=_Any())
stub("adafruit_connection_manager", get_radio_socketpool=lambda r: object(),
     get_radio_ssl_context=lambda r: object())
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")

import noknok_usb as nu  # noqa: E402
nu.time.sleep = lambda s: None
nu.DEFAULT_DP, nu.DEFAULT_DM = "GP0", "GP1"

src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)
ns["log"] = lambda msg: None

# ── a real cache on disk: 20 KB images + sidecars ────────────────────────────
TMP = tempfile.mkdtemp(prefix="dev209_")
ns["_cache_paths"] = lambda t: (os.path.join(TMP, "fw_%s.bin" % t), os.path.join(TMP, "fw_%s.json" % t))


def put(mtype, image, version, layout=None, crc=None, size=None):
    b, j = ns["_cache_paths"](mtype)
    with open(b, "wb") as fh:
        fh.write(image)
    meta = {"version": version, "layout": layout, "size": len(image) if size is None else size,
            "crc32": "%08x" % ((zlib.crc32(image) & 0xFFFFFFFF) if crc is None else crc)}
    with open(j, "w") as fh:
        json.dump(meta, fh)


IMG = bytes((i * 7 + 3) & 0xFF for i in range(20000))   # 20 KB, not page-aligned
put("buzzer", IMG, "3.5.0", layout=2)
put("leds16", IMG, "2.2.2")

# ── read tracker: the largest single read() of a cache .bin file ─────────────
_real_open = builtins.open
MAXREAD = [0]


class _Track:
    def __init__(self, fh):
        self._fh = fh

    def read(self, n=-1):
        data = self._fh.read(n)
        MAXREAD[0] = max(MAXREAD[0], len(data))
        return data

    def __getattr__(self, a):
        return getattr(self._fh, a)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self._fh.close()


def _open(path, mode="r", *a, **k):
    fh = _real_open(path, mode, *a, **k)
    if "b" in mode and str(path).startswith(TMP) and str(path).endswith(".bin"):
        return _Track(fh)
    return fh


builtins.open = _open


def drain(image, step):
    """Read the image the way a flasher does: slices of `step` bytes."""
    return b"".join(image[o:o + step] for o in range(0, len(image), step))


# ── 1. A/B: the old whole-file read vs the page-by-page open ────────────────
print("DEV-209: cached images are read page by page")
MAXREAD[0] = 0
ns["_cache_read"]("buzzer")
check("control: old _cache_read reads the whole 20000 B at once", MAXREAD[0] == 20000, MAXREAD[0])

MAXREAD[0] = 0
img = ns["_cached_image"]({"type": "buzzer", "bootloader_layout": 2})
check("rescue image is file-backed (known_crc32, len 20000)",
      getattr(img, "known_crc32", None) == zlib.crc32(IMG) & 0xFFFFFFFF and len(img) == 20000)
data = drain(img, 64)                                       # I2C flash page size
check("rescue: bytes handed to the flasher == the file", data == IMG)
check("rescue: largest single read <= 1 KB (was 20000)", 0 < MAXREAD[0] <= 1024, MAXREAD[0])

MAXREAD[0] = 0
entry = {"type": "leds16"}
uimg = ns["_cached_usb_image"](entry)
check("USB image: version handed back for usb_fw_pass", entry.get("version") == "2.2.2")
check("USB image: largest single read <= 1 KB", 0 < MAXREAD[0] <= 1024, MAXREAD[0])

# ── 2. integrity rules unchanged ─────────────────────────────────────────────
print("\nDEV-209: integrity rules unchanged")


def raises(fn):
    try:
        fn()
        return ""
    except ValueError as e:
        return str(e) or "ValueError"


check("wrong layout refused", "layout" in raises(lambda: ns["_cached_image"](
    {"type": "buzzer", "bootloader_layout": 3})))
check("module without a known layout refused", raises(lambda: ns["_cached_image"](
    {"type": "buzzer", "bootloader_layout": None})) != "")
put("knob", IMG, "1.0.0", layout=2, crc=0x12345678)
check("crc32 mismatch vs sidecar refused (half-written file)", "crc32" in raises(
    lambda: ns["_cached_image"]({"type": "knob", "bootloader_layout": 2})))
put("knob", IMG[:-10], "1.0.0", layout=2, size=20000, crc=zlib.crc32(IMG[:-10]) & 0xFFFFFFFF)
check("size mismatch vs sidecar refused", "size" in raises(
    lambda: ns["_cached_image"]({"type": "knob", "bootloader_layout": 2})))
check("no sidecar at all refused", "no cached image" in raises(
    lambda: ns["_cached_usb_image"]({"type": "ledbutton"})))
os.remove(ns["_cache_paths"]("knob")[0])
check("sidecar but no .bin refused", raises(
    lambda: ns["_cached_image"]({"type": "knob", "bootloader_layout": 2})) != "")

# ── 3. the REAL USB flasher takes a CachedImage ─────────────────────────────
print("\nDEV-209: noknok_usb flashes a file-backed image")
check("noknok_usb version >= 1.5", tuple(int(x) for x in nu.__version__.split(".")) >= (1, 5), nu.__version__)
S = "cdabc2f333bcc25b39e339e3"
d = BlDev(S)
BUS[:] = [d]
MAXREAD[0] = 0
uimg = ns["_cached_usb_image"]({"type": "leds16"})
nu.UsbModuleFlasher().flash(uimg, serial=S, confirm_app=False)
w = d.writes
chunks = [c for c in w if c[0] == 0x02]
crc = zlib.crc32(IMG) & 0xFFFFFFFF
# DEV-385: one STATUS (0x03) syncs the USB data toggle before the first command.
check("STATUS sync, ERASE, then every byte in 32-byte WRITE chunks", w[:2] == [b"\x03", b"\x01"]
      and b"".join(c[2:] for c in chunks) == IMG)
check("VERIFY 0x04 carries the image CRC32 (from known_crc32)",
      any(c == b"\x04" + crc.to_bytes(4, "little") for c in w))
check("USB flash: largest single read <= 1 KB", 0 < MAXREAD[0] <= 1024, MAXREAD[0])
check("crc32() of plain bytes unchanged", nu.crc32(IMG) == crc)

builtins.open = _real_open
print("\nRESULT %s (%d failure(s))" % ("PASS" if not fails else "FAIL", fails))
sys.exit(1 if fails else 0)
