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
BRAIN = "aesio dualbank mdns nvm rtc storage usb usb_cdc usb_host watchdog".split()
NEEDED = PROMISED + BRAIN

def mk(board):
    return open(os.path.join(HERE, "cpbuild", "boards", board, "mpconfigboard.mk"), encoding="utf-8").read()

def off(text):
    return set(re.search(r"^NOKNOK_OFF = ((?:.*\\\n)*.*)$", text, re.M)[1].replace("\\", " ").split())

print("build settings")
pico, s3 = mk("noknok_pico2w"), mk("noknok_s3_zero")
p, s = off(pico), off(s3)
check("Pico: nothing is switched on again that the list switches off",
      not [n for n in p if re.search(r"^CIRCUITPY_%s\s*[?:]?=\s*1" % n, pico, re.M)])
stay = {"ULAB", "AUDIOCORE", "AUDIOBUSIO", "AUDIOPWMIO", "AUDIOMIXER", "AUDIOMP3", "SYNTHIO", "DISPLAYIO", "TERMINALIO", "JPEGIO", "GIFIO", "KEYPAD",
        "TOUCHIO", "ROTARYIO", "COUNTIO", "PULSEIO", "ONEWIREIO", "SDCARDIO", "ANALOGBUFIO", "BITBANGIO", "USB_HID", "USB_MIDI"}
check("Pico: audio, ulab, displays and pin modules stay in", not p & stay, p & stay)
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
    missing = [m for m in NEEDED if not have & {m + "_module", "mp_module_" + m, *ALIAS.get(m, ())}]
    check("every promised module and all the brain needs are in the image", not missing, missing)
print("\n%s" % ("ALL PASS (0 failures)" if not fails else "FAIL (%d failures)" % fails))
sys.exit(1 if fails else 0)
