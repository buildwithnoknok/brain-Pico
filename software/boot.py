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
    """ESP32-S2/S3 brain (DEV-319): make the one USB port a HOST for the noknok USB
    modules. On these chips the same controller is either a USB device (CIRCUITPY
    drive + USB console) or a host, and CircuitPython only lets boot.py choose
    (creating usb_host.Port here; code.py then gets the same port back). Runs only
    when settings.toml sets the USB host pins (NOKNOK_USB_DP / NOKNOK_USB_DM =
    "IO20" / "IO19" on the S3) AND the brain passed the fail-open checks above, so a
    damaged brain stays a USB device and can be recovered over USB.
    Way back to device mode on a host-mode brain: safe mode (hold BOOT while
    pressing RESET) skips boot.py, or remove the two keys from settings.toml.
    The Pico (RP2) brain's PIO host port is created later by noknok_usb: nothing here."""
    import sys
    if sys.platform != "Espressif":
        return
    dp, dm = os.getenv("NOKNOK_USB_DP"), os.getenv("NOKNOK_USB_DM")
    if not dp or not dm:
        return
    try:
        import board
        import usb_host
        usb_host.Port(getattr(board, str(dp).strip()), getattr(board, str(dm).strip()))
        print("noknok boot: USB port is a host (NOKNOK_USB_DP/DM set), no USB drive or USB console")
    except Exception as e:
        print("noknok boot: USB host not started, USB stays a device:", e)


try:
    v = os.getenv("NOKNOK_USB_DRIVE")                      # int 0/1, or None if absent
    hide = v is not None and int(v) == 0                   # absent key -> visible
    os.stat("code.py")                                     # missing -> OSError -> visible
    # The libraries code.py imports on EVERY boot (without them code.py dies,
    # so the brain must fail open to be recoverable). Optional, lazily imported
    # ones (noknok_usb, module_flasher) are deliberately not checked. Each ships
    # precompiled (.mpy, tools/build_mpy.ps1) or as source on a maker's brain -
    # either counts. Checking only noknok.py made an .mpy brain fail open:
    # drive visible, every program write refused, the product download saved
    # nowhere (2 Oct 2026).
    # DEV-283: noknok_main = the program body (code.py is only a stub that imports it).
    for lib in ("noknok", "noknok_rpc", "noknok_main"):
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
