# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_board.py - the brain's board profile + the USB host shim (DEV-320).
#
# One brain codebase runs on two brain boards: the Raspberry Pi Pico 2 W (RP2350)
# and the ESP32-S3 (DevKitC-1 N8R8, Waveshare ESP32-S3-Zero). Everything that
# differs between them and is a FACT of the chip or of our CircuitPython image
# lives here, in one place. Everything a maker may change (which pins the I2C
# buses and the USB host port use) stays a SETTING in settings.toml (DEV-74);
# each board has its own settings file (Pico: software/settings.toml, S3:
# software/boards/<board>/settings.toml).
#
# The board is detected at import from the running firmware (no manual flag):
#   board.board_id       "raspberry_pi_pico2_w", "espressif_esp32s3_devkitc_1_n8r8", ...
#   os.uname().machine   "... with rp2350a" / "... with ESP32S3" -> the chip family
#
# Facts per chip family:
#   usb_host   which USB host backend this chip has:
#              "pio"    RP2040/RP2350: PIO-USB on any two consecutive GPIOs, the port
#                       is created when the first USB module is looked for (noknok_usb).
#              "native" ESP32-S3: the chip's own USB controller, fixed pins IO20 (D+) /
#                       IO19 (D-). The SAME controller is either a USB device (CIRCUITPY
#                       drive + USB console) or a host, and CircuitPython only lets
#                       boot.py choose: usb_host_at_boot() below, called by boot.py.
#              None when this CircuitPython build has no usb_host module.
#   setup      ways a customer can hand over the WiFi: "hotspot" everywhere, "ble" on
#              the ESP32-S3 (the Pico 2 W has no BLE under CircuitPython, ADR-001).
#   console    "usb": the REPL is USB CDC. "uart": our ESP32-S3 image puts the REPL on
#              UART0, IO43 TX / IO44 RX, 115200 (decision D-020, built into the image:
#              tools/bench/s3rig/build_cp_usbhost.sh). A fact of the image, never a
#              setting; those pins are reserved (pin_problem() refuses them for a bus).
#   store      "nvm": the Store lives in microcontroller.nvm on both (ADR-003).
#
# Product scripts and the Conductor never import this module for board facts:
# they use noknok / noknok_usb, which ask here. Imported by noknok.py at import and
# by boot.py (USB host start); it imports nothing heavy and never noknok itself.

import os

__version__ = "1.0.2"   # 1.0.2 = DEV-223: our own Pico 2 W build reports itself as raspberry_pi_pico2_w; 1.0.1 = DEV-319: board_pin() resolves "IOnn" to the chip pin when the board file has no such name (S3-Zero IO19/IO20); 1.0.0 = DEV-320: board profile, USB host shim, reserved pins

# Chip family -> facts. Keep this table small: it is in RAM on every boot.
_FAMILIES = {
    "rp2350":  {"usb_host": "pio",    "setup": ("hotspot",),        "console": "usb"},
    "rp2040":  {"usb_host": "pio",    "setup": ("hotspot",),        "console": "usb"},
    "esp32s3": {"usb_host": "native", "setup": ("hotspot", "ble"),  "console": "uart",
                "console_pins": ("IO43", "IO44"), "usb_pins": ("IO20", "IO19")},
}
# Any other chip: if the build has usb_host, the port is made the plain way at code time
# ("generic", the pre-DEV-320 behaviour; also what host-Python tests see).
_UNKNOWN = {"usb_host": "generic", "setup": ("hotspot",), "console": "usb"}

_profile = None
_port = None            # the one usb_host.Port of this brain (shim cache)


def _family(machine):
    """'rp2350' / 'rp2040' / 'esp32s3' / ... from os.uname().machine
    ('Raspberry Pi Pico 2 W with rp2350a', 'ESP32-S3-DevKitC-1-N8R8 with ESP32S3')."""
    chip = machine.rsplit(" with ", 1)[-1].strip().lower().replace("-", "")
    for fam in _FAMILIES:
        if chip.startswith(fam):
            return fam
    return chip or "unknown"


def _has_usb_host():
    try:
        import usb_host     # noqa: F401 - only asks whether the build has it
        return True
    except ImportError:
        return False


def profile(refresh=False):
    """This brain's board profile (cached). A dict:
      board         board.board_id, e.g. "raspberry_pi_pico2_w"
      family        chip family: "rp2350", "rp2040", "esp32s3", or the raw chip name
      usb_host      "pio" | "native" | "generic" (other chip) | None (no usb_host in the build)
      setup         ("hotspot",) or ("hotspot", "ble")
      console       "usb" | "uart"
      console_pins  ("IO43", "IO44") on the S3 image, else None (reserved pins)
      usb_pins      fixed (D+, D-) of a native host, else None (PIO: any pair)
      store         "nvm"
      nvm_bytes     size of microcontroller.nvm (the Store's room), or None
    Works on a host Python too (tests): board/os.uname missing -> "unknown"."""
    global _profile
    if _profile is not None and not refresh:
        return _profile
    try:
        import board
        board_id = board.board_id
        if board_id == "noknok_pico2w":     # DEV-223: our own build of the same board (two slots);
            board_id = "raspberry_pi_pico2_w"   # the app and noknok_release know it by this name
    except (ImportError, AttributeError):
        board_id = "unknown"
    try:
        machine = os.uname().machine
    except AttributeError:
        machine = ""
    fam = _family(machine)
    facts = _FAMILIES.get(fam, _UNKNOWN)
    try:
        import microcontroller
        nvm = len(microcontroller.nvm) if microcontroller.nvm is not None else None
    except (ImportError, AttributeError, TypeError):
        nvm = None
    _profile = {
        "board": board_id,
        "family": fam,
        "usb_host": facts["usb_host"] if _has_usb_host() else None,
        "setup": facts["setup"],
        "console": facts["console"],
        "console_pins": facts.get("console_pins"),
        "usb_pins": facts.get("usb_pins"),
        "store": "nvm",
        "nvm_bytes": nvm,
    }
    return _profile


def summary():
    """The profile for the app (hello) and logs: small, JSON-ready, plus the heap
    size right now (free + in use: the brain's memory limit for products)."""
    p = profile()
    out = {"id": p["board"], "family": p["family"], "usb_host": p["usb_host"],
           "setup": list(p["setup"]), "console": p["console"]}
    try:
        import gc
        out["heap"] = gc.mem_free() + gc.mem_alloc()
    except (ImportError, AttributeError):
        pass
    return out


def describe():
    """One log line: 'raspberry_pi_pico2_w (rp2350): USB host pio, setup hotspot, console usb'."""
    p = profile()
    return "%s (%s): USB host %s, setup %s, console %s%s" % (
        p["board"], p["family"], p["usb_host"] or "none", "+".join(p["setup"]),
        p["console"], (" " + "/".join(p["console_pins"])) if p["console_pins"] else "")


# ── Reserved pins ────────────────────────────────────────────────────────────

def board_pin(name):
    """The pin object for a settings.toml pin name: board.<name>, or, for an ESP32
    name "IOnn" the board file does not list, the chip pin microcontroller.pin.GPIOnn
    (DEV-319: the Waveshare S3-Zero's board file has no IO19 / IO20, they are its USB
    pins). Raises AttributeError for an unknown name."""
    import board
    p = getattr(board, name, None)
    if p is not None:
        return p
    import sys
    if sys.platform == "Espressif" and name[:2] == "IO" and name[2:].isdigit():
        try:
            import microcontroller
            p = getattr(microcontroller.pin, "GPIO" + name[2:], None)
        except ImportError:
            p = None
        if p is not None:
            return p
    raise AttributeError("%s is not a pin on this board" % name)


def pin_problem(group, names, label):
    """None if the pin pair `names` (settings.toml pin names) may be used for the pin
    group `group` ("i2c_a", "i2c_b", "usb") on this board, else the reason (text for
    noknok.pin_config()'s problems list). Pins are compared as board objects, so an
    alias (board.TX for IO43) is caught too.
      - the console pins of our S3 image are never a bus;
      - a native USB host has fixed pins: the "usb" group must be exactly them, and
        no I2C bus may use them."""
    p = profile()
    try:
        import board
        objs = [getattr(board, n) for n in names]
        def _is(n, ref):
            return getattr(board, ref, None) is n
    except (ImportError, AttributeError):
        objs = list(names)
        def _is(n, ref):
            return n == ref
    for ref in (p["console_pins"] or ()):
        for n, o in zip(names, objs):
            if _is(o, ref):
                return ("%s is off: %s is the console pin of this board (%s, fixed in the "
                        "brain image) - pick other pins in settings.toml" % (label, n, ref))
    usb = p["usb_pins"]
    if usb and p["usb_host"] == "native":
        if group == "usb":
            if not (_is(objs[0], usb[0]) and _is(objs[1], usb[1])):
                return ("%s is off: this board's USB host port is fixed at D+ %s / D- %s "
                        "(settings.toml NOKNOK_USB_DP / NOKNOK_USB_DM)" % (label, usb[0], usb[1]))
        else:
            for n, o in zip(names, objs):
                if _is(o, usb[0]) or _is(o, usb[1]):
                    return ("%s is off: %s is a pin of this board's USB port - pick other "
                            "pins in settings.toml" % (label, n))
    return None


# ── USB host shim ────────────────────────────────────────────────────────────
# One call for every backend: usb_host_port(dp, dm) returns the brain's host port.
# noknok_usb (the USB module drivers) is the only caller in the brain code.

def usb_host_port(dp, dm):
    """The brain's usb_host.Port (created once, then cached). dp / dm are board pin
    objects (noknok.pins("usb")).
      pio:    creates the PIO-USB port now (the Pico's existing behaviour).
      native: the port boot.py already made a host; CircuitPython hands the same
              port back. If boot.py did not (keys added after power-up, or boot.py
              failed open), CircuitPython refuses and the error says to restart.
    Raises RuntimeError when this build has no USB host."""
    global _port
    if _port is not None:
        return _port
    backend = profile()["usb_host"]
    if backend is None:
        raise RuntimeError("this brain's CircuitPython build has no USB host (usb_host)")
    import usb_host
    try:
        _port = usb_host.Port(dp, dm)
    except Exception as e:
        if backend == "native":
            raise RuntimeError("USB host port not available (%r): on this board boot.py makes "
                               "the USB port a host at power-up when settings.toml has "
                               "NOKNOK_USB_DP / NOKNOK_USB_DM - check the keys and restart" % (e,))
        raise
    return _port


def usb_host_at_boot(env=os.getenv, out=print):
    """Called by boot.py after its fail-open checks passed. On a board with a NATIVE
    USB host (ESP32-S3) and NOKNOK_USB_DP / NOKNOK_USB_DM set, make the USB port a
    host now (the only moment CircuitPython allows it): the brain then has no
    CIRCUITPY drive and no USB console (console = UART0, recovery = the browser
    flasher, tools/image/README.md). Nothing on a PIO board (the Pico makes its port
    later, in code.py) or without the keys. Never raises: a failure keeps the port a
    USB device, which is the recoverable state. Returns True when the port is a host.
    Way back to device mode: remove the two keys from settings.toml (over the UART console).
    In safe mode, after repeated crashes, boot.py does not run and the port is a device too."""
    global _port
    p = profile()
    if p["usb_host"] != "native":
        return False
    dp, dm = env("NOKNOK_USB_DP"), env("NOKNOK_USB_DM")
    if not dp or not dm:
        return False
    names = (str(dp).strip(), str(dm).strip())
    try:
        why = pin_problem("usb", names, "USB host port")
        if why:
            raise ValueError(why)
        import board
        import usb_host
        _port = usb_host.Port(board_pin(names[0]), board_pin(names[1]))
        out("noknok boot: USB port is a host (NOKNOK_USB_DP/DM set), no USB drive or USB console")
        return True
    except Exception as e:
        out("noknok boot: USB host not started, USB stays a device:", e)
        return False
