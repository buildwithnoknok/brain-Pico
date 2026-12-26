# boot.py — runs once at power-up, before code.py. Its only job: decide who
# may write the CIRCUITPY filesystem (DEV-18).
#
# Why this matters: the CIRCUITPY drive is a FAT filesystem on raw flash with
# no journal. A power cut in the middle of a write can corrupt it — taking
# unrelated files (product.py) with it — and unplugging is how a noknok product
# is switched off. CircuitPython allows exactly one writer at a time: either a
# PC (drive visible) or the program (drive hidden). Policy:
#
#   Shipped brain (settings.toml: NOKNOK_USB_DRIVE = 0)
#     The drive is hidden from PCs. The filesystem stays READ-ONLY to the
#     program; code.py / noknok.py open short write windows (noknok.writable())
#     only for provisioning, OTA, roles and factory reset — never while
#     product.py runs. Bench file transfers go over the REPL (pico.py put) and
#     are unaffected. Serial console stays available.
#
#   Maker / bench brain (NOKNOK_USB_DRIVE = 1)
#     The drive is visible and a PC may write it. CircuitPython then refuses a
#     runtime remount, so program writes raise OSError — provisioning fails
#     loudly instead of two writers silently sharing one FAT volume.
#     Switch from the REPL:  >>> import noknok; noknok.set_usb_drive(True)
#     then power-cycle. Switch back by editing settings.toml on the PC.
#
#   Fail open
#     If settings.toml has no NOKNOK_USB_DRIVE key, or code.py / a library it
#     always imports (noknok, noknok_rpc - as .mpy or .py) is missing, or
#     anything here raises, the drive stays VISIBLE. A damaged
#     brain therefore always shows up on a PC and can be recovered (DEV-38:
#     one-file recovery image). This file can never lock a brain out.
#
# Nothing here writes to flash. CircuitPython only rewrites boot_out.txt when
# its content changes, so keep the prints below constant.

import os
import storage


def _usb_host_at_boot():
    """ESP32-S3 brain (DEV-319, DEV-320): make the one USB port a HOST for the noknok
    USB modules when settings.toml sets NOKNOK_USB_DP / NOKNOK_USB_DM. On these chips
    CircuitPython only lets boot.py choose host vs device, so it happens here, and only
    after the fail-open checks above passed: a damaged brain stays a USB device and can
    be recovered over USB. The board facts and the work live in noknok_board
    (usb_host_at_boot); the Pico's PIO host port is made later by noknok_usb, so this
    does nothing there. A brain without noknok_board stays a USB device.
    Way back to device mode: remove the two keys from settings.toml (over the UART console).
    In safe mode, after repeated crashes, boot.py does not run and the port is a device too."""
    try:
        import noknok_board
    except ImportError:
        return
    noknok_board.usb_host_at_boot()


def _image():
    """DEV-225: the module noknok_image when the noknok program is part of the image, else None.
    That program is never missing, so the drive may be empty: a lost settings.toml comes back
    from the image. The only write in this file, and only when the settings are gone."""
    try:
        import noknok_image as im
    except ImportError:
        return None
    if not getattr(im, "FROZEN", False):
        return None
    try:
        lost = os.getenv("NOKNOK_USB_DRIVE") is None and os.getenv("NOKNOK_I2C_SDA") is None
    except Exception:                                      # a damaged file
        lost = True
    try:                                                   # DEV-437: half of it can still be readable
        with open("settings.toml", "rb") as f:
            data = f.read()
        for c in data:                                     # bytes no editor writes (an ANSI umlaut is fine)
            if c < 9 or 13 < c < 32:
                lost = True
                break
        if b"\xff\xff" in data:
            lost = True
    except OSError as e:                                   # there, but not readable; 2 = not there
        if e.args and e.args[0] != 2:
            lost = True
    if lost:
        try:                                               # somebody's own file: keep the FIRST copy
            os.stat("settings.old")
        except OSError:
            try:
                if os.stat("settings.toml")[6]:
                    os.rename("settings.toml", "settings.old")
            except OSError:
                pass
        try:
            with open("settings.toml", "w") as f:
                f.write(im.SETTINGS)
            print("noknok boot: settings.toml was missing or damaged, default settings written")
        except OSError as e:                               # a broken drive: stay hidden, below
            print("noknok boot: settings.toml cannot be written: %r" % (e,))
    return im


try:
    _im = _image()
    try:
        v = os.getenv("NOKNOK_USB_DRIVE")                  # int 0/1, or None if absent
        if v is None and _im is not None and os.getenv("NOKNOK_I2C_SDA") is None:
            v = 0                                          # DEV-437: no settings at all and they cannot be
    except Exception:                                      # written: hidden, or the brain cannot repair the drive
        if _im is None:
            raise
        v = 0
    hide = v is not None and int(v) == 0                   # absent key -> visible
    if _im is None:
        os.stat("code.py")                                 # missing -> OSError -> visible
    # The libraries code.py imports on EVERY boot (without them code.py dies,
    # so the brain must fail open to be recoverable). Optional, lazily imported
    # ones (noknok_usb, module_flasher) are deliberately not checked. Each ships
    # precompiled (.mpy, tools/build_mpy.ps1) or as source on a maker's brain -
    # either counts. Checking only noknok.py made an .mpy brain fail open:
    # drive visible, every program write refused, the product download saved
    # nowhere (2 Oct 2026).
    # DEV-283: noknok_main = the program body (code.py is only a stub that imports it).
    for lib in ("noknok", "noknok_rpc", "noknok_main") if _im is None else ():
        found = False
        for ext in (".mpy", ".py"):
            try:
                os.stat(lib + ext)
                found = True
                break
            except OSError:
                pass
        if not found:
            raise OSError("%s library missing" % lib)
    if hide:
        storage.disable_usb_drive()
        # Bench-proven 15 Sep 2026: with the drive disabled CircuitPython makes
        # the filesystem WRITABLE to the program by default (read-only-to-code
        # only exists to let a PC write). So say it explicitly — this line is
        # the whole policy; noknok.writable() lifts it for a few hundred ms.
        storage.remount("/", readonly=True)
        print("noknok boot: CIRCUITPY drive hidden (NOKNOK_USB_DRIVE = 0), filesystem read-only to code")
    else:
        print("noknok boot: CIRCUITPY drive visible (maker mode)")
    _usb_host_at_boot()
except Exception as e:
    print("noknok boot: fail-open, drive visible:", e)
