# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev470_image_parts.py - DEV-470: what is in the brain image and what is not.
#   python -I tools/test_dev470_image_parts.py [firmware.elf ...]
# Without a file: the build settings and the frozen files. With firmware.elf of an image (Pico or ESP32-S3): every module the maker
# guide promises on every brain is really in it.
import os, re, shutil, struct, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "image"))
import freeze_set

fails = 0
def check(what, ok, info=""):
    global fails
    print(("  ok   " if ok else "  FAIL ") + what + ("" if ok else "   -> %r" % (info,)))
    fails += not ok

# "CircuitPython modules on every noknok brain" in the maker guide (Ecosystem, authoring-products.md). Keep both the same.
PROMISED = """adafruit_bus_device adafruit_pixelbuf analogio array binascii board busio collections digitalio errno gc hashlib io ipaddress
    json math microcontroller neopixel_write os pwmio random re select socketpool ssl struct supervisor sys time traceback wifi
    zlib""".split()
# What the brain's own program needs on top.
BRAIN = "dualbank mdns nvm rtc storage usb usb_cdc usb_host watchdog".split()
NEEDED = PROMISED + BRAIN
BLE = ["aesio", "_bleio"]                       # ESP32-S3 only: setup over Bluetooth
# Kept on the Pico by decision (D-065), promised to nobody.
KEPT = """alarm analogbufio bitbangio countio keypad onewireio pulseio rainbowio rotaryio rp2pio sdcardio touchio usb_hid usb_midi""".split()
# "On no noknok brain" in the maker guide.
GONE = """aesio atexit audiobusio audiocore audiomixer audiomp3 audiopwmio bitmaptools displayio framebufferio gifio i2ctarget jpegio
    msgpack synthio terminalio ulab vectorio warnings""".split()

def mk(board):
    return open(os.path.join(HERE, "cpbuild", "boards", board, "mpconfigboard.mk"), encoding="utf-8").read()

def off(text):
    return set(re.search(r"^NOKNOK_OFF = ((?:.*\\\n)*.*)$", text, re.M)[1].replace("\\", " ").split())

print("build settings")
pico, s3 = mk("noknok_pico2w"), mk("noknok_s3_zero")
p, s = off(pico), off(s3)
check("Pico: nothing is switched on again that the list switches off",
      not [n for n in p if re.search(r"^CIRCUITPY_%s\s*[?:]?=\s*1" % n, pico, re.M)])
stay = {m.upper() for m in KEPT} | {"MEMORYMAP", "PIXELMAP"}
check("Pico: pin modules, USB keyboard + MIDI and alarm stay in", not p & stay, p & stay)
check("Pico: sound, screens on the pins, ulab and the small leftovers are out", not {m.upper() for m in GONE} - p, {m.upper() for m in GONE} - p)
check("ESP32-S3: what its Bluetooth setup needs stays in", not {"AESIO", "BLEIO", "BLEIO_NATIVE"} & s)
bad = {m.upper() for m in NEEDED} & (p | s)
check("no promised module and none the brain needs is switched off", not bad, bad)

print("frozen files")
tmp = tempfile.mkdtemp()
try:
    for board, ble in (("pico2w", False), ("zero", True)):
        d = os.path.join(tmp, board); freeze_set.make(board, d)
        man = open(os.path.join(d, "manifest.py"), encoding="utf-8").read()
        check("%s: Bluetooth library %s" % (board, "in (setup uses it)" if ble else "out"),
              ("adafruit_ble/" in man) is ble and os.path.isdir(os.path.join(d, "lib", "adafruit_ble")) is ble)
        check("%s: no Bluetooth files nothing uses" % board, not re.search("hid.mpy|device_info.mpy|ble/services/circuitpython.mpy", man))
        check("%s: web server and HTTPS libraries in" % board, "adafruit_httpserver/" in man and "adafruit_requests" in man)
finally:
    shutil.rmtree(tmp)

def modules(path):
    """Names of the built-in modules, from the symbols of an ELF file (32 bit)."""
    d = open(path, "rb").read()
    off_, n, = struct.unpack_from("<I", d, 32)[0], struct.unpack_from("<H", d, 48)[0]
    sec = [struct.unpack_from("<10I", d, off_ + 40 * i) for i in range(n)]
    names = set()
    for x in sec:
        if x[1] == 2:
            for o in range(x[4], x[4] + x[5], 16):
                a = sec[x[6]][4] + struct.unpack_from("<I", d, o)[0]
                names.add(d[a:d.index(b"\0", a)].decode("latin-1"))
    return names

ALIAS = {"adafruit_pixelbuf": ("pixelbuf_module",), "microcontroller": ("mcu_module",), "sys": ("mp_module_sys",), "usb": ("usb_module",)}
for path in sys.argv[1:]:
    print(path)
    have = modules(path)
    def without(names):
        return [m for m in names if not have & {m.strip("_") + "_module", "mp_module_" + m, *ALIAS.get(m, ())}]
    s3_ = not without(["_bleio"])
    missing = without(NEEDED + (BLE if s3_ else KEPT + ["noknok_keep"]))        # DEV-507: the setup code's own sector
    check("%s: every promised module and all the brain needs are in the image" % ("ESP32-S3" if s3_ else "Pico"), not missing, missing)
    there = sorted(set(GONE) - set(BLE if s3_ else ()) - set(without(GONE)))
    check("...and none of the modules on no noknok brain", not there, there)
print("\n%s" % ("ALL PASS (0 failures)" if not fails else "FAIL (%d failures)" % fails))
sys.exit(1 if fails else 0)
