# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok.py  v1.9
# CircuitPython library for the noknok modular ecosystem
# Raspberry Pi Pico — I2C master ("Conductor")
#
# v1.1 (Sam): added Conductor.check_factory_reset() — hold the knob button 5 s
#             to wipe creds/state and reboot into the noknok-setup-xxxx AP.
# v1.2 (Sue): check_factory_reset(knob_status) now takes the KnobStatus the
#             product already read, instead of reading the knob itself — a second
#             read was eating the rotation delta and breaking knob control.
# v1.3 (Sue): factory reset no longer wipes noknok_state.json (the I2C address
#             map). A soft reset doesn't power-cycle modules, so they keep their
#             addresses; keeping the map lets the next product find them.
# v1.4 (Sam): app-driven role assignment ("PoC v1 Step 3"). Added
#             Conductor.detect_interaction() — watch a module type for a NEW
#             physical interaction (knob turn/press, LED-button press) and return
#             the UID of the module the customer touched. Added
#             Conductor.append_role() — write a single role->UID entry into
#             noknok_roles.json (compatible with load_roles()). Both are additive;
#             no existing methods changed.
# v1.5 (Sue): detect_interaction() now guides the customer with light + sound —
#             LED buttons go amber (waiting) / green (assigned), a buzzer "ready"
#             beep when a choice is requested, and a green flash + confirm beep on
#             the module they pick. Best-effort; never breaks detection.
# v1.6 (Sue): noknok Display support — TYPE_DISPLAY (0x05) threaded through
#             enumeration / state / roles, plus the NoknokDisplay driver, RGB565
#             colour helpers and a BUILT-IN 8x16 font, so text at ANY pixel size
#             works with no extra font files on the Pico.
# v1.7 (Sue): DEV-18 — no filesystem writes while a product runs. Bench-proven
#             15 Sep 2026: on RP2 flash ANY FAT write can destroy the whole
#             directory on a power cut (3 pulls, 3 losses, one total). So:
#             - the FS is read-only to the program by default (boot.py);
#               setup/OTA-time writes go through writable() + write_atomic()
#               into /data, whose directory block is not the one naming
#               code.py / noknok.py / lib;
#             - everything that changes at runtime lives in the Store —
#               microcontroller.nvm on every shipping brain (self-healing;
#               no noknok board fits FRAM, DEV-40 cancelled; an optional
#               maker-wired I2C FRAM at 0x50 is supported): module state, roles,
#               settings (DEV-34), event history, a credentials copy;
#             - enumeration gives a known module its previous address, so
#               the state stops changing from boot to boot.
#             Pins come from settings.toml (since v1.15 ONLY from there, DEV-74).
# v1.8 (Sue): DEV-34 — reachable by the app while the product runs. Every
#             driver read/write and Conductor.sleep() call _service(), the
#             hook code.py points at noknok_rpc.service (non-blocking,
#             throttled; ~1 ms idle, bench-soaked 17 Sep 2026). conductor()
#             exposes the product's Conductor to the RPC handlers; the
#             factory-reset wipe is a module function shared with the
#             `factory_reset` op. No API removed; makers add zero lines.
# v1.9 (Sue): DEV-41 — the Display for everyone. d.print() works like Python's
#             print() (cursor, wrapping, scrolling); d.icon("wifi") draws from a
#             built-in named icon set rendered on the Pico and blitted, so the
#             module needs no icon store; d.image("/pic.bmp") draws a 1-bit BMP;
#             d.region()/d.set() update a named box by name. New Bitmap class
#             (ASCII-art or .bmp -> 1bpp). Fixed the native text sizes: the
#             module has ONE 8x8 font scaled 1-8 (8..64 px), the old table
#             assumed an 8x16 font and drew 16 px text 8 px tall.
# v1.10 (Sue): DEV-46 — noknok LEDs 16x (RGBW, module type 0x06) in c.leds16,
#             manifest type "usb_leds_16x". USB modules are now told apart by
#             their 0xF0 type byte, not the PID (all noknok USB apps share
#             0x4E4E) — before this, every USB module became an 8x NoknokLEDs.
#             The 8x ring (c.leds) is unchanged.
# v1.11 (Sue): DEV-46 — read-only "info" settings: c.settings.info(id, fn)
#             shows a live value (e.g. the LEDs 16x temperature) on the app's
#             settings page. Computed on each settings.get, never stored;
#             the app cannot set it.
# v1.12 (Sue): DEV-65 — flash-layout gate in the library: firmware_report() shows
#             layout_image / layout_installed / blocked per module, and
#             update_all() refuses (fail closed) any I2C module whose bootloader
#             layout is not EXACTLY the image's — a wrong-layout image hangs the
#             module until SWD. update_all(check_layout=False) is bench-only.
# v1.13 (Sue): DEV-65 follow-up from the first run on real modules —
#             bootloader_version() now ALWAYS sends BOOT after entering the
#             bootloader, even if the read fails (before, a failed read left the
#             module parked at 0x7E, invisible to enumerate()); "layout read but
#             unknown" (stage-1 older than 1.2.0) is remembered so it is not
#             re-read, with a full re-enumeration, on every call.
# v1.14 (Sue): DEV-101 — the Store probes an I2C FRAM only with NOKNOK_FRAM = 1.
# v1.15 (Sue): DEV-74 — no hard-coded GPIOs: pin_config() takes I2C bus A, the
#             optional bus B (NOKNOK_I2C_B_SDA / _SCL) and the USB host pins only
#             from settings.toml, keeps a last-known-good copy in the Store and
#             lists problems. Two I2C buses: one enumeration over both (polled in
#             turn, still ~3 s), one shared address space, c.i2c_b, module.i2c_bus,
#             "i2c_bus" in the saved state and firmware_report(); rescue probes
#             both buses; Conductor.deinit() releases both.
# v1.16 (Sue): DEV-123 — NoknokPicoHub driver (type 0x07, the noknok PicoHub's
#             power manager) as c.picohub: status(), source_caps(), set_rail(),
#             cycle_rail(), reset_pico(), set_min_input_voltage(), clear_faults();
#             CRC-checked, one retry, then PicoHubError. Modules without a driver
#             now keep their address reserved in the saved state. No OTA for
#             0x07 until its bootloader exists (DEV-124).
# v1.17 (Sam): DEV-124 — firmware update for the PicoHub power manager (type
#             0x07, CH32X035, bootloader layout 3): "picohub" joins the firmware
#             groups and the parked-module rescue map; the X035 stage-1's
#             refusal of a foreign image (error 9) has a plain message.
# v1.18 (Sam): DEV-133 — USB module updates go around a hard reset of the brain
#             (the Pico PIO-USB host misses a re-enumeration within one session,
#             DEV-45). update_module() on USB only records the update in the
#             Store ("usb") and sends 0xB0, returning "pending"; usb_fw_pass(),
#             run after enumerate_all() on the next boot, flashes every module it
#             finds in its bootloader (PID 4E42) from the cache (= USB rescue),
#             verifies the version one boot later, at most 2 flashes and 2 0xB0
#             requests per serial. USB serial -> type is remembered in the Store.
# v1.19 (Sue): DEV-108 — NoknokDisplay no longer drops to 80x160 portrait when one
#             GET_INFO reply is lost (a landscape product crashed "region ... is off
#             the panel"): info() tries 3 times, then falls back to the module's boot
#             geometry 160x80 (or the one rotation()/orient() asked for), logs that
#             once, and backs off 2 s instead of asking again on every draw.
# v1.20 (Sue): DEV-106 — stage1_update() remembers the stage-1 version read back
#             after the install (module.bootloader, _bl_seen, Store "bl"), so the
#             layout gate no longer judges the module by its old stage-1.
#             DEV-147 — bootloader_version() sends 0xB0 a second time after 200 ms
#             when the module did not appear at 0x7E (healthy modules missed the
#             first one after an OTA flash / on due boots).
# v1.21 (Sue): DEV-119 — enumerate() scans each bus once after the restore and
#             never hands out an address where something already answers (a
#             Qwiic / Stemma QT board at a fixed address), logging it. Restore is
#             identity-checked, INTERIM (ADR-005): a remembered address is only
#             trusted if its 0xB1 reply starts with PROTOCOL_VERSION (3 tries);
#             _restore_identity() is the one place DEV-21 swaps for 0xB4 GET_ID.
# v1.22 (Sam): DEV-155 — a module with the LEGACY monolithic bootloader (e.g. a
#             Knob with app 2.1.0) answers the bootloader's 0xB1 with its status
#             bytes padded with zeros, (0,0,0,0,0), not with silence. That was
#             taken for "stage-1 without a layout byte" (layout None: app updates
#             refused, a daily "stage-1 refused" alert). Any reply that is not a
#             real stage-1 version (protocol byte 0x01, major >= 1) now means
#             legacy (None, layout 0), also for a value already remembered in the
#             Store. Needs module_flasher.py from the same commit.
# v1.23 (Sue): DEV-109 — settings.set from the app (apply_remote) only accepts keys
#             the product declared with s.defaults(); any other key is rejected
#             ("unknown setting"), never stored, never handed to the product. The
#             product's own s.set() is unchanged.
# v1.24 (Sue): DEV-178 — all output goes through _print(): usb_cdc.console.write
#             with write_timeout 0, never print() (which waits forever when the
#             host does not read). console_file for tracebacks.
#             DEV-172 — hard_reset(): every deliberate reset switches the WiFi
#             radio off first (a reset with the radio busy hung the next boot on
#             the bench). factory_reset() uses it.
# v1.25 (Sue): DEV-188 — a brain with NO saved modules (wiped, or Store lost) adopts
#             noknok modules that kept their address while it was wiped: an unknown
#             address that answers 0xB1 with PROTOCOL_VERSION is sent through the
#             bootloader round trip (0xB0 -> 0x7E -> boot), one at a time, and the
#             0x7F sweep adopts it (_adopt_orphan). A foreign board gets at most one
#             0xB1 probe there; a brain with saved modules never writes to unknown
#             addresses (DEV-119 unchanged). No bootloader answer = still skipped.
# v1.26 (Sue): DEV-204 — restore compares the firmware version a module reports with the
#             one saved for that UID ('fw' in the Store record); a mismatch = a different
#             module at the saved address: not restored, sent through the bootloader round
#             trip, re-adopted at 0x7F with its real UID + type, [MODULE] event.
#             Modules seen at 0x7F this boot are _verified; verify_modules() round-trips
#             the others. check_factory_reset() only wipes after the knobs verified.
#             (set_event_hook() was removed in 1.62.0, nothing used it.) A pass that
#             round-tripped the PicoHub ends in hard_reset() (fresh USB host, DEV-133).
# v1.28 (Sue): DEV-21 (ADR-005) — identify(address, bus): 0xB4 GET_ID -> (uid, type),
#             valid CRC-8 + known type + real UID only. Restore asks it first: the saved
#             UID = restored; another noknok UID = stale entry, not restored, round trip
#             to 0x7F; silence from a module saved with 0xB4-capable firmware (GET_ID_SINCE)
#             = foreign, not restored. Old firmware keeps the DEV-119/DEV-204 0xB1 check.
#             Rescue asks 0xB4 at 0x7E for a UID the state does not know, only from a
#             stage-1 newer than 1.2.0 (DEV-22). No bus scanning: saved addresses only.
# v1.29 (Sue): DEV-21 (Sam's review) — the rescue gate is per flash layout (0xB1 byte 4):
#             V003 (layout 2) from stage-1 1.3.0, X035 (layout 3, PicoHub) from 1.1.0
#             (_BL_GET_ID_SINCE). 1.28 compared versions across chip families and shut
#             the X035 1.1.0 out. Unknown layouts never get 0xB4.
# v1.30 (Sam, exploration, DEV-245): I2C bus clear in _init_i2c(). A third-party
#             chip interrupted mid-read holds SDA low through a Pico reset (PicoHub keeps
#             the bus powered); busio.I2C then failed and the whole bus was skipped.
#             _bus_clear() clocks SCL (max 9) until SDA is free, then sends a STOP. A bus
#             that is switched off (SDA and SCL both low) is left alone. Never raises;
#             also run before the Store's temporary FRAM bus (every bus open, ADR-011).
# v1.31 (Sue): DEV-249 — factory reset also wipes the Store key "thirdparty" (third-party
#             board namings + OLED height the app saved), like roles and settings.
# v1.34 (Sam): DEV-316 — _entry_bus() resolves the module's own bus by UID when an entry has no
#             "i2c_bus" (it fell back to bus A: a bus-B module's 0xB0 went to the wrong bus).
# v1.33 (Sue): DEV-302 — Store writes allocate no record-sized block: the record is encoded
#             piece by piece (_RecWriter) into ONE 4 KB buffer taken at the first Store use,
#             the event ring is trimmed in place. The old path built each ~4 KB record 4-6
#             times (dumps, encode, header concat, _fit) and failed with MemoryError after
#             every module update of the daily OTA pass. Record format unchanged.
# v1.36 (Sam): DEV-320 — board profile (noknok_board): the console rule below asks the
#             profile instead of os.uname(); pin_config() refuses pins the board reserves
#             (S3 image console IO43/IO44, the S3's fixed USB host pins IO20/IO19 for a bus;
#             the S3 USB group must be exactly IO20/IO19); _pin_name() knows IOxx names.
#             No noknok_board on the brain = the old behaviour (guarded import).
# v1.37 (Sue): DEV-120 — factory reset also forgets the product slot record (Store "pslot",
#   noknok_install): after a reset the same product is downloaded fresh, as before.
# v1.32 (Sue): DEV-298 — USB stage-1 bootloader update (CH32V203, bootloader 2.0.0 /
#             flash layout 4). usb_fw_pass() reads 0xB1 of every module it finds in its
#             bootloader (kept as "bl" in the USB Store record, None = 1.x) and carries
#             out bootloader visits scheduled with usb_schedule_visit(): "read" (one
#             dedicated version read per module lifetime, then BOOT) or a stage-1
#             version (install from get_stage1(layout, version), the module comes back
#             in its bootloader, the app is pushed on the next boot, verified on the one
#             after). Caps: 2 installs per published version, 2 read visits. New
#             usb_bootloader(serial). Needs noknok_usb 1.4.
#
# Quick start:
#   from noknok import Conductor
#   c = Conductor()
#   c.enumerate()                             # discover all modules (~3 s)
#   c.load_roles()                            # load noknok_roles.json (optional)
#   c.role["volume_knob"].value               # access by role name
#   c.buzzer[0].play(440, 500)                # or by type + index
#   c.ledbutton[0].set_color(255, 0, 0)       # red LED on LED button module
#   c.display[0].text("Hello", size=24)       # text on the display module
#   c.display[0].print("Hello World")         # ...or just print() to it
#   c.display[0].icon("wifi", x=60, y=2)      # built-in icon, any size

import busio
import board
import time
import json
import os
import struct

__version__ = "1.66.0"   # 1.66.0 = DEV-505: release_behind(), Conductor.bootloader_state(); 1.65.0 = DEV-59: signed_only(), image_release(): an image with the noknok program inside takes only signed software; 1.64.0 = DEV-466: long_step(), long_hook: the guard against a frozen product is off while the brain saves or searches; 1.63.1 = DEV-473: a factory reset also deletes the slot records on the drive; 1.63.0 = DEV-479: Conductor.orphans(), may_reset: setup mode repairs addresses before the hotspot and keeps an accepted request; 1.62.0 = DEV-470: set_event_hook() and Conductor.save_roles() removed, nothing used them; 1.61.1 = DEV-384: docstrings only; 1.61.0 = DEV-210: lost settings stay "lost" until a restore or a reset; keys touched since are remembered and a restore leaves them alone; 1.60.1 = DEV-359: asked again before a repeated 0xB0; DEV-210: no settings declared = "none", never "lost"; 1.60.0 = DEV-359: flash_protection(); a stage-1 is sent only to a module that says it is not read-protected; 1.59.0 = DEV-210: settings origin / epoch / gen (Settings.state()); a failed settings write is really tried again; 1.58.4 = DEV-415: the module search listens until 2.9 s after a hard reset; 1.58.3 = DEV-445: nvm_ready(); 1.58.2 = DEV-443: OWN_SETTINGS_KEY; 1.58 = DEV-421: lock_fs(); DEV-225: own_image() is true on the ESP32-S3 image; 1.57 = DEV-418: before_reset (called by hard_reset); 1.56 = DEV-399: time_valid() / set_time_source() (date on every brain), newcomers() + "newcomers" Store key (H6); DEV-407: a hard reset after an address repair only when the PicoHub really restarted (reset cause); 1.55 = DEV-396: a factory reset also forgets a product install under way; 1.54 = DEV-398: search_hook, Store.scrub(); 1.53 = DEV-409: in_use(), own_image(), a factory reset clears every saved item of the "Saved items" table (update orders, switch, approval, crash data, clock offset); 1.52 = DEV-35: "pair" in _RESET_KEYS (factory reset forgets paired phones); 1.51 = DEV-408: fs_refused says why the last write window was refused; 1.50 = DEV-212: Store.stage(); 1.49 = DEV-390: factory_reset() ends with the "reset accepted" light signal; 1.48 = DEV-389: replace_missing() - a new module of the same type takes the place of a missing one (active set + roles), unconfirmed_modules(); 1.47 = DEV-388: after each ASSIGN the brain checks who took the address (0xB4) and restarts modules that share one; 1.46 = DEV-404/405: ota_due + floor_try in _RESET_KEYS; 1.45 = DEV-388: active set (Store "active"), H2 stop rule + 0.3 s newcomer grace, hand_over() -> the next Conductor()'s first enumerate() returns the boot result, discover(expected=); 1.44 = DEV-153: NoknokDisplay keeps an error byte its own busy polls read (read-to-clear since display fw 0.7.1) until status() reports it; 1.43 = DEV-319: pins() / env_pin() / I2C bus pins resolve names through _pin() too (1.42 only fixed the check); 1.42 = DEV-319: pin names the board file lacks but the chip has (S3-Zero IO19/IO20) are accepted via noknok_board.board_pin(); 1.41 = DEV-337: c.clock (1.40, DEV-296) reverted - it made the brain deaf after power-up; 1.39 = housekeeping: dropped X035 stage-1 1.1.0 out of _BL_GET_ID_SINCE (1.38 = DEV-303)

try:
    import noknok_board as _board   # DEV-320: board profile + USB host shim
except ImportError:
    _board = None

try:
    import storage            # CircuitPython only; absent on a host Python
except ImportError:
    storage = None


# ── Console output that never blocks (DEV-178, DEV-172 workaround B) ─────────
# CircuitPython 10's print() waits without a timeout until the USB host takes
# the bytes. When the host has the port open but does not read (a terminal left
# open, CP issue #10814), or when TinyUSB loses the console's IN transfer
# (DEV-172), the next print() hangs the whole brain: lamp, buttons, WiFi, app.
# All noknok output (this library, code.py's log(), crash tracebacks) goes
# through _print() instead: usb_cdc.console.write() with write_timeout = 0
# writes what fits right now and never waits (bench, 31 Oct: an unread port
# gives up at once instead of print()'s 13 s). A jammed console just loses
# lines; code.py keeps the last ones in its RAM ring. A maker's own print() and
# the REPL are not changed. On a host Python (tests) it falls back to print().
try:
    import usb_cdc
    _console = usb_cdc.console        # None when boot.py disabled the console
    if _console is not None:
        _console.write_timeout = 0
except (ImportError, AttributeError):
    _console = False                  # not CircuitPython: plain print()
# ESP32-S3 brain (DEV-274): its REPL also lives on a hardware UART (GPIO43/44) that
# print() feeds and that never blocks on an absent reader. With the USB port in host
# mode there is no usb_cdc console at all, so without this every brain log line was
# dropped. The Pico keeps the rule above (no UART console in its build).
if _console is None:
    try:
        if _board is not None:                  # DEV-320: the board profile knows
            if _board.profile()["console"] == "uart":
                _console = False
        elif "ESP32" in os.uname().machine:
            _console = False
    except Exception:
        pass

def _print(*args, sep=" ", end="\n"):
    """print() for noknok's own output: never blocks (see above)."""
    if _console is False:
        print(*args, sep=sep, end=end)
        return
    if _console is None:
        return
    try:
        text = sep.join(str(a) for a in args) + end
        _console.write(text.replace("\n", "\r\n").encode("utf-8"))
    except Exception:
        pass                          # output must never break the product

class _ConsoleFile:
    """File-like wrapper so traceback.print_exception(e, file=...) uses _print."""
    def write(self, s):
        _print(s, end="")
        return len(s)

console_file = _ConsoleFile()


# ── App channel servicing hook (DEV-34) ───────────────────────────────────────
# After setup the maker's product loop is the only Python running, so the app
# can only be answered when the product gives us a moment. Every module driver
# calls _service() at the top of its read/write — before it locks the bus — and
# Conductor.sleep() calls it while sleeping. code.py installs the real pump
# (noknok_rpc.service: non-blocking, throttled to 50 ms, ~1 ms when idle) with
# set_service_hook(); without a hook this is a no-op, so bench scripts and
# offline products pay nothing. Makers add zero lines.

_service_hook = None

def _event(msg):
    _print("  " + msg)

# DEV-409: is somebody using the product? Automatic updates wait until nobody does.
IN_USE_S    = 1800      # after the last turn or press
_used_until = 0.0       # time.monotonic()

def in_use(seconds=None):
    """True while the product is in use: a knob or button was used in the last 30 minutes, or the
    product said so. A product that works without being touched (a timer, a light that is on) calls
    noknok.in_use(3600) now and then: "do not update me for the next hour"."""
    global _used_until
    if seconds is not None:
        _used_until = max(_used_until, time.monotonic() + seconds)
    return time.monotonic() < _used_until

def own_image():
    """True when the brain software is part of the image and no longer on the drive (DEV-225): only
    then may an update run while nobody is there (D-050). That image carries the frozen module
    `noknok_image` with FROZEN = True (ESP32-S3 image, tools/image/freeze_set.py)."""
    try:
        import noknok_image
        return getattr(noknok_image, "FROZEN", False) is True
    except ImportError:
        return False

def signed_only():
    """DEV-59: does this brain refuse products and releases that noknok did not sign (ADR-018)? Yes when the brain
    software is part of the image: an update never changes settings.toml, so the rule cannot live there. Only
    NOKNOK_ALLOW_UNSIGNED = 1 (benches, makers; needs the USB cable) switches it off. Software on the drive: no,
    unless NOKNOK_REQUIRE_SIGNED is anything but 0 or nothing."""
    if str(env("NOKNOK_REQUIRE_SIGNED", "0")).strip() not in ("", "0"):
        return True
    return own_image() and str(env("NOKNOK_ALLOW_UNSIGNED", "0")).strip() != "1"

def image_release():
    """DEV-59: number of the noknok release this image was built for, None without one. A brain flashed by cable
    was never brought to a release: it takes its module firmware from this one."""
    try:
        import noknok_image
        return getattr(noknok_image, "RELEASE", None)
    except ImportError:
        return None

BEHIND_KEY = "behind"       # Store; not in Conductor._RESET_KEYS: a factory reset keeps the parts

def release_behind():
    """DEV-505: the release whose brain software runs here while modules stayed on older firmware:
    {"to": "2.1.0", "m": {uid: [type, installed, wanted, why]}}, else None. `why`: noknok_release._row().
    The release number itself is not stored then. Writer: noknok_release.settle()."""
    v = store().get(BEHIND_KEY)
    return v if isinstance(v, dict) and isinstance(v.get("to"), str) and isinstance(v.get("m"), dict) else None

def set_service_hook(fn):
    """Install (or clear with None) the function the drivers call to service
    the app channel between module transactions."""
    global _service_hook
    _service_hook = fn

search_hook = None      # DEV-398: called between the steps of an I2C search (setup mode serves the app)
may_reset = None        # DEV-479: fn() -> False = the search must not hard-reset now (setup data accepted, the join ends with a reset)

def _service():
    if _service_hook is not None:
        try:
            _service_hook()
        except Exception:
            pass                    # the product loop must never die for the radio
    if _settings_by_key:            # deliver app-side changes, flush after idle
        _settings_tick()

long_hook = None        # DEV-466: fn(True) before a long step, fn(False) after it (noknok_guard.hold)

class long_step:
    """`with noknok.long_step():` - this takes longer than 4 s on purpose, do not take it for a freeze.
    For a product that waits or works in one piece without using a module. c.sleep() needs no such
    block, and is the better way to wait: the app is answered meanwhile."""

    def __enter__(self):
        if long_hook is not None:
            long_hook(True)
        return self

    def __exit__(self, *exc):
        if long_hook is not None:
            long_hook(False)
        return False

_last_conductor = None

# ── Active set + boot hand-over (DEV-388, T1 boot core) ─────────────────────────
# The active set is the list of modules a set-up brain expects: Store key "active",
# {"m": {uid_or_serial: [type, "i2c"|"usb"]}, "i2c": 1, "usb": 1}. "i2c" / "usb" = that
# bus kind has been learned. It is learned automatically: the first enumerate() /
# enumerate_usb() on a brain without the flag does today's full search and records
# every module that answered (first boot after an update, first product boot after
# setup). From then on the search stops the moment every expected module has
# answered (one missing -> today's 3 s quiet limit). A module added later is NOT
# waited for until the app's "search again" (clear_active_set()) or a factory reset
# (the key is in Conductor._RESET_KEYS). Newcomers are T10 (DEV lifecycle H6).
ACTIVE_KEY = "active"

# DEV-443: a maker's own settings.toml lines, only while noknok_main makes the drive new
OWN_SETTINGS_KEY = "own_set"

# ── Date on every brain (DEV-399, lifecycle H4) ────────────────────────────────
# A brain has no battery clock. The date is valid once code.py set the RTC from the internet
# (NTP after a join, source "ntp") or from the app (op time.set, source "app"). RAM only: after
# a power cut it is invalid again until one of them happens. Products read time_valid(); the
# update orders (DEV-409) only look at the time when it is valid. No clock features here
# (time zone, summer time: the optional clock module, ADR-016).
_time_src = None

def time_valid():
    """True once the RTC holds a real date in this power-up (internet or app)."""
    return _time_src is not None

def time_source():
    """"ntp", "app" or None."""
    return _time_src

def set_time_source(src):
    """code.py only: the RTC was just set from `src` ("ntp" / "app")."""
    global _time_src
    _time_src = src

# ── Newcomers (DEV-399, lifecycle H6) ──────────────────────────────────────────
# A module that knocked during the boot search but is not in the active set and fills no
# role: it is not part of the product. Reported to the app ONCE: its UID goes into the
# Store key "newcomers" {uid: type} the first time, and only new UIDs are reported later.
NEWCOMERS_KEY = "newcomers"

def newcomers(c):
    """The modules `c` (the enumerated Conductor) found that the product does not use:
    [(uid, type)], sorted. Empty while the active set is not learned (first boot: every
    module is learned, none is new). Replacements (DEV-389) and role holders are not new."""
    act = active_set()
    if not act.get("i2c"):
        return []
    members = act.get("m") if isinstance(act.get("m"), dict) else {}
    try:
        holders = set(c._roles_map().values())
    except Exception:
        holders = set()
    skip = set(members) | holders | set(unconfirmed_modules())
    try:
        smap = c._state_map()
    except Exception:
        smap = {}
    out = []
    for u in list(c._registry) + list(c._unknown or {}):
        if u not in skip:
            info = smap.get(u) or (c._unknown or {}).get(u)
            out.append((u, info.get("type") if isinstance(info, dict) else None))
    return sorted(out)

def report_newcomers(c):
    """H6: newcomers not reported before -> saved as reported, returned [(uid, type)]. One
    Store write, only when there is something new. Never raises."""
    try:
        seen = store().get(NEWCOMERS_KEY)
        seen = dict(seen) if isinstance(seen, dict) else {}
        new = [(u, t) for u, t in newcomers(c) if u not in seen]
        if not new:
            return []
        for u, t in new:
            seen[u] = t
        store().set(NEWCOMERS_KEY, seen)
        return new
    except Exception as e:
        _print("[h6] newcomer check failed: %r" % (e,))
        return []

def active_set():
    """The active set as stored, or {} when nothing is learned yet."""
    a = store().get(ACTIVE_KEY)
    return a if isinstance(a, dict) else {}

def clear_active_set():
    """Forget the expected modules: the next boot searches fully and learns again
    ("search again" in the app; the op itself is wired by T2 / DEV-356)."""
    return store().delete(ACTIVE_KEY)

# DEV-389: modules the replacement rule picked by a best guess: {new uid: [old uid, type]}.
# An entry goes away when the app assigns a role to that module (append_role).
UNCONFIRMED_KEY = "unconfirmed"

def unconfirmed_modules():
    d = store().get(UNCONFIRMED_KEY)
    return d if isinstance(d, dict) else {}

def _active_expected(act, kind):
    """Identities of the expected modules of one bus kind ("i2c" / "usb")."""
    m = act.get("m") if isinstance(act.get("m"), dict) else {}
    return {u for u, v in m.items() if isinstance(v, (list, tuple)) and len(v) > 1 and v[1] == kind}

def _active_learn(kind, members):
    """Record `members` {identity: type} for bus kind `kind` and set its flag."""
    act = active_set()
    m = dict(act.get("m") or {})
    for u, t in members.items():
        m[u] = [t, kind]
    act = dict(act)
    act["m"] = m
    act[kind] = 1
    if store().set(ACTIVE_KEY, act):
        _print("[active] learned %d %s module(s) - later boots stop as soon as they have answered"
               % (len(members), kind.upper()))

# The brain's boot Conductor, handed to the product's first Conductor() so its first
# enumerate() returns the boot's search result without a second search (DEV-388).
_handover = None

def conductor():
    """The most recently created Conductor, or None. Lets the RPC handlers in
    code.py reach the product's own Conductor (created inside product.py)
    without creating a second one on the same pins."""
    return _last_conductor


# ── settings.toml — the one maker-facing config file ──────────────────────────
# CircuitPython reads /settings.toml natively; os.getenv("KEY") returns the
# value (str, or int for a bare number) or None when the key is absent. Makers
# wiring their own Pico change the file, never this library.
#
# PINS HAVE NO DEFAULT IN CODE (DEV-74, decided 18 Oct 2026): settings.toml is
# the only source; see pin_config() below. The repo's settings.toml carries the
# reference carrier's values (noknok PicoHub MOD-0011):
#   NOKNOK_I2C_SDA   = "GP10"    NOKNOK_I2C_SCL   = "GP11"   I2C bus A
#   NOKNOK_I2C_B_SDA = "GP20"    NOKNOK_I2C_B_SCL = "GP21"   I2C bus B (optional)
#   NOKNOK_USB_DP    = "GP0"     NOKNOK_USB_DM    = "GP1"    USB host port (optional)
# Other keys keep a default: NOKNOK_I2C_FREQ = 100000 (both buses),
# NOKNOK_USB_DRIVE = 0 (read by boot.py, see set_usb_drive() below).

SETTINGS_FILE = "/settings.toml"

def env(key, default=None):
    """settings.toml value for `key`, or `default` when absent / unreadable."""
    try:
        v = os.getenv(key)
    except Exception:
        v = None
    return default if v is None else v

def _pin(name):
    """Board pin object for a settings.toml pin name (DEV-319: via noknok_board.board_pin,
    so an ESP32 "IOnn" the board file lacks still works). Raises AttributeError."""
    name = str(name).strip()
    if _board is not None:
        return _board.board_pin(name)
    return getattr(board, name)


def env_pin(key, default):
    """A board pin named in settings.toml (e.g. "GP8"), or `default`. An unknown
    pin name is reported once and the default used. The library's own buses no
    longer use this (pin_config() has no defaults, DEV-74); kept for makers'
    scripts."""
    name = env(key)
    if not name:
        return default
    try:
        return _pin(name)
    except AttributeError:
        _print(f"[settings] {key}={name!r} is not a pin on this board — using default")
        return default


# ── Pin configuration: settings.toml is the ONLY source (DEV-74) ─────────────
# No GPIO is hard-coded in this library. Three pin groups, each a pair of keys:
PIN_GROUPS = (
    ("i2c_a", "NOKNOK_I2C_SDA",   "NOKNOK_I2C_SCL",   "I2C bus A"),
    ("i2c_b", "NOKNOK_I2C_B_SDA", "NOKNOK_I2C_B_SCL", "I2C bus B"),
    ("usb",   "NOKNOK_USB_DP",    "NOKNOK_USB_DM",    "USB host port"),
)
PINS_STORE_KEY = "pins"     # last-known-good copy in the Store
_pin_config = None

def pin_config(refresh=False):
    """The brain's pins, from settings.toml, checked. Cached; refresh=True rereads.

    Returns {"i2c_a": ("GP10", "GP11") or None, "i2c_b": ..., "usb": ("GP0", "GP1")
    or None, "source": "settings" | "last-known-good" | "none", "problems": [str]}.
    A group that is None is OFF: the Conductor brings up no bus there.

    Rules (decided with Christopher, 18 Oct 2026):
    - A group needs BOTH keys and real pin names, otherwise it is off and the
      reason is in "problems" (a typo is reported, never papered over).
    - The file is authoritative whenever it has ANY pin key: a group it leaves
      out is simply off (that is how a maker turns bus B or USB off). Having no
      I2C bus at all is reported, because then no I2C module can be reached.
    - Last-known-good: whenever the file gives a complete, problem-free set, it
      is copied to the Store (only when it changed, so no write per boot). If the
      file has NO pin key at all - lost or damaged, e.g. by a power cut during a
      PC edit - that copy is used and the problem says so.
    Callers report "problems" (code.py: console, [CFG] event, onboard LED, the
    `config` block of the hello op)."""
    global _pin_config
    if _pin_config is not None and not refresh:
        return _pin_config
    cfg = {"source": "settings", "problems": []}
    any_key = False
    for group, k1, k2, label in PIN_GROUPS:
        cfg[group] = None
        a, b = env(k1), env(k2)
        if a is None and b is None:
            continue
        any_key = True
        if a is None or b is None or not str(a).strip() or not str(b).strip():
            cfg["problems"].append("%s is off: %s and %s must both be set in settings.toml"
                                   % (label, k1, k2))
            continue
        a, b = str(a).strip(), str(b).strip()
        def _known(n):
            if _board is None:
                return hasattr(board, n)
            try:
                _board.board_pin(n)
                return True
            except AttributeError:
                return False
        bad = [n for n in (a, b) if not _known(n)]
        if bad:
            cfg["problems"].append("%s is off: %s is not a pin on this board (settings.toml)"
                                   % (label, " / ".join(repr(n) for n in bad)))
            continue
        if _board is not None:                  # DEV-320: pins the board reserves
            why = _board.pin_problem(group, (a, b), label)
            if why:
                cfg["problems"].append(why)
                continue
        cfg[group] = (a, b)

    if not any_key:
        saved = None
        try:
            saved = store().get(PINS_STORE_KEY)
        except Exception:
            pass
        if isinstance(saved, dict) and any(saved.get(g) for g, _, _, _ in PIN_GROUPS):
            for group, _, _, _ in PIN_GROUPS:
                v = saved.get(group)
                cfg[group] = (v[0], v[1]) if v and all(hasattr(board, n) for n in v) else None
            cfg["source"] = "last-known-good"
            cfg["problems"].append(
                "settings.toml has no pin settings (file lost or damaged?) - using the "
                "last known good pins: " + _pins_text(cfg) + ". Restore settings.toml.")
        else:
            cfg["source"] = "none"
            cfg["problems"].append(
                "settings.toml has no pin settings (NOKNOK_I2C_SDA / NOKNOK_I2C_SCL, ...) "
                "and no earlier copy exists - no module can be reached. Install settings.toml.")
    else:
        if cfg["i2c_a"] is None and cfg["i2c_b"] is None and not cfg["problems"]:
            cfg["problems"].append("no I2C pins in settings.toml (NOKNOK_I2C_SDA / "
                                   "NOKNOK_I2C_SCL) - I2C modules are off")
        if not cfg["problems"]:
            _remember_pins(cfg)
    _pin_config = cfg
    return cfg

def _pins_text(cfg):
    parts = []
    for group, _, _, label in PIN_GROUPS:
        if cfg.get(group):
            parts.append("%s %s/%s" % (label, cfg[group][0], cfg[group][1]))
    return ", ".join(parts) or "none"

def _remember_pins(cfg):
    """Keep a problem-free pin set as the last-known-good copy (Store, only on change)."""
    rec = {g: (list(cfg[g]) if cfg[g] else None) for g, _, _, _ in PIN_GROUPS}
    try:
        st = store()
        if st.get(PINS_STORE_KEY) != rec:
            st.set(PINS_STORE_KEY, rec)
    except Exception as e:
        _print("[settings] could not keep the last-known-good pins (%r)" % (e,))

def _pin_name(pin):
    """'GP10' for board.GP10 (best effort, for messages)."""
    for n in dir(board):
        if n[:2] in ("GP", "IO") and getattr(board, n, None) is pin:
            return n
    return str(pin)

def i2c_bus_pins():
    """[(name, sda, scl, label)] for each I2C bus settings.toml configures, e.g.
    ("A", board.GP10, board.GP11, "GP10/GP11"). For bench and test scripts that
    open their own busio.I2C. Empty when no I2C pins are set (no defaults)."""
    out = []
    for name, group in (("A", "i2c_a"), ("B", "i2c_b")):
        p = pins(group)
        if p:
            out.append((name, p[0], p[1], "%s/%s" % pin_config()[group]))
    return out

NO_PINS_MSG = ("no I2C pins in settings.toml (NOKNOK_I2C_SDA / NOKNOK_I2C_SCL, "
               "optional NOKNOK_I2C_B_SDA / NOKNOK_I2C_B_SCL) - nothing to test")

def pins(group):
    """(pin, pin) board objects for a PIN_GROUPS group, or None when it is off."""
    names = pin_config().get(group)
    if not names:
        return None
    return _pin(names[0]), _pin(names[1])


# ── Filesystem policy (DEV-18) ────────────────────────────────────────────────
# The CIRCUITPY drive is a FAT filesystem on raw flash with no journal. A power
# cut in the middle of ANY write can corrupt it — and unplugging is how a noknok
# product is switched off. Software cannot make a FAT write survive a power
# cut; it can only make sure no write is in flight when the plug is pulled and
# that the rare writes cannot destroy what is already there. Hence:
#
#   1. The filesystem is READ-ONLY to the program by default. boot.py hides the
#      CIRCUITPY drive from PCs (NOKNOK_USB_DRIVE = 0) and remounts read-only
#      (with the drive hidden CircuitPython would otherwise leave it writable).
#      A stray open(..., "w") anywhere raises OSError instead of silently
#      writing flash — the OS enforces the policy, not code discipline.
#   2. writable() opens a short window: remount rw, write, os.sync(), remount
#      ro. Windows exist for provisioning, OTA and factory reset — moments the
#      app tells the customer to keep the plug in — and NEVER while product.py
#      runs. A power cut inside a window CAN still destroy the filesystem
#      (bench-proven: the flash driver rewrites whole 4 KB blocks in place);
#      /data + DEV-38 (one-file recovery) are the mitigations, not a cure.
#   3. write_atomic() writes <path>.tmp first and renames it over the target,
#      so a power cut mid-write leaves the OLD file's bytes intact. Orphan .tmp
#      files are cleaned by clean_tmp() on the next boot.
#   4. Runtime data never touches the FAT: see Store below.
#
# Maker/bench mode (NOKNOK_USB_DRIVE = 1): the drive is visible and a PC may
# write it. CircuitPython then refuses a runtime remount, so writable() is a
# no-op and program writes raise OSError — provisioning fails loudly rather
# than the brain and the PC both writing one FAT volume. Bench file transfers
# go over the REPL (pico.py put), which is unaffected by any of this.

_write_depth = 0          # nesting counter: one remount per outermost window
_we_remounted = False     # True only if THIS window flipped the FS to rw
fs_refused = None         # DEV-408: why the last window stayed read-only (text), None = it opened

def _fs_readonly():
    """Current state of '/', or None if unknown (host Python)."""
    try:
        return storage.getmount("/").readonly
    except Exception:
        return None

def lock_fs():
    """DEV-421: code.py calls this first. boot.py made the filesystem read-only, but on the
    ESP32-S3 with its USB port as host CircuitPython makes it writable again after boot.py
    (usb_init()). True = it was open and is read-only now."""
    if _write_depth or usb_drive_visible() or _fs_readonly() is not False:
        return False
    try:
        storage.remount("/", readonly=True)
        return True
    except (RuntimeError, OSError):
        return False

class writable:
    """`with writable():` — the filesystem is writable inside the block.
    Nests safely; the outermost exit syncs and returns to read-only — but only
    if it was this window that made the FS writable. A filesystem that was
    already writable (an old rw-remounting boot.py, a maker's own boot.py) is
    left exactly as found."""

    def __enter__(self):
        global _write_depth, _we_remounted, fs_refused
        if _write_depth == 0 and long_hook is not None:
            long_hook(True)                   # DEV-466: a restart in the middle of a write costs files
        if _write_depth == 0 and storage is not None:
            _we_remounted = False
            fs_refused = None
            if _fs_readonly():
                try:
                    storage.remount("/", readonly=False)
                    _we_remounted = True
                except (RuntimeError, OSError) as e:
                    fs_refused = str(e)   # drive in use by a PC — the write will raise
        _write_depth += 1
        return self

    def __exit__(self, *exc):
        global _write_depth, _we_remounted
        _write_depth -= 1
        if _write_depth == 0 and storage is not None:
            try:
                os.sync()
            except Exception:
                pass
            if _we_remounted:
                try:
                    storage.remount("/", readonly=True)
                except (RuntimeError, OSError):
                    pass
                _we_remounted = False
        if _write_depth == 0 and long_hook is not None:
            long_hook(False)
        return False           # never swallow the caller's exception

def ensure_dir(path):
    """Create the parent directory of `path` if missing (inside a window)."""
    parent = path.rsplit("/", 1)[0] if "/" in path.strip("/") else ""
    if not parent:
        return
    try:
        os.stat(parent)
    except OSError:
        with writable():
            os.mkdir(parent)

def write_atomic(path, data):
    """Write `data` (str or bytes) to `path`: bytes go to <path>.tmp, are
    synced, then renamed over the target. Protects the FILE's bytes (the old
    content is never truncated in place) — it does NOT protect the directory
    or the FAT: on RP2 flash any directory/FAT change rewrites a whole 4 KB
    block in place, and a power cut during that can take every entry in the
    block (bench-proven 15 Sep 2026, DEV-18). Hence the rule: call this only
    at setup / OTA time, never while a product runs; runtime data goes to
    Store (FRAM / nvm). Raises OSError when the filesystem is not writable."""
    tmp = path + ".tmp"
    binary = isinstance(data, (bytes, bytearray, memoryview))
    ensure_dir(path)
    with writable():
        with open(tmp, "wb" if binary else "w") as f:
            f.write(data)
            f.flush()
        try:
            os.sync()
        except Exception:
            pass
        os.rename(tmp, path)   # replaces an existing target (MicroPython semantics)

def write_json_atomic(path, obj):
    """json.dumps(obj) → write_atomic(). Returns True on success, False when the
    filesystem is read-only; never raises."""
    try:
        write_atomic(path, json.dumps(obj))
        return True
    except OSError:
        return False

def read_json(path, default=None):
    """json.load(path), or `default` when the file is absent or malformed."""
    try:
        with open(path, "r") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default

def append_line(path, line):
    """Append one line inside a write window. Appends cannot be made atomic on
    FAT; keep them rare (audit events) and never call this from a product loop.
    Best-effort: returns False instead of raising."""
    try:
        ensure_dir(path)
        with writable():
            with open(path, "a") as f:
                f.write(line + "\n")
        return True
    except OSError:
        return False

def remove(*paths):
    """Delete files inside one write window. Missing files are ignored."""
    removed = 0
    try:
        with writable():
            for p in paths:
                try:
                    os.remove(p)
                    removed += 1
                except OSError:
                    pass
    except OSError:
        pass
    return removed

def clean_tmp(*roots):
    """Delete leftover *.tmp files from a write interrupted by a power cut.
    Called once at boot by code.py. Opens a window only if there is something
    to delete. Returns the number of files removed."""
    orphans = []
    for root in roots or ("/", DATA_DIR):
        try:
            orphans += [root.rstrip("/") + "/" + n for n in os.listdir(root) if n.endswith(".tmp")]
        except OSError:
            pass
    if not orphans:
        return 0
    n = remove(*orphans)
    if n:
        _print(f"[fs] removed {n} orphan .tmp file(s) left by an interrupted write")
    return n

# Field-written files live in their own directory. Their directory entries then
# sit in /data's own cluster, not in the root-directory block that names
# code.py / noknok.py / lib — so a power cut during a setup-time write can at
# worst lose /data/* (recoverable: re-provision, or the Store copies), never
# the brain itself. The FAT block is still shared; that residual risk is why
# such writes happen only at setup / OTA, and why DEV-38 exists.
DATA_DIR = "/data"


# ── Store: runtime data that must NEVER touch the FAT (DEV-18) ────────────────
# Everything that changes while a product runs — module state, settings (DEV-34),
# the event history, plus recovery copies of the WiFi credentials and roles —
# lives here, as one small JSON record with a CRC:
#
#   FRAM backend (optional, maker-wired I2C FM24CL64B at 0x50; no noknok board
#     fits one - the board story DEV-40 was cancelled). OPT-IN: probed only
#     with settings.toml NOKNOK_FRAM = 1 (DEV-101); unset or anything else
#     means nvm, and the bus is not touched. Two 4 KB slots,
#     written alternately with a rising sequence number; a power cut mid-write
#     leaves one slot with a bad CRC and the other intact. FRAM writes are
#     byte-atomic and wear-free, so this is genuinely power-safe.
#   nvm backend (the backend of every shipping brain): the record at microcontroller.nvm[64:]
#     (nvm[0] and nvm[1:5] belong to code.py). nvm is one 4 KB flash sector
#     rewritten in place, so a cut mid-write loses the whole record — which is
#     ACCEPTABLE only because every key here is self-healing: state is
#     re-enumerated, settings fall back to defaults, the history starts empty,
#     and credentials/roles have their primaries on the filesystem.
#
# API: st = store(); st.get(key, default); st.set(key, value); st.append(key,
# item, max_items); st.delete(key); st.wipe(). Each set() writes immediately.

STORE_MAGIC      = b"NKS1"
STORE_NVM_OFFSET = 64
FRAM_ADDR        = 0x50
FRAM_SLOT_BYTES  = 4096        # 2 slots = one FM24CL64B (8 KB); bigger chips use the same 2 slots

_crc_table = None
def _crc32(data):
    """zlib-compatible CRC-32 (table-driven; ~1 KB of RAM on first use)."""
    global _crc_table
    if _crc_table is None:
        t = []
        for i in range(256):
            c = i
            for _ in range(8):
                c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
            t.append(c)
        _crc_table = t
    crc = 0xFFFFFFFF
    for b in data:
        crc = _crc_table[(crc ^ b) & 0xFF] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFF

STORE_REC_BYTES = 4096        # the one record buffer (DEV-302): >= nvm cap and FRAM slot

class _RecFull(Exception):
    pass

class _RecWriter:
    """Writes compact JSON for a Store record straight into a fixed buffer,
    starting after the 16-byte header. Only small pieces are allocated (one
    escaped string or number at a time), never the whole record (DEV-302).
    Output is plain JSON: json.loads() reads it back like json.dumps() output."""
    def __init__(self, buf, cap):
        self.mv, self.cap, self.n = memoryview(buf), cap, 16

    def _w(self, b):
        e = self.n + len(b)
        if e > self.cap:
            raise _RecFull()
        self.mv[self.n:e] = b
        self.n = e

    def put(self, v):
        if isinstance(v, dict):
            self._w(b"{")
            first = True
            for k in v:
                if not first:
                    self._w(b",")
                first = False
                self._w(json.dumps(str(k)).encode())
                self._w(b":")
                self.put(v[k])
            self._w(b"}")
        elif isinstance(v, (list, tuple)):
            self._w(b"[")
            for i, x in enumerate(v):
                if i:
                    self._w(b",")
                self.put(x)
            self._w(b"]")
        else:
            self._w(json.dumps(v).encode())

class Store:
    def __init__(self):
        self._data, self._seq = None, 0
        self._buf = None            # record buffer, allocated on first load (DEV-302)
        self._backend = None        # "fram" | "nvm"
        self._bus = None            # a Conductor's busio.I2C when one exists
        self._fram_slot = 0         # slot the current record lives in

    # ── bus handling ─────────────────────────────────────────────────────────
    def attach(self, i2c):
        """Share a Conductor's bus (None to detach)."""
        self._bus = i2c

    def _with_bus(self, fn):
        """Run fn(i2c) on the attached bus, or on a temporary one that is
        deinit'ed afterwards so a later Conductor can claim the pins."""
        if self._bus is not None:
            try:
                return fn(self._bus)
            except (ValueError, RuntimeError):
                self._bus = None    # bus was deinit'ed under us — use a temporary one
        # Bus A pins straight from settings.toml - NOT via pin_config(), which
        # reads the Store itself (loop). No pins, no FRAM: _load() falls back
        # to nvm. No default pins in code (DEV-74).
        sda, scl = env("NOKNOK_I2C_SDA"), env("NOKNOK_I2C_SCL")
        if not sda or not scl:
            raise OSError("no I2C bus A pins in settings.toml")
        scl_pin, sda_pin = _pin(scl), _pin(sda)
        _bus_clear(sda_pin, scl_pin)    # DEV-245: every bus open (a jammed bus = wrong record)
        bus = busio.I2C(scl_pin, sda_pin, frequency=int(env("NOKNOK_I2C_FREQ", 100_000)))
        try:
            return fn(bus)
        finally:
            bus.deinit()

    # ── FRAM primitives (FM24CL64B / MB85RC: 2-byte address, then data) ──────
    @staticmethod
    def _fram_write(i2c, addr, data):
        while not i2c.try_lock():
            pass
        try:
            for off in range(0, len(data), 30):
                a = addr + off
                i2c.writeto(FRAM_ADDR, bytes([a >> 8, a & 0xFF]) + bytes(data[off:off + 30]))
        finally:
            i2c.unlock()

    @staticmethod
    def _fram_read(i2c, addr, n):
        out = bytearray(n)
        while not i2c.try_lock():
            pass
        try:
            for off in range(0, n, 32):
                a = addr + off
                chunk = memoryview(out)[off:min(off + 32, n)]
                i2c.writeto_then_readfrom(FRAM_ADDR, bytes([a >> 8, a & 0xFF]), chunk)
        finally:
            i2c.unlock()
        return out

    @staticmethod
    def _fram_present(i2c):
        while not i2c.try_lock():
            pass
        try:
            return FRAM_ADDR in i2c.scan()
        finally:
            i2c.unlock()

    # ── record encoding ──────────────────────────────────────────────────────
    @staticmethod
    def _encode(seq, data):
        body = json.dumps(data).encode()
        hdr = STORE_MAGIC + seq.to_bytes(4, "little") + len(body).to_bytes(4, "little")
        return hdr + _crc32(body).to_bytes(4, "little") + body

    @staticmethod
    def _decode(buf):
        """(seq, dict) or None for anything that is not an intact record."""
        try:
            if bytes(buf[:4]) != STORE_MAGIC:
                return None
            seq = int.from_bytes(bytes(buf[4:8]), "little")
            n   = int.from_bytes(bytes(buf[8:12]), "little")
            crc = int.from_bytes(bytes(buf[12:16]), "little")
            body = bytes(buf[16:16 + n])
            if len(body) != n or _crc32(body) != crc:
                return None
            data = json.loads(body)
            return (seq, data) if isinstance(data, dict) else None
        except Exception:
            return None

    # ── record building without big allocations (DEV-302) ────────────────────
    # The old path built every record as json.dumps() str -> .encode() bytes ->
    # header + body bytes, and _fit() encoded it once more per write: four to
    # six separate ~4 KB blocks per event. After the daily OTA pass the heap has
    # no 4 KB hole left, so every [FW] event failed with MemoryError. Now the
    # record is written piece by piece into ONE buffer allocated when the Store
    # is first used (early in boot, heap still clean); the largest allocation
    # per write is a single JSON-escaped string (an event line, ~120 B).
    def _build(self, cap):
        """Encode seq + data into self._buf. Returns the record length.
        Raises _RecFull when the record does not fit cap bytes."""
        buf = self._buf
        if buf is None:
            buf = self._buf = bytearray(STORE_REC_BYTES)
        w = _RecWriter(buf, min(cap, len(buf)))
        w.put(self._data)
        n = w.n - 16
        buf[0:4]   = STORE_MAGIC
        buf[4:8]   = self._seq.to_bytes(4, "little")
        buf[8:12]  = n.to_bytes(4, "little")
        buf[12:16] = _crc32(memoryview(buf)[16:16 + n]).to_bytes(4, "little")
        return 16 + n

    # ── load / flush ─────────────────────────────────────────────────────────
    def _load(self):
        if self._data is not None:
            return
        if self._buf is None:
            # First Store use is early in boot: the one 4 KB block every later
            # write reuses is taken while the heap is still unfragmented (DEV-302).
            self._buf = bytearray(STORE_REC_BYTES)
        self._data, self._seq = {}, 0
        # FRAM only when the maker opts in (settings.toml NOKNOK_FRAM = 1, DEV-101).
        # Default is nvm: an unrelated EEPROM/FRAM a maker wires to 0x50 must
        # never silently become the Store.
        if str(env("NOKNOK_FRAM", "0")).strip() == "1":
            try:
                def probe(i2c):
                    if not self._fram_present(i2c):
                        return None
                    best = None
                    for slot in (0, 1):
                        hdr = self._fram_read(i2c, slot * FRAM_SLOT_BYTES, 16)
                        n = int.from_bytes(bytes(hdr[8:12]), "little")
                        if bytes(hdr[:4]) == STORE_MAGIC and 0 <= n <= FRAM_SLOT_BYTES - 16:
                            rec = self._decode(hdr + self._fram_read(i2c, slot * FRAM_SLOT_BYTES + 16, n))
                            if rec and (best is None or rec[0] > best[0]):
                                best = (rec[0], rec[1], slot)
                    return best or (0, {}, 1)      # empty FRAM: first write goes to slot 0
                found = self._with_bus(probe)
                if found is not None:
                    self._backend = "fram"
                    self._seq, self._data, self._fram_slot = found
                    return
            except Exception as e:
                _print("[store] FRAM probe failed (%r) — using nvm" % (e,))
        self._backend = "nvm"
        try:
            import microcontroller
            rec = self._decode(microcontroller.nvm[STORE_NVM_OFFSET:])
            if rec:
                self._seq, self._data = rec
        except Exception:
            pass

    def _cap(self):
        if self._backend == "fram":
            return FRAM_SLOT_BYTES
        try:
            import microcontroller
            return min(len(microcontroller.nvm), 4096) - STORE_NVM_OFFSET
        except ImportError:
            return 4096 - STORE_NVM_OFFSET          # host tests

    def _fit_build(self):
        """Build the record, trimming the event ring until it fits the backend.
        Returns the record length (bytes in self._buf)."""
        cap = self._cap()
        while True:
            try:
                return self._build(cap)
            except _RecFull:
                ev = self._data.get("events")
                if not ev:
                    raise ValueError("store record too large")
                del ev[0:max(1, len(ev) // 8)]      # few rebuilds even for a full ring

    def _flush(self):
        self._seq += 1
        n = self._fit_build()
        rec = memoryview(self._buf)[:n]
        if self._backend == "fram":
            slot = 1 - self._fram_slot
            def w(i2c):
                self._fram_write(i2c, slot * FRAM_SLOT_BYTES, rec)
                back = self._fram_read(i2c, slot * FRAM_SLOT_BYTES, n)
                if bytes(back) != bytes(rec):
                    raise OSError("FRAM verify failed")
            self._with_bus(w)
            self._fram_slot = slot
        else:
            import microcontroller
            with long_step():             # DEV-466: a restart in here would empty the Store (Pico)
                microcontroller.nvm[STORE_NVM_OFFSET:STORE_NVM_OFFSET + n] = rec

    def _fit(self):
        """Kept for callers/benches: trim the event ring until the record fits."""
        self._fit_build()

    # ── public API ───────────────────────────────────────────────────────────
    @property
    def backend(self):
        self._load()
        return self._backend

    def get(self, key, default=None):
        self._load()
        return self._data.get(key, default)

    def set(self, key, value):
        """Write immediately. Returns True on success; never raises."""
        self._load()
        if self._data.get(key) == value and key in self._data:
            return True
        self._data[key] = value
        try:
            self._flush()                   # trims the event ring itself
            return True
        except Exception as e:
            _print("[store] write failed: %r" % (e,))
            return False

    def stage(self, key, value):
        """Change a value in RAM only; the next write of any key saves it too. For data that
        always comes with an event: one flash write instead of two (DEV-212)."""
        self._load()
        self._data[key] = value

    def append(self, key, item, max_items=40):
        self._load()
        lst = self._data.get(key)
        if not isinstance(lst, list):
            lst = self._data[key] = list(lst or [])
        lst.append(item)                    # in place: no copy of the ring (DEV-302)
        if len(lst) > max_items:
            del lst[0:len(lst) - max_items]
        try:
            self._flush()
            return True
        except Exception as e:
            _print("[store] write failed: %r" % (e,))
            return False

    def delete(self, key):
        self._load()
        if key in self._data:
            del self._data[key]
            try:
                self._flush(); return True
            except Exception as e:
                _print("[store] write failed: %r" % (e,)); return False
        return True

    def scrub(self):
        """Clear the nvm bytes behind the record, where an older, longer one may have left text
        (DEV-398: a WiFi password). The record itself is not touched."""
        if self.backend != "nvm":
            return
        try:
            import microcontroller
            nvm = microcontroller.nvm
            n = int.from_bytes(bytes(nvm[STORE_NVM_OFFSET + 8:STORE_NVM_OFFSET + 12]), "little")
            at, end = STORE_NVM_OFFSET + 16 + n, STORE_NVM_OFFSET + self._cap()
            if at < end and any(nvm[at:end]):
                nvm[at:end] = bytes(end - at)
        except Exception as e:
            _print("[store] scrub failed: %r" % (e,))

    def wipe(self):
        """Factory reset: empty record."""
        self._load()
        self._data = {}
        try:
            self._flush(); return True
        except Exception:
            return False

NVM_MARK = 0xA5                 # at nvm[4096], behind the Store (ESP32-S3)

def nvm_ready():
    """ESP32-S3 (DEV-445): the first nvm access of a start. Its nvm has 8 KB in a 20 KB flash area, and a save is
    safe against a power cut only while two copies fit: the upper half stays empty. CircuitPython 11.0.1 stores nvm
    only up to its last byte that is not 0, and 11.0.0 (an older image in the other slot) then writes behind its
    buffer. The mark keeps the stored part longer than the Store can ever be. Nothing to do on the Pico (4 KB)."""
    try:
        import microcontroller
        nvm = microcontroller.nvm
        if len(nvm) > 4096 and (nvm[4096] != NVM_MARK or any(nvm[4097:])):
            nvm[4096:] = bytes([NVM_MARK]) + bytes(len(nvm) - 4097)
    except Exception as e:
        _print("[store] nvm mark failed: %r" % (e,))

_store = None
def store():
    """The brain's one Store instance (lazy)."""
    global _store
    if _store is None:
        _store = Store()
    return _store


# ── Settings — the values the app and the product both change (DEV-34) ───────
# Principle (Device Protocol v1 §3): the manifest carries the schema, the
# device carries the values; a knob turn and the app's settings page change
# the same thing, so the device is the source of truth and the app a view of
# it. Values live in the Store (key "settings"), never in a file (DEV-18), and
# the Store is DESIGNED FOR nvm: one 4 KB flash sector, ~80 ms blocking per
# write, finite endurance. So: write only what changed, and only after
# IDLE_S without a change — a knob generates dozens of changes a second and a
# product must never write from its hot loop. The flush and app-side change
# callbacks both run from the servicing hook, i.e. at the top of a module
# read/write or inside c.sleep() — never inside a module transaction.
#
#   s = c.settings                      # a Settings, created by the Conductor
#   s.defaults({"brightness": 180, "color": "#FFAF5F", "on": True})
#   s.get("brightness")                 # current value
#   s.set("brightness", 200)            # device-side change (persisted later)
#   s.on_change(lambda changed: apply(changed))   # app-side changes arrive here
#
# Records: {"product": "<tag>", "values": {...}, "defaults": {...}, "seq": n, "epoch": "8 hex", "gen": n, "o": origin}.
# A record tagged for another product is ignored, so a product switch starts
# from defaults while a reinstall of the same product keeps its values.
# Origin (ADR-008 D4, DEV-210), for the app: every install writes a record, so a set-up brain without one lost it
# (a power cut during a save wipes the nvm of a Pico). "lost" is saved with the next write that happens anyway and
# stays until a restore or a reset, so an app that comes days later still knows.

SETTINGS_KEY        = "settings"
DEVICE_SETTINGS_KEY = "device_settings"
SETTINGS_IDLE_S     = 5.0      # flush this long after the last change ...
SETTINGS_MAX_WAIT_S = 60.0     # ... or at the latest this long after the first (knob held forever)
SETTINGS_MIN_GAP_S  = 30.0     # never two nvm flushes closer than this (flash wear: ~100k erases)
SETTINGS_RETRY_S    = 60.0     # after a failed write, wait this long before trying again
SETTINGS_MAX_KEYS   = 32
SETTINGS_MAX_KEY    = 32       # characters
SETTINGS_MAX_STR    = 256      # characters per string value
SETTINGS_MAX_BYTES  = 1024     # JSON size of all values of one scope

def product_tag():
    """What the current product is called in the Store: the manifest id the app
    sent at provisioning (code.py 0.17+), else the script's file name."""
    creds = read_json(DATA_DIR + "/wifi.json") or read_json("/wifi.json") \
        or store().get("wifi") or {}
    pid = creds.get("product_id")
    if pid:
        return str(pid)[:64]
    url = creds.get("script_url") or ""
    return url.rsplit("/", 1)[-1][:64] if url else "unknown"


def _check_value(key, value, default=None):
    """Why a (key, value) is not acceptable, or None if it is. Settings are
    scalars only (every config_schema type is one); a value's type must match
    the declared default's, so a phone that sends "abc" for a slider cannot
    crash the product three times and park it (bool is checked apart from
    numbers — Python's bool is an int)."""
    if not isinstance(key, str) or not key or len(key) > SETTINGS_MAX_KEY:
        return "bad key"
    if isinstance(value, bool):
        kind = "bool"
    elif isinstance(value, (int, float)):
        kind = "number"
    elif isinstance(value, str):
        if len(value) > SETTINGS_MAX_STR:
            return "string too long"
        kind = "string"
    elif value is None:
        kind = "null"
    else:
        return "must be a boolean, number or string"
    if default is not None:
        want = ("bool" if isinstance(default, bool) else
                "number" if isinstance(default, (int, float)) else
                "string" if isinstance(default, str) else None)
        if want is not None and kind != want:
            return "expected %s" % want
        # A default that looks like a colour or a time fixes the format too.
        if kind == "string":
            if _looks_like_color(default) and not _looks_like_color(value):
                return "expected #RRGGBB"
            if _looks_like_time(default) and not _looks_like_time(value):
                return "expected HH:MM"
    elif kind == "null":
        return "null not allowed"
    return None

def _looks_like_color(s):
    if not isinstance(s, str) or len(s) != 7 or s[0] != "#":
        return False
    try:
        int(s[1:], 16)
        return True
    except ValueError:
        return False

def _looks_like_time(s):
    if not isinstance(s, str) or len(s) != 5 or s[2] != ":":
        return False
    try:
        return 0 <= int(s[0:2]) <= 23 and 0 <= int(s[3:5]) <= 59
    except ValueError:
        return False


class Settings:
    def __init__(self, tag=None, key=SETTINGS_KEY):
        self._key   = key
        self._tag   = tag
        self._vals  = {}
        self._defs  = {}
        self._seq   = 0
        self._epoch, self._gen = None, 0        # this record's birth mark, writes since then (DEV-210)
        self._origin = "installed"
        self._touched = set()       # while "lost": keys set since the loss, a restore leaves them alone
        self._dirty = False
        self._first_change = 0.0    # when the current dirty period began
        self._last_change  = 0.0
        self._last_flush   = -1e9
        self._error = None          # last write failure, shown in snapshot()
        self._cbs   = []
        self._pending = {}          # app-side changes not yet delivered to on_change
        self._info  = {}            # read-only id -> provider (DEV-46), RAM only
        self._info_failed = set()   # providers that raised (logged once)
        rec = store().get(key)
        if isinstance(rec, dict) and (tag is None or rec.get("product") == tag):
            self._vals = dict(rec.get("values") or {})
            self._defs = dict(rec.get("defaults") or {})
            self._seq  = int(rec.get("seq") or 0)
            self._epoch, self._gen = rec.get("epoch"), int(rec.get("gen") or 0)
            self._origin = rec.get("o") or "stored"
            self._touched = set(rec.get("t") or ())
        elif rec is None:
            self._origin = "lost"
        elif isinstance(rec, dict):
            _print("[settings] stored values belong to %r, not %r - starting from defaults"
                  % (rec.get("product"), tag))

    # ── product API ──────────────────────────────────────────────────────────
    def defaults(self, defs):
        """Declare defaults; fills in any key that has no value yet. Values of
        the wrong type (a stale record, an old app) are replaced by the default."""
        touched = False
        for k, v in defs.items():
            if _check_value(k, v) is not None:
                _print("[settings] default %r rejected: %s" % (k, _check_value(k, v)))
                continue
            if self._defs.get(k) != v or k not in self._defs:
                self._defs[k] = v
                touched = True
            if k not in self._vals or _check_value(k, self._vals[k], v) is not None:
                self._vals[k] = v
                touched = True
        if touched:
            self._mark()
        return self

    def get(self, key, default=None):
        """The value of one setting. Without a value: the default from defaults(); for a key nobody
        declared: `default`. Reads memory only, so it is fine in every loop pass.

            c.settings.defaults({"speed": 5})
            speed = c.settings.get("speed")"""
        return self._vals.get(key, self._defs.get(key, default))

    def set(self, key, value):
        """Device-side change (a knob, the product). Persisted later — see
        _tick(). Returns True if the value changed, False if equal or rejected."""
        if key in self._info:
            _print("[settings] set %r rejected: read-only info field" % (key,))
            return False
        why = _check_value(key, value, self._defs.get(key))
        if why is not None:
            _print("[settings] set %r rejected: %s" % (key, why))
            return False
        if key in self._vals and self._vals[key] == value:
            if self._touch(key):    # chosen on purpose, also when it equals the default
                self._mark()
            return False
        if key not in self._vals and len(self._vals) >= SETTINGS_MAX_KEYS:
            _print("[settings] set %r rejected: too many keys" % (key,))
            return False
        self._vals[key] = value
        self._touch(key)
        self._mark()
        return True

    def _touch(self, key):
        """Somebody set `key` (device or app). While the settings are lost they stay lost, but the
        key is remembered, saved with the values (DEV-210). True if it is new in the list."""
        if self._origin != "lost":
            self._origin = "stored"
        elif key not in self._touched:
            self._touched.add(key)
            return True
        return False

    def _found(self):
        """A restore or a reset: the settings are not lost any more."""
        self._origin = "stored"
        self._touched = set()

    def update(self, values):
        """set() for several keys at once: `values` is a dict {key: value}. True if at least one value
        changed. A rejected value is skipped (one console line), the others are still set.

            c.settings.update({"speed": 7, "sound": False})"""
        return any([self.set(k, v) for k, v in values.items()])

    # ── read-only info fields (config_schema type "info", DEV-46) ────────────
    def info(self, key, provider):
        """Show a live, read-only value on the app's settings page, e.g.

            c.settings.info("temperature", lambda: c.leds16[0].temperature())

        `key` = the id of a config_schema entry with "type": "info".
        `provider` = a function returning a number, string, bool or None, or
        a plain constant. It is called fresh every time the app asks (about
        every 3 s while the page is open) — never stored, never written to
        flash, never passed to on_change. Keep it quick (one module read).
        If it raises, the app shows the value as empty."""
        if not isinstance(key, str) or not key or len(key) > SETTINGS_MAX_KEY:
            _print("[settings] info %r rejected: bad key" % (key,))
            return self
        if key not in self._info and len(self._info) >= SETTINGS_MAX_KEYS:
            _print("[settings] info %r rejected: too many info fields" % (key,))
            return self
        self._info[key] = provider
        self._info_failed.discard(key)
        return self

    def info_values(self):
        """Evaluate every info provider now. id -> scalar value or None."""
        out = {}
        for k, p in self._info.items():
            try:
                v = p() if callable(p) else p
            except Exception as e:
                if k not in self._info_failed:
                    self._info_failed.add(k)
                    _print("[settings] info %r failed: %r" % (k, e))
                v = None
            if not (v is None or isinstance(v, (bool, int, float, str))):
                v = str(v)
            if isinstance(v, str) and len(v) > SETTINGS_MAX_STR:
                v = v[:SETTINGS_MAX_STR]
            out[k] = v
        return out

    def all(self):
        """All settings as a new dict {key: value}. Changing that dict changes no setting: use set() or
        update(). The read-only fields of info() are not in it."""
        return dict(self._vals)

    @property
    def seq(self):
        return self._seq

    def on_change(self, callback):
        """callback(changed: dict) for changes made by the app, delivered from
        the servicing hook (top of a module read / c.sleep), never mid-transaction."""
        self._cbs.append(callback)
        return callback

    def reset(self):
        """Back to defaults (app 'Reset to defaults'). Everything that actually
        changes is handed to on_change like an app-side change, so the product
        repaints."""
        old = self._vals
        self._vals = dict(self._defs)
        changed = {k: v for k, v in self._vals.items()
                   if k not in old or old[k] != v}
        if changed:
            self._pending.update(changed)
        self._found()
        self._mark()
        return dict(self._vals)

    def flush(self, force=False):
        """Write now if anything changed (force ignores the wear gap — used
        before a reboot). Returns True if the record is now on the Store."""
        if not self._dirty:
            return True
        now = time.monotonic()
        if not force and now - self._last_flush < SETTINGS_MIN_GAP_S:
            return False
        self._epoch = self._epoch or _new_epoch()
        self._gen += 1              # also for a failed try: the retry must differ, or Store.set() skips it
        rec = {"product": self._tag, "values": dict(self._vals), "defaults": dict(self._defs), "seq": self._seq,
               "epoch": self._epoch, "gen": self._gen, "o": self._origin}
        if self._touched:
            rec["t"] = sorted(self._touched)
        if len(json.dumps(self._vals)) > SETTINGS_MAX_BYTES:
            self._error = "values too large"
            self._last_flush = now                  # back off, don't spin
            return False
        ok = store().set(self._key, rec)
        self._last_flush = now
        if ok:
            self._dirty = False
            self._error = None
        else:
            self._error = "store write failed"      # retried after SETTINGS_RETRY_S
            self._last_flush = now + SETTINGS_RETRY_S - SETTINGS_MIN_GAP_S
        return ok

    # ── app side (called by the settings.* ops) ──────────────────────────────
    def touched(self):
        """Keys set since the settings were lost ([] when they are not lost)."""
        return sorted(self._touched)

    def apply_remote(self, values, restore=False):
        """Merge values sent by the app. Returns (changed, rejected) — rejected
        maps key -> reason, so the app can show why. Rejected values never
        reach the product. Only keys the product declared (defaults()) are
        accepted (DEV-109): a LAN client cannot fill the Store with junk keys.
        restore = put lost settings back: keys touched since the loss are left
        alone, and "lost" ends, also when nothing was left to put back."""
        changed, rejected, fresh = {}, {}, False
        for k, v in values.items():
            if restore and k in self._touched:
                continue
            if k in self._info:
                why = "read-only"
            elif not isinstance(k, str) or k not in self._defs:
                why = "unknown setting"
            else:
                why = _check_value(k, v, self._defs.get(k))
            if why is None and k not in self._vals and len(self._vals) >= SETTINGS_MAX_KEYS:
                why = "too many keys"
            if why is not None:
                rejected[k] = why
                continue
            if k not in self._vals or self._vals[k] != v:
                self._vals[k] = v
                changed[k] = v
            if not restore and self._touch(k):
                fresh = True
        if changed or fresh:
            self._mark()
        self._pending.update(changed)
        if restore and len(rejected) < len(values):
            self._found()               # nothing changed = no write only for that
        return changed, rejected

    def state(self):
        """{origin, epoch, gen, seq} for hello / status (DEV-210). No module is asked."""
        # no values = the product has no settings, or has not declared them yet
        return {"origin": self._origin if self._vals else "none",
                "epoch": self._epoch, "gen": self._gen, "seq": self._seq}

    def snapshot(self):
        out = {"product": self._tag, "values": dict(self._vals),
               "defaults": dict(self._defs), "seq": self._seq,
               "dirty": self._dirty}
        if self._info:
            out["info"] = self.info_values()     # live, read-only (DEV-46)
        if self._error:
            out["error"] = self._error
        return out

    # ── internals ────────────────────────────────────────────────────────────
    def _mark(self):
        """Every change bumps seq at once (the app polls it to notice knob
        turns within its 3 s cycle); the Store write follows its own, slower
        policy (_tick) and just records the seq it saw."""
        now = time.monotonic()
        if not self._dirty:
            self._first_change = now
        self._dirty = True
        self._last_change = now
        self._seq += 1

    def _tick(self):
        """Called from the servicing hook: deliver app-side changes, then flush
        once the values have been quiet for SETTINGS_IDLE_S — or, if they never
        go quiet, SETTINGS_MAX_WAIT_S after the first change — but never two
        nvm writes closer than SETTINGS_MIN_GAP_S."""
        if self._pending:
            changed, self._pending = self._pending, {}
            for cb in self._cbs:
                try:
                    cb(changed)
                except Exception as e:
                    _print("[settings] on_change callback failed: %r" % (e,))
        if self._dirty:
            now = time.monotonic()
            if (now - self._last_change >= SETTINGS_IDLE_S
                    or now - self._first_change >= SETTINGS_MAX_WAIT_S):
                self.flush()
_settings_by_key = {}

def _new_epoch():
    return "".join("%02x" % b for b in os.urandom(4))

def settings(scope="product"):
    """The brain's Settings for a scope — one instance per scope, shared by
    every Conductor and the RPC handlers. "product" values are tagged with
    product_tag(); "device" values (meant for timezone, radios, pairing —
    DEV-35/36) survive product switches. The "device" scope exists, is served
    by settings.* and wiped by factory reset, but nothing writes it yet."""
    key = SETTINGS_KEY if scope == "product" else DEVICE_SETTINGS_KEY
    s = _settings_by_key.get(key)
    if s is None:
        s = Settings(product_tag() if scope == "product" else None, key)
        _settings_by_key[key] = s
    return s

def install_defaults(tag, defaults):
    """Provisioning-time (setup, not the hot loop): write the product's
    config_defaults so device and app agree from first boot. Same product
    (same tag) keeps its values and only gains new keys; a different product
    starts from these defaults. Immediate Store write; returns True on success."""
    defaults = {k: v for k, v in dict(defaults or {}).items()
                if _check_value(k, v) is None}          # scalars only, sane sizes
    if len(defaults) > SETTINGS_MAX_KEYS:
        defaults = dict(list(defaults.items())[:SETTINGS_MAX_KEYS])
    rec = store().get(SETTINGS_KEY)
    if isinstance(rec, dict) and rec.get("product") == tag:
        values = dict(rec.get("values") or {})
        for k, v in defaults.items():
            values.setdefault(k, v)
        values = {k: v for k, v in values.items() if k in defaults} if defaults else values
        seq = int(rec.get("seq") or 0) + 1
        epoch, gen = rec.get("epoch"), int(rec.get("gen") or 0) + 1
    else:
        values, seq, epoch, gen = dict(defaults), 1, None, 1
    _settings_by_key.pop(SETTINGS_KEY, None)          # a live instance is now stale
    return store().set(SETTINGS_KEY, {"product": tag, "values": values,
                                      "defaults": defaults, "seq": seq,
                                      "epoch": epoch or _new_epoch(), "gen": gen,
                                      "o": "installed" if values == defaults else "stored"})

def _settings_tick():
    for s in _settings_by_key.values():
        try:
            s._tick()
        except Exception:
            pass

def flush_settings():
    """Write every dirty scope now, ignoring the wear gap. Call before any
    reset / reload so the last few seconds of changes are not lost."""
    ok = True
    for s in _settings_by_key.values():
        try:
            ok = s.flush(force=True) and ok
        except Exception:
            ok = False
    return ok

def usb_drive_visible():
    """True when settings.toml asks boot.py to show the CIRCUITPY drive
    (NOKNOK_USB_DRIVE = 1). Absent key = visible (fail open, see boot.py)."""
    v = env("NOKNOK_USB_DRIVE")
    if v is None:                    # DEV-437: no settings at all in an image brain = boot.py hid it
        return not (own_image() and env("NOKNOK_I2C_SDA") is None)
    try:
        return int(v) != 0
    except (TypeError, ValueError):
        return True

def set_usb_drive(visible):
    """Rewrite NOKNOK_USB_DRIVE in settings.toml. Takes effect on the next
    power cycle (boot.py reads it). From the REPL on a shipped brain:
        >>> import noknok; noknok.set_usb_drive(True)
    then unplug/replug — the drive appears and a PC can edit files. To hide it
    again, edit settings.toml on the PC (the program cannot write while the
    drive is visible) and power-cycle. Returns True when the file was written."""
    key, val = "NOKNOK_USB_DRIVE", "1" if visible else "0"
    try:
        with open(SETTINGS_FILE, "r") as f:
            lines = f.read().split("\n")
    except OSError:
        lines = []
    out, done = [], False
    for ln in lines:
        if ln.split("=")[0].strip() == key:
            out.append(f"{key} = {val}")
            done = True
        else:
            out.append(ln)
    if not done:
        if out and out[-1] != "":
            out.append("")
        out.append(f"{key} = {val}")
    text = "\n".join(out)
    if not text.endswith("\n"):
        text += "\n"
    try:
        write_atomic(SETTINGS_FILE, text)
        _print(f"[settings] {key} = {val} — power-cycle the brain to apply")
        return True
    except OSError:
        _print("[settings] cannot write settings.toml (drive visible to a PC?) "
              "— edit it on the PC instead")
        return False


# ── CRC8 (polynomial 0x07) — matches firmware ────────────────────────────────
def _crc8(data):
    crc = 0x00
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


# ═════════════════════════════════════════════════════════════════════════════
def _bus_clear(sda_pin, scl_pin):
    """I2C bus clear (NXP UM10204 3.1.16) before busio takes the pins. A chip that
    was in the middle of a register read when the brain was interrupted (soft
    reload, crash, Ctrl-C, Pico reset while the PicoHub keeps the bus powered)
    holds SDA low forever, and busio.I2C then fails with "No pull up found": the
    whole bus is skipped. RDM-13 bench, 16 Nov 2026: an Adafruit VEML7700 did this
    6/6 times after an interrupted write-then-read; noknok modules never (0/12).
    One SCL pulse released it.
    Returns 0 = SDA free (nothing done), n = released after n SCL pulses,
    -1 = still held low after 9 pulses, -2 = SCL low as well: the bus is switched
    off or has no pull-ups (a PicoHub bus rail that is off reads SDA = SCL = 0,
    RDM-13 bench 17 Nov 2026) - not clocked, busio then reports the bus.
    Recovery only - digitalio never carries I2C traffic.
    Never raises (DEV-245 review): any error (pin in use, e.g. a settings.toml typo
    that gives two buses the same SCL pin; host Python) returns 0, and busio then
    reports the bus as before."""
    sda = scl = None
    try:
        import digitalio
        try:
            from microcontroller import delay_us as _wait    # exact 5 us half periods
        except ImportError:
            def _wait(us):
                time.sleep(us / 1_000_000)
        sda = digitalio.DigitalInOut(sda_pin)
        sda.switch_to_input()
        if sda.value:
            return 0
        scl = digitalio.DigitalInOut(scl_pin)
        scl.switch_to_input(pull=digitalio.Pull.DOWN)   # pull-down: a floating
        if not scl.value:                               # line reads low, not random
            return -2
        scl.switch_to_output(value=True, drive_mode=digitalio.DriveMode.OPEN_DRAIN)
        n = -1
        for i in range(1, 10):                  # 100 kHz minimums: tLOW 4.7 us, tHIGH 4.0 us
            scl.value = False
            _wait(5)
            scl.value = True
            _wait(5)
            if sda.value:
                n = i
                break
        # STOP: SDA rises while SCL is high
        sda.switch_to_output(value=False, drive_mode=digitalio.DriveMode.OPEN_DRAIN)
        _wait(5)
        sda.value = True
        return n
    except Exception:
        return 0
    finally:
        for p in (scl, sda):
            if p is not None:
                try:
                    p.deinit()
                except Exception:
                    pass


def _semver3(s):
    """'2.0.1' -> (2, 0, 1); None if it does not parse (DEV-298)."""
    try:
        t = tuple(int(x) for x in str(s).split("."))
    except (ValueError, AttributeError):
        return None
    return t[:3] if len(t) >= 3 else None


class Conductor:
    """
    I2C master for the noknok ecosystem.
    Discovers all connected modules and assigns each a unique address.

    Typical usage:
        c = Conductor()
        c.enumerate()           # ~3 s, discovers all modules
        c.load_roles()          # load noknok_roles.json if it exists

        # Access by role (stable — same physical module every boot):
        c.role["volume_knob"].value
        c.role["alert_buzzer"].play(880, 200)
        c.role["ok_button"].set_color(0, 255, 0)

        # Access by type + index (order = discovery order):
        c.buzzer[0].play(440, 500)
        c.ledbutton[0].set_color(255, 0, 0)
    """

    ENUM_ADDR  = 0x7F
    NEWCOMER_GRACE_MS = 300   # DEV-388: quiet listened after the last expected module
    KNOCK_BY_S = 2.9          # DEV-415: ... but at least until this long after a hard reset (a module knocks within 2.8 s)
    ASSIGN_REG = 0x1D

    TYPE_BUZZER    = 0x01
    TYPE_KNOB      = 0x02
    TYPE_LEDBUTTON = 0x03
    TYPE_DISPLAY   = 0x05
    TYPE_PICOHUB   = 0x07    # noknok PicoHub power manager (DEV-123), c.picohub

    # Standard system commands — reserved ecosystem range 0xB0-0xBF, honoured by
    # every noknok module (see DEV-1 / the bootloader doc). 0xB0 = ENTER_BOOTLOADER.
    CMD_GET_VERSION  = 0xB1   # write 0xB1, read 4 bytes [PROTO, FW_MAJOR, MINOR, PATCH]
    PROTOCOL_VERSION = 0x01   # the standard-command protocol version this lib understands
    CMD_GET_ID       = 0xB4   # DEV-21 / ADR-005: write 0xB4, read 10 bytes [UID x8][TYPE][CRC8],
                              # the same bytes as the 0x7F enumeration reply
    CMD_GET_PROTECTION = 0xB5 # DEV-359: write 0xB5, read 3 bytes [0xB5, state, state ^ 0xFF],
                              # state 0x01 = flash not read-protected, 0x02 = read-protected
    # First app version per type that answers 0xB4 (DEV-21). A module saved with this
    # firmware or newer MUST prove its identity on restore; older ones fall back to 0xB1.
    GET_ID_SINCE = {TYPE_BUZZER: (3, 6, 0), TYPE_KNOB: (2, 4, 0), TYPE_LEDBUTTON: (2, 5, 0),
                    TYPE_DISPLAY: (0, 8, 0), TYPE_PICOHUB: (0, 4, 0)}

    def __init__(self, sda=None, scl=None, frequency=None, sda_b=None, scl_b=None):
        # Pins: explicit arguments (board pin objects) > settings.toml. There is
        # NO default in code (DEV-74): a bus without pins stays off and
        # pin_config() says why. Two buses (noknok PicoHub MOD-0011: A = J3/J4,
        # B = J5/J6), each on its own hardware I2C peripheral; bus B is optional.
        cfg = pin_config()
        a = (sda, scl) if sda is not None and scl is not None else pins("i2c_a")
        b = (sda_b, scl_b) if sda_b is not None and scl_b is not None else pins("i2c_b")
        self._bus_pins = {"A": a, "B": b}         # (sda, scl) per bus, or None = off
        self._sda, self._scl = a if a else (None, None)   # kept for older callers
        self._freq = int(frequency if frequency is not None
                         else env("NOKNOK_I2C_FREQ", 100_000))
        self.i2c   = None      # bus A (busio.I2C); product scripts and the Store use it
        self.i2c_b = None      # bus B, None when not configured / not up
        self.bus_problems = []  # why a configured bus did not come up (this boot)
        # DEV-388: adopt the boot Conductor's buses (same pins + speed) so the product's
        # Conductor() needs no second busio.I2C on the same pins, and remember it as the
        # donor of the first enumerate() / enumerate_usb() result.
        global _handover
        self._donor_i2c = self._donor_usb = None
        d = _handover
        if (d is not None and d._bus_pins == self._bus_pins and d._freq == self._freq
                and (d.i2c is not None or d.i2c_b is not None)):
            self.i2c, self.i2c_b = d.i2c, d.i2c_b
            self.bus_problems = list(d.bus_problems)
            self._donor_i2c = d
            self._donor_usb = d if getattr(d, "_usb_done", False) else None
            cfg = {}                # the boot already printed the settings problems
        _handover = None            # one hand-over per boot, matching pins or not
        for p in cfg.get("problems", ()):
            _print("[settings] " + p)
        self._init_i2c()   # tolerant: warns + leaves a bus None if no pull-ups / no pins
        store().attach(self.i2c)   # the Store (opt-in FRAM at 0x50 / nvm) shares bus A
        global _last_conductor
        _last_conductor = self     # see conductor()
        self.settings = settings() # c.settings — product values (DEV-34), shared instance
        self.buzzer    = []    # NoknokBuzzer instances, indexed by discovery order
        self.knob      = []    # NoknokKnob instances
        self.ledbutton = []    # NoknokLedButton instances
        self.display   = []    # NoknokDisplay instances
        self.picohub   = None  # NoknokPicoHub - the carrier's power manager, None without one
        self.leds      = []    # NoknokLEDs (USB, 8x RGB) instances, populated by enumerate_usb()
        self.leds16    = []    # NoknokLEDs16 (USB, 16x RGBW) instances, ditto (DEV-46)
        self.role      = {}    # role_name → module object, populated by load_roles()
        self._registry = {}    # identity (I2C uid_hex / USB serial) → module object

    # ── Cooperative sleep (DEV-34) ────────────────────────────────────────────

    def sleep(self, seconds):
        """Sleep like time.sleep(), but keep answering the app meanwhile.
        A product that polls modules is serviced implicitly (every read/write
        pumps the channel); one that idles in a long time.sleep() polls nothing,
        so use c.sleep(s) there instead. Optional — forgetting it only delays
        replies until the next module read."""
        end = time.monotonic() + seconds
        while True:
            _service()
            left = end - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(0.02, left))

    # ── Low-level I2C ─────────────────────────────────────────────────────────

    def _init_i2c(self):
        """Bring up the configured I2C buses, tolerantly. A bus that cannot
        initialise - no pull-ups because nothing is plugged in, or bus B on the
        same hardware peripheral as bus A - is reported and left None; the other
        bus and the USB side still work. Returns True if at least one bus is up."""
        for name, attr in (("A", "i2c"), ("B", "i2c_b")):
            if getattr(self, attr) is not None or not self._bus_pins.get(name):
                continue
            sda, scl = self._bus_pins[name]
            n = _bus_clear(sda, scl)          # RDM-13: free a bus a chip holds low
            if n > 0:
                _print("[i2c] bus %s: SDA was held low - released after %d clock pulse(s)"
                       % (name, n))
            elif n == -1:
                _print("[i2c] bus %s: SDA held low - still stuck after 9 clock pulses "
                       "(unplug the boards on this bus)" % name)
            try:
                setattr(self, attr, busio.I2C(scl, sda, frequency=self._freq))
            except Exception as e:
                msg = ("I2C bus %s (%s/%s) unavailable: %s - its modules are skipped. "
                       "(No pull-ups? Both buses on the same I2C peripheral?)"
                       % (name, _pin_name(sda), _pin_name(scl), e))
                _print(msg)
                if msg not in self.bus_problems:
                    self.bus_problems.append(msg)
        return self.i2c is not None or self.i2c_b is not None

    def hand_over(self):
        """DEV-388: keep this (boot) Conductor and its buses alive for the product: the
        next Conductor() with the same pins adopts them, and its first enumerate() /
        enumerate_usb() returns this one's result at once (no second search). Use in
        place of deinit() when the product follows directly."""
        global _handover
        _handover = self

    def _i2c_total(self):
        return sum([len(self.buzzer), len(self.knob), len(self.ledbutton),
                    len(self.display), 1 if self.picohub else 0])

    def deinit(self):
        """Release BOTH I2C buses so another Conductor (product.py) can claim the
        pins - busio.I2C owns its pins once per process. Safe to call twice."""
        for attr in ("i2c", "i2c_b"):
            bus = getattr(self, attr, None)
            if bus is not None:
                try:
                    bus.deinit()
                except Exception:
                    pass
                setattr(self, attr, None)
        store().attach(None)

    def _buses(self):
        """[(name, busio.I2C)] for every bus that is up: A first, then B."""
        return [(n, b) for n, b in (("A", self.i2c), ("B", self.i2c_b)) if b is not None]

    def _bus(self, name):
        """The busio.I2C for bus "A"/"B" (None or missing = "A"), or None if off."""
        return self.i2c_b if name == "B" else self.i2c

    def _read(self, addr, n, i2c=None):
        bus = i2c if i2c is not None else self.i2c
        if bus is None:
            return None
        _service()
        buf = bytearray(n)
        while not bus.try_lock():
            pass
        try:
            bus.readfrom_into(addr, buf)
            return buf
        except OSError:
            return None
        finally:
            bus.unlock()

    def _scan(self, bus):
        """Addresses that ACK on `bus` (busio's scan: 0x08-0x77, so the 0x7E/0x7F
        bootloader and hand-out addresses are not touched). [] on a bus error."""
        _service()
        while not bus.try_lock():
            pass
        try:
            return list(bus.scan())
        except OSError:
            return []
        finally:
            bus.unlock()

    def orphans(self):
        """DEV-479: True when a noknok module sits on an address although the brain knows no module at
        all (brain wiped, modules still powered). enumerate() then restarts it, and with a PicoHub ends
        in a hard reset. Quick: one scan per bus, 0xB1 only where something answers."""
        if self._state_map() or not self._init_i2c():
            return False
        return any(self.read_version(a, bus)[0] == self.PROTOCOL_VERSION
                   for _, bus in self._buses() for a in self._scan(bus) if 0x08 <= a <= 0x77)

    def _write(self, addr, data, i2c=None):
        bus = i2c if i2c is not None else self.i2c
        if bus is None:
            return False
        _service()
        while not bus.try_lock():
            pass
        try:
            bus.writeto(addr, bytes(data))
            return True
        except OSError:
            return False
        finally:
            bus.unlock()

    # ── Standard system commands (GET_VERSION) ─────────────────────────────────

    def read_version(self, address, i2c=None):
        """
        Read a module's installed firmware version via the standard GET_VERSION
        command (0xB1) at its RUNTIME address. The module replies with 4 bytes:
        [PROTOCOL_VERSION, FW_MAJOR, FW_MINOR, FW_PATCH].

        Returns (protocol_version:int, "MAJOR.MINOR.PATCH":str) on a valid reply,
        or (None, None) if the module does not support the standard command.

        Old / third-party firmware that doesn't implement 0xB1 may return nothing
        OR garbage, so we only trust a reply whose first byte equals
        PROTOCOL_VERSION (0x01). Anything else => "unknown firmware".
        """
        if not self._write(address, [self.CMD_GET_VERSION], i2c):
            return (None, None)
        time.sleep(0.003)                       # let the module latch the command
        buf = self._read(address, 4, i2c)
        if buf is None or buf[0] != self.PROTOCOL_VERSION:
            return (None, None)
        return (buf[0], "%d.%d.%d" % (buf[1], buf[2], buf[3]))

    def identify(self, address, i2c=None):
        """DEV-21 (ADR-005): ask the module at `address` who it is. Returns
        (uid_hex, type) or None.

        Write 0xB4 GET_ID, read 10 bytes [UID x8][TYPE][CRC8] - the same reply as
        at 0x7F. Only accepted with a valid CRC-8, a known noknok I2C type and a
        real UID: an app older than 0xB4 answers zeros (whose CRC-8 is also 0) or
        junk, a foreign chip answers anything. Two tries. Used only at addresses
        the saved state lists (restore) and at 0x7E (rescue): no bus scanning."""
        for attempt in range(2):
            if self._write(address, [self.CMD_GET_ID], i2c):
                time.sleep(0.003)                   # let the module latch the command
                buf = self._read(address, 10, i2c)
                if buf is not None and len(buf) == 10 and _crc8(buf[:9]) == buf[9]:
                    uid = bytes(buf[:8])
                    if (buf[8] in self.GET_ID_SINCE and uid != b"\x00" * 8
                            and uid != b"\xff" * 8):
                        return (uid.hex(), buf[8])
            time.sleep(0.01)
        return None

    def flash_protection(self, entry):
        """DEV-359: is this module's flash read-protected? "off", "on", or None =
        unknown (app firmware without 0xB5, no answer, junk, module in its
        bootloader). Asked live every time and never remembered: a clamp session
        can change it.

        On a read-protected chip a new stage-1 leaves the module without a working
        bootloader or app, and only a clamp brings it back (DEV-351). So a caller
        must treat None like "on". App updates do not need this."""
        if entry.get("bus") == "usb":
            for list_attr, _mf in self._USB_FW_GROUPS:
                for m in getattr(self, list_attr, []):
                    if getattr(m, "_uid_hex", None) == entry.get("uid"):
                        # one try: a second silent read brings the driver close to "module gone"
                        return self._protection_of(m._query(self.CMD_GET_PROTECTION, 3))
            return None
        address = entry.get("address")
        if address is None:
            return None
        bus = self._entry_bus(entry)
        for attempt in range(2):
            if self._write(address, [self.CMD_GET_PROTECTION], bus):
                time.sleep(0.003)                   # let the module latch the command
                state = self._protection_of(self._read(address, 3, bus))
                if state:
                    return state
            time.sleep(0.01)
        return None

    @staticmethod
    def _protection_of(buf):
        """The 0xB5 reply -> "off" / "on" / None. An older app answers its normal
        read (or zeros), so the echo and the complement must both fit."""
        if buf is None or len(buf) != 3 or buf[0] != 0xB5 or buf[2] != buf[1] ^ 0xFF:
            return None
        return {0x01: "off", 0x02: "on"}.get(buf[1])

    @staticmethod
    def _vtuple(v):
        """"3.6.0" -> (3, 6, 0); None / junk -> None."""
        try:
            return tuple(int(x) for x in str(v).split(".")[:3])
        except (TypeError, ValueError):
            return None

    def _apply_version(self, module, address):
        """Populate module.protocol_version / module.firmware_version (both None if
        the module doesn't speak GET_VERSION). Called for every enumerated module."""
        if module is None:
            return
        module.protocol_version, module.firmware_version = self.read_version(
            address, getattr(module, "i2c", None))

    # ── Firmware version checking (against a product manifest) ─────────────────

    # module list attribute -> manifest module_firmware{} key
    # I2C modules carry a runtime address; USB modules are identified by serial.
    _FW_GROUPS     = (("buzzer", "buzzer"), ("knob", "knob"), ("ledbutton", "led_button"),
                      ("display", "display"), ("_picohub_fw", "picohub"))
    _USB_FW_GROUPS = (("leds", "usb_leds"), ("leds16", "usb_leds_16x"))

    @property
    def _picohub_fw(self):
        """The carrier's power manager as a firmware group (a list, like the
        other types): c.picohub is a single object, None without a PicoHub."""
        hub = getattr(self, "picohub", None)
        return [hub] if hub is not None else []

    @staticmethod
    def _parse_semver(s):
        """'3.3.0' -> (3, 3, 0). Returns None if missing/unparseable."""
        if not s:
            return None
        try:
            parts = [int(x) for x in str(s).split(".")]
        except ValueError:
            return None
        while len(parts) < 3:
            parts.append(0)
        return tuple(parts[:3])

    def _update_decision(self, installed, proto, required):
        """
        Apply the DEV-3 safety policy and return (needs_update:bool, reason:str).
        Auto-update ONLY official, outdated firmware within the SAME major version;
        never silently overwrite firmware we can't positively identify (unknown
        protocol, unparseable version, or a major-version gap -> confirm first).
        """
        req = self._parse_semver(required)
        if req is None:
            return (False, "no required version in manifest")
        if proto != self.PROTOCOL_VERSION or installed is None:
            return (False, "unknown firmware (no GET_VERSION) - confirm before flashing")
        ins = self._parse_semver(installed)
        if ins is None:
            return (False, "unparseable installed version - confirm before flashing")
        if ins[0] != req[0]:
            return (False, "major-version gap %s vs %s - confirm before flashing"
                           % (installed, required))
        if ins < req:
            return (True, "update available %s -> %s" % (installed, required))
        return (False, "up to date (%s)" % installed)

    def _fw_entry(self, m, mf_key, spec, bus, address):
        """Build one firmware_report() entry for module `m`."""
        installed     = getattr(m, "firmware_version", None)
        proto         = getattr(m, "protocol_version", None)
        required      = spec.get("version")
        needs, reason = self._update_decision(installed, proto, required)
        # Layout of the INSTALLED bootloader, only if already known (remembered on
        # the module / in the saved state) - reading it costs a bootloader round
        # trip, see _check_layout(). Legacy bootloader = 0, unknown = None.
        # "Read" matters: a stage-1 older than 1.2.0 answers WITHOUT a layout byte,
        # so "read, layout unknown" must not look like "never read" (it would be
        # re-read - bootloader round trip + re-enumeration - on every call).
        uid_hex = getattr(m, "_uid_hex", None)
        seen = getattr(self, "_bl_seen", None) or {}
        if bus == "i2c" and hasattr(m, "bootloader"):
            lay_read, lay_inst = True, self.layout_of(m.bootloader)
        elif bus == "i2c" and uid_hex in seen:
            lay_read, lay_inst = True, self.layout_of(seen[uid_hex])
        else:
            lay_read, lay_inst = False, None
        return {
            "type":         mf_key,
            "bus":          bus,            # "i2c" or "usb" — routes update_module()
            "i2c_bus":      getattr(m, "i2c_bus", "A") if bus == "i2c" else None,  # "A"/"B" (DEV-74)
            "uid":          getattr(m, "_uid_hex", None),
            "address":      address,        # I2C runtime addr, or None for USB
            "installed":    installed,
            "protocol":     proto,
            "required":     required,
            "url":          spec.get("url"),
            "needs_update": needs,
            "reason":       reason,
            "layout_image":     spec.get("layout"),   # flash layout the image is linked for
            "layout_installed": lay_inst,             # flash layout the module's bootloader runs
            "layout_read":  lay_read,       # True once the bootloader was asked (even if it did not say)
            "blocked":      None,           # plain reason string if the image must not be flashed
        }

    def _check_layout(self, r, read, strict):
        """DEV-65: refuse an image the module's bootloader cannot run.

        An app image is linked for ONE flash layout (where the app base is); the
        CRC covers image bytes, not the link address, so a wrong-layout image
        passes every check and then hangs the module - recoverable only by SWD.
        The match is EXACT ("newer bootloader" is not "compatible") and the
        bootloader states its own layout; nothing here infers it from a version.

        Annotates report entry `r` in place: on a refusal sets r['blocked'] to a
        plain reason, prefixes r['reason'] and clears r['needs_update'] (so
        nothing downstream flashes it). Only entries with a pending I2C update
        are checked (USB modules have no stage-0 port yet).
          read   - an unknown installed layout may be read from the module now
                   (enters its bootloader, re-enumerates; once per module).
          strict - fail closed: unknown layout or an index without one is a refusal.
        """
        if not r["needs_update"] or r["bus"] != "i2c":
            return
        why = None
        img = r["layout_image"]
        inst = r["layout_installed"]
        if inst is None and read and r["uid"] and not r["layout_read"]:
            try:
                inst = self.bootloader_layout(r)
                r["layout_installed"] = inst
                r["layout_read"] = True
            except Exception as ex:
                why = "could not read the bootloader layout (%r)" % (ex,)
        if why is None:
            if inst == 0:
                why = "legacy bootloader, needs SWD recovery - not flashing"
            elif img is None and strict:
                why = "the firmware index declares no layout for this image - not flashing"
            elif inst is None and strict:
                why = "stage-1 predates the layout byte, update the bootloader first - not flashing"
            elif inst is not None and img is not None and inst != img:
                why = ("bootloader runs flash layout %d, image is layout %d - needs SWD "
                       "recovery or a bootloader update, not flashing" % (inst, img))
        if why:
            r["blocked"] = why
            r["reason"] = "BLOCKED: " + why
            r["needs_update"] = False

    def firmware_report(self, manifest_fw, read_layout=False, strict_layout=False,
                        layout_gate=True):
        """
        Compare every enumerated module's installed firmware against a manifest's
        module_firmware{} block, e.g.
            {"knob": {"version": "2.1.0", "url": "...", "layout": 2}, "usb_leds": {...}}
        Returns one dict per module (both I2C and USB):
            {type, bus, uid, address, installed, protocol, required, url,
             needs_update, reason, layout_image, layout_installed, blocked}
        `bus` is "i2c" (carries `address`) or "usb" (identified by `uid`/serial).
        Single source of truth for PoC v1 (log) and PoC v2 (flash outdated ones).

        Layout (DEV-65): `layout_image` is the manifest's `layout`,
        `layout_installed` the module bootloader's own (None = not known yet).
        A definite mismatch sets `blocked` to a plain reason and `needs_update`
        to False. With read_layout=True an unknown installed layout is read from
        the module first (slow: bootloader round trip per module); with
        strict_layout=True anything not provably runnable is blocked too.
        update_all() uses both. The defaults keep the report cheap and read-only.
        layout_gate=False skips the layout check altogether (the fields stay).
        """
        manifest_fw = manifest_fw or {}
        report = []
        for list_attr, mf_key in self._FW_GROUPS:
            spec = manifest_fw.get(mf_key, {})
            for m in list(getattr(self, list_attr)):
                report.append(self._fw_entry(m, mf_key, spec, "i2c", m.address))
        for list_attr, mf_key in self._USB_FW_GROUPS:
            spec = manifest_fw.get(mf_key, {})
            for m in list(getattr(self, list_attr)):
                report.append(self._fw_entry(m, mf_key, spec, "usb", None))
        if layout_gate:
            for r in report:
                self._check_layout(r, read_layout, strict_layout)
        return report

    def log_firmware_report(self, manifest_fw, logfn=print):
        """PoC v1 convenience: run firmware_report() and log one line per module.
        Returns the report list so the caller can also act on needs_update."""
        report = self.firmware_report(manifest_fw)
        for r in report:
            flag  = ("UPDATE AVAILABLE" if r["needs_update"]
                     else "BLOCKED" if r.get("blocked") else "ok")
            where = ("0x%02X" % r["address"]) if r["address"] is not None \
                    else ("usb:%s" % (r["uid"] or "?"))
            logfn("  fw %-11s %-14s installed=%s required=%s  [%s] %s"
                  % (r["type"], where, r["installed"], r["required"],
                     flag, r["reason"]))
        return report

    # ── Firmware update (OTA) ──────────────────────────────────────────────────
    # Routes a firmware_report() entry to the right OTA flasher: the I2C
    # ModuleFlasher (module_flasher.py) or the USB UsbModuleFlasher (noknok_usb.py).
    # Both are lazily imported so a single-bus product never loads the other stack.

    def _entry_bus(self, entry):
        """The busio.I2C an I2C firmware_report() entry lives on (DEV-74).

        DEV-316: an entry without "i2c_bus" (the daily stage-1 pass built one
        until code 0.56; bench scripts still do) resolves the module's own bus
        by UID before falling back to A. Defaulting to A sent a bus-B module's
        0xB0 to the wrong bus: "bootloader did not appear at 0x7E"."""
        name = entry.get("i2c_bus")
        if not name and entry.get("uid"):
            m = self.by_uid(entry.get("uid"))
            name = getattr(m, "i2c_bus", None) if m is not None else None
        name = name or "A"
        bus = self._bus(name)
        if bus is None:
            raise OSError("I2C bus %s is not up" % name)
        return bus

    # ── USB firmware: around a hard reset (DEV-133) ───────────────────────────
    # The Pico PIO-USB host does not see a module re-enumerate (app -> bootloader
    # -> app) within one host session (DEV-45); a host that starts fresh always
    # does. So a USB update never waits for a re-enumeration: it records the
    # update in the Store, sends 0xB0 and the caller hard-resets the brain. On
    # the next boot discover() sees the module at PID 4E42 and usb_fw_pass()
    # flashes it; one more hard reset and the boot after verifies the version.
    # The same pass rescues any module found in its bootloader for another reason
    # (an interrupted flash): its type is known from the Store, keyed by serial
    # (the bootloader reports the same chip-UID serial as the app).
    USB_UPDATE_VIA_RESET = True       # False = the old in-session flash (bench only)
    USB_MAX_FLASHES      = 2          # flash attempts per serial before giving up
    USB_MAX_ASKS         = 2          # 0xB0 requests per serial before giving up
    _USB_TYPE_TO_MF_KEY  = {0x04: "usb_leds", 0x06: "usb_leds_16x"}
    USB_STORE_KEY        = "usb"      # serial -> {type, pending, asks, tries, flashed, ...}
    # One update cycle; cleared when the module is verified (or given up on).
    #   s1      a bootloader visit is scheduled: "read" (version read only) or the
    #           target stage-1 version to install (DEV-298)
    #   s1_done stage-1 installed on the previous boot: check it, then push the app
    #   app     an app update was asked while a bootloader visit was scheduled
    #   open    the app said "not read-protected" when the stage-1 visit was planned
    #           (DEV-359); in its bootloader the module cannot be asked any more
    _USB_CYCLE_KEYS      = ("pending", "asks", "tries", "flashed", "s1", "s1_done", "app", "open")
    # Kept for the module's lifetime (DEV-298):
    #   bl         its bootloader's 0xB1 reply as a list, or None (1.x: no 0xB1);
    #              absent = never read
    #   bl_app     the app version the module ran when "bl" was read; a module seen
    #              later with an app version this brain did not install (re-flashed
    #              elsewhere, e.g. the one-time layout-4 full image) gets "bl" re-read
    #   bl_visits  dedicated version-read visits for that app version (capped)
    #   s1_ver/s1_n  stage-1 install attempts for that published version (capped)
    USB_MAX_S1_TRIES     = 2          # stage-1 installs per published version
    USB_MAX_BL_READS     = 2          # dedicated version-read visits per lifetime

    def _usb_records(self):
        data = store().get(self.USB_STORE_KEY)
        return json.loads(json.dumps(data)) if isinstance(data, dict) else {}

    def _usb_save(self, recs, before=None):
        now = json.dumps(recs)
        if before is not None and now == before:
            return                      # unchanged: no Store write
        store().set(self.USB_STORE_KEY, recs)
        self._usb_saved = now           # what the Store holds now (usb_fw_pass)

    def _remember_usb_types(self, found):
        """serial -> manifest key for every USB app seen, so a module later found
        in its bootloader (which cannot say its type) can be rescued."""
        recs = self._usb_records()
        before = json.dumps(recs)
        for serial, _name, module in found:
            mf_key = self._USB_TYPE_TO_MF_KEY.get(getattr(module, "MODULE_TYPE", None))
            if mf_key:
                recs.setdefault(serial, {})["type"] = mf_key
        self._usb_save(recs, before)

    def _usb_flasher(self):
        if getattr(self, "_usb_fl", None) is None:
            import noknok_usb
            self._usb_fl = noknok_usb.UsbModuleFlasher()
        return self._usb_fl

    def usb_fw_pass(self, get_image, logfn=print, get_stage1=None):
        """Finish pending USB updates and rescue USB modules left in their
        bootloader. Call right after enumerate_all(). `get_image(entry) -> bytes`
        as for update_all() (code.py passes the on-device cache; it may set
        entry["version"] to the image's version for the check one boot later).

        DEV-298: a module found in its bootloader also gets its bootloader
        version read (0xB1, kept as "bl" in its USB record), and a scheduled
        bootloader visit (usb_schedule_visit()) is carried out here:
        `get_stage1(layout, version) -> bytes` gives the stage-1 image (the
        cache); without it no stage-1 is ever installed.

        Returns a list of {uid, type, action, detail}; action is one of
        flashed, asked, verified, failed, gave_up, unknown, and for bootloader
        visits read, stage1, stage1_ok, stage1_failed. Sets
        self.usb_needs_reset = True when the brain must hard-reset before the
        product runs (a module was flashed or asked into its bootloader: this
        host session will not see it come back)."""
        self.usb_needs_reset = False
        results = []
        parked = list(getattr(self, "usb_parked", None) or [])
        recs = self._usb_records()
        if not parked and not any(isinstance(r, dict) and r.get("pending")
                                  for r in recs.values()):
            return results              # the normal boot: nothing to do, no write
        self._usb_saved = json.dumps(recs)

        for serial in parked:
            rec = recs.setdefault(serial, {})
            mf_key = rec.get("type")
            # It is in its bootloader anyway: the version read is free here
            # (DEV-298). Read when unknown, when a visit asked for it, after a
            # stage-1 install, and while it looks like 1.x (one empty answer
            # must not decide forever).
            visit, s1_done = rec.get("s1"), rec.get("s1_done")
            if visit or s1_done or rec.get("bl", "unread") in ("unread", None):
                self._usb_read_bl(serial, rec, logfn)
            if not mf_key:
                logfn("[usb] module %s is in its bootloader, type unknown - "
                      "needs a manual flash" % serial)
                results.append({"uid": serial, "type": None, "action": "unknown",
                                "detail": "serial not in the Store"})
                continue
            bl = rec.get("bl")
            have = ".".join(str(x) for x in bl[1:4]) if bl else "1.x"

            if s1_done:
                # Stage-1 went in on the previous boot; stage-0 installed it and
                # the module came back here without an app. Check, then push it.
                ok = bool(bl) and tuple(bl[1:4]) == _semver3(s1_done)
                logfn("[usb] %s %s stage-1 now %s (installed %s) - %s"
                      % (mf_key, serial, have, s1_done, "OK" if ok else "MISMATCH"))
                results.append({"uid": serial, "type": mf_key,
                                "action": "stage1_ok" if ok else "stage1_failed",
                                "detail": "bootloader %s, expected %s" % (have, s1_done)})
                rec.pop("s1_done", None)
                rec.pop("s1", None)
            elif visit == "read":
                rec.pop("s1", None)
                if not rec.pop("app", None):
                    # Version read only: nothing was written, start the app again.
                    for k in ("pending", "asks"):
                        rec.pop(k, None)
                    self._usb_save(recs)
                    try:
                        self._usb_flasher().boot_only(serial)
                        self.usb_needs_reset = True
                        results.append({"uid": serial, "type": mf_key, "action": "read",
                                        "detail": "bootloader %s" % have})
                    except Exception as e:
                        results.append({"uid": serial, "type": mf_key, "action": "failed",
                                        "detail": "BOOT after the version read: %s" % e})
                    continue
            elif visit:
                if self._usb_stage1_visit(serial, rec, recs, mf_key, visit, get_stage1,
                                          results, logfn):
                    continue            # stage-1 armed: the app follows next boot
                rec.pop("s1", None)     # not installed (or refused): app below

            self._usb_push_app(serial, rec, recs, mf_key, get_image, results, logfn)

        for m in list(getattr(self, "leds", [])) + list(getattr(self, "leds16", [])):
            serial = getattr(m, "_uid_hex", None)
            rec = recs.get(serial) if serial else None
            if not isinstance(rec, dict) or not rec.get("pending"):
                continue
            flashed = rec.get("flashed")
            if flashed:
                # Flashed on the previous boot; now running as the app again.
                ok = flashed == "?" or flashed == m.firmware_version
                results.append({"uid": serial, "type": rec.get("type"),
                                "action": "verified" if ok else "failed",
                                "detail": "running %s (flashed %s)" % (m.firmware_version, flashed)})
                if "bl" in rec:
                    rec["bl_app"] = m.firmware_version   # this brain installed it
                for k in self._USB_CYCLE_KEYS:
                    rec.pop(k, None)
                continue
            # Asked into the bootloader but back as the app: it lost power before
            # it was flashed (the request lives in its SRAM). Ask once more.
            if rec.get("asks", 0) >= self.USB_MAX_ASKS:
                results.append({"uid": serial, "type": rec.get("type"), "action": "gave_up",
                                "detail": "did not stay in its bootloader after %d requests"
                                          % rec["asks"]})
                for k in self._USB_CYCLE_KEYS:
                    rec.pop(k, None)
                continue
            if rec.get("s1") not in (None, "read") and self.flash_protection(
                    {"bus": "usb", "uid": serial}) != "off":
                # DEV-359: protected (or silent) since the visit was planned: no stage-1
                logfn("[usb] %s: read-protected or unknown now - stage-1 visit dropped" % serial)
                rec.pop("s1", None)
                rec.pop("open", None)
                if not rec.get("app"):
                    for k in self._USB_CYCLE_KEYS:
                        rec.pop(k, None)
                    continue
            rec["asks"] = rec.get("asks", 0) + 1
            self._usb_save(recs)
            try:
                if self._usb_flasher().request_bootloader(serial):
                    self.usb_needs_reset = True
                    results.append({"uid": serial, "type": rec.get("type"), "action": "asked",
                                    "detail": "0xB0 again (request %d)" % rec["asks"]})
            except Exception as e:
                results.append({"uid": serial, "type": rec.get("type"), "action": "failed",
                                "detail": "0xB0: %s" % e})
        self._usb_save(recs, self._usb_saved)
        return results

    def _usb_push_app(self, serial, rec, recs, mf_key, get_image, results, logfn):
        """Flash the app onto a module in its bootloader (the DEV-133 rescue /
        pending-update step). Counts the attempt in the Store BEFORE flashing."""
        if rec.get("tries", 0) >= self.USB_MAX_FLASHES:
            logfn("[usb] %s %s still in its bootloader after %d flashes - giving up"
                  % (mf_key, serial, rec["tries"]))
            results.append({"uid": serial, "type": mf_key, "action": "gave_up",
                            "detail": "%d flashes" % rec["tries"]})
            return
        rec["tries"] = rec.get("tries", 0) + 1
        rec["pending"] = True
        rec.pop("flashed", None)
        rec.pop("app", None)
        self._usb_save(recs)            # count the attempt BEFORE flashing
        entry = {"type": mf_key, "bus": "usb", "uid": serial, "address": None}
        try:
            image = get_image(entry)
            if not image:
                raise ValueError("no image available for %s" % mf_key)
            logfn("[usb] %s %s is in its bootloader - flashing %d bytes (attempt %d)"
                  % (mf_key, serial, len(image), rec["tries"]))
            self._usb_flasher().flash(image, serial=serial, confirm_app=False)
            rec["flashed"] = entry.get("version") or "?"
            self.usb_needs_reset = True
            results.append({"uid": serial, "type": mf_key, "action": "flashed",
                            "detail": "%d bytes, version %s" % (len(image), rec["flashed"])})
        except Exception as e:
            logfn("[usb] flashing %s %s FAILED: %s" % (mf_key, serial, e))
            results.append({"uid": serial, "type": mf_key, "action": "failed",
                            "detail": str(e)})

    # ── USB bootloader version + stage-1 install (DEV-298) ────────────────────
    # A V203 module on bootloader 2.0.0 (flash layout 4) can replace its stage-1
    # over USB. It answers 0xB1 only IN its bootloader, and every bootloader visit
    # costs a brain hard reset on the Pico (DEV-45). So: the version is read for
    # free whenever a module is in its bootloader anyway (app update, rescue), and
    # once by a dedicated visit if it was never read (usb_schedule_visit("read")).
    # One stage-1 update = up to 3 extra resets: ask (0xB0) -> install stage-1 ->
    # push the app -> verify. A 1.x bootloader (no 0xB1 answer) is never offered
    # a stage-1. Flow + diagram: architecture repo flows/ota-update.md, 6b.

    def _usb_read_bl(self, serial, rec, logfn=print):
        """0xB1 on a module in its bootloader; the answer goes into rec["bl"]
        (list, or None = 1.x). A failure to talk to it leaves rec unchanged."""
        try:
            v = self._usb_flasher().get_version(serial)
        except Exception as e:
            logfn("[usb] %s: bootloader version read failed (%s)" % (serial, e))
            return
        v = self._bl_norm(v)
        rec["bl"] = list(v) if v else None
        logfn("[usb] %s: bootloader %s" % (serial, ".".join(str(x) for x in v[1:4])
                                           + " layout %s" % (v[4] if len(v) > 4 else "?")
                                           if v else "1.x (no 0xB1)"))

    def _usb_stage1_visit(self, serial, rec, recs, mf_key, target, get_stage1,
                          results, logfn):
        """Install the stage-1 `target` on a module in its bootloader. True =
        armed (BOOT sent; the module comes back in its bootloader with the new
        stage-1 and no app). False = not installed; the caller pushes the app
        (an ERASE may already have cleared it)."""
        bl = rec.get("bl")
        want = _semver3(target)
        if not bl:
            logfn("[usb] %s %s: bootloader 1.x - no stage-1 update" % (mf_key, serial))
            return False
        lay = self.layout_of(tuple(bl))
        if want is None or tuple(bl[1:4]) >= want:
            # Already current, e.g. a power cut after VERIFY_STAGE1: stage-0
            # installed it at power-on. Counts as done.
            results.append({"uid": serial, "type": mf_key, "action": "stage1_ok",
                            "detail": "bootloader already %s" % ".".join(str(x) for x in bl[1:4])})
            return False
        if not rec.get("open"):
            # DEV-359: a visit planned by an older brain software, which did not ask
            logfn("[usb] %s %s: read protection unknown - no stage-1 update, app only"
                  % (mf_key, serial))
            return False
        if rec.get("s1_ver") != target:
            rec["s1_ver"], rec["s1_n"] = target, 0
        if rec.get("s1_n", 0) >= self.USB_MAX_S1_TRIES:
            results.append({"uid": serial, "type": mf_key, "action": "gave_up",
                            "detail": "stage-1 %s: %d attempts" % (target, rec["s1_n"])})
            return False
        try:
            if get_stage1 is None:
                raise ValueError("no stage-1 image source")
            image = get_stage1(lay, target)
            if not image:
                raise ValueError("no stage-1 %s (layout %s) in the cache" % (target, lay))
        except Exception as e:
            results.append({"uid": serial, "type": mf_key, "action": "stage1_failed",
                            "detail": str(e)})
            return False
        rec["s1_n"] = rec.get("s1_n", 0) + 1
        rec["pending"] = True
        self._usb_save(recs)            # count the attempt BEFORE the ERASE
        logfn("[usb] %s %s: stage-1 %s -> %s (%d bytes, attempt %d)"
              % (mf_key, serial, ".".join(str(x) for x in bl[1:4]), target, len(image),
                 rec["s1_n"]))
        try:
            self._usb_flasher().flash_stage1(image, serial=serial)
        except Exception as e:
            # Refused (wrong image = error 8, too big = 4) or the link broke. The
            # old stage-1 is still in place and nothing is armed, but the ERASE
            # cleared the app: the caller pushes it now, same host session.
            logfn("[usb] %s %s: stage-1 install FAILED: %s" % (mf_key, serial, e))
            results.append({"uid": serial, "type": mf_key, "action": "stage1_failed",
                            "detail": str(e)})
            return False
        rec.pop("s1", None)
        rec["s1_done"] = target
        self.usb_needs_reset = True
        results.append({"uid": serial, "type": mf_key, "action": "stage1",
                        "detail": "%d bytes, %s -> %s"
                                  % (len(image), ".".join(str(x) for x in bl[1:4]), target)})
        return True

    def usb_bootloader(self, serial, app_version=None):
        """(known, version): what the brain knows about a USB module's
        bootloader. known=False = never read, or stale: the module now runs an
        app version (`app_version`) other than the one it ran when "bl" was read,
        so something outside this brain re-flashed it; version None = 1.x (no
        0xB1), else the 0xB1 tuple (proto, major, minor, patch, layout)."""
        rec = self._usb_records().get(serial)
        if not isinstance(rec, dict) or "bl" not in rec:
            return False, None
        if app_version and rec.get("bl_app") != app_version:
            return False, None
        bl = rec["bl"]
        return True, (tuple(bl) if bl else None)

    def bootloader_state(self, m):
        """DEV-505: can module `m` get new firmware from the brain? "new" = yes, "old" = its bootloader
        is from before that (a cable is needed; a USB module on 1.x takes firmware, only no new
        bootloader), "unknown" = never asked. From memory, nothing is sent."""
        serial = getattr(m, "serial", None)
        if getattr(m, "address", None) is None and serial:
            known, bl = self.usb_bootloader(serial, getattr(m, "firmware_version", None))
        else:
            seen = getattr(self, "_bl_seen", None) or {}
            uid = getattr(m, "_uid_hex", None)
            known = hasattr(m, "bootloader") or uid in seen
            bl = m.bootloader if hasattr(m, "bootloader") else seen.get(uid)
        return "unknown" if not known else "new" if self.layout_of(bl) else "old"

    def usb_schedule_visit(self, serial, purpose, mf_key=None, app_version=None):
        """Ask a running USB module into its bootloader for a visit on the next
        boot (DEV-298): purpose "read" (version only) or a stage-1 version to
        install. Records the visit in the Store BEFORE the 0xB0, so a power cut
        cannot lose it. Returns (True, "") when asked - the caller must then
        hard-reset the brain - else (False, why) and nothing is sent."""
        recs = self._usb_records()
        rec = recs.setdefault(serial, {})
        if rec.get("pending"):
            return False, "another update is pending"
        if purpose == "read":
            if app_version and rec.get("bl_app") != app_version:
                rec["bl_app"], rec["bl_visits"] = app_version, 0   # new reason to read
            if rec.get("bl_visits", 0) >= self.USB_MAX_BL_READS:
                return False, "version read %d times without an answer" % rec["bl_visits"]
            rec["bl_visits"] = rec.get("bl_visits", 0) + 1
        elif rec.get("s1_ver") == purpose and rec.get("s1_n", 0) >= self.USB_MAX_S1_TRIES:
            return False, "stage-1 %s failed %d times" % (purpose, rec["s1_n"])
        rec.pop("open", None)
        if purpose != "read":
            state = self.flash_protection({"bus": "usb", "uid": serial})   # DEV-359
            if state != "off":
                return False, ("flash is read-protected" if state == "on"
                               else "read protection unknown")
            rec["open"] = 1
        if mf_key:
            rec["type"] = mf_key
        rec["s1"] = purpose
        rec["pending"] = True
        rec["asks"] = rec.get("asks", 0) + 1
        for k in ("flashed", "s1_done", "app"):
            rec.pop(k, None)
        self._usb_save(recs)            # BEFORE 0xB0
        if not self._usb_flasher().request_bootloader(serial):
            for k in ("s1", "pending", "asks", "open"):
                rec.pop(k, None)
            if purpose == "read":
                rec["bl_visits"] -= 1
            self._usb_save(recs)
            return False, "running app not found"
        return True, ""

    def _usb_request_update(self, entry):
        """update_module() for a USB module (DEV-133): record, then 0xB0."""
        serial = entry.get("uid")
        if not serial:
            raise ValueError("USB update needs the module's serial")
        recs = self._usb_records()
        rec = recs.setdefault(serial, {})
        if rec.get("s1") and rec.get("pending"):
            # A bootloader visit is already on its way (DEV-298): it pushes the
            # current app from the cache, so no second 0xB0.
            rec["app"] = True
            rec["type"] = entry.get("type") or rec.get("type")
            self._usb_save(recs)
            return "pending"
        if rec.get("asks", 0) >= self.USB_MAX_ASKS:
            raise RuntimeError("asked into its bootloader %d times already - giving up"
                               % rec["asks"])
        rec["type"] = entry.get("type") or rec.get("type")
        rec["pending"] = True
        rec["asks"] = rec.get("asks", 0) + 1
        rec.pop("flashed", None)
        self._usb_save(recs)            # BEFORE 0xB0: a power cut after it keeps the record
        if not self._usb_flasher().request_bootloader(serial):
            raise RuntimeError("running app (PID 4E4E) %s not found" % serial)
        return "pending"

    def update_module(self, entry, image, progress=None):
        """
        Flash one module's firmware. `entry` is a firmware_report() dict (needs
        'bus' + 'address'/'uid'); `image` is the offset-linked app .bin as bytes.

        NOTE: the module RE-ENUMERATES after a flash (new I2C address / new USB
        handle), so the Conductor's existing instance for it goes stale — call
        enumerate()/enumerate_usb()/enumerate_all() afterwards to refresh. update_all()
        does this for you. Returns True on success; raises on failure.

        USB (DEV-133): with USB_UPDATE_VIA_RESET the module is only asked into its
        bootloader and "pending" is returned; the caller must hard-reset the brain,
        and usb_fw_pass() on the next boot flashes it (get_image there).
        """
        bus = entry.get("bus")
        if bus == "i2c":
            from module_flasher import ModuleFlasher
            ModuleFlasher(self._entry_bus(entry)).flash(image, runtime_addr=entry.get("address"),
                                                        progress=progress)
            return True
        if bus == "usb":
            if self.USB_UPDATE_VIA_RESET:
                return self._usb_request_update(entry)
            import noknok_usb
            noknok_usb.UsbModuleFlasher().flash(image, serial=entry.get("uid"),
                                                progress=progress)
            return True
        raise ValueError("update_module: unknown bus %r" % bus)

    # ── Bootloader self-update (DEV-31) ────────────────────────────────────────
    # A second, separate update type: same transport, different payload, and it
    # always destroys the application (the staging area IS the app region), so the
    # app is re-pushed straight afterwards. I2C only until the CH32V203 port lands.

    def bootloader_version(self, entry):
        """
        Read a module's bootloader version — the fleet discriminator.

        Drops the running app into the bootloader (0xB0), asks 0xB1, then BOOTs
        the app again and re-enumerates. Returns (proto, major, minor, patch,
        layout) for a stage-0/stage-1 module — layout is 0 if the stage-1 predates
        1.2.0 — or None for the legacy monolithic bootloader, which does not
        implement 0xB1 and cannot self-update (needs SWD).

        Heavier than it sounds — the module has to be in the bootloader to answer —
        so call it once per module when deciding whether a stage-1 update applies,
        not on every enumeration.
        """
        if entry.get("bus") != "i2c":
            raise NotImplementedError("bootloader_version: a USB module answers 0xB1 only in its "
                                      "bootloader - see usb_bootloader() / usb_schedule_visit() (DEV-298)")
        from module_flasher import ModuleFlasher
        f = ModuleFlasher(self._entry_bus(entry))
        f.enter_bootloader(entry["address"])
        try:
            try:
                f.wait_for_bootloader()
            except Exception:
                # DEV-147: a healthy module sometimes misses the first 0xB0 (seen
                # right after an OTA flash and on due boots, 2-3 of ~12 passes).
                # Ask once more after 200 ms. A module already at 0x7E does not
                # hear the second 0xB0 at its runtime address: harmless.
                time.sleep(0.2)
                f.enter_bootloader(entry["address"])
                f.wait_for_bootloader()
            v = f.get_version()
        finally:
            # Whatever happened while reading (timeout, I2C error, a stale
            # module_flasher.py), the app is still valid: jump straight back. A
            # failed read must never leave the module parked at 0x7E, where it
            # is invisible to enumerate() and several of them would share one
            # address (DEV-65, found on the bench with an old module_flasher).
            try:
                f.boot()
            except Exception:
                pass
        self.enumerate()
        v = self._bl_norm(v)          # DEV-155: zero-padded legacy reply -> None
        self._remember_bl(entry.get("uid"), v)
        return v

    @staticmethod
    def _bl_norm(v):
        """A bootloader 0xB1 reply as the Conductor keeps it: the tuple for a
        real stage-1 (protocol byte 0x01, major >= 1), else None = legacy
        monolithic bootloader. The legacy one answers its status padded with
        zeros, (0,0,0,0,0) - and older brains remembered exactly that in the
        Store, so values read back from the state go through here too (DEV-155)."""
        if not v or len(v) < 4 or v[0] != 0x01 or v[1] < 1:
            return None
        return tuple(v)

    def _remember_bl(self, uid, v):
        """Keep a module's bootloader version. Reading costs a bootloader round
        trip and a re-enumeration, so the answer is kept on the module object, in
        _bl_seen (survives a re-enumeration) and in the saved state (Store,
        "bl": [...] or null for legacy) — one read per module lifetime, then a free
        comparison whenever a newer stage-1 is published. stage1_update() calls it
        too, with the version read back after the install (DEV-106)."""
        if not uid:
            return
        v = self._bl_norm(v)
        seen = getattr(self, "_bl_seen", None)
        if seen is None:
            seen = self._bl_seen = {}
        seen[uid] = v
        m = self.by_uid(uid)
        if m is not None:
            m.bootloader = v
            self._save_state()

    @staticmethod
    def layout_of(bl_version):
        """Flash layout from a bootloader_version() tuple.

        The bootloader states it itself: byte 4 of its 0xB1 reply (stage-1
        1.2.0+). Only the bootloader knows where it puts the app, so nothing
        host-side infers it. Returns 0 for the legacy monolithic bootloader
        (no 0xB1 at all), and None when the stage-1 predates the layout byte
        (it answers 0 there) — refuse rather than guess; that module needs a
        stage-1 update first. A reply that is not a stage-1 version at all (the
        legacy bootloader's zero-padded status, (0,0,0,0,0)) is legacy too, so
        it gives 0 (DEV-155)."""
        if Conductor._bl_norm(bl_version) is None:
            return 0
        if len(bl_version) < 5 or bl_version[4] == 0:
            return None
        return bl_version[4]

    def bootloader_layout(self, entry):
        """Which flash layout this module's bootloader installs apps for. Same
        cost as bootloader_version() (enters the bootloader, re-enumerates).
        An app image linked for a different layout will not run — the CRC
        cannot catch it, since it is over image bytes, not the link address."""
        return self.layout_of(self.bootloader_version(entry))

    def stage1_update(self, entry, stage1_image, app_image=None, progress=None):
        """
        Replace one module's stage-1 bootloader over the bus, then (optionally)
        restore its application.

        `entry`        a firmware_report() dict (needs 'bus' + 'address')
        `stage1_image` the stage-1 .bin (linked at 0x0400)
        `app_image`    the module's offset-linked app .bin; if given it is pushed
                       straight after the bootloader install so the module comes
                       back running. If None the module is left in the bootloader
                       with no app — you must flash one before it is usable.

        Returns {'before': (proto,maj,min,pat), 'after': (...), 'app_restored': bool}.
        Raises on a legacy module (no 0xB1) — those need SWD. Raises BEFORE the
        module is touched when it does not say that its flash is not
        read-protected (DEV-359): such an install cannot be undone over the bus.

        Re-enumerates at the end, same as update_module(). Sequence per the
        module-I2C-bootloader spec §5: ERASE -> WRITE_CHUNK xN -> VERIFY_STAGE1 ->
        BOOT -> (module vanishes while stage-0 copies, ~300 ms) -> new stage-1
        answers -> version read back -> app re-pushed.
        """
        if entry.get("bus") != "i2c":
            raise NotImplementedError("stage1_update: USB modules update around brain hard resets - "
                                      "usb_schedule_visit() + usb_fw_pass() (DEV-298)")
        from module_flasher import ModuleFlasher
        state = self.flash_protection(entry)
        if state != "off":
            raise ValueError("stage-1 not sent: " + ("flash is read-protected" if state == "on"
                                                     else "read protection unknown"))
        f = ModuleFlasher(self._entry_bus(entry))
        before, after = f.flash_stage1(stage1_image, runtime_addr=entry.get("address"),
                                       progress=progress)
        restored = False
        if app_image:
            f.flash(app_image, runtime_addr=None, progress=progress)   # already in BL
            restored = True
        self.enumerate()
        # DEV-106: the remembered "bl" must follow the install, or the layout gate
        # keeps judging the module by its OLD stage-1 (and refuses every app update
        # when that one predates the layout byte).
        if after:
            self._remember_bl(entry.get("uid"), tuple(after))
        return {"before": before, "after": after, "app_restored": restored}

    # Type code (as saved in noknok_state.json) -> manifest module_firmware key.
    _TYPE_TO_MF_KEY = {TYPE_BUZZER: "buzzer", TYPE_KNOB: "knob",
                       TYPE_LEDBUTTON: "led_button", TYPE_DISPLAY: "display",
                       TYPE_PICOHUB: "picohub"}
    # Types with a driver but deliberately NO firmware update yet (no bootloader
    # on the module): OTA would only fail, and retry every day. Move into
    # _TYPE_TO_MF_KEY + _FW_GROUPS when the bootloader exists. Empty since
    # DEV-124 (the PicoHub's X035 got its bootloader); kept for the registry test.
    _NO_OTA_YET = {}

    def rescue_parked_module(self, get_image, logfn=print, state_file="noknok_state.json"):
        """
        DEV-31 hardening D. Call BEFORE enumerate() at start-up.

        A module parked in the bootloader at 0x7E does not enumerate, so nothing
        else in the Conductor will ever see it. Two things put a module there:
          - a bootloader or app update that lost power part-way (stage-0 finished
            the install; the app region now holds staging junk), or
          - stage-1 refusing to boot an app that crashed three times in a row
            (hardening C, last_error = 7).
        In both cases the fix is the same: push a good application. The module
        cannot say what TYPE it is, but it can say its chip UID (0xB3), and we
        remember UID -> type from the last successful enumeration (the saved
        state in the Store, read via _state_map(); `state_file` is a leftover
        parameter from the JSON era and is ignored).

        `get_image(entry) -> bytes` is injected, as for update_all(). The entry
        passed has 'type' (manifest key), 'bus', 'uid', 'address': None and a
        'reason' string.

        Returns None if nothing is parked, else a dict {uid, type, reason,
        action, detail}. Never raises on the "cannot help" paths — a parked
        module we cannot identify is logged and left for a human.

        Also the reason to do this FIRST: with a module already at 0x7E, starting
        another update would put two modules there and neither could be reached.
        """
        # Every bus that is up (DEV-74): a module can park on bus B too. One
        # rescue per boot, as before - the first parked module found.
        from module_flasher import ModuleFlasher
        for bus_name, bus in self._buses():
            f = ModuleFlasher(bus)
            st = f._read_status()
            if st is not None:
                res = self._rescue_on(f, st, bus_name, get_image, logfn, bus)
                res["i2c_bus"] = bus_name
                return res
        return None                                       # nothing at 0x7E — normal

    # First stage-1 per flash layout (0xB1 byte 4) that answers 0xB4 at 0x7E (DEV-21
    # rescue; DEV-22): V003 (layout 2) from 1.3.0 with the type it kept. The X035 (layout 3,
    # PicoHub) entry "from 1.1.0" is gone (1.39): that stage-1 was dropped (DEV-317 cancelled,
    # code removed in module-I2C-bootloader 45909a0), so no PicoHub answers 0xB4. Older
    # stage-1s and unknown layouts never get the new command. Versions are per chip family:
    # never compare across layouts.
    _BL_GET_ID_SINCE = {2: (1, 3, 0)}

    def _rescue_on(self, f, st, bus_name, get_image, logfn, bus=None):
        """rescue_parked_module() for the module parked at 0x7E on one bus."""
        from module_flasher import ST_ERROR
        state, err = st
        reason = ("app unhealthy (stage-1 refused to boot it)"
                  if (state == ST_ERROR and err == 7) else
                  "interrupted update (no valid app)")
        logfn("Module parked in bootloader at 0x7E on I2C bus %s: %s" % (bus_name, reason))

        ver = f.get_version()
        if ver is None:
            logfn("  legacy bootloader (no 0xB1): cannot identify it - needs a manual flash")
            return {"uid": None, "type": None, "reason": reason,
                    "action": "none", "detail": "legacy bootloader, unidentifiable"}
        uid = f.get_uid()
        if not uid:
            logfn("  bootloader v%d.%d.%d answered but gave no UID" % tuple(ver[1:4]))
            return {"uid": None, "type": None, "reason": reason,
                    "action": "none", "detail": "no UID"}

        saved = self._state_map()
        info = saved.get(uid)
        mf_key = self._TYPE_TO_MF_KEY.get(info.get("type", 0)) if info else None
        since = self._BL_GET_ID_SINCE.get(self.layout_of(ver))
        if not mf_key and bus is not None and since is not None and tuple(ver[1:4]) >= since:
            # DEV-21: never seen on this brain (or the state was lost). A DEV-22
            # stage-1 keeps the module type in its metadata and answers 0xB4 at 0x7E;
            # type 0 (unknown) or another UID = no help, fall through as before.
            from module_flasher import BL_ADDR
            ident = self.identify(BL_ADDR, bus)
            if ident is not None and ident[0] == uid:
                mf_key = self._TYPE_TO_MF_KEY.get(ident[1])
                if mf_key:
                    logfn("  UID %s is not in the module state; its bootloader says %s (0xB4)"
                          % (uid, mf_key))
        if not mf_key:
            logfn("  UID %s is not in the module state - cannot tell what app to push" % uid)
            return {"uid": uid, "type": None, "reason": reason,
                    "action": "none", "detail": "unknown UID"}

        # The parked module is already in its bootloader, so its layout is known
        # for free — pass it on so get_image() can refuse a wrong-layout image
        # instead of pushing one that will hang the module all over again.
        entry = {"type": mf_key, "bus": "i2c", "i2c_bus": bus_name, "uid": uid, "address": None,
                 "reason": reason, "bootloader": ver,
                 "bootloader_layout": self.layout_of(ver)}
        logfn("  UID %s was a %s (bootloader v%d.%d.%d, layout %s) - fetching its app..."
              % (uid, mf_key, ver[1], ver[2], ver[3], entry["bootloader_layout"]))
        try:
            image = get_image(entry)
            if not image:
                raise ValueError("no image available for %s" % mf_key)
            f.flash(image, runtime_addr=None)             # already in the bootloader
            logfn("  app pushed and booted")
            return {"uid": uid, "type": mf_key, "reason": reason,
                    "action": "reflashed", "detail": "%d bytes" % len(image)}
        except Exception as e:
            logfn("  FAILED: %s" % e)
            return {"uid": uid, "type": mf_key, "reason": reason,
                    "action": "failed", "detail": str(e)}

    def update_all(self, manifest_fw, get_image, progress=None, logfn=print,
                   exclude_uids=None, check_layout=True):
        """
        Flash every module that firmware_report() flags needs_update.

        `get_image(entry) -> bytes` supplies the app .bin for an entry — INJECT the
        source: a local-file reader on the bench, or a WiFi downloader of
        entry['url'] in provisioning. (Keeps this method network-agnostic and
        bench-testable.)

        `exclude_uids` — modules to leave alone even though they are outdated.
        The provisioning layer uses it for modules whose bootloader cannot run
        the new image (wrong flash layout): one such module must not stop the
        others of its type from updating.

        Layout gate (DEV-65): an I2C module is flashed only if its bootloader's
        flash layout EQUALS the image's `layout` (manifest_fw[type]["layout"]).
        Fails closed - a manifest without `layout`, or a module whose layout
        cannot be read, is not flashed. Such modules come back in the result with
        updated=False and the plain reason in 'error'; nothing is written to them.
        check_layout=False switches this off - bench experiments only.

        Re-enumerates at the end so the Conductor's module instances are fresh.
        Returns the list of attempted entries, each with added 'updated':bool and
        'error':str|None.
        """
        skip = set(exclude_uids or ())
        report = self.firmware_report(manifest_fw, read_layout=check_layout,
                                      strict_layout=check_layout,
                                      layout_gate=check_layout)
        todo = [r for r in report if r["needs_update"] and r.get("uid") not in skip]
        done = []
        for r in report:
            if r.get("blocked") and r.get("uid") not in skip:
                logfn("Firmware: %s %s REFUSED - %s" % (r["type"], r.get("uid"), r["blocked"]))
                r2 = dict(r)
                r2["updated"], r2["error"] = False, r["blocked"]
                done.append(r2)
        if not todo:
            logfn("Firmware: nothing to flash.")
            return done
        for r in todo:
            r2 = dict(r)
            try:
                image = get_image(r)
                if not image:
                    raise ValueError("no image available")
                logfn("Updating %s (%s -> %s) over %s..."
                      % (r["type"], r["installed"], r["required"], r["bus"]))
                res = self.update_module(r, image, progress=progress)
                if res == "pending":
                    r2["updated"], r2["error"], r2["pending"] = False, None, True
                    logfn("  PENDING - in its bootloader, flashed after a hard reset (DEV-133)")
                else:
                    r2["updated"], r2["error"] = True, None
                    logfn("  OK")
            except Exception as e:
                r2["updated"], r2["error"] = False, str(e)
                logfn("  FAILED: %s" % e)
            done.append(r2)
        logfn("Re-enumerating after updates...")
        self.enumerate_all()
        return done

    # ── Enumeration ───────────────────────────────────────────────────────────

    def _make_module(self, module_type, bus_name, address, uid_hex):
        """Driver object for a module of `module_type` on bus "A"/"B", appended to
        its type list (c.buzzer, ...). Returns (module or None, type_name)."""
        i2c = self._bus(bus_name)
        if module_type == self.TYPE_BUZZER:
            module, type_name, lst = NoknokBuzzer(i2c, address=address), "noknokbuzzer", self.buzzer
        elif module_type == self.TYPE_KNOB:
            module, type_name, lst = NoknokKnob(i2c, address=address), "noknokknob", self.knob
        elif module_type == self.TYPE_LEDBUTTON:
            module, type_name, lst = NoknokLedButton(i2c, address=address), "noknokledbutton", self.ledbutton
        elif module_type == self.TYPE_DISPLAY:
            module, type_name, lst = NoknokDisplay(i2c, address=address), "noknokdisplay", self.display
        elif module_type == self.TYPE_PICOHUB:
            module, type_name, lst = NoknokPicoHub(i2c, address=address), "noknokpicohub", None
        else:
            # No driver: keep its address so it is never handed out twice (it
            # keeps it, e.g. a power manager over a Pico reboot), see _save_state.
            if uid_hex:
                self._unknown[uid_hex] = {"address": address, "type": module_type,
                                          "i2c_bus": bus_name}
            return None, "unknown(0x%02X)" % module_type
        module._uid_hex = uid_hex
        module.i2c_bus = bus_name           # "A" / "B" - state record, OTA, diagnostics
        if lst is not None:
            lst.append(module)
        elif self.picohub is None:          # one carrier per brain
            self.picohub = module
        else:
            _print("  a second PicoHub (0x%02X) - c.picohub stays the first one" % address)
        return module, type_name

    def enumerate(self, total_timeout_sec=10):
        """
        Discover all modules on every I2C bus that is up (A, and B when
        configured - DEV-74). Each bus has its own 0x7F hand-out address; both
        are polled in turn every 20 ms, and the sweep stops once EVERY bus has
        been quiet for 3000 ms, so two buses cost no extra boot time. Addresses
        are unique across both buses (one shared address space), so a module
        moved from one bus to the other keeps its address.
        Returns total number of modules found.
        """
        with long_step():
            return self._enumerate(total_timeout_sec)

    def _enumerate(self, total_timeout_sec):
        # DEV-388: the first enumerate() after a hand-over returns the boot's search
        # result (same driver objects, no bus traffic). Any later call searches.
        d = getattr(self, "_donor_i2c", None)
        if d is not None:
            self._donor_i2c = None
            for k in ("buzzer", "knob", "ledbutton", "display", "picohub", "_registry",
                      "_unknown", "missing"):
                setattr(self, k, getattr(d, k, None))
            self.missing = self.missing or []
            if self._registry is None:
                self._registry = {}
            if self._unknown is None:
                self._unknown = {}
            self.role = {}
            total = self._i2c_total()
            _print("Modules from the boot search (DEV-388): %d I2C module(s), no new search" % total)
            return total

        _print("Enumerating noknok modules...")
        self.buzzer    = []
        self.knob      = []
        self.ledbutton = []
        self.display   = []
        self.picohub   = None
        self._registry = {}
        self.role      = {}
        self._unknown  = {}      # uid -> {"address", "type", "i2c_bus"} of modules without a driver

        if not self._init_i2c():
            _print("  No I2C bus (no pins in settings.toml, no pull-ups, or no I2C "
                  "modules) - skipping I2C enumeration.")
            return 0

        # ── Step 1: Restore already-assigned modules ──────────────────────────
        restored = self._restore_state()
        if restored > 0:
            _print(f"  {restored} module(s) already assigned.")

        # Stable addresses (DEV-18): a module we have seen before gets the SAME
        # address it had last time, so the saved state does not change from
        # boot to boot — modules come up at 0x7F after every power cycle and
        # used to be numbered in whatever order they answered, which rewrote
        # the state on most boots. Addresses of known-but-absent modules stay
        # reserved so a newcomer cannot take them.
        known    = self._state_map()
        used     = {m.address for m in self._registry.values() if m is not None}
        reserved = {info.get("address") for info in known.values()
                    if isinstance(info, dict) and info.get("address")}
        # DEV-119: an address where something already answers is never handed
        # out - a Qwiic / Stemma QT board at a fixed address (SSD1306 0x3C,
        # VEML7700 0x10, ...) or a noknok module whose saved state was lost. One
        # scan per bus; addresses are one space across both buses.
        for bus_name, bus in self._buses():
            for a in self._scan(bus):
                if 0x08 <= a <= 0x77 and a not in used:
                    # DEV-188: a noknok module whose saved state was lost (brain wiped
                    # or Store gone while the modules stayed powered) still sits on its
                    # old address. If it passes the same interim noknok check restore
                    # uses (DEV-119), send it through the bootloader round trip; its
                    # app restarts at 0x7F and the sweep below adopts it with UID +
                    # type. Only on a brain with NO saved modules (wiped / new): there
                    # a foreign board gets at most TWO 0xB1 probes per boot (setup mode: orphans() too; a register
                    # pointer write; it never answers 0x01 so it gets nothing else).
                    # A brain with saved modules never writes to unknown addresses.
                    if (not known and self.read_version(a, bus)[0] == self.PROTOCOL_VERSION
                            and self._adopt_orphan(a, bus, bus_name)):
                        continue                # address is free again
                    used.add(a)
                    _print("  [enum] device at 0x%02X (bus %s) is not a known noknok "
                          "module - address skipped" % (a, bus_name))

        def pick_address(uid_hex):
            a = known.get(uid_hex, {}).get("address") if isinstance(known.get(uid_hex), dict) else None
            if not a or a in used:
                a = 0x08
                while a in used or a in reserved or 0x50 <= a <= 0x57:   # 0x50-57 = brain FRAM
                    a += 1
            used.add(a)
            return a

        # ── Step 2: Scan 0x7F for new (unassigned) modules ───────────────────
        # Not learned yet: wait the full 3000 ms quiet so a new module with a long
        # backoff (up to 2799 ms) is never missed, then learn the active set.
        # Learned (DEV-388 H2 stop rule): stop the moment every expected module has
        # answered (restored or at 0x7F); one missing -> the same 3000 ms limit.
        no_resp_limit = 3000
        buses         = self._buses()
        quiet_ms      = {name: 0 for name, _ in buses}
        deadline      = time.monotonic() + total_timeout_sec
        hard_deadline = deadline + 12     # DEV-388: room for restarts of shared addresses
        rechecked     = {}                # UID -> how often its address was recovered (max 2)
        new_found     = 0
        act           = active_set()
        learned       = bool(act.get("i2c"))
        expected      = (_active_expected(act, "i2c") - set(self._registry)
                         - set(self._unknown)) if learned else None
        t_sweep       = time.monotonic()
        # Once every expected module has answered, listen only NEWCOMER_GRACE_MS of
        # quiet more: a module added since is still taken in. On a cold boot every module knocks
        # within 2.8 s of getting power; an image that starts without CircuitPython's safe-mode wait
        # (DEV-415) can be here earlier, so listen at least until KNOCK_BY_S. No effect later on.
        knock_until = self.KNOCK_BY_S if learned else 0
        if learned and not expected:
            no_resp_limit = self.NEWCOMER_GRACE_MS
            _print("  all %d expected module(s) restored" % len(_active_expected(act, "i2c")))

        while ((any(q < no_resp_limit for q in quiet_ms.values()) or time.monotonic() < knock_until)
               and time.monotonic() < deadline):

            for bus_name, bus in buses:
                if quiet_ms[bus_name] >= no_resp_limit and time.monotonic() >= knock_until:
                    continue                    # this bus is done; keep polling the other

                buf = self._read(self.ENUM_ADDR, 10, bus)

                if buf is None:
                    quiet_ms[bus_name] += 20
                    continue

                quiet_ms[bus_name] = 0

                # Verify CRC
                if _crc8(buf[:9]) != buf[9]:
                    _print("  CRC mismatch on bus %s — possible collision, retrying..." % bus_name)
                    time.sleep(0.05)
                    continue

                uid_hex     = bytes(buf[:8]).hex()
                module_type = buf[8]
                addr        = pick_address(uid_hex)

                # DEV-388: still alone? A second module that began to listen since the read above
                # would take the address too. A 4-byte look right before the ASSIGN cuts that
                # window from about 2.1 to 0.6 ms (the check below catches the rest).
                assign = [self.ASSIGN_REG, addr]
                look = self._read(self.ENUM_ADDR, 4, bus)
                if look is None or bytes(look[:4]) != bytes(buf[:4]):
                    used.discard(addr)
                    _print("  second module on bus %s at the hand-out, retrying..." % bus_name)
                    time.sleep(0.05)
                    continue

                # Assign address - on the bus the module answered on
                self._write(self.ENUM_ADDR, assign, bus)
                time.sleep(0.05)

                # DEV-388: ASSIGN names no module, so every module listening at 0x7F right
                # now takes the address. Ask who really sits there before trusting it.
                holder = self._check_assigned(addr, bus, uid_hex, module_type,
                                              known.get(uid_hex), rechecked.get(uid_hex, 0) >= 2)
                if holder == "nobody":          # it knocks again
                    used.discard(addr)
                    continue
                if holder == "shared":
                    rechecked[uid_hex] = rechecked.get(uid_hex, 0) + 1
                    _event("[MODULE] address 0x%02X (bus %s) not answered cleanly by %s - "
                           "restarting what sits there" % (addr, bus_name, uid_hex))
                    hub_safe = self.picohub is not None   # it has its own address already
                    trips = getattr(self, "_roundtrips", 0)
                    if self._adopt_orphan(addr, bus, bus_name):
                        if hub_safe:            # not the PicoHub: no USB drop, no hard reset below
                            self._roundtrips = trips
                        used.discard(addr)
                        # The restarted modules knock again within 2.8 s: full quiet time until
                        # every expected module has answered.
                        no_resp_limit = 3000
                        for k in quiet_ms:
                            quiet_ms[k] = 0
                        deadline = min(deadline + 4, hard_deadline)
                        continue
                elif isinstance(holder, tuple):  # another module took it: register that one
                    uid_hex, module_type = holder

                module, type_name = self._make_module(module_type, bus_name, addr, uid_hex)
                if module is not None:
                    self._apply_version(module, addr)
                    module._verified = True      # DEV-204: UID + type read from the module this boot

                self._registry[uid_hex] = module
                new_found += 1
                _print(f"  {type_name} → 0x{addr:02X} (bus {bus_name})  UID: {uid_hex}  [new]")
                if expected is not None:
                    expected.discard(uid_hex)
                    if not expected:            # H2: every expected module has answered
                        no_resp_limit = self.NEWCOMER_GRACE_MS

            time.sleep(0.02)
            if search_hook is not None:
                search_hook()

        if learned:
            if expected:
                _print("  [active] search ended at the limit after %.1f s - expected but "
                       "missing: %s" % (time.monotonic() - t_sweep, ",".join(sorted(expected))))
            else:
                _print("  [active] all expected modules answered after %.1f s"
                       % (time.monotonic() - t_sweep))
        self.missing = sorted(expected) if expected else []

        # ── Step 3: Save state ────────────────────────────────────────────────
        self._save_state()
        if not learned:
            try:
                smap = self._state_map()
                members = {}
                for u in list(self._registry) + list(self._unknown):
                    info = smap.get(u)
                    members[u] = info.get("type") if isinstance(info, dict) else None
                _active_learn("i2c", members)
            except Exception as e:
                _print("  [active] could not learn the active set: %r" % (e,))

        # DEV-204: the PicoHub went through the bootloader round trip in this pass (it was
        # an orphan or sat on another module's saved address). Its restart drops the USB
        # host port for a moment, and the Pico's PIO USB host never sees a USB module come
        # back within one session (DEV-133): the product would run without its USB LEDs,
        # crash and park. The corrected state is saved above, so a hard reset now gives a
        # fresh host and the next boot restores everything normally (no loop: nothing is
        # round-tripped again once the saved versions match).
        # DEV-407: only when the PicoHub REALLY restarted. A repair of another module (other
        # bus, or the PicoHub not yet found when the repair ran) left the USB port powered,
        # and the hard reset only cost about 4 s of start time. Evidence: the power manager
        # clears its reset flags at every start, so after any bootloader visit it can no
        # longer say "power_on" until a real power cut. No answer = assume it restarted.
        if (getattr(self, "_roundtrips", 0) and self.picohub is not None
                and getattr(self.picohub, "_verified", False) and pins("usb") is not None):
            self._roundtrips = 0
            if self._hub_kept_usb():
                _print("  [enum] address repair did not restart the PicoHub (reset cause "
                       "power_on): USB stayed powered, no hard reset (DEV-407)")
            else:
                if may_reset is not None and not may_reset():
                    _event("[MODULE] the PicoHub restarted during enumeration - setup data is "
                           "waiting, the hard reset comes after the WiFi join")
                else:
                    _event("[MODULE] the PicoHub restarted during enumeration - hard reset for a "
                           "fresh USB host")
                    hard_reset()
        self._roundtrips = 0

        # ── Summary ───────────────────────────────────────────────────────────
        total = sum([len(self.buzzer), len(self.knob), len(self.ledbutton),
                     len(self.display), 1 if self.picohub else 0])
        if new_found == 0 and restored > 0:
            _print(f"No new modules. {restored} module(s) already assigned:")
            for uid, m in self._registry.items():
                if m: _print(f"  {type(m).__name__} at 0x{m.address:02X} (bus {getattr(m, 'i2c_bus', 'A')})  UID: {uid}")
        else:
            _print(f"Done — {total} module(s) ({restored} restored, {new_found} new).")
        return total

    # ── USB module discovery (lazy: noknok_usb only loaded if used) ────────────

    def enumerate_usb(self, dp=None, dm=None):
        """
        Discover noknok USB modules (the LED ring, future USB modules) on the USB
        host port and fold them into this Conductor's registry, keyed by each
        module's serial — its chip-UID, the USB counterpart of the I2C UID — so
        by_uid() and the role system work the same across both buses.

        `noknok_usb` is imported HERE (not at module top) so I2C-only products
        never load the USB stack. Pins come from settings.toml
        (NOKNOK_USB_DP / NOKNOK_USB_DM; no default, DEV-74). Returns the number
        of USB modules found.
        """
        with long_step():
            return self._enumerate_usb(dp, dm)

    def _enumerate_usb(self, dp, dm):
        try:
            import noknok_usb
        except ImportError as e:
            _print("USB stack unavailable (%s) - skipping USB enumeration." % e)
            return 0
        if not noknok_usb.available():
            _print("No USB host support on this build - skipping USB enumeration.")
            return 0
        if (dp is None or dm is None) and pins("usb") is None:
            _print("No USB host pins in settings.toml (NOKNOK_USB_DP / NOKNOK_USB_DM) "
                  "- skipping USB enumeration.")
            return 0

        _print("Enumerating noknok USB modules...")
        d = getattr(self, "_donor_usb", None)
        if d is not None:                       # DEV-388: the boot's USB result
            self._donor_usb = None
            self.leds, self.leds16 = list(d.leds), list(d.leds16)
            self.usb_parked = list(getattr(d, "usb_parked", None) or [])
            for k, m in d._registry.items():
                if m in self.leds or m in self.leds16:
                    self._registry[k] = m
            n = len(self.leds) + len(self.leds16)
            _print("USB modules from the boot search (DEV-388): %d" % n)
            return n
        self.leds = []
        self.leds16 = []
        self.usb_parked = []
        act = active_set()
        expected = _active_expected(act, "usb") if act.get("usb") else None
        try:
            found = (noknok_usb.discover(dp, dm, expected=expected) if expected is not None
                     else noknok_usb.discover(dp, dm))
        except Exception as e:
            _print("  USB discovery failed:", e)
            return 0
        self.usb_parked = list(getattr(noknok_usb, "last_bootloaders", None) or [])
        hub = self.picohub[0] if isinstance(self.picohub, list) and self.picohub else self.picohub
        if hub is not None and hasattr(noknok_usb, "set_port_cycler"):
            noknok_usb.set_port_cycler(lambda: hub.cycle_rail("usb", ms=500))   # DEV-303
        for serial in self.usb_parked:
            _print("  module in its USB bootloader (PID 4E42)  serial: %s" % serial)
        try:
            self._remember_usb_types(found)
        except Exception as e:
            _print("  could not remember the USB module types:", e)

        for serial, type_name, module in found:
            if type_name == "noknokleds":
                self.leds.append(module)
            elif type_name == "noknokleds16":
                self.leds16.append(module)
            self._registry[serial] = module     # serial is already lower-case
            _print("  %s  serial: %s  fw: %s"
                  % (type_name, serial, module.firmware_version))
        _print("USB: %d module(s)." % len(found))
        self._usb_done = True
        if expected is None:
            _active_learn("usb", {s: t for s, t, _ in found})
        elif expected - {s for s, _, _ in found}:
            _print("  [active] expected USB module(s) missing: %s"
                   % ",".join(sorted(expected - {s for s, _, _ in found})))
        return len(found)

    def enumerate_all(self, dp=None, dm=None):
        """
        Enumerate BOTH buses for a mixed product: I2C modules first, then USB.
        USB modules join the SAME registry, so by_uid()/roles span both buses.
        Call this (instead of enumerate()) for products that mix I2C + USB.
        Returns the total module count.
        """
        n = self.enumerate()
        n += self.enumerate_usb(dp, dm)
        return n

    # ── State persistence ─────────────────────────────────────────────────────

    def _state_map(self):
        """UID -> {address, type, bl} as last saved. Lives in the Store (FRAM /
        nvm) since DEV-18; a legacy noknok_state.json is imported once, read-
        only, when the Store has no state yet."""
        data = store().get("state")
        if isinstance(data, dict):
            return json.loads(json.dumps(data))   # a copy: callers mutate entries
        legacy = read_json("noknok_state.json")
        return legacy if isinstance(legacy, dict) else {}

    def _save_state(self, filename=None):
        """Save current module assignments (to the Store — never to the FAT)
        so next run can restore them. `filename` is accepted for backwards
        compatibility and ignored.

        MERGES into the existing map rather than replacing it. A module that
        did not answer this time — parked in its bootloader after an interrupted
        update, refused by stage-1 as unhealthy (DEV-31), or simply unplugged —
        must NOT be forgotten: its UID -> type entry is the only way
        rescue_parked_module() can tell what app to push. Found on the bench
        11 Sep 2026: one enumeration with the module parked wiped the file and
        the rescue reported 'unknown UID'.

        A stale entry's ADDRESS, however, is only kept while nothing live has
        claimed it. Found on the bench 12 Sep 2026: the buzzer died, only the
        LED Button re-enumerated and took 0x08, the merge kept the buzzer's old
        0x08 too, and _restore_state() — which only checks that *something*
        answers — then 'restored' the buzzer as a phantom object pointing at the
        LED Button. Two UIDs, one address. So: a stale entry whose address a
        live module now owns gets address None (type kept, that is all rescue
        needs), and _restore_state() skips None."""
        data = dict(self._state_map())
        before = json.dumps(data)
        live_addrs = set()
        for uid_hex, module in self._registry.items():
            if module is not None:
                if isinstance(module, NoknokBuzzer):
                    t = self.TYPE_BUZZER
                elif isinstance(module, NoknokKnob):
                    t = self.TYPE_KNOB
                elif isinstance(module, NoknokLedButton):
                    t = self.TYPE_LEDBUTTON
                elif isinstance(module, NoknokDisplay):
                    t = self.TYPE_DISPLAY
                elif isinstance(module, NoknokPicoHub):
                    t = self.TYPE_PICOHUB
                else:
                    t = 0
                entry = {"address": module.address, "type": t,
                         "i2c_bus": getattr(module, "i2c_bus", "A")}   # DEV-74
                fw = getattr(module, "firmware_version", None)
                if fw:
                    entry["fw"] = fw                # DEV-204: restore compares it
                elif isinstance(data.get(uid_hex), dict) and data[uid_hex].get("fw"):
                    entry["fw"] = data[uid_hex]["fw"]
                if hasattr(module, "bootloader"):
                    bl = module.bootloader
                    entry["bl"] = list(bl) if bl else None
                elif isinstance(data.get(uid_hex), dict) and "bl" in data[uid_hex]:
                    entry["bl"] = data[uid_hex]["bl"]     # keep a value read on an earlier boot
                data[uid_hex] = entry
                live_addrs.add(module.address)
        # Modules without a driver keep their address reserved too (DEV-123:
        # found with the PicoHub before its driver existed - not saved, so after
        # a Pico reboot its address was handed to a newcomer: two devices, one
        # address). Restore cannot rebuild them, but the address stays taken.
        for uid_hex, info in (getattr(self, "_unknown", None) or {}).items():
            data[uid_hex] = dict(info)
            live_addrs.add(info["address"])
        for uid_hex, info in data.items():
            if (uid_hex in self._registry or uid_hex in (getattr(self, "_unknown", None) or {})
                    or not isinstance(info, dict)):
                continue
            if info.get("address") in live_addrs:
                info["address"] = None
        # This runs on every enumeration, i.e. every boot. With stable addresses
        # the map only changes when hardware changes; compare first and write
        # only then — to the Store (FRAM: power-safe; nvm: self-healing), never
        # to the FAT (DEV-18).
        if json.dumps(data) == before:
            return
        store().set("state", data)

    def _restore_identity(self, addr, bus, type_code, uid_hex=None, saved_fw=None):
        """Is the device at a remembered address still THE saved module? The one
        place restore asks. Returns (verdict, version):
          "same"    - it answered 0xB4 with the saved UID and type (DEV-21, ADR-005);
                      version = (protocol_version, "x.y.z")
          "legacy"  - no 0xB4 answer, but the saved firmware predates 0xB4 and the
                      0xB1 reply starts with PROTOCOL_VERSION (DEV-119 interim check,
                      three tries): an old-firmware module, trusted as before
          "other"   - a DIFFERENT noknok module answers 0xB4 here (stale entry)
          "foreign" - not a noknok module we can trust (version None)
        A module saved with firmware that answers 0xB4 (GET_ID_SINCE) must answer
        it: a foreign chip can echo 0x01 to 0xB1, it cannot produce a UID + CRC."""
        if not isinstance(type_code, int) or not 0 < type_code < 0xFF:
            return ("foreign", None)
        ident = self.identify(addr, bus)
        if ident is not None:
            if ident[0] != uid_hex or ident[1] != type_code:
                return ("other", None)
            for attempt in range(3):                # identity proven; get its version
                proto, ver = self.read_version(addr, bus)
                if proto == self.PROTOCOL_VERSION:
                    break
                time.sleep(0.02)
            return ("same", (proto, ver))
        since = self.GET_ID_SINCE.get(type_code)
        saved = self._vtuple(saved_fw)
        if since is not None and saved is not None and saved >= since:
            return ("foreign", None)     # it answered 0xB4 before: silence = not it
        for attempt in range(3):
            proto, ver = self.read_version(addr, bus)
            if proto == self.PROTOCOL_VERSION:
                return ("legacy", (proto, ver))
            time.sleep(0.02)
        return ("foreign", None)

    def _check_assigned(self, addr, bus, uid_hex, module_type, saved, again):
        """DEV-388: who took `addr` after an ASSIGN? None = the module it was meant for
        (or firmware too old to say, accepted as before), "nobody", "shared" = answers
        garbled, so probably two modules, or (uid_hex, type) = only another module took it.
        `again`: this module's address was recovered twice already - then accept a module
        that cannot identify itself, so old firmware is not restarted for ever."""
        who = self.identify(addr, bus)
        if who is not None:
            if who[0] == uid_hex:
                return None
            return who if who[0] not in self._registry else "shared"
        if not self._write(addr, [self.CMD_GET_ID], bus):
            return "nobody"
        time.sleep(0.003)
        raw = self._read(addr, 10, bus)
        if again or module_type not in self.GET_ID_SINCE:
            return None                     # tried twice, or a type without 0xB4
        if raw is not None and not any(raw):
            # All zeros = firmware older than 0xB4 (two current modules cannot AND to zeros:
            # noknok UIDs share their first bytes). Suspicious only when the saved state
            # knows another version for this module: an old one may be sharing with it.
            sfw = saved.get("fw") if isinstance(saved, dict) else None
            if not sfw or self.read_version(addr, bus)[1] == sfw:
                return None
        return "shared"

    def _hub_kept_usb(self):
        """DEV-407: True when the PicoHub's power manager has run since power-on without a
        restart (reset cause "power_on"), so its J2 USB port was never switched off (it is
        off only while the X035 sits in its bootloader). Any other answer, a blank one, or none: False."""
        try:
            st = self.picohub.status()
            # format >= 1 on every real reply: all zeros pass the CRC (CRC-8 of zeros is 0)
            return st.get("format", 0) >= 1 and st.get("reset_cause") == "power_on"
        except Exception as e:
            _print("  [enum] PicoHub reset cause not readable (%r): assuming it restarted" % (e,))
            return False

    def _adopt_orphan(self, addr, bus, bus_name):
        """DEV-188: make a noknok module that the Store does not know (it kept its
        address while the brain was wiped) start over at 0x7F, so enumerate()'s
        sweep adopts it. Same round trip as bootloader_version(): 0xB0 -> bootloader
        at 0x7E -> boot -> the app restarts unassigned. One module at a time (two at
        0x7E would collide). True when the module left `addr`. A module without a
        0x7E bootloader ignores 0xB0: False, it stays skipped (logged)."""
        try:
            from module_flasher import ModuleFlasher
            f = ModuleFlasher(bus)
            f.enter_bootloader(addr)
            try:
                f.wait_for_bootloader(timeout=1.0)
            except Exception:
                _print("  [enum] noknok module at 0x%02X (bus %s) is not in the saved "
                       "state and has no bootloader answer - not adopted" % (addr, bus_name))
                return False
            try:
                f.boot()
            finally:
                try:
                    f.wait_for_bootloader_gone(timeout=2.0)
                except Exception:
                    pass
        except Exception as e:
            _print("  [enum] adopting 0x%02X (bus %s) failed: %r" % (addr, bus_name, e))
            return False
        _print("  [enum] adopted orphan noknok module from 0x%02X (bus %s): restarted, "
               "re-enumerates at 0x7F" % (addr, bus_name))
        self._roundtrips = getattr(self, "_roundtrips", 0) + 1
        return True

    def verify_modules(self, mods):
        """DEV-204: make sure each module in `mods` really is what the brain thinks.
        A module seen at 0x7F this boot is verified (UID + type came from it). A
        restored one is not: its address came from the Store. It is sent through the
        bootloader round trip (as _adopt_orphan), re-enumerates at 0x7F, and passes
        only if the same UID comes back as the same type. Used before any action
        that reads a button for a factory reset. Re-enumerates the I2C buses if it
        checked anything (addresses are stable). True when every module passed."""
        todo = [m for m in mods if m is not None and not getattr(m, "_verified", False)]
        if not todo:
            return True
        want = [(getattr(m, "_uid_hex", None), type(m), m.address,
                 getattr(m, "i2c_bus", "A")) for m in todo]
        for uid, cls, addr, bus_name in want:
            bus = self._bus(bus_name)
            if bus is not None:
                self._adopt_orphan(addr, bus, bus_name)
        self.enumerate()
        ok = True
        for uid, cls, addr, bus_name in want:
            m = self._registry.get(uid)
            if m is None or type(m) is not cls or not getattr(m, "_verified", False):
                _event("[MODULE] 0x%02X (bus %s) is not the saved %s %s - its button is "
                       "ignored" % (addr, bus_name, cls.__name__, uid))
                ok = False
        return ok

    def verified_pressables(self):
        """DEV-204, for code.py's boot-hold: verify every knob / LED button (bootloader
        round trip for the ones restored from the Store) and return only the verified
        ones. A different module at a saved Knob address read as 'held' and wiped a brain.
        Lives here, not in code.py: code.py is compiled from source at every boot and
        each KB there costs boot RAM (a 1 KB larger code.py left the radio deaf, 6 Nov)."""
        self.verify_modules(list(self.ledbutton) + list(self.knob))
        return [m for m in list(self.ledbutton) + list(self.knob)
                if getattr(m, "_verified", False)]

    def _restore_state(self, filename=None):
        """
        Load saved state and ping each module at its known address.
        Returns the number of modules successfully restored.
        """
        data = self._state_map()
        if not data:
            return 0

        restored = 0
        claimed  = set()          # one address restores at most one UID
        for uid_hex, info in data.items():
            if not isinstance(info, dict):
                continue
            addr      = info.get("address")
            type_code = info.get("type", 0)

            if not addr:
                continue   # known UID, no current address (parked or moved) — rescue's job
            if addr in claimed:
                # A second UID on an address already restored this pass can only come
                # from a file written before _save_state() nulled such addresses.
                # First entry wins; a presence ping cannot tell which UID actually
                # answered, so this is the best available until modules answer a
                # runtime GET_UID and restore becomes identity-checked.
                _print("  state: %s also claims 0x%02X — skipped (stale)" % (uid_hex, addr))
                continue
            bus_name = info.get("i2c_bus") or "A"   # state written before DEV-74 = bus A
            bus = self._bus(bus_name)
            if bus is None:
                continue   # that bus is off this boot - keep the entry, try next time
            if self._read(addr, 1, bus) is None:
                continue   # module not responding (or moved to the other bus: the 0x7F sweep finds it)
            saved_fw = info.get("fw")
            verdict, version = self._restore_identity(addr, bus, type_code, uid_hex, saved_fw)
            if verdict == "foreign":
                # Something answers, but not as the saved noknok module: a foreign
                # board now sits on the old address (DEV-119, DEV-21). No object for
                # it; the entry stays (rescue may still need UID -> type) and
                # enumerate()'s scan keeps the address from being handed out.
                _event("[MODULE] 0x%02X (bus %s) answers but not as a noknok module "
                       "(saved %s) - not restored" % (addr, bus_name, uid_hex))
                continue
            if verdict == "other":
                # DEV-21: a different noknok module answers 0xB4 at this address (a
                # stale entry). Never restore it under the saved UID; send it through
                # the bootloader round trip so it re-enumerates at 0x7F as itself.
                _event("[MODULE] 0x%02X (bus %s) is another noknok module, not saved %s - "
                       "not restored, re-enumerating it" % (addr, bus_name, uid_hex))
                self._adopt_orphan(addr, bus, bus_name)
                continue
            if verdict == "legacy" and saved_fw and version[1] != saved_fw:
                # DEV-204: the device at this address reports another firmware than the
                # module saved here - it is a different module (a PicoHub at an old Knob
                # address factory-reset a brain through the boot-hold check). Do not
                # restore it as the saved module; send it through the bootloader round
                # trip so it re-enumerates at 0x7F with its real UID + type.
                _event("[MODULE] 0x%02X (bus %s) answers fw %s, saved %s fw %s (type %s) - "
                       "not restored, re-enumerating it" % (addr, bus_name, version[1],
                                                             uid_hex, saved_fw, type_code))
                self._adopt_orphan(addr, bus, bus_name)
                continue
            claimed.add(addr)

            module, _ = self._make_module(type_code, bus_name, addr, uid_hex)

            if module is not None:
                module.protocol_version, module.firmware_version = version
                if "bl" in info:
                    module.bootloader = self._bl_norm(info["bl"])   # DEV-155
                self._registry[uid_hex] = module
                restored += 1

        return restored

    # ── Role management ───────────────────────────────────────────────────────

    # Roles live in two places since DEV-18: the Store (FRAM: power-safe; nvm:
    # may be lost on a cut mid-write) and a copy in /data/noknok_roles.json
    # written at setup time (the app's role step — a moment the customer is
    # holding the phone). Whichever survives wins; both are written together.
    ROLES_FILE = DATA_DIR + "/noknok_roles.json"

    def _roles_map(self):
        data = store().get("roles")
        if isinstance(data, dict) and data:
            return dict(data)
        for path in (self.ROLES_FILE, "noknok_roles.json"):     # copy, then legacy root file
            data = read_json(path)
            if isinstance(data, dict):
                return data
        return {}

    def _write_roles(self, data):
        ok_store = store().set("roles", data)
        ok_file  = write_json_atomic(self.ROLES_FILE, data)
        return ok_store or ok_file

    def load_roles(self, filename=None):
        """
        Load role assignments (Store, or the /data copy). `filename` is kept
        for backwards compatibility and ignored.
        Returns True if all roles were found, False if any are missing.
        """
        mapping = self._roles_map()
        if not mapping:
            _print("  No roles saved yet. Run c.setup_roles() (or assign roles in the app).")
            return False

        _print("Loading roles...")
        self.role = {}
        missing   = []

        for role_name, uid_hex in mapping.items():
            uid_hex = uid_hex.lower().replace("-", "").replace(" ", "")
            module  = self._registry.get(uid_hex)
            if module is not None:
                self.role[role_name] = module
                type_name = type(module).__name__
                _print(f"  '{role_name}' → {type_name} at 0x{module.address:02X}")
            else:
                self.role[role_name] = None
                missing.append(role_name)
                _print(f"  '{role_name}' → NOT FOUND  (UID: {uid_hex})")

        if missing:
            _print(f"  ⚠ {len(missing)} role(s) not found: {', '.join(missing)}")
        else:
            _print(f"  All {len(self.role)} role(s) loaded.")

        return len(missing) == 0

    def setup_roles(self, filename="noknok_roles.json"):
        """
        Interactive role assignment wizard. Run once from the Thonny REPL.

        Walks through every discovered module, activates it so you can identify
        it physically, then asks you to type a role name.

          noknokbuzzer    → plays a beep
          noknokledbutton → flashes LED white for 1 s

        Example session:
            >>> c.enumerate()
            >>> c.setup_roles()
            Module 1/2: NoknokLedButton at 0x08  (UID: fc6eabcd65f3bdb8)
            Flashing LED so you can identify it...
            Role name (or Enter to skip): ok_button
            → assigned as 'ok_button'
            ...
            Saved 2 role(s) to 'noknok_roles.json'
        """
        all_modules = []
        for uid_hex, module in self._registry.items():
            if module is not None:
                all_modules.append((uid_hex, module))

        if not all_modules:
            _print("No modules found. Run enumerate() first.")
            return

        _print(f"\nRole setup wizard — {len(all_modules)} module(s) found.")
        _print("For each module: identify it physically, then type a role name.")
        _print("The role name is how you'll refer to it in code: c.role[\"name\"]\n")

        assignment = {}

        for i, (uid_hex, module) in enumerate(all_modules):
            type_name = type(module).__name__
            _print(f"Module {i+1}/{len(all_modules)}: {type_name} at 0x{module.address:02X}  (UID: {uid_hex})")

            if isinstance(module, NoknokBuzzer):
                _print("  → Playing a beep so you can identify it...")
                module.tune(module.BEEP_OK)
                time.sleep(0.5)
            elif isinstance(module, NoknokKnob):
                _print("  → Turn the knob or press it to identify it.")
            elif isinstance(module, NoknokLedButton):
                _print("  → Flashing LED white so you can identify it...")
                module.set_color(40, 40, 40)
                time.sleep(1.0)
                module.led_off()
            elif isinstance(module, NoknokDisplay):
                _print("  → Lighting up the display so you can identify it...")
                module.role_cue(True)
                time.sleep(1.5)
                module.role_cue(False)

            role = input("  Role name (or Enter to skip): ").strip()

            if role:
                assignment[role] = uid_hex
                _print(f"  → assigned as '{role}'\n")
            else:
                _print(f"  → skipped\n")

        if assignment:
            if not self._write_roles(assignment):
                _print("⚠ Could not save roles — Store write failed and filesystem read-only "
                      "(drive visible to a PC? see settings.toml NOKNOK_USB_DRIVE)")
                return None
            _print(f"Saved {len(assignment)} role(s)")
            _print(f"\nIn your app code:")
            _print(f"  c.enumerate()")
            _print(f"  c.load_roles()")
            for role_name in assignment:
                _print(f"  c.role[\"{role_name}\"]  # always this physical module")
        else:
            _print("No roles assigned. File not written.")

    # ── Lookup ────────────────────────────────────────────────────────────────

    def by_uid(self, uid_hex):
        """Return a module by its UID hex string (hyphens and spaces ignored)."""
        key = uid_hex.lower().replace("-", "").replace(" ", "")
        return self._registry.get(key)

    # ── App-driven role assignment (v1.4) ──────────────────────────────────────
    # Added v1.4 (Sam): the noknok app drives role assignment over the AP HTTP
    # connection. The app asks the customer to interact with a specific module
    # ("press the button you want for OK"); detect_interaction() watches the
    # modules of that type and returns the UID of the one that was touched.
    # append_role() then persists that role->UID mapping to noknok_roles.json.

    # module_type strings accepted by detect_interaction(), mapped to the list
    # attribute on this Conductor that holds those module instances.
    _ROLE_TYPE_LISTS = {
        "knob":       "knob",
        "led_button": "ledbutton",
        "buzzer":     "buzzer",
        "leds":       "leds",
        "display":    "display",
        "leds16":       "leds16",   # LEDs 16x (DEV-46); both spellings accepted
        "usb_leds_16x": "leds16",
    }

    # Role-assignment method per module type: "input" = the customer interacts
    # with the module (detect_interaction); "output" = the Conductor cues each
    # candidate and the customer confirms via the app (cue-and-confirm). Mirrors
    # each driver's ROLE_SELECT, kept here too so the mode is known even when no
    # module of that type is currently connected. Spans I2C and USB uniformly.
    _ROLE_SELECT = {
        "knob":       "input",
        "led_button": "input",
        "buzzer":     "output",
        "leds":       "output",
        "display":    "output",   # a display can't be "pressed" — cue-and-confirm
        "leds16":       "output",
        "usb_leds_16x": "output",
    }

    def _modules_for_type(self, module_type):
        """Return the module list for a module_type string, or None if unknown."""
        attr = self._ROLE_TYPE_LISTS.get(str(module_type).lower())
        if attr is None:
            return None
        return getattr(self, attr, None)

    def role_select_mode(self, module_type):
        """How a module type is role-assigned: "input" (customer interacts) or
        "output" (cue-and-confirm via the app), or None if the type is unknown.
        Prefers a live module's ROLE_SELECT, falling back to the static table."""
        mods = self._modules_for_type(module_type)
        if mods:
            mode = getattr(mods[0], "ROLE_SELECT", None)
            if mode:
                return mode
        return self._ROLE_SELECT.get(str(module_type).lower())

    def role_candidates(self, module_type, exclude=None):
        """Identities (uid_hex / USB serial) of all modules of a type, minus any
        in `exclude`. The app cycles through these for OUTPUT modules during
        cue-and-confirm. Order = discovery order."""
        mods = self._modules_for_type(module_type) or []
        excluded = set()
        if exclude:
            for u in exclude:
                if u:
                    excluded.add(str(u).lower().replace("-", "").replace(" ", ""))
        out = []
        for m in mods:
            uid = getattr(m, "_uid_hex", None)
            if uid is None:
                continue
            if uid.lower().replace("-", "").replace(" ", "") in excluded:
                continue
            out.append(uid)
        return out

    def role_cue(self, identity, on=True):
        """Activate (on=True) or clear (on=False) the role-assignment cue on a
        specific module — for OUTPUT modules (buzzer beeps, LED ring lights) during
        cue-and-confirm. `identity` = uid_hex / serial. Returns True if cued."""
        m = self.by_uid(identity)
        fn = getattr(m, "role_cue", None) if m is not None else None
        if fn is None:
            return False
        try:
            fn(on)
            return True
        except Exception:
            return False

    # Role-assignment feedback colours (LED button): amber = waiting for a role,
    # green = assigned. Best-effort cues so the customer is guided by light + sound.
    _ROLE_COLOR_PENDING  = (180, 120, 0)   # amber / yellow
    _ROLE_COLOR_ASSIGNED = (0, 180, 0)     # green

    def _role_cue_ready(self, module_type, modules, excluded):
        """Light the modules up for selection and play a 'make a choice' beep.
        LED buttons: already-assigned (excluded) -> green, the rest -> amber.
        All outputs best-effort (a missing LED/buzzer never breaks detection)."""
        if module_type == "led_button":
            for m in modules:
                uid  = getattr(m, "_uid_hex", "") or ""
                norm = uid.lower().replace("-", "").replace(" ", "")
                try:
                    if norm in excluded:
                        m.set_color(*self._ROLE_COLOR_ASSIGNED)
                    else:
                        m.set_color(*self._ROLE_COLOR_PENDING)
                except Exception:
                    pass
        if self.buzzer:
            try:
                self.buzzer[0].play(660, 150, 60)   # short "ready — choose now" beep
            except Exception:
                pass

    def _role_cue_confirm(self, module):
        """Confirm a just-picked module: turn it green + a confirmation beep."""
        try:
            module.set_color(*self._ROLE_COLOR_ASSIGNED)
        except Exception:
            pass   # not every module type has an LED (e.g. a knob)
        if self.buzzer:
            try:
                self.buzzer[0].tune(self.buzzer[0].BEEP_OK)
            except Exception:
                pass

    def detect_interaction(self, module_type, timeout=20.0, exclude=None):
        """
        Watch all modules of `module_type` and return the UID (hex string) of the
        first one the customer physically interacts with, or None on timeout.

        module_type : "knob", "led_button", or "buzzer".
        timeout     : seconds to wait for an interaction (default 20 s).
        exclude     : optional list/set of uid_hex strings to ignore (modules
                      that have already been assigned a role).

        Requires the Conductor to be enumerated already (the caller ensures this).
        Returns None if there are no modules of that type.

        What counts as a NEW interaction:
          knob       : a read with delta != 0 (rotation) OR a button press edge
                       (was not pressed, now pressed).
          led_button : a button press edge (was not pressed, now pressed).
        The press_event edge flag is unreliable, so we detect presses via the
        .pressed level edge instead.

        A baseline read of every candidate is taken first to clear any pending
        knob delta and capture the current pressed state, so a button already
        held when detection starts does not count as a new interaction.
        Robust to read() returning None (those samples are skipped).
        Non-destructive to enumeration/state.
        """
        modules = self._modules_for_type(module_type)
        if not modules:
            return None

        # Normalise the exclude set to comparable uid_hex strings.
        excluded = set()
        if exclude:
            for u in exclude:
                if u:
                    excluded.add(str(u).lower().replace("-", "").replace(" ", ""))

        # Candidate (uid_hex, module) pairs, skipping excluded modules.
        candidates = []
        for m in modules:
            uid = getattr(m, "_uid_hex", None)
            if uid is None:
                continue
            if uid.lower().replace("-", "").replace(" ", "") in excluded:
                continue
            candidates.append((uid, m))

        if not candidates:
            return None

        # ── Guide the customer: light up the candidates + a "ready" beep ──────
        self._role_cue_ready(module_type, modules, excluded)

        # ── Baseline: one read each to clear knob delta and capture pressed ──
        last_pressed = {}
        for uid, m in candidates:
            s = m.read()
            last_pressed[uid] = bool(s.pressed) if s is not None else False

        # ── Watch for a new interaction ──────────────────────────────────────
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for uid, m in candidates:
                s = m.read()
                if s is None:
                    continue  # transient I2C error — skip this sample

                # Knob rotation counts as an interaction.
                if getattr(s, "delta", 0):
                    self._role_cue_confirm(m)
                    return uid

                # Button press: rising edge on .pressed (was up, now down).
                pressed = bool(s.pressed)
                if pressed and not last_pressed.get(uid, False):
                    self._role_cue_confirm(m)
                    return uid
                last_pressed[uid] = pressed

            time.sleep(0.04)

        return None

    def append_role(self, role_id, uid_hex, filename=None):
        """
        Add or update a single role->UID entry and persist the whole map
        (Store + /data copy). Compatible with load_roles() ({role: uid}).
        Never raises; returns True if at least one home took the write.
        """
        uid = str(uid_hex).lower().replace("-", "").replace(" ", "")
        data = self._roles_map()
        old = data.get(role_id)
        data[role_id] = uid
        ok = self._write_roles(data)
        guess = dict(unconfirmed_modules())          # DEV-389: the customer has decided now
        if guess.pop(uid, None) is not None or guess.pop(old, None) is not None:
            store().set(UNCONFIRMED_KEY, guess) if guess else store().delete(UNCONFIRMED_KEY)
        return ok

    def _present_types(self):
        """{identity: (type, "i2c"|"usb")} of every module found, types as in the active set."""
        smap, out = self._state_map(), {}
        usb = {id(m): t for t, lst in (("noknokleds", self.leds), ("noknokleds16", self.leds16))
               for m in lst}
        for u, m in self._registry.items():
            if id(m) in usb:
                out[u] = (usb[id(m)], "usb")
            else:
                info = smap.get(u)
                out[u] = (info.get("type") if isinstance(info, dict) else None, "i2c")
        return out

    def replace_missing(self):
        """DEV-389, the replacement rule. Call after enumerate_all(). A module that was missed
        by this boot's search leaves an empty place (in the active set and in its roles); a
        module of the SAME type that is here and has no place yet takes it over. One empty
        place and one candidate: clear. Otherwise the lowest module ID is taken and marked
        unconfirmed, for the app to re-assign. Nothing missing or no candidate: no change.
        Returns [{"old", "new", "type", "confirmed", "roles"}]."""
        act = active_set()
        members = act.get("m") if isinstance(act.get("m"), dict) else {}
        if not act.get("i2c") and not act.get("usb"):
            return []                                # nothing learned yet: nobody is missing
        here, roles, smap = self._present_types(), self._roles_map(), self._state_map()
        holders = set(roles.values())
        empty = {}                                   # old uid -> (type, kind)
        for u, v in members.items():
            if u not in here and u not in self._unknown and act.get(v[1]):
                empty[u] = (v[0], v[1])
        for u in holders:                            # a role left behind ("search again" after a swap)
            info = smap.get(u)
            if u not in here and u not in members and isinstance(info, dict) and info.get("type"):
                t = info["type"]
                empty[u] = (t, "usb" if isinstance(t, str) else "i2c")
        done, groups = [], {}
        for u, k in empty.items():
            groups.setdefault(k, []).append(u)
        for (mtype, kind), olds in groups.items():
            if mtype is None:
                continue
            olds.sort(key=lambda u: (u not in holders, u))       # places with a role first
            # A role but no place: a power cut stopped this rule half way. It goes first.
            half = sorted(u for u, k in here.items() if k == (mtype, kind) and u in holders
                          and u not in members)
            free = sorted(u for u, k in here.items() if k == (mtype, kind) and u not in holders
                          and (u not in members or not any(o in members for o in olds)))
            if half:
                olds.sort(key=lambda u: (u in holders, u))   # its old place has no role any more
            one = len(olds) == 1 and len(free) == 1
            for old, new in zip(olds, half + free):
                sure = new not in unconfirmed_modules() if new in half else one
                done.append({"old": old, "new": new, "type": mtype, "kind": kind, "confirmed": sure,
                             "roles": sorted(r for r, u in roles.items() if u == old)})
        guess = dict(unconfirmed_modules())
        if not done:
            left = {u: v for u, v in guess.items() if u in members or u in holders}
            if left != guess:                        # marked, then cut off, then the old one came back
                store().set(UNCONFIRMED_KEY, left) if left else store().delete(UNCONFIRMED_KEY)
            return []
        members = dict(members)
        for d in done:
            for r in d["roles"]:
                roles[r] = d["new"]
            members.pop(d["old"], None)
            members[d["new"]] = [d["type"], d["kind"]]
            guess.pop(d["old"], None)
            if not d["confirmed"]:
                guess[d["new"]] = [d["old"], d["type"]]
        # Order matters for a power cut: mark, roles, active set. Until the last one is written
        # the old module is still missed, so the next boot finishes the same choice.
        if guess != unconfirmed_modules():
            store().set(UNCONFIRMED_KEY, guess) if guess else store().delete(UNCONFIRMED_KEY)
        if any(d["roles"] for d in done):
            self._write_roles(roles)
        act = dict(act)
        act["m"] = members
        store().set(ACTIVE_KEY, act)
        for d in done:
            self.missing = [u for u in (getattr(self, "missing", None) or []) if u != d["old"]]
            _event("[MODULE] %s replaces %s%s%s" % (
                d["new"], d["old"], " (roles: %s)" % ",".join(d["roles"]) if d["roles"] else "",
                "" if d["confirmed"] else " - best guess, please check in the app"))
        return done

    # ── Factory reset ─────────────────────────────────────────────────────────
    # Added v1.1 (Sam): hold the knob button for 5 s to wipe all credentials /
    # state and reboot into the noknok-setup-xxxx provisioning AP. Call once per
    # product main-loop iteration: ks = knb.read(); c.check_factory_reset(ks)

    # Removed on reset: the credentials (wifi.json), the product script
    # (product.py) and the product-level role map — in /data (DEV-18) and, for
    # brains provisioned before /data existed, in the root. The Store loses its
    # credentials copy, roles and product settings; it deliberately KEEPS the
    # module state (UID -> address/type): a reset reboots the Pico but does NOT
    # power-cycle the modules, so they keep their addresses, and rescue needs
    # the UID -> type map. The restore logic self-heals if hardware changed.
    # DEV-473: the slot records first. While wifi.json is there, a cut leaves the brain with its WiFi.
    _RESET_FILES = (DATA_DIR + "/p0/noknok_slot.json", DATA_DIR + "/p1/noknok_slot.json",   # noknok_install.KEPT
                    DATA_DIR + "/wifi.json", DATA_DIR + "/product.py", ROLES_FILE,
                    "wifi.json", "product.py", "noknok_roles.json")
    # "thirdparty" = noknok_thirdparty.STORE_KEY (board namings, DEV-249); not imported here.
    _RESET_KEYS  = ("wifi", "roles", SETTINGS_KEY, DEVICE_SETTINGS_KEY, "thirdparty",
                    "pslot",      # DEV-120: a reset product slot is never run again
                    ACTIVE_KEY,   # DEV-388: a reset brain learns its modules again
                    "ota_due",            # DEV-405: noknok_main's boot-path flag
                    "floor_try",          # 0.80 / 0.81 only, no longer written
                    UNCONFIRMED_KEY, "fit_tried", "fit_update",   # DEV-389
                    "pair",       # DEV-35: noknok_pair.STORE_KEY, a reset forgets every phone
                    # DEV-409: the rest of the "Saved items" table (architecture lifecycle-target.md)
                    "inst",                       # DEV-396: a product install under way
                    "orders", "auto_update",      # noknok_orders: no order, automatic updates on
                    "switch", "unsigned_ok", "crash", "clock_offset", OWN_SETTINGS_KEY,
                    "hang",                       # DEV-466: noknok_guard.KEY
                    NEWCOMERS_KEY)                # DEV-399: reported newcomers

    def check_factory_reset(self, knob_status, hold_seconds=5.0):
        """
        Non-blocking factory-reset watchdog. Call ONCE per main-loop iteration,
        passing the KnobStatus you already read this loop:

            ks = knb.read()
            c.check_factory_reset(ks)

        Pass the status in (rather than reading the knob here) so there is only
        ONE knob read per loop. A second read would consume the rotation delta
        (it auto-clears on read) and the product would never see the knob turn.

        Hold the knob button continuously for `hold_seconds` (default 5 s) to
        wipe credentials/state and reboot into the noknok-setup-xxxx AP. Releasing
        the button at any point resets the timer.

        Escalating, best-effort feedback (a missing buzzer/LED never breaks it):
          ~3 s held  → short warning beep + LED flash (once)
          5 s held   → confirmation beep + LED flash, then wipe & reboot
        """
        # Use the status the product already read — treat None as not-pressed.
        pressed = bool(knob_status is not None and knob_status.pressed)

        now = time.monotonic()

        # Released (or read failed) → reset the hold timer and bail.
        if not pressed:
            self._reset_hold_start = None
            self._reset_warned     = False
            return

        # First frame of a press → start the timer.
        if getattr(self, "_reset_hold_start", None) is None:
            self._reset_hold_start = now
            self._reset_warned     = False
            return

        held = now - self._reset_hold_start

        # ~3 s warning (fire once per hold).
        if held >= 3.0 and not getattr(self, "_reset_warned", False):
            self._reset_warned = True
            self._reset_feedback(warn=True)

        # Target reached → confirm and reset.
        if held >= hold_seconds:
            # DEV-204: a factory reset only from a knob verified in this boot - a
            # different module at a saved knob address must never wipe the brain.
            if not self.verify_modules(list(self.knob) + list(self.ledbutton)):
                _print("[reset] hold ignored: a knob could not be verified (DEV-204)")
                self._reset_hold_start = None
                self._reset_warned = False
                return
            self._reset_feedback(warn=False)   # confirmation
            self._do_factory_reset()

    def _reset_feedback(self, warn):
        """Best-effort buzzer + LED feedback. Each output wrapped so a missing
        module can never break the reset path."""
        # Buzzer: low tone for warning, higher confirmation tone.
        if self.buzzer:
            try:
                if warn:
                    self.buzzer[0].play(220, 150, 60)   # low warn beep
                else:
                    self.buzzer[0].play(880, 250, 80)   # confirmation beep
            except Exception:
                pass
        # LED button flash.
        if self.ledbutton:
            try:
                if warn:
                    self.ledbutton[0].set_color(60, 30, 0)    # dim amber warn
                else:
                    self.ledbutton[0].set_color(120, 0, 0)    # red confirm
            except Exception:
                pass

    def _do_factory_reset(self):
        """Wipe credentials/state and reboot into the provisioning AP."""
        # Let the confirmation beep/flash finish before the board drops out.
        factory_reset(delay=0.8)


def factory_reset(delay=0.0):
    """Wipe credentials, roles and settings (Store + files) and hard-reset into
    the provisioning AP. Shared by the knob-hold gesture and the app's
    `factory_reset` op (DEV-34) so both wipe exactly the same things."""
    _print("[reset] Factory reset triggered — wiping credentials and state.")
    st = store()
    for key in Conductor._RESET_KEYS:         # Store first: power-safe on FRAM
        st.delete(key)
    try:                                      # DEV-409: strikes, last update check, park reason
        import microcontroller
        b = bytearray(microcontroller.nvm[0:24])
        b[0:5], b[23] = bytes(5), 0
        microcontroller.nvm[0:24] = bytes(b)
    except Exception:
        pass
    # One write window for all of them (DEV-18); absent files are ignored.
    n = remove(*Conductor._RESET_FILES)
    _print(f"[reset] removed {n} file(s)")
    if delay:
        time.sleep(delay)
    try:                                      # DEV-390: "reset accepted" = three quick flashes, then dark
        import noknok_signal
        noknok_signal.flash(conductor())
    except Exception:
        pass
    _print("[reset] rebooting...")
    hard_reset()


before_reset = None         # DEV-418: fn(), called by hard_reset() before the radio goes off

def hard_reset(radio_off=True):
    """microcontroller.reset() with the WiFi radio switched off first (DEV-172).
    radio_off=False is the plain reset, for the bench A/B only (DEV-179: the
    app's `reboot` op with {"radio_off": false}); products never pass it.

    Bench, 29 Oct 2026: a reset while the radio was connected and busy left the
    brain hung on the next boot (USB back, then silent, Ctrl-C ignored; only a
    power cycle helped) in 3 of 26 cases; a reset with the radio already off
    (console reset of a stopped product) in 0 of 25. The RP2350's reset does not
    power-cycle the CYW43, so it is put down in an orderly way first. Every
    reset noknok code makes on purpose goes through here."""
    import microcontroller
    if before_reset is not None:
        try:
            before_reset()
        except Exception:
            pass
    if radio_off:
        try:
            import wifi
            wifi.radio.enabled = False
            time.sleep(0.2)
        except Exception:
            pass
    microcontroller.reset()


# ═════════════════════════════════════════════════════════════════════════════
class NoknokBuzzer:
    """
    Driver for the noknok Buzzer Module (noknokbuzzer, CH32V003, firmware v3+).

    Normally obtained via Conductor.enumerate():
        c = Conductor()
        c.enumerate()
        b = c.buzzer[0]            # by discovery index
        b = c.role["alert_buzzer"] # by role name (after load_roles)
    """

    NOKIA           = 1
    HAPPY_BIRTHDAY  = 2
    BEEP_OK         = 3
    BEEP_ERROR      = 4
    STARTUP         = 5

    ROLE_SELECT = "output"   # role assignment via cue-and-confirm (output-only module)

    _CMD_STOP      = 0x00
    _CMD_PLAY_NOTE = 0x01
    _CMD_PLAY_TUNE = 0x02

    def __init__(self, i2c, address=0x08):
        self.i2c      = i2c
        self.address  = address
        self._uid_hex = None   # set by Conductor.enumerate()

    def _send(self, data):
        """Send bytes to the module. Returns True on success, False on I2C error."""
        _service()                      # DEV-34: pump the app channel (before the lock)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.writeto(self.address, bytes(data))
            return True
        except OSError:
            return False
        finally:
            self.i2c.unlock()

    def _read(self, n=1):
        """Read n bytes from the module. Returns bytearray or None on I2C error."""
        _service()                      # DEV-34: pump the app channel (before the lock)
        buf = bytearray(n)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.readfrom_into(self.address, buf)
            return buf
        except OSError:
            return None
        finally:
            self.i2c.unlock()

    def play(self, freq_hz, duration_ms, volume=100):
        """Play a single note. Fire and forget — returns immediately."""
        if freq_hz <= 0:
            return self.stop()
        dur     = max(1, int(duration_ms / 100))
        vol     = max(0, min(100, volume))
        freq_hi = (freq_hz >> 8) & 0xFF
        freq_lo =  freq_hz       & 0xFF
        self._send([self._CMD_PLAY_NOTE, freq_hi, freq_lo, dur, vol])

    beep = play   # backwards compatibility

    def note(self, freq_hz, duration_ms, volume=100, gap_ms=50):
        """Play a note and wait until it finishes. Use in melodies."""
        self.play(freq_hz, duration_ms, volume)
        with long_step():
            time.sleep((duration_ms + gap_ms) / 1000)

    def tune(self, tune_id):
        """Play a preloaded tune. Fire and forget."""
        self._send([self._CMD_PLAY_TUNE, tune_id])

    def stop(self):
        """Stop playback immediately."""
        self._send([self._CMD_STOP])

    def role_cue(self, on=True):
        """Role-assignment cue (output module): beep to identify THIS physical
        buzzer during cue-and-confirm. on=False stops it."""
        if on:
            self.play(880, 200, 80)
        else:
            self.stop()

    def is_playing(self):
        """Returns True if currently playing. Returns False on I2C error."""
        buf = self._read(1)
        if buf is None:
            return False
        return buf[0] == 0x01

    def wait(self, timeout_sec=30):
        """Block until idle or timeout. Returns True if idle."""
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            if not self.is_playing():
                return True
            time.sleep(0.05)
        return False


# ═════════════════════════════════════════════════════════════════════════════
class NoknokKnob:
    """
    Driver for the noknok Knob Module (noknokknob, CH32V003J4M6, firmware v1+).

    Normally obtained via Conductor.enumerate():
        c = Conductor()
        c.enumerate()
        k = c.knob[0]              # by discovery index
        k = c.role["volume_knob"]  # by role name (after load_roles)

    Reading:
        s = k.read()
        s.position   # signed int, cumulative turns (each detent = ±1)
        s.delta      # signed int, change since last read (auto-clears)
        s.pressed    # True if button currently pressed

    Commands:
        k.reset()            # set position to 0
        k.set_position(42)   # set position to any signed value

    Simple polling example:
        while True:
            s = k.read()
            if s is not None and s.delta != 0:
                print("Position:", s.position)
            if s is not None and s.pressed:
                print("Button held")
            time.sleep(0.05)
    """

    ROLE_SELECT = "input"   # role assignment by interaction (rotate or press)

    _CMD_RESET    = 0x10
    _CMD_SET_POS  = 0x11

    def __init__(self, i2c, address=0x08):
        self.i2c      = i2c
        self.address  = address
        self._uid_hex = None   # set by Conductor.enumerate()

    def _send(self, data):
        """Send bytes to the module. Returns True on success, False on I2C error."""
        _service()                      # DEV-34: pump the app channel (before the lock)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.writeto(self.address, bytes(data))
            return True
        except OSError:
            return False
        finally:
            self.i2c.unlock()

    def _read_raw(self, n=4):
        """Read n bytes from the module. Returns bytearray or None on I2C error."""
        _service()                      # DEV-34: pump the app channel (before the lock)
        buf = bytearray(n)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.readfrom_into(self.address, buf)
            return buf
        except OSError:
            return None
        finally:
            self.i2c.unlock()

    def read(self):
        """
        Read position, delta, and button state from the module.
        Returns a KnobStatus object, or None on I2C error.

        delta auto-clears on the module after each read — you won't miss
        increments as long as you poll before the int8 overflows (±127 steps).
        """
        buf = self._read_raw(4)
        if buf is None:
            return None
        if buf[2] or buf[3]:
            in_use(IN_USE_S)
        return KnobStatus(buf)

    def reset(self):
        """Set position to 0."""
        self._send([self._CMD_RESET])

    def set_position(self, value):
        """Set position to any signed 16-bit value (-32768 to 32767)."""
        value = max(-32768, min(32767, int(value)))
        hi = (value >> 8) & 0xFF
        lo = value & 0xFF
        self._send([self._CMD_SET_POS, hi, lo])

    @property
    def position(self):
        """Current cumulative position as a signed integer. Returns None on error."""
        s = self.read()
        return s.position if s is not None else None

    @property
    def is_pressed(self):
        """True if the button is currently held down. Returns False on error."""
        s = self.read()
        return s.pressed if s is not None else False


# ─────────────────────────────────────────────────────────────────────────────
class KnobStatus:
    """
    Result of NoknokKnob.read().

    Attributes:
        position  (int)  — signed 16-bit cumulative position
        delta     (int)  — signed 8-bit change since last read (cleared on read)
        pressed   (bool) — True if button is currently held down
    """
    __slots__ = ("position", "delta", "pressed")

    def __init__(self, buf):
        raw = (buf[0] << 8) | buf[1]
        self.position = raw if raw < 32768 else raw - 65536
        self.delta    = buf[2] if buf[2] < 128 else buf[2] - 256
        self.pressed  = bool(buf[3])

    def __repr__(self):
        return (f"KnobStatus(position={self.position}, "
                f"delta={self.delta}, pressed={self.pressed})")


# ═════════════════════════════════════════════════════════════════════════════
class NoknokLedButton:
    """
    Driver for the noknok LED Button Module (noknokledbutton, CH32V003F4U6, firmware v1+).

    Normally obtained via Conductor.enumerate():
        c = Conductor()
        c.enumerate()
        k = c.ledbutton[0]          # by discovery index
        k = c.role["ok_button"]     # by role name (after load_roles)

    LED control:
        k.set_color(255, 0, 0)      # red  (R, G, B — 0-255 each)
        k.set_color(0, 255, 0)      # green
        k.set_color(255, 255, 255)  # white
        k.led_off()                  # off

    Button reading:
        status = k.read()
        status.pressed       # True if button is held down right now
        status.press_event   # True if pressed since last read (edge, clears on read)
        status.release_event # True if released since last read (edge, clears on read)
        status.count         # cumulative press count (0-255, wraps)

        k.reset_count()      # reset cumulative counter to 0

    Simple polling example:
        while True:
            s = k.read()
            if s is not None and s.press_event:
                print("Button pressed!")
            time.sleep(0.05)
    """

    ROLE_SELECT = "input"   # role assignment by interaction (press the button)

    _CMD_LED_OFF   = 0x00
    _CMD_LED_SET   = 0x10
    _CMD_CNT_RESET = 0x11

    def __init__(self, i2c, address=0x08):
        self.i2c      = i2c
        self.address  = address
        self._uid_hex = None   # set by Conductor.enumerate()

    def _send(self, data):
        """Send bytes to the module. Returns True on success, False on I2C error."""
        _service()                      # DEV-34: pump the app channel (before the lock)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.writeto(self.address, bytes(data))
            return True
        except OSError:
            return False
        finally:
            self.i2c.unlock()

    def _read_raw(self, n=2):
        """Read n bytes from the module. Returns bytearray or None on I2C error."""
        _service()                      # DEV-34: pump the app channel (before the lock)
        buf = bytearray(n)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.readfrom_into(self.address, buf)
            return buf
        except OSError:
            return None
        finally:
            self.i2c.unlock()

    def set_color(self, r, g, b):
        """Set LED colour. R, G, B each 0-255. (SK6812MINI-E is RGB only.)"""
        self._send([self._CMD_LED_SET,
                    max(0, min(255, r)),
                    max(0, min(255, g)),
                    max(0, min(255, b)),
                    0])   # W byte kept for protocol compatibility — ignored by firmware

    def led_off(self):
        """Turn LED off."""
        self._send([self._CMD_LED_OFF])

    def read(self):
        """
        Read button state and press count from the module.
        Returns a LedButtonStatus object, or None on I2C error.

        Edge flags (press_event, release_event) are cleared on the module
        after each read — you won't miss events as long as you poll faster
        than the user can press and release (~50 ms is plenty).
        """
        buf = self._read_raw(2)
        if buf is None:
            return None
        if buf[0]:
            in_use(IN_USE_S)
        return LedButtonStatus(buf[0], buf[1])

    def reset_count(self):
        """Reset the cumulative press counter to 0."""
        self._send([self._CMD_CNT_RESET])

    @property
    def is_pressed(self):
        """True if the button is currently held down. Returns False on error."""
        buf = self._read_raw(1)
        if buf is None:
            return False
        return bool(buf[0] & 0x01)


# ─────────────────────────────────────────────────────────────────────────────
class LedButtonStatus:
    """
    Result of NoknokLedButton.read().

    Attributes:
        pressed       (bool) — button is currently held down
        press_event   (bool) — button was pressed since last read
        release_event (bool) — button was released since last read
        count         (int)  — cumulative press count (0-255)
    """
    __slots__ = ("pressed", "press_event", "release_event", "count")

    def __init__(self, status_byte, count_byte):
        self.pressed       = bool(status_byte & 0x01)
        self.press_event   = bool(status_byte & 0x02)
        self.release_event = bool(status_byte & 0x04)
        self.count         = count_byte

    def __repr__(self):
        return (f"LedButtonStatus(pressed={self.pressed}, "
                f"press_event={self.press_event}, "
                f"release_event={self.release_event}, "
                f"count={self.count})")

# ═════════════════════════════════════════════════════════════════════════════
# noknok PicoHub (MOD-0011) power manager — type 0x07 (DEV-123, ADR-004)
# ═════════════════════════════════════════════════════════════════════════════

class PicoHubError(OSError):
    """The PicoHub's power manager did not answer, or its reply failed the CRC
    twice. A product that uses c.picohub catches this (the board itself keeps
    running safely without the brain: it decides everything inside the board)."""


class NoknokPicoHub:
    """
    Driver for the noknok PicoHub's power manager (CH32X035, module type 0x07).
    The protocol (command map) is specified in module-I2C-picohub-MOD-0011
    firmware/readme.md, "I2C interface"; design: ADR-004. The board decides
    everything inside itself (charger contract, input voltage, protection); the
    brain reads telemetry and steers, and the board refuses what a safety rule
    forbids.

    Normally obtained via the Conductor (None on a brain without a PicoHub):
        c = Conductor(); c.enumerate()
        hub = c.picohub
        if hub:
            s = hub.status()
            print(s["contract_v"], "V", s["vin"], "V in", s["temp_c"], "C")

    Reading (CRC-checked, one retry, then PicoHubError):
        hub.status()          -> dict, see status()
        hub.source_caps()     -> [(volts, amps), ...] the charger offers
        hub.firmware_version  -> "0.2.0" (read at enumeration)

    Steering (each returns the board's result code, see RESULT_TEXT):
        hub.set_rail("bus_b" | "usb" | "mezz", True | False | "auto")
        hub.cycle_rail("bus_a" | "bus_b" | "usb" | "mezz", ms=250)
        hub.set_min_input_voltage(12 | 15 | 20 | None)  # for a mezzanine that needs it (12: fw 0.4.0+)
        hub.set_fixed_input_voltage(9 | 12 | 15 | 20 | None)  # hold exactly that level (fw 0.4.0+)
        hub.reset_pico(ms=100)                      # reboots THIS brain
        hub.clear_faults()

    It never polls by itself: every call is one I2C exchange on demand.
    """

    MODULE_TYPE = 0x07

    # results of the steering commands
    APPLIED, INTERLOCK, NO_POWER, INVALID, UNKNOWN = 0, 1, 2, 3, 0xFF
    RESULT_TEXT = {0: "applied", 1: "held off by an interlock",
                   2: "held off by a fault or too little power",
                   3: "invalid (length, value or key)", 0xFF: "unknown command"}

    _CMD_STATUS     = 0x10
    _CMD_CAPS       = 0x11
    _CMD_CLEAR      = 0x12
    _CMD_SET_RAIL   = 0x20
    _CMD_CYCLE_RAIL = 0x21
    _CMD_RESET_PICO = 0x22
    _CMD_MIN_VIN    = 0x23
    _CMD_FIXED_VIN  = 0x24          # fw 0.4.0+ (DEV-143 / DEV-233)
    _KEY            = 0x5A          # required by CYCLE_RAIL / RESET_PICO

    RAILS = {"bus_a": 0, "bus_b": 1, "usb": 2, "mezz": 3}   # bus_a: cycle_rail only
    _WANT = {False: 0, "off": 0, True: 1, "on": 1, "auto": 2}

    _PD_STATE = ("none", "negotiating", "contract", "failed")
    _RAIL_BITS = (("bus_a", 0x01), ("bus_b", 0x02), ("usb", 0x04),
                  ("mezz", 0x08), ("buck", 0x10))
    _INPUT_BITS = (("usb_device", 0x01), ("mezz_present", 0x02), ("mezz_fault", 0x04),
                   ("min_set", 0x08), ("min_suspended", 0x10),
                   ("fixed_set", 0x20))
    _FAULT_BITS = (("input_overcurrent", 0x01), ("heat_shed", 0x02), ("heat_critical", 0x04),
                   ("mezz_fault", 0x08), ("rail_5v_low", 0x10), ("pd_failed", 0x20),
                   ("temp_sensor", 0x40))
    _NOTICE_BITS = (("limited_power", 0x01), ("weak_charger", 0x02), ("hot", 0x04),
                    ("usb_held_by_mezz", 0x08), ("usb_held_for_power", 0x10),
                    ("min_not_met", 0x20), ("fixed_not_offered", 0x40))
    _RESET_CAUSE = ("power_on", "watchdog", "other", "software")

    def __init__(self, i2c, address=0x08):
        self.i2c      = i2c
        self.address  = address
        self._uid_hex = None   # set by Conductor.enumerate()
        self.last_result = None

    # ── transport ────────────────────────────────────────────────────────────
    def _write(self, data):
        _service()                      # DEV-34: pump the app channel (before the lock)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.writeto(self.address, bytes(data))
            return True
        except OSError:
            return False
        finally:
            self.i2c.unlock()

    def _read(self, n):
        _service()
        buf = bytearray(n)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.readfrom_into(self.address, buf)
            return buf
        except OSError:
            return None
        finally:
            self.i2c.unlock()

    def _query(self, cmd, n, length_of):
        """Command + read of a CRC-terminated reply. `length_of(buf)` gives the
        number of bytes the CRC covers. One retry, then PicoHubError."""
        why = "no answer"
        for _ in range(2):
            if self._write([cmd]):
                buf = self._read(n)
                if buf is not None:
                    k = length_of(buf)
                    if k is not None and k < n and _crc8(buf[:k]) == buf[k]:
                        return buf
                    why = "bad CRC"
        raise PicoHubError("PicoHub at 0x%02X: %s (command 0x%02X)" % (self.address, why, cmd))

    def _command(self, data):
        """Steering command: write, read the result byte. Returns the code;
        raises PicoHubError if the board does not answer (one retry)."""
        for _ in range(2):
            if self._write(data):
                buf = self._read(1)
                if buf is not None:
                    self.last_result = buf[0]
                    return buf[0]
        raise PicoHubError("PicoHub at 0x%02X: no answer (command 0x%02X)" % (self.address, data[0]))

    @staticmethod
    def _u16(b, i):
        return b[i] | (b[i + 1] << 8)

    @staticmethod
    def _flags(byte, table):
        return {name: bool(byte & bit) for name, bit in table}

    # ── reading ──────────────────────────────────────────────────────────────
    def status(self):
        """One GET_STATUS. Returns a dict:
          pd_state   "none" (Type-C current only) | "negotiating" | "contract" | "failed"
          contract_v, contract_a   the charger contract (capped at 3 A)
          vin, iin, v5v            input V / A, 5 V rail V
          temp_c                   board temperature next to the buck
          rails    {bus_a, bus_b, usb, mezz, buck: on?}
          inputs   {usb_device, mezz_present, mezz_fault, min_set, min_suspended,
                   fixed_set (fw 0.4.0+: a fixed input level is held)}
          faults   [names] latched until clear_faults(): input_overcurrent, heat_shed,
                   heat_critical, mezz_fault, rail_5v_low, pd_failed, temp_sensor
          warnings [names] live notices: limited_power (5 V-only charger, not an
                   error), weak_charger, hot, usb_held_by_mezz, usb_held_for_power,
                   min_not_met, fixed_not_offered (fw 0.4.0+)
          reset_cause  why the power manager last restarted
        Raises PicoHubError (no answer / bad CRC twice)."""
        b = self._query(self._CMD_STATUS, 20, lambda buf: 19)
        u16 = self._u16
        t = u16(b, 12)
        if t & 0x8000:
            t -= 0x10000
        faults = self._flags(b[16], self._FAULT_BITS)
        notices = self._flags(b[17], self._NOTICE_BITS)
        return {
            "format":     b[0],
            "pd_state":   self._PD_STATE[b[1]] if b[1] < 4 else b[1],
            "contract_v": u16(b, 2) / 1000,
            "contract_a": u16(b, 4) / 1000,
            "vin":        u16(b, 6) / 1000,
            "iin":        u16(b, 8) / 1000,
            "v5v":        u16(b, 10) / 1000,
            "temp_c":     t / 10,
            "rails":      self._flags(b[14], self._RAIL_BITS),
            "inputs":     self._flags(b[15], self._INPUT_BITS),
            "faults":     [n for n, on in faults.items() if on],
            "warnings":   [n for n, on in notices.items() if on],
            "reset_cause": self._RESET_CAUSE[b[18]] if b[18] < 4 else b[18],
        }

    def source_caps(self):
        """What the charger offers (fixed PDOs): [(volts, amps), ...]. Empty
        for a charger without USB-PD. Raises PicoHubError."""
        def covered(buf):
            n = buf[0]
            return 1 + 4 * n if n <= 7 else None
        b = self._query(self._CMD_CAPS, 30, covered)
        return [(self._u16(b, 1 + 4 * i) / 1000, self._u16(b, 3 + 4 * i) / 1000)
                for i in range(b[0])]

    # ── steering ─────────────────────────────────────────────────────────────
    def set_rail(self, rail, want):
        """Switch a rail: rail "bus_b", "usb" (host port J2 VBUS) or "mezz"
        (MEZZ_EN); want True/"on", False/"off" or "auto". The wish survives a
        Pico reboot; the board still applies its interlocks (e.g. "usb" on with
        no device plugged in answers INTERLOCK). Bus A cannot be switched off,
        only cycled. Returns the result code."""
        if rail not in ("bus_b", "usb", "mezz") or want not in self._WANT:
            raise ValueError("set_rail(rail in bus_b/usb/mezz, want True/False/'auto')")
        return self._command([self._CMD_SET_RAIL, self.RAILS[rail], self._WANT[want]])

    def cycle_rail(self, rail, ms=250):
        """Power-cycle a rail for `ms` (bus_a 50-2000 ms, others 50-5000 ms),
        then back to its wish. Starts 20 ms after the call. Modules on a cycled
        bus lose power and enumerate again (call c.enumerate() ~3 s later); the
        PicoHub itself keeps its address. Returns the result code."""
        if rail not in self.RAILS:
            raise ValueError("cycle_rail(rail in bus_a/bus_b/usb/mezz, ms)")
        ms = int(ms)
        return self._command([self._CMD_CYCLE_RAIL, self.RAILS[rail],
                              ms & 0xFF, (ms >> 8) & 0xFF, self._KEY])

    def reset_pico(self, ms=100):
        """Hold the Pico in reset for `ms` (10-1000), 50 ms after the call: this
        brain reboots. Modules keep power and their addresses. Returns the
        result code (if the reboot did not happen first)."""
        ms = int(ms)
        return self._command([self._CMD_RESET_PICO, ms & 0xFF, (ms >> 8) & 0xFF, self._KEY])

    def set_min_input_voltage(self, volts=None):
        """Ask for at least 12, 15 or 20 V input (a mezzanine that needs it; 12 needs
        power-manager firmware 0.4.0+), or None/0 for no minimum. The board otherwise
        picks the voltage by demand. Survives a Pico reboot. NO_POWER = the charger does
        not offer exactly that level (the board takes the highest level below it).
        INVALID = a value the board does not know (older firmware: 12). Returns the result code."""
        v = int(volts or 0)
        if v not in (0, 12, 15, 20):
            raise ValueError("set_min_input_voltage(12, 15, 20 or None)")
        return self._command([self._CMD_MIN_VIN, v])

    def set_fixed_input_voltage(self, volts=None):
        """Hold the charger contract at EXACTLY 9, 12, 15 or 20 V (None/0 = off, demand
        control again). Demand and the minimum are ignored while it is set. Power-manager
        firmware 0.4.0+; an older one answers UNKNOWN (0xFF) and nothing changes - this
        call never raises for that. NO_POWER = the charger does not offer that level: the
        board stays on its demand level (never a substitute voltage) and status()["warnings"]
        has "fixed_not_offered". status()["inputs"]["fixed_set"] says a level is held.
        Returns the result code."""
        v = int(volts or 0)
        if v not in (0, 9, 12, 15, 20):
            raise ValueError("set_fixed_input_voltage(9, 12, 15, 20 or None)")
        return self._command([self._CMD_FIXED_VIN, v])

    def clear_faults(self):
        """Clear the latched faults (and a 3-sheds suspension). Returns the result code."""
        return self._command([self._CMD_CLEAR])

    def role_cue(self, on=True):
        """No light or sound of its own: role assignment never picks a PicoHub."""
        return False

    def __repr__(self):
        return "NoknokPicoHub(0x%02X)" % self.address

# ═════════════════════════════════════════════════════════════════════════════
# COLOURS — shared by the display driver (and anything else that needs RGB565)
# ═════════════════════════════════════════════════════════════════════════════
#
# Everywhere a colour is accepted you may pass EITHER form — whichever you find
# easier to read:
#     0xFF8800            a 24-bit 0xRRGGBB int (same as CSS / HTML hex)
#     (255, 136, 0)       an (r, g, b) tuple, 0-255 each
# rgb565() converts to the 16-bit format the panel actually wants.

# Named colours (0xRRGGBB) — import them: from noknok import WHITE, RED, ...
BLACK      = 0x000000
WHITE      = 0xFFFFFF
RED        = 0xFF0000
GREEN      = 0x00FF00
BLUE       = 0x0000FF
YELLOW     = 0xFFFF00
CYAN       = 0x00FFFF
MAGENTA    = 0xFF00FF
ORANGE     = 0xFF8000
PURPLE     = 0x8000FF
PINK       = 0xFF4080
LIME       = 0x80FF00
GREY       = 0x808080
GRAY       = GREY          # both spellings, so neither one is "wrong"
DARK_GREY  = 0x303030
DARK_GRAY  = DARK_GREY
NOKNOK     = 0x0097FF      # noknok brand blue

# Handy lookup so a UI (or the test script) can offer colours by name.
COLORS = {
    "black": BLACK, "white": WHITE, "red": RED, "green": GREEN, "blue": BLUE,
    "yellow": YELLOW, "cyan": CYAN, "magenta": MAGENTA, "orange": ORANGE,
    "purple": PURPLE, "pink": PINK, "lime": LIME, "grey": GREY, "gray": GREY,
    "darkgrey": DARK_GREY, "darkgray": DARK_GREY, "noknok": NOKNOK,
}


# ═════════════════════════════════════════════════════════════════════════════
# DISPLAY ORIENTATION
# ═════════════════════════════════════════════════════════════════════════════
#
# Pass one of these to display.rotation(), by constant or by name:
#
#     from noknok import Conductor, LANDSCAPE
#     d.rotation(LANDSCAPE)        # or d.rotation("landscape")
#
# The module BOOTS IN LANDSCAPE (display firmware v0.6.0+), so most products
# never need to call this at all - set it once at the start only if you want a
# different orientation. All four are bench-verified on rev 1.1 hardware.

PORTRAIT          = 0      # 80x160
LANDSCAPE         = 1      # 160x80  <- the module's boot default
PORTRAIT_FLIPPED  = 2      # 80x160, 180 degrees from PORTRAIT
LANDSCAPE_FLIPPED = 3      # 160x80, 180 degrees from LANDSCAPE

ORIENTATIONS = {
    "portrait":          PORTRAIT,
    "landscape":         LANDSCAPE,
    "portraitflipped":   PORTRAIT_FLIPPED,
    "landscapeflipped":  LANDSCAPE_FLIPPED,
    "portrait180":       PORTRAIT_FLIPPED,
    "landscape180":      LANDSCAPE_FLIPPED,
}


def orientation(value):
    """
    Normalise an orientation to 0-3. Accepts a constant (0-3) or a name such as
    "landscape" / "portrait_flipped" (case, spaces, hyphens and underscores are
    all ignored), so product code can read however suits it.
    """
    if isinstance(value, str):
        key = value.strip().lower().replace(" ", "").replace("_", "").replace("-", "")
        if key not in ORIENTATIONS:
            raise ValueError("unknown orientation: %r (try %s)"
                             % (value, ", ".join(sorted(ORIENTATIONS))))
        return ORIENTATIONS[key]
    v = int(value)
    if not 0 <= v <= 3:
        raise ValueError("orientation must be 0-3, got %r" % (value,))
    return v

def rgb565(color):
    """
    Convert a colour to the panel's 16-bit RGB565 value.

    Accepts:
        0xRRGGBB        24-bit int, e.g. 0xFF8800
        (r, g, b)       tuple/list, 0-255 each
        "red"           a name from COLORS
        already-565     ints are treated as 0xRRGGBB, so if you already have a
                        565 value pass it through rgb565_raw() instead.
    """
    if isinstance(color, str):
        c = COLORS.get(color.strip().lower().replace(" ", "").replace("_", ""))
        if c is None:
            raise ValueError("unknown colour name: %r" % color)
        color = c
    if isinstance(color, (tuple, list)):
        r, g, b = color[0], color[1], color[2]
    else:
        color = int(color)
        r = (color >> 16) & 0xFF
        g = (color >> 8) & 0xFF
        b = color & 0xFF
    r = 0 if r < 0 else (255 if r > 255 else int(r))
    g = 0 if g < 0 else (255 if g > 255 else int(g))
    b = 0 if b < 0 else (255 if b > 255 else int(b))
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def rgb565_raw(value):
    """Pass a colour through that is ALREADY a 16-bit RGB565 value."""
    return int(value) & 0xFFFF


# ═════════════════════════════════════════════════════════════════════════════
# BUILT-IN 8x16 FONT
# ═════════════════════════════════════════════════════════════════════════════
#
# A complete 8x16 pixel font (ASCII 32-126 + Latin-1 160-255, so umlauts and
# accents work) shipped INSIDE this library as base64. That is deliberate: the
# display module only stores a couple of small fonts in its own tiny flash, so
# when you ask for a text size the module can't do natively, the Pico scales
# THIS font and sends the finished pixels. No font file ever has to be copied
# onto the Pico — text at any pixel size just works, out of the box.
#
# Layout: 16 bytes per glyph, one byte per pixel row, MSB = leftmost pixel.

_FONT8X16_B64 = (
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAYGBgYGBgYABgYAAAAAAAAfn5+AAAAAAAAAAAAAAAAADY2"
    "Nv88LP9sbGwAAAAAAAw+aPh4eB4fHxb8MDAAAAAA897e/BgYP39vzwAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAYGBgAAAAAAAAAAAAAAAAGDBg4MDAwMDAwOBgMAAAAIDAYHAwMDAwMDBwYMAAA"
    "AAAYfjw8fhgAAAAAAAAAAAAAAAAAGBgY/xgYGAAAAAAAAAAAAAAAAAAAGBwcGAAAAAAAAAAA"
    "AAA+AAAAAAAAAAAAAAAAAAAAAAA4OAAAAAAAAAYGDgwMGBgwMDBgYAAAAAA8ZmfH3/vj5mY8"
    "AAAAAAAAGHhYGBgYGBgYfwAAAAAAADxmBgYGDBw4cH8AAAAAAAB8BgYOPAYGBgZ8AAAAAAAA"
    "Dh4eNmZmxv8GBgAAAAAAAH5gYGB8BgYGDnwAAAAAAAAeMGBgfuZjY2Y8AAAAAAAA/wcGDgwM"
    "GBgwMAAAAAAAAD5mZnY8fmfnZjwAAAAAAAA8ZsbHZ38GBgx4AAAAAAAAAAAAGBgAAAAYGAAA"
    "AAAAAAAAABgYAAAAGBwcGAAAAAAAAAYMOHBwOAwGAAAAAAAAAAAAAH8AfwAAAAAAAAAAAAAA"
    "YDgcDg4cOGAAAAAAAAA4DAYGBjwwADg4AAAAAAAAPndjw9///+///sDmAAAAABw8PD5mZmb/"
    "w8MAAAAAAAB8ZmZmfGZnZ2Z8AAAAAAAAPnJg4MDA4GByPgAAAAAAAPzGx8PDw8PHzvwAAAAA"
    "AAB+YGBgfmBgYGB+AAAAAAAAfmBgYGB+YGBgYAAAAAAAAD5zYMDAz8Pjcz8AAAAAAADDw8PD"
    "/8PDw8PDAAAAAAAAfhgYGBgYGBgYfgAAAAAAAH4ODg4ODg4OTHgAAAAAAABnbmx4cHB4bGZn"
    "AAAAAAAAYGBgYGBgYGBgfwAAAAAAAOfn5///29vDw8MAAAAAAADn9/f3///v7+/nAAAAAAAA"
    "PGbjw8PDw8NmPAAAAAAAAHxmZ2dmfGBgYGAAAAAAAAA8ZuPDw8PD52Y8GB0AAAAAfGZmZnxs"
    "bGZmZwAAAAAAAD5g4GB4HgYHBvwAAAAAAAD/GBgYGBgYGBgYAAAAAAAAw8PDw8PDw+dmPAAA"
    "AAAAAMPD42ZmZjw8PBgAAAAAAADDw8Pb29///+dnAAAAAAAA42Z+PBw8PH5mxwAAAAAAAMPn"
    "Zj48GBgYGBgAAAAAAAB/Bg4MGBgwMGB/AAAAAAA8MDAwMDAwMDAwMDAwAAAAAGBgMDAYGAwM"
    "DAYGAwAAADwMDAwMDAwMDAwMDAwAAAAAGDw8ZmYAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AABwGAAAAAAAAAAAAAAAAAAAAAAAPGYGfmZmfgAAAAAAAGBgYH52Y2NnZnwAAAAAAAAAAAA+"
    "cGBgYHA+AAAAAAAABgYGPmbmxuZufgAAAAAAAAAAADxmZ//gYD4AAAAAAAAfGBgY/hgYGBgY"
    "AAAAAAAAAAAAP2ZmZnxgfuPnAAAAAGBgYH52ZmZmZmYAAAAAAAAYGAB4GBgYGBh/AAAAAAAA"
    "DAwAfAwMDAwMDAxMAAAAAGBgYGdseHh8bmcAAAAAAAB4GBgYGBgYGBh/AAAAAAAAAAAA///b"
    "29vb2wAAAAAAAAAAAH52ZmZmZmYAAAAAAAAAAAA8ZsPDw2Y8AAAAAAAAAAAAfnZjY2dmfGBg"
    "AAAAAAAAAD5m5sbmbn4GBgAAAAAAAAB+d2NgYGBgAAAAAAAAAAAAPmBwPAYGfAAAAAAAAAAw"
    "MP8wMDAwOB8AAAAAAAAAAABmZmZmZm5+AAAAAAAAAAAAw2ZmZjw8GAAAAAAAAAAAAMPD29v/"
    "fmYAAAAAAAAAAADndjwYPGbnAAAAAAAAAAAAw2ZmbDw8GBgwAAAAAAAAAH4GDBgwMH8AAAAA"
    "AA4YGBgYGGA4GBgYGBgAABgYGBgYGBgYGBgYGBgYAAAAcBgYGBgcBhwYGBgYGAAAAAAAAAAA"
    "c9vOAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABgYABgYGBgYGAAAAAwMPnxsbGh4eD4Y"
    "GBgAAAAAHjIwcHD+cHBw/gAAAAAAAADnfmZmZmZ+5wAAAAAAAADjZnY8PBh+GH4YAAAAABgY"
    "GBgYGAAAABgYGBgYAAAAAD5wcDh8Zmc+HAYGfAAAAAB+fgAAAAAAAAAAAAAAAAAAPGbD//Pz"
    "/8NmPAAAAAAAADwMPGw8AH4AAAAAAAAAAAAAAAAzNmxsNjMAAAAAAAAAAAAAAAAA/gYGAAAA"
    "AAAAAAAAAAAAAD4AAAAAAAAAAAA8Zv//ZjwAAAAAAAAAAAAAPAAAAAAAAAAAAAAAAAAAADxm"
    "ZmY8AAAAAAAAAAAAAAAAGBgY/xgYGAD/AAAAAAAAPCwMHDh+AAAAAAAAAAAAADwMPA4MPAAA"
    "AAAAAAAAAAAOHAAAAAAAAAAAAAAAAAAAAAAAZmZmZmZuf2BgAAAAAD9///9/PwcHBwZmPAAA"
    "AAAAAAAAABwYAAAAAAAAAAAAAAAAAAAAAAAAABgYAAAAADh4GBgYfgAAAAAAAAAAAAA8ZmZm"
    "PAB+AAAAAAAAAAAAAAAA7Gw2Nm7sAAAAAAAAAGPmZmwYGDdvb8MAAAAAAABj5mZsGBg/Y2bP"
    "AAAAAAAA4zb2PPgYN29vwwAAAAAAAAAAABwcAAw8YGBgMABwGAAcPDw+ZmZm/8PDAAAADhgA"
    "HDw8PmZmZv/DwwAAABh8ABw8PD5mZmb/w8MAAAB+bgAcPDw+ZmZm/8PDAAAAbm4AHDw8PmZm"
    "Zv/DwwAAADw8HBw8PD5mZmb/w8MAAAAAAAAfHDw8b2xs/MzPAAAAAAAAPnNg4MDA4GBzPhgY"
    "AHAYAH5gYGB+YGBgYH4AAAAOGAB+YGBgfmBgYGB+AAAAGHwAfmBgYH5gYGBgfgAAAG5uAH5g"
    "YGB+YGBgYH4AAABwGAB+GBgYGBgYGBh+AAAADhgAfhgYGBgYGBgYfgAAABh8AH4YGBgYGBgY"
    "GH4AAABubgB+GBgYGBgYGBh+AAAAAAAAfGZnY/NjY2ZufAAAAH5uAOf39/f//+/v7+cAAABw"
    "GAA8ZuPDw8PDw2Y8AAAADhgAPGbjw8PDw8NmPAAAABh8ADxm48PDw8PDZjwAAAB+bgA8ZuPD"
    "w8PDw2Y8AAAAbm4APGbjw8PDw8NmPAAAAAAAAAAAAGZ+PBw+ZwAAAAAABgQ8bu/L29vb93Y8"
    "MGAAcBgAw8PDw8PDw+dmPAAAAA4YAMPDw8PDw8PnZjwAAAAYfADDw8PDw8PD52Y8AAAAbm4A"
    "w8PDw8PDw+dmPAAAAA4YAMPnZj48GBgYGBgAAAAAAABgfGZnY2dmfGBgAAAAAAAAPGZmbHh8"
    "bmdnfgAAAAAAAHAYADxmBn5mZn4AAAAAAAAOHAA8ZgZ+ZmZ+AAAAAAAAGHwAPGYGfmZmfgAA"
    "AAAAAH5uADxmBn5mZn4AAAAAAAB+fgA8ZgZ+ZmZ+AAAAAAA8PDwAPGYGfmZmfgAAAAAAAAAA"
    "AH7bG//Y2P8AAAAAAAAAAAA+cGBgYHA+GBgAAAAAcBgAPGZn/+BgPgAAAAAAAA4cADxmZ//g"
    "YD4AAAAAAAAYfAA8Zmf/4GA+AAAAAAAAfn4APGZn/+BgPgAAAAAAAHAYAHgYGBgYGH8AAAAA"
    "AAAOHAB4GBgYGBh/AAAAAAAAGHwAeBgYGBgYfwAAAAAAAH5+AHgYGBgYGH8AAAAAAAA+fAw+"
    "ZubH5mY8AAAAAAAAfm4AfnZmZmZmZgAAAAAAAHAYADxmw8PDZjwAAAAAAAAOHAA8ZsPDw2Y8"
    "AAAAAAAAGHwAPGbDw8NmPAAAAAAAAH5uADxmw8PDZjwAAAAAAAB+fgA8ZsPDw2Y8AAAAAAAA"
    "AAAAGBgA/wAYGAAAAAAAAAAGDDxu29vbdjwwIAAAAABwGABmZmZmZm5+AAAAAAAADhwAZmZm"
    "ZmZufgAAAAAAABh8AGZmZmZmbn4AAAAAAAB+fgBmZmZmZm5+AAAAAAAADhwAw2ZmbDw8GBgw"
    "AAAAAGBgYH52Y2NnZnxgYAAAAAB+fgDDZmZsPDwYGDA="
)

_FONT8X16 = None          # decoded lazily on first use, then cached


def _b64decode(s):
    """Decode base64 -> bytes. Uses binascii when available (every normal
    CircuitPython build has it) and falls back to a tiny pure-Python decoder."""
    try:
        import binascii
        return binascii.a2b_base64(s)
    except Exception:
        pass
    alphabet = ("ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                "abcdefghijklmnopqrstuvwxyz0123456789+/")
    lut = {}
    for i, ch in enumerate(alphabet):
        lut[ch] = i
    out, acc, bits = bytearray(), 0, 0
    for ch in s:
        if ch == "=":
            break
        v = lut.get(ch)
        if v is None:
            continue
        acc = (acc << 6) | v
        bits += 6
        if bits >= 8:
            bits -= 8
            out.append((acc >> bits) & 0xFF)
    return bytes(out)


def _font8x16():
    """Return the built-in 8x16 font as bytes (decoded once, then cached)."""
    global _FONT8X16
    if _FONT8X16 is None:
        _FONT8X16 = _b64decode(_FONT8X16_B64)
    return _FONT8X16


def _glyph_index(ch):
    """Map a character to its slot in the built-in font.
    ASCII 32-126 -> 0..94, Latin-1 160-255 -> 95..190, anything else -> '?'."""
    c = ord(ch)
    if 32 <= c <= 126:
        return c - 32
    if 160 <= c <= 255:
        return 95 + (c - 160)
    return ord("?") - 32


class BdfFont:
    """
    Minimal BDF (bitmap font) reader, so a maker can use their OWN font:

        from noknok import BdfFont
        f = BdfFont("/fonts/myfont.bdf")
        d.text("Hello", size=28, font=f)

    Only what we need is parsed: per-glyph bitmaps keyed by character code.
    Glyphs are normalised into a fixed cell (the font's bounding box), then the
    display driver scales that cell to whatever pixel height you asked for.
    A .bdf PATH may also be passed straight to text(font="/fonts/myfont.bdf").
    """

    def __init__(self, path):
        self.path   = path
        self.width  = 8
        self.height = 16
        self.glyphs = {}      # char code -> list of ints, one per row (MSB left)
        self._parse(path)

    def _parse(self, path):
        code, bbw, bbh, bbx, bby = None, 0, 0, 0, 0
        rows, in_bitmap = [], False
        with open(path, "r") as f:
            for line in f:
                line = line.strip()
                if in_bitmap:
                    if line.startswith("ENDCHAR"):
                        in_bitmap = False
                        if code is not None:
                            self.glyphs[code] = self._place(rows, bbw, bbh, bbx, bby)
                        rows, code = [], None
                    else:
                        try:
                            rows.append(int(line, 16))
                        except ValueError:
                            pass
                    continue
                if line.startswith("FONTBOUNDINGBOX"):
                    p = line.split()
                    self.width, self.height = int(p[1]), int(p[2])
                    self._base_x, self._base_y = int(p[3]), int(p[4])
                elif line.startswith("ENCODING"):
                    code = int(line.split()[1])
                elif line.startswith("BBX"):
                    p = line.split()
                    bbw, bbh, bbx, bby = int(p[1]), int(p[2]), int(p[3]), int(p[4])
                elif line.startswith("BITMAP"):
                    in_bitmap, rows = True, []
        if not self.glyphs:
            raise ValueError("no glyphs found in %s — is it a real .bdf?" % path)

    def _place(self, rows, bbw, bbh, bbx, bby):
        """Drop a glyph's own bounding box into the font's full cell, so every
        glyph ends up the same width/height and scaling stays simple."""
        cell = [0] * self.height
        src_bytes = (bbw + 7) // 8
        # BDF rows are top-to-bottom; the glyph sits bby pixels above the baseline.
        top = self.height + getattr(self, "_base_y", 0) - bby - bbh
        for i, raw in enumerate(rows[:bbh]):
            y = top + i
            if y < 0 or y >= self.height:
                continue
            # left-align the glyph row inside the cell, honouring its x offset
            shift = (src_bytes * 8) - bbw
            val   = (raw >> shift) if shift > 0 else raw
            xoff  = bbx - getattr(self, "_base_x", 0)
            row   = 0
            for bit in range(bbw):
                if val & (1 << (bbw - 1 - bit)):
                    px = xoff + bit
                    if 0 <= px < self.width:
                        row |= 1 << (self.width - 1 - px)
            cell[y] = row
        return cell

    def rows_for(self, ch):
        """Rows (ints, MSB = leftmost) for a character, or the blank cell."""
        g = self.glyphs.get(ord(ch))
        if g is None:
            g = self.glyphs.get(ord("?"))
        return g or [0] * self.height


# ═════════════════════════════════════════════════════════════════════════════
# BITMAPS AND ICONS (DEV-41)
# ═════════════════════════════════════════════════════════════════════════════
#
# Everything the display shows beyond its own tiny font is rendered on the Pico
# as a 1-bit-per-pixel picture and streamed to the module, which paints "on"
# pixels in one colour and "off" pixels in another. That is what makes the
# display unlimited: icons, logos, glyphs from any font — the module never has
# to store any of it. Bitmap is that picture. Makers make one three ways:
#
#     Bitmap.from_rows(["..##..",         # draw it as ASCII art in your code
#                       ".####.",
#                       "..##.."])
#     Bitmap.from_bmp("/pics/logo.bmp")   # a 1-bit .bmp saved by any paint app
#     Bitmap(16, 16, packed_bytes)        # raw rows, MSB = leftmost pixel
#
# and hand it to d.icon(), d.image() or d.set().

class Bitmap:
    """
    A 1-bit-per-pixel image: `width` x `height` pixels, rows packed MSB-first
    and padded to whole bytes (exactly the layout the display module streams).

        bm = Bitmap.from_rows(["#..#", ".##.", ".##.", "#..#"])
        bm.get(1, 1)          -> True
        bm.scaled(8, 8)       -> a new 8x8 Bitmap (nearest-neighbour)
        bm.flipped()          -> upside down;  bm.rotated() -> 90° clockwise
    """
    __slots__ = ("width", "height", "row_bytes", "data")

    def __init__(self, width, height, data=None):
        self.width     = int(width)
        self.height    = int(height)
        self.row_bytes = (self.width + 7) // 8
        n = self.row_bytes * self.height
        if data is None:
            self.data = bytearray(n)
        else:
            self.data = bytearray(data)
            if len(self.data) < n:
                raise ValueError("Bitmap needs %d bytes for %dx%d, got %d"
                                 % (n, self.width, self.height, len(self.data)))

    @classmethod
    def from_rows(cls, rows, on="#"):
        """Build from a list of strings, one per row; every `on` character is a
        lit pixel, anything else is dark. Short rows are padded with dark."""
        h = len(rows)
        w = 0
        for r in rows:
            if len(r) > w:
                w = len(r)
        bm = cls(w, h)
        for y in range(h):
            row = rows[y]
            base = y * bm.row_bytes
            for x in range(len(row)):
                if row[x] == on:
                    bm.data[base + (x >> 3)] |= 0x80 >> (x & 7)
        return bm

    # Largest .bmp we will decode: 64 KB of pixels (e.g. 640x800 at 1 bpp). A
    # bigger file would exhaust the Pico's RAM mid-product; the panel is 80x160
    # anyway, so resize the picture on the PC instead.
    MAX_BMP_BYTES = 65536

    @classmethod
    def from_bmp(cls, source, invert=False):
        """
        Load a 1-bit (monochrome) Windows .bmp. Save one from any paint
        program with "Monochrome bitmap" / "1-bit" as the colour mode.
        `source` is a path, or an already-open binary file / io.BytesIO (so a
        picture can also be embedded in your script as bytes).

        The BRIGHTER of the file's two colours becomes the lit pixels — so draw
        the picture in white on black (or black on white, it's detected) and
        it shows up in whatever `color` you draw it with. `invert=True` swaps.
        Only uncompressed 1-bit files up to MAX_BMP_BYTES of pixels are
        accepted; anything else raises ValueError telling you why.
        """
        if hasattr(source, "read"):
            return cls._from_bmp_file(source, "<bmp>", invert)
        with open(source, "rb") as f:
            return cls._from_bmp_file(f, source, invert)

    @classmethod
    def _from_bmp_file(cls, f, name, invert):
        hdr = f.read(54)
        if len(hdr) < 54 or hdr[0:2] != b"BM":
            raise ValueError("%s is not a .bmp file" % name)
        data_off = struct.unpack("<I", hdr[10:14])[0]
        dib      = struct.unpack("<I", hdr[14:18])[0]
        w, h     = struct.unpack("<ii", hdr[18:26])
        bpp      = struct.unpack("<H", hdr[28:30])[0]
        comp     = struct.unpack("<I", hdr[30:34])[0]
        if bpp != 1:
            raise ValueError("%s is %d-bit; save it as a 1-bit (monochrome) "
                             "bitmap" % (name, bpp))
        if comp != 0:
            raise ValueError("%s is compressed; save it uncompressed" % name)
        top_down = h < 0
        h = -h if top_down else h
        if w <= 0 or h <= 0:
            raise ValueError("%s has an unusable size %dx%d" % (name, w, h))
        if ((w + 7) // 8) * h > cls.MAX_BMP_BYTES:
            raise ValueError("%s is %dx%d — too big for the Pico's RAM; resize it "
                             "(the panel is only 80x160)" % (name, w, h))
        # Palette: two BGRA entries right after the DIB header. Whichever is
        # brighter is "lit", so both white-on-black and black-on-white work.
        f.seek(14 + dib)
        pal = f.read(8)
        if len(pal) == 8:
            lum0 = pal[0] + pal[1] + pal[2]
            lum1 = pal[4] + pal[5] + pal[6]
            if lum0 > lum1:
                invert = not invert
        bm     = cls(w, h)
        stride = ((w + 31) // 32) * 4          # BMP rows pad to 4 bytes
        rb     = bm.row_bytes
        for y in range(h):
            src_row = y if top_down else (h - 1 - y)   # BMP is bottom-up
            f.seek(data_off + src_row * stride)
            row = f.read(rb)
            if len(row) < rb:
                raise ValueError("%s ends early — corrupt file?" % name)
            base = y * rb
            if invert:
                for i in range(rb):
                    bm.data[base + i] = row[i] ^ 0xFF
            else:
                bm.data[base:base + rb] = row
        return bm

    def get(self, x, y):
        """True if pixel (x, y) is lit. Off-image = False."""
        if x < 0 or y < 0 or x >= self.width or y >= self.height:
            return False
        return bool(self.data[y * self.row_bytes + (x >> 3)] & (0x80 >> (x & 7)))

    def set(self, x, y, on=True):
        """Light (or clear) pixel (x, y). Off-image is ignored."""
        if x < 0 or y < 0 or x >= self.width or y >= self.height:
            return
        i = y * self.row_bytes + (x >> 3)
        if on:
            self.data[i] |= 0x80 >> (x & 7)
        else:
            self.data[i] &= ~(0x80 >> (x & 7)) & 0xFF

    def scaled(self, width, height):
        """A new Bitmap resized to width x height (nearest-neighbour, so pixel
        art stays crisp). Same size -> returns self."""
        width, height = int(width), int(height)
        if width == self.width and height == self.height:
            return self
        out = Bitmap(width, height)
        sw, sh = self.width, self.height
        for y in range(height):
            sy    = (y * sh) // height
            sbase = sy * self.row_bytes
            obase = y * out.row_bytes
            for x in range(width):
                sx = (x * sw) // width
                if self.data[sbase + (sx >> 3)] & (0x80 >> (sx & 7)):
                    out.data[obase + (x >> 3)] |= 0x80 >> (x & 7)
        return out

    def cropped(self, width, height):
        """The top-left width x height corner as a new Bitmap."""
        width  = min(int(width), self.width)
        height = min(int(height), self.height)
        if width == self.width and height == self.height:
            return self
        out = Bitmap(width, height)
        rb  = out.row_bytes
        for y in range(height):
            s = y * self.row_bytes
            out.data[y * rb:(y + 1) * rb] = self.data[s:s + rb]
        # bits past `width` in the last byte are ignored by every consumer
        return out

    def flipped(self):
        """A new Bitmap mirrored top-to-bottom."""
        out = Bitmap(self.width, self.height)
        rb  = self.row_bytes
        for y in range(self.height):
            s = (self.height - 1 - y) * rb
            out.data[y * rb:(y + 1) * rb] = self.data[s:s + rb]
        return out

    def rotated(self):
        """A new Bitmap turned 90° clockwise (width and height swap)."""
        out = Bitmap(self.height, self.width)
        for y in range(self.height):
            for x in range(self.width):
                if self.get(x, y):
                    out.set(self.height - 1 - y, x)
        return out

    def rows(self, on="#", off="."):
        """The image as a list of strings — handy for printing to the REPL."""
        return ["".join(on if self.get(x, y) else off for x in range(self.width))
                for y in range(self.height)]

    def __repr__(self):
        return "Bitmap(%dx%d)" % (self.width, self.height)


# Built-in icons, 16x16, drawn as ASCII art so anyone can read, copy and tweak
# them. Decoded into a Bitmap on first use and cached. Add your own the same
# way: ICONS["myicon"] = ["....", ...] and then d.icon("myicon").
# arrow_down/left/right are derived from arrow_up (see icon_bitmap()).
ICONS = {
    "wifi": [
        "................",
        "....########....",
        "..##........##..",
        ".#............#.",
        "#....######....#",
        "....#......#....",
        "...#........#...",
        "......####......",
        ".....#....#.....",
        "................",
        ".......##.......",
        "......####......",
        "......####......",
        ".......##.......",
        "................",
        "................",
    ],
    "battery": [
        "................",
        "................",
        "................",
        ".############...",
        ".#..........#...",
        ".#.########.##..",
        ".#.########..#..",
        ".#.########..#..",
        ".#.########..#..",
        ".#.########.##..",
        ".#..........#...",
        ".############...",
        "................",
        "................",
        "................",
        "................",
    ],
    "battery_low": [
        "................",
        "................",
        "................",
        ".############...",
        ".#..........#...",
        ".#.##.......##..",
        ".#.##........#..",
        ".#.##........#..",
        ".#.##........#..",
        ".#.##.......##..",
        ".#..........#...",
        ".############...",
        "................",
        "................",
        "................",
        "................",
    ],
    "check": [
        "................",
        "................",
        "................",
        "..............#.",
        ".............##.",
        "............##..",
        "...........##...",
        "..........##....",
        "..#......##.....",
        "..##....##......",
        "...##..##.......",
        "....####........",
        ".....##.........",
        "................",
        "................",
        "................",
    ],
    "cross": [
        "................",
        "................",
        "..##........##..",
        "..###......###..",
        "...###....###...",
        "....###..###....",
        ".....######.....",
        "......####......",
        "......####......",
        ".....######.....",
        "....###..###....",
        "...###....###...",
        "..###......###..",
        "..##........##..",
        "................",
        "................",
    ],
    "warning": [
        ".......##.......",
        ".......##.......",
        "......#..#......",
        "......#..#......",
        ".....#....#.....",
        ".....#.##.#.....",
        "....#..##..#....",
        "....#..##..#....",
        "...#...##...#...",
        "...#...##...#...",
        "..#..........#..",
        "..#....##....#..",
        ".#.....##.....#.",
        ".#............#.",
        "################",
        "................",
    ],
    "play": [
        "................",
        "................",
        "....#...........",
        "....##..........",
        "....###.........",
        "....####........",
        "....#####.......",
        "....######......",
        "....######......",
        "....#####.......",
        "....####........",
        "....###.........",
        "....##..........",
        "....#...........",
        "................",
        "................",
    ],
    "pause": [
        "................",
        "................",
        "....##....##....",
        "....##....##....",
        "....##....##....",
        "....##....##....",
        "....##....##....",
        "....##....##....",
        "....##....##....",
        "....##....##....",
        "....##....##....",
        "....##....##....",
        "....##....##....",
        "....##....##....",
        "................",
        "................",
    ],
    "gear": [
        "......####......",
        "......####......",
        "..##..####..##..",
        "..############..",
        "...##########...",
        "..####....####..",
        ".####......####.",
        "######......####",
        "######......####",
        ".####......####.",
        "..####....####..",
        "...##########...",
        "..############..",
        "..##..####..##..",
        "......####......",
        "......####......",
    ],
    "arrow_up": [
        "................",
        ".......##.......",
        "......####......",
        ".....######.....",
        "....########....",
        "...##########...",
        "..####.##.####..",
        ".###...##...###.",
        ".......##.......",
        ".......##.......",
        ".......##.......",
        ".......##.......",
        ".......##.......",
        ".......##.......",
        "................",
        "................",
    ],
    "heart": [
        "................",
        "................",
        "..###.....###...",
        ".#####...#####..",
        "###############.",
        "###############.",
        "###############.",
        "###############.",
        ".#############..",
        "..###########...",
        "...#########....",
        "....#######.....",
        ".....#####......",
        "......###.......",
        ".......#........",
        "................",
    ],
    "bell": [
        ".......##.......",
        ".......##.......",
        ".....######.....",
        "....#......#....",
        "...#........#...",
        "...#........#...",
        "...#........#...",
        "...#........#...",
        "...#........#...",
        "..#..........#..",
        "..#..........#..",
        ".#............#.",
        "################",
        "................",
        "......####......",
        ".......##.......",
    ],
}

_ICON_CACHE = {}


def icon_names():
    """Names you can pass to d.icon(), sorted."""
    names = list(ICONS.keys()) + ["arrow_down", "arrow_left", "arrow_right"]
    names.sort()
    return names


def icon_bitmap(name):
    """The Bitmap for a built-in icon name (cached). Raises ValueError with the
    list of valid names if it doesn't exist."""
    bm = _ICON_CACHE.get(name)
    if bm is not None:
        return bm
    if name in ICONS:
        bm = Bitmap.from_rows(ICONS[name])
    elif name == "arrow_down":
        bm = icon_bitmap("arrow_up").flipped()
    elif name == "arrow_right":
        bm = icon_bitmap("arrow_up").rotated()
    elif name == "arrow_left":
        bm = icon_bitmap("arrow_up").rotated().rotated().rotated()
    else:
        raise ValueError("unknown icon %r — pick one of: %s"
                         % (name, ", ".join(icon_names())))
    _ICON_CACHE[name] = bm
    return bm


# ═════════════════════════════════════════════════════════════════════════════
class NoknokDisplay:
    """
    Driver for the noknok Display Module (noknokdisplay, MODULE_TYPE 0x05).

    The module is a little GPU: the Pico sends drawing COMMANDS over I2C and the
    module's CH32V003 paints the panel. There is no frame buffer anywhere — the
    module draws straight into the panel — so anything you draw stays until you
    draw over it.

    Normally obtained via Conductor.enumerate():
        c = Conductor()
        c.enumerate()
        d = c.display[0]              # by discovery index
        d = c.role["screen"]          # by role name (after load_roles)

    The simplest thing that works — it behaves like Python's print():
        d.print("Hello World")                # next line each call, wraps,
        d.print("Temp:", 22.5, "C")           # scrolls when the screen is full

    Everyday use:
        d.clear(BLACK)                        # wipe the screen
        d.text("Hello", size=16)              # text, any pixel size you like
        d.text("22.5", size=16, x=8, y=40, color=YELLOW)   # 4 chars x 16 px = 64 px of 80
        d.icon("wifi", x=60, y=2)             # built-in icon (see icon_names())
        d.image("/pics/logo.bmp", x=8, y=40)  # a 1-bit .bmp from your paint app
        d.fill_rect(0, 0, 80, 10, RED)        # a bar
        d.backlight(0.8)                      # 80 % brightness
        d.off() / d.on() / d.sleep()
        print(d.info())                       # 80x160, RGB565, ...

    Named regions — define a box once, update it by name (only that box is
    redrawn, so a live value never flickers):
        d.region("temp", 0, 40, 80, 16, size=16, color=YELLOW, align="right")
        d.region("net", 60, 0, 20, 16)
        d.set("temp", text="22.5")            # later, as often as you like
        d.set("net", icon="wifi")

    About `size`
    ------------
    `size` is the PIXEL HEIGHT of the text and it is ALWAYS exact — ask for 27
    and you get 27 pixels tall. Behind the scenes the library picks the fastest
    of three routes automatically; you never have to think about it:
      1. multiples of 8 up to 64 -> the module scales its own 8x8 font: one
         small command, ~2 ms. Blocky at big sizes, but fast.
      2. any other size -> the Pico scales its BUILT-IN 8x16 font and sends the
         finished pixels as a 1-bit-per-pixel blit. No font file needed.
      3. font="/fonts/mine.bdf" -> the Pico uses YOUR font, same blit path.
    Prefer looks over speed? `d.native_text = False` sends every size through
    route 2 (the 8x16 font is smoother than the module's doubled 8x8).

    About backgrounds
    -----------------
    By default text is drawn on an OPAQUE box in the last colour you cleared to.
    That is what lets a clock tick over cleanly on a panel with no frame buffer:
    the old digits are covered as the new ones are drawn, so there is no flicker.
    Pass bg=None for transparent text, or bg=<colour> to pick the box colour.

    Colours
    -------
    Anywhere a colour is wanted, pass 0xRRGGBB, an (r, g, b) tuple or a name:
        d.text("Hi", color=0xFF8800)
        d.text("Hi", color=(255, 136, 0))
        d.text("Hi", color="orange")
    """

    ROLE_SELECT = "output"   # you can't press a screen — the app cues it instead

    # ── Command bytes (see the firmware header in module-I2C-1.42-display) ────
    _CMD_CLEAR         = 0x01   # [0x01, colHi, colLo]
    _CMD_FILL_RECT     = 0x02   # [0x02, x, y, w, h, colHi, colLo]
    _CMD_DRAW_TEXT     = 0x03   # [0x03, x, y, style, fgHi, fgLo, bgHi, bgLo, chars...]
    _CMD_DRAW_ICON     = 0x04   # reserved — icons are host-blitted (DEV-41)
    _CMD_BLIT_BEGIN    = 0x05   # [0x05, x, y, w, h, fgHi, fgLo, bgHi, bgLo, flags]
    _CMD_BLIT_DATA     = 0x06   # [0x06, <=64 bytes of 1bpp rows]
    _CMD_SET_BACKLIGHT = 0x10   # [0x10, level 0-255]
    _CMD_SET_ROTATION  = 0x11   # [0x11, rot 0-3]  (fw v0.3.0+)
    _CMD_DISPLAY       = 0x12   # [0x12, 0=off 1=on 2=sleep]
    _CMD_SET_ORIENT    = 0x14   # [0x14, madctl, xoff, yoff, w, h]  bench calibration
    _CMD_GET_INFO      = 0x15   # [0x15] then read 5 bytes

    # The module's I2C receive buffer is 72 bytes, so one command must fit in it.
    _MAX_BLIT_CHUNK = 64
    _MAX_TEXT_CHARS = 60

    # Module-side fonts: index -> (cell width, cell height). Firmware v0.2.0+
    # has exactly ONE font, 8x8, and scales it by an integer 1-8 (it ignores
    # the font-index bits of the style byte). Keep in step with the firmware.
    _MODULE_FONTS = {0: (8, 8)}

    # Pixel heights the MODULE can render on its own: height -> (font index, scale).
    # Anything not in here is rendered on the Pico and blitted instead.
    _NATIVE_SIZES = {
        8:  (0, 1),
        16: (0, 2),
        24: (0, 3),
        32: (0, 4),
        40: (0, 5),
        48: (0, 6),
        56: (0, 7),
        64: (0, 8),
    }

    # Used only if GET_INFO never answers (very old firmware / bus trouble), so
    # nothing crashes. Real geometry always comes from the module itself.
    # DEV-108: = the module's BOOT geometry (landscape, 160x80, firmware 0.6.0+);
    # it was 80x160 portrait, so one missed reply on a disturbed bus made a
    # landscape product crash ("region ... is off the panel"). After rotation()
    # / orient() the fallback follows the geometry that was asked for.
    _FALLBACK_W = 160
    _FALLBACK_H = 80
    _INFO_TRIES = 3          # GET_INFO attempts per info() call
    _INFO_RETRY_S = 2.0      # after a failed info(), use the fallback this long

    def __init__(self, i2c, address=0x08):
        self.i2c        = i2c
        self.address    = address
        self._uid_hex   = None    # set by Conductor.enumerate()
        self._info      = None    # cached DisplayInfo from GET_INFO
        self._fallback  = (self._FALLBACK_W, self._FALLBACK_H)
        self._info_next = 0.0     # monotonic time of the next GET_INFO try after a failure
        self._info_warned = False # "GET_INFO failed" is logged once
        self._pending_err = 0     # DEV-153: error byte a wait_ready() poll read, kept for status()
        self._bg        = BLACK   # last clear() colour = default text background
        self._backlight = None    # last level we set (0-255), for role_cue()
        self.auto_wait  = True    # wait for the module to finish before each draw
        self.native_text = True   # False = never use the module's 8x8 font
        # print() — a little terminal: lines drawn so far, whether the last
        # print() left its line open (end=""), and the y below the last line.
        self._term      = []      # [paragraph text, size, colour] per line
        self._term_open = False
        self._term_y    = 0
        self.print_size  = 16     # defaults for print(); change them any time
        self.print_color = WHITE
        self.print_x     = 0      # left margin in pixels
        # print() uses the Pico's 8x16 font: 10 columns at 16 px on this panel
        # and a normal text shape. True = the module's square 8x8 font instead:
        # ~5x faster to send, but only 5 columns at 16 px.
        self.print_native = False
        self._regions   = {}      # name -> dict, see region()
        # Filled in by Conductor.enumerate() via GET_VERSION; safe defaults here
        # so a hand-built instance never raises AttributeError.
        self.protocol_version = None
        self.firmware_version = None

    # ── Low-level I2C (same try_lock/OSError pattern as the other drivers) ────

    def _send(self, data):
        """Send bytes to the module. Returns True on success, False on I2C error."""
        _service()                      # DEV-34: pump the app channel (before the lock)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.writeto(self.address, bytes(data))
            return True
        except OSError:
            return False
        finally:
            self.i2c.unlock()

    def _read_raw(self, n=2):
        """Read n bytes from the module. Returns bytearray or None on I2C error."""
        _service()                      # DEV-34: pump the app channel (before the lock)
        buf = bytearray(n)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.readfrom_into(self.address, buf)
            return buf
        except OSError:
            return None
        finally:
            self.i2c.unlock()

    def _draw(self, data):
        """Send a drawing command, first waiting for any previous draw to finish
        (the module paints over SPI and can't take a new command mid-draw)."""
        if self.auto_wait:
            self.wait_ready()
        return self._send(data)

    # ── Status ────────────────────────────────────────────────────────────────

    def status(self):
        """Return (busy, error) from the module, or (False, None) on an I2C error.
        `error` is the first error code since the last status() call, 0 = none.
        Display fw 0.7.1+ clears its error byte on every read, and the driver's
        own wait_ready() polls read it before each draw; those polls keep a code
        they see, so an error from an earlier command in a sequence is not lost
        (DEV-153). Reported once: the next status() starts from 0 again."""
        buf = self._read_raw(2)
        if buf is None:
            return (False, None)         # the pending code waits for a good read
        err = self._pending_err or buf[1]
        self._pending_err = 0
        return (bool(buf[0] & 0x01), err)

    def wait_ready(self, timeout=1.0):
        """Block until the module has finished drawing. Returns True if it is
        idle, False on timeout or I2C error. Best-effort — never raises."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            buf = self._read_raw(2)
            if buf is None:
                return False
            if buf[1] and not self._pending_err:
                self._pending_err = buf[1]   # DEV-153: read-to-clear, keep it for status()
            if not (buf[0] & 0x01):
                return True
            time.sleep(0.002)
        return False

    def info(self, refresh=False):
        """
        Ask the module what it is: size, colour depth, how many built-in fonts
        and icons it has. Returns a DisplayInfo (cached after the first call),
        or None if the module didn't answer.

        This is why one driver can serve every noknok display — geometry is
        asked for, never hard-coded.
        """
        if self._info is not None and not refresh:
            return self._info
        if not refresh and time.monotonic() < self._info_next:
            return None                       # failed a moment ago: don't stall every draw
        for _ in range(self._INFO_TRIES):     # DEV-108: one missed reply is not "no answer"
            if self._send([self._CMD_GET_INFO]):
                time.sleep(0.003)             # let the module load its reply
                buf = self._read_raw(5)
                if buf is not None and buf[0] != 0 and buf[1] != 0:
                    self._info = DisplayInfo(buf)
                    return self._info
            time.sleep(0.02)
        self._info = None                     # never keep a stale size after a refresh
        self._info_next = time.monotonic() + self._INFO_RETRY_S
        if not self._info_warned:
            self._info_warned = True
            _print("[display] 0x%02X: no answer to GET_INFO - assuming %dx%d"
                  % (self.address, self._fallback[0], self._fallback[1]))
        return None

    @property
    def width(self):
        """Panel width in pixels (from the module; falls back to 160, landscape)."""
        i = self.info()
        return i.width if i else self._fallback[0]

    @property
    def height(self):
        """Panel height in pixels (from the module; falls back to 80, landscape)."""
        i = self.info()
        return i.height if i else self._fallback[1]

    # ── Screen control ────────────────────────────────────────────────────────

    def backlight(self, level):
        """
        Set backlight brightness.
            d.backlight(0.8)    # 80 %  (0.0 - 1.0 — the normal way)
            d.backlight(200)    # raw 0-255, if you prefer
        """
        level = float(level)
        raw = int(round(level * 255)) if level <= 1.0 else int(round(level))
        raw = 0 if raw < 0 else (255 if raw > 255 else raw)
        self._backlight = raw
        return self._send([self._CMD_SET_BACKLIGHT, raw])

    def display(self, mode):
        """Low-level power state: 0 = off, 1 = on, 2 = sleep. Prefer on/off/sleep."""
        return self._send([self._CMD_DISPLAY, int(mode) & 0xFF])

    def on(self):
        """Turn the panel on."""
        return self.display(1)

    def off(self):
        """Turn the panel off (backlight and panel dark)."""
        return self.display(0)

    def sleep(self):
        """Put the panel into its low-power sleep state."""
        return self.display(2)

    def rotation(self, rot):
        """
        Turn the picture. Takes a constant or a name:

            PORTRAIT (0)   LANDSCAPE (1)   PORTRAIT_FLIPPED (2)
            LANDSCAPE_FLIPPED (3)
            or "portrait" / "landscape" / "portrait_flipped" / ...

        The module BOOTS IN LANDSCAPE (160x80) on display firmware v0.4.0+, so
        you only need this if you want something else. Needs v0.3.0+ (before v0.6.0
        the module booted in PORTRAIT and all four values were unverified). The screen is cleared, width/height
        are re-read from the module, print() starts again at the top and
        regions are re-clipped (ones that fall off the panel are dropped —
        the dropped names are returned).
        """
        o = orientation(rot)
        ok = self._send([self._CMD_SET_ROTATION, o])
        # 80x160 panel: the odd rotations are landscape (used only if GET_INFO fails)
        self._fallback = (self._FALLBACK_W, self._FALLBACK_H) if o & 1 else \
                         (self._FALLBACK_H, self._FALLBACK_W)
        time.sleep(0.08)
        return self._after_geometry_change(ok)

    def orient(self, madctl, xoff, yoff, w, h):
        """
        BENCH CALIBRATION ONLY — raw panel MADCTL byte plus GRAM offsets and the
        visible size, for finding the right values on a new panel or a reworked
        board (the firmware's own guesses for rotations 1-3 are unverified).
        Production code uses rotation(). Same clean-up as rotation().
        """
        ok = self._send([self._CMD_SET_ORIENT, int(madctl) & 0xFF,
                         int(xoff) & 0xFF, int(yoff) & 0xFF,
                         int(w) & 0xFF, int(h) & 0xFF])
        self._fallback = (int(w) & 0xFF, int(h) & 0xFF)
        time.sleep(0.08)
        return self._after_geometry_change(ok)

    def _after_geometry_change(self, ok):
        """Re-read the panel size, wipe, and drop state that no longer fits."""
        self.info(refresh=True)
        self.clear(self._bg)                       # also resets print()
        dropped = []
        for name in list(self._regions.keys()):
            r = self._regions[name]
            x, y, w, h = self._clip(r["x"], r["y"], r["w"], r["h"])
            if w <= 0 or h <= 0:
                dropped.append(name)
                del self._regions[name]
            else:
                r["x"], r["y"], r["w"], r["h"] = x, y, w, h
        return dropped

    # ── Drawing ───────────────────────────────────────────────────────────────

    def clear(self, color=BLACK):
        """
        Fill the whole screen with one colour and remember it as the default
        text background (so text() can cover its own footprint cleanly).
        Also puts print() back at the top. Regions keep their definitions.
        """
        self._bg = color
        self._term      = []
        self._term_open = False
        self._term_y    = 0
        c = rgb565(color)
        return self._draw([self._CMD_CLEAR, (c >> 8) & 0xFF, c & 0xFF])

    def fill_rect(self, x, y, w, h, color):
        """Fill a rectangle. Coordinates and sizes are pixels, clipped to the panel."""
        x, y, w, h = self._clip(x, y, w, h)
        if w <= 0 or h <= 0:
            return True
        c = rgb565(color)
        return self._draw([self._CMD_FILL_RECT, x, y, w, h,
                           (c >> 8) & 0xFF, c & 0xFF])

    def _clip(self, x, y, w, h):
        """Clamp a rectangle to the panel (and to the 0-255 byte range)."""
        dw, dh = self.width, self.height
        x, y, w, h = int(x), int(y), int(w), int(h)
        if x < 0:
            w += x
            x = 0
        if y < 0:
            h += y
            y = 0
        if x >= dw or y >= dh:
            return (0, 0, 0, 0)
        w = min(w, dw - x, 255)
        h = min(h, dh - y, 255)
        return (x, y, max(0, w), max(0, h))

    # ── Icons and images (DEV-41: rendered on the Pico, streamed as 1bpp) ─────

    def icon(self, name, x=0, y=0, scale=1, size=None, color=WHITE, bg="auto"):
        """
        Draw an icon. `name` is one of the built-in names (icon_names() lists
        them: wifi, battery, battery_low, check, cross, warning, play, pause,
        gear, arrow_up/down/left/right, heart, bell) or your own Bitmap.

            d.icon("wifi", x=60, y=2)                    # 16x16
            d.icon("battery_low", x=0, y=0, scale=2, color=RED)   # 32x32
            d.icon("check", size=40, color=GREEN)        # any pixel height
            d.icon(Bitmap.from_rows([...]), x=10, y=10)  # your own

        `scale` is an integer multiplier of the icon's own size; `size` is an
        exact pixel height and wins if both are given. Width follows the
        icon's aspect ratio. `bg="auto"` = the last clear() colour (opaque, so
        a changing icon replaces the old one cleanly); None = transparent.
        Returns the y just below the icon, like text().
        """
        bm = name if isinstance(name, Bitmap) else icon_bitmap(name)
        h  = int(size) if size is not None else bm.height * max(1, int(scale))
        w  = max(1, (bm.width * h) // max(1, bm.height))
        self._blit_bitmap(bm, x, y, w, h, color, bg)
        return int(y) + h

    def image(self, source, x=0, y=0, w=None, h=None, color=WHITE, bg="auto",
              invert=False):
        """
        Draw a picture: a path to a 1-bit .bmp file, or a Bitmap.

            d.image("/pics/logo.bmp")                 # at its own size, top-left
            d.image("/pics/logo.bmp", x=8, y=40, w=64) # resized, keeps aspect
            d.image(bm, color=NOKNOK, bg=None)        # tinted, transparent

        Lit pixels are drawn in `color`, dark ones in `bg` ("auto" = the last
        clear() colour; None = transparent). Give `w` and/or `h` to resize —
        one of them keeps the aspect ratio. Bigger than the panel is clipped.
        Returns the y just below the picture, like text().
        """
        bm = source if isinstance(source, Bitmap) else Bitmap.from_bmp(source, invert)
        if w is None and h is None:
            w, h = bm.width, bm.height
        elif h is None:
            h = max(1, (bm.height * int(w)) // max(1, bm.width))
        elif w is None:
            w = max(1, (bm.width * int(h)) // max(1, bm.height))
        self._blit_bitmap(bm, x, y, int(w), int(h), color, bg)
        return int(y) + int(h)

    def _blit_bitmap(self, bm, x, y, w, h, color, bg):
        """Send a Bitmap to the panel at x,y, resized to w x h and clipped to
        the panel. Negative x/y are clamped to 0 (the image is not shifted)."""
        fg = rgb565(color)
        bgc, transparent = self._bg_value(bg)
        x, y = max(0, int(x)), max(0, int(y))
        cw = min(w, self.width - x, 255)
        ch = min(h, self.height - y, 255)
        if cw <= 0 or ch <= 0:
            return True
        if w != bm.width or h != bm.height:
            bm = bm.scaled(w, h)
        bm = bm.cropped(cw, ch)
        return self._blit(x, y, cw, ch, fg, bgc, transparent,
                          bm.data[:bm.row_bytes * ch])

    # ── Text ──────────────────────────────────────────────────────────────────

    def _bg_value(self, bg):
        """Work out the background colour to send. Returns (rgb565, transparent).
        bg="auto" -> last clear() colour; bg=None -> transparent; else that colour."""
        if bg is None:
            return (rgb565(self._bg), True)
        if isinstance(bg, str) and bg == "auto":
            return (rgb565(self._bg), False)
        return (rgb565(bg), False)

    @staticmethod
    def _pack_style(font_index, scale, transparent):
        """
        Build the DRAW_TEXT style byte:
            bits 0-1  font index   (0 = 6x8, 1 = 8x16)
            bits 2-4  scale - 1    (so 1-8; the module supports 1-4)
            bit  7    1 = transparent background (don't paint the box)
        Must match the firmware's decoding — keep the two in step.
        """
        return ((font_index & 0x03)
                | ((max(1, min(8, scale)) - 1) << 2)
                | (0x80 if transparent else 0x00))

    def _route(self, s, size, font, allow_native=None):
        """Pick how to render text (see the class docstring) and how wide one
        character cell is. Returns (native (font_index, scale) or None, cell_w)."""
        if allow_native is None:
            allow_native = self.native_text
        native = None
        if allow_native and font is None and size in self._NATIVE_SIZES \
                and self._is_ascii(s.replace("\n", "")):
            native = self._NATIVE_SIZES[size]
        if native is not None:
            font_index, scale = native
            cell_w = self._MODULE_FONTS[font_index][0] * scale
        elif font is not None:
            cell_w = max(1, int(round(font.width * size / float(font.height))))
        else:
            cell_w = max(1, (size + 1) // 2)      # built-in font is 8 wide x 16 high
        return native, cell_w

    @staticmethod
    def _line_height(size, line_gap=None):
        gap = (size // 8) if line_gap is None else int(line_gap)
        return size + max(0, gap)

    def text(self, s, size=16, color=WHITE, bg="auto", x=0, y=0,
             font=None, wrap=True, line_gap=None, max_w=None, max_h=None,
             native=None):
        """
        Draw text. `size` is the exact PIXEL HEIGHT — any size works.

            d.text("Hello World")                        # 16 px, white, from 0,0
            d.text("22.5", size=16, x=8, y=40, color=YELLOW)
            d.text("tiny", size=11)                      # non-native -> blitted
            d.text("mine", size=28, font="/fonts/a.bdf") # your own font
            d.text("ghost", bg=None)                     # transparent background

        Arguments:
            s        — the text. "\\n" starts a new line.
            size     — pixel height (default 16). Always exact.
            color    — text colour: 0xRRGGBB, (r,g,b) or a name.
            bg       — "auto" (default) = an opaque box in the last clear()
                       colour; None = transparent; or any colour.
            x, y     — top-left corner in pixels.
            font     — None = built-in font; or a BdfFont, or a path to a .bdf.
            wrap     — True (default) wraps to the panel width; False clips.
            line_gap — extra pixels between wrapped lines (default size // 8).
            max_w,   — keep the text inside a box this wide / tall (pixels)
            max_h      instead of the whole panel; lines that don't fit are
                       not drawn. Regions use this.
            native   — None = follow d.native_text; True/False = allow / forbid
                       the module's own 8x8 font for this call. Note its
                       cells are SQUARE (16 px text = 16 px wide = 5 columns
                       on an 80 px panel); the Pico's 8x16 font is half as
                       wide (10 columns) but slower to send.

        Returns the y coordinate just BELOW the last line drawn, so you can
        stack text:
            y = d.text("Title", size=24)
            d.text("subtitle", size=12, y=y)
        """
        s = str(s)
        size = int(size)
        if size < 1:
            raise ValueError("size must be at least 1 pixel tall")

        fg = rgb565(color)
        bgc, transparent = self._bg_value(bg)

        # Load a .bdf if a path was passed instead of a BdfFont object.
        if isinstance(font, str):
            font = BdfFont(font)

        native, cell_w = self._route(s, size, font, native)

        # Split into lines that fit the panel (or the box).
        x, y  = int(x), int(y)
        avail = self.width - x
        if max_w is not None:
            avail = min(avail, int(max_w))
        avail = max(1, avail)
        lines = self._layout(s, cell_w, avail, wrap)

        line_h = self._line_height(size, line_gap)
        bottom = self.height if max_h is None else min(self.height, y + int(max_h))
        cur_y  = y

        for line in lines:
            if cur_y >= self.height:
                break                              # off the bottom — stop
            if max_h is not None and cur_y + size > bottom:
                break                              # doesn't fit the box — stop
            if line:
                if native is not None:
                    self._text_native(x, cur_y, line, fg, bgc, transparent,
                                      native[0], native[1])
                else:
                    self._text_blit(x, cur_y, line, size, cell_w,
                                    fg, bgc, transparent, font, avail)
            cur_y += line_h
        return cur_y

    @staticmethod
    def _is_ascii(s):
        """True if every character is in the module's own ASCII font range."""
        for ch in s:
            if not (32 <= ord(ch) <= 126):
                return False
        return True

    @staticmethod
    def _layout(s, cell_w, avail_px, wrap):
        """Break text into display lines. Honours "\\n"; wraps on spaces when it
        can and hard-breaks a too-long word when it can't."""
        max_chars = max(1, avail_px // cell_w)
        out = []
        for para in s.split("\n"):
            if not wrap:
                out.append(para[:max_chars])
                continue
            if not para:
                out.append("")
                continue
            while len(para) > max_chars:
                cut = para.rfind(" ", 0, max_chars + 1)
                if cut <= 0:
                    cut = max_chars           # one long word — break it
                out.append(para[:cut].rstrip())
                para = para[cut:].lstrip()
            out.append(para)
        return out

    def _text_native(self, x, y, line, fg, bg, transparent, font_index, scale):
        """Route 1: let the module render with its own font (fastest path)."""
        line  = line[:self._MAX_TEXT_CHARS]
        style = self._pack_style(font_index, scale, transparent)
        payload = [self._CMD_DRAW_TEXT, x & 0xFF, y & 0xFF, style,
                   (fg >> 8) & 0xFF, fg & 0xFF, (bg >> 8) & 0xFF, bg & 0xFF]
        payload.extend([ord(ch) & 0xFF for ch in line])
        return self._draw(payload)

    def _text_blit(self, x, y, line, size, cell_w, fg, bg, transparent, font,
                   max_w=None):
        """Routes 2 and 3: render on the Pico, send the pixels.

        The glyphs are scaled with nearest-neighbour sampling so ANY pixel height
        is possible, packed 1 bit per pixel (rows padded to whole bytes) and sent
        as BLIT_BEGIN + as many BLIT_DATA chunks as it takes."""
        w = min(cell_w * len(line), max(0, self.width - x), 255)
        if max_w is not None:
            w = min(w, max(0, int(max_w)))
        h = min(size, max(0, self.height - y), 255)
        if w <= 0 or h <= 0:
            return True

        # Source glyph cell dimensions (built-in font is 8x16).
        src_w  = font.width if font is not None else 8
        src_h  = font.height if font is not None else 16
        table  = None if font is not None else _font8x16()

        row_bytes = (w + 7) // 8
        buf = bytearray(row_bytes * h)

        for i, ch in enumerate(line):
            base_x = i * cell_w
            if base_x >= w:
                break
            if font is not None:
                rows = font.rows_for(ch)
            else:
                gi   = _glyph_index(ch)
                rows = None                       # read from `table` directly
                off  = gi * 16
            for dy in range(h):
                sy = (dy * src_h) // size
                if sy >= src_h:
                    sy = src_h - 1
                src = rows[sy] if font is not None else table[off + sy]
                if not src:
                    continue
                row_base = dy * row_bytes
                for dx in range(cell_w):
                    px = base_x + dx
                    if px >= w:
                        break
                    sx = (dx * src_w) // cell_w
                    if src & (1 << (src_w - 1 - sx)):
                        buf[row_base + (px >> 3)] |= 0x80 >> (px & 7)

        return self._blit(x, y, w, h, fg, bg, transparent, buf)

    def _blit(self, x, y, w, h, fg, bg, transparent, data):
        """Send a 1bpp bitmap to the module: BLIT_BEGIN then BLIT_DATA chunks."""
        ok = self._draw([self._CMD_BLIT_BEGIN, x & 0xFF, y & 0xFF,
                         w & 0xFF, h & 0xFF,
                         (fg >> 8) & 0xFF, fg & 0xFF,
                         (bg >> 8) & 0xFF, bg & 0xFF,
                         0x01 if transparent else 0x00])
        if not ok:
            return False
        step = self._MAX_BLIT_CHUNK
        for i in range(0, len(data), step):
            chunk = data[i:i + step]
            # _draw, not _send: the module snapshots its 72-byte RX buffer when
            # it STARTS a command, so a chunk landing while the previous one is
            # still being painted (transparent blits paint pixel by pixel) could
            # be overwritten. One status poll per chunk (~0.3 ms) rules it out.
            if not self._draw(bytes([self._CMD_BLIT_DATA]) + bytes(chunk)):
                return False
        return True

    # ── print(): the display as a little terminal (DEV-41) ────────────────────

    def print(self, *args, sep=" ", end="\n", size=None, color=None):
        """
        Write to the display the way print() writes to the REPL.

            d.print("Hello World")
            d.print("Temp:", 22.5, "C")          # several values, joined by sep
            d.print("Big", size=24, color=YELLOW)
            d.print("loading", end="")           # stay on this line...
            d.print(" done")                     # ...and continue it

        Each call starts below the previous one; long lines wrap; when the
        screen is full everything moves up one line (redrawn in place, no
        blank-out flash). d.clear() starts again from the top. Defaults come
        from d.print_size (16), d.print_color (white) and d.print_x (0).
        At 16 px that is 10 columns x 8 lines on the 80x160 panel. Set
        d.print_native = True for the module's own (square, faster) font.
        Returns the y just below the last line.

        For a value that changes often (a clock, a sensor) use a region —
        d.set() redraws only that box instead of the whole terminal. But keep
        the two apart: when print() scrolls it repaints full-width bands from
        the top down, so a region inside the terminal's area gets wiped.
        Put regions where the terminal never reaches, or use one or the other.
        """
        size  = self.print_size  if size  is None else int(size)
        color = self.print_color if color is None else color
        s = sep.join([str(a) for a in args]) + end

        paras = s.split("\n")
        open_after = paras[-1] != ""      # no trailing "\n" -> line stays open
        if not open_after:
            paras.pop()
        if not paras:
            return self._term_y            # print("", end="") draws nothing

        # A line left open by the previous print() continues with this text.
        if self._term_open and self._term:
            last = self._term.pop()
            paras[0] = last[0] + paras[0]
        for p in paras:
            self._term.append([p, size, color])
        self._term_open = open_after
        return self._term_draw(len(paras))

    def _term_height(self, entry):
        """Pixels one terminal entry takes on screen (it may wrap)."""
        text, size, _ = entry
        _, cell_w = self._route(text, size, None, self.print_native)
        avail = max(1, self.width - self.print_x)
        return len(self._layout(text, cell_w, avail, True)) * self._line_height(size)

    def _term_draw(self, n_new):
        """Redraw what print() needs: only the `n_new` newest entries when they
        fit, everything when the screen has to scroll."""
        heights = [self._term_height(e) for e in self._term]
        total   = sum(heights)
        drop    = 0
        while total > self.height and drop < len(self._term) - 1:
            total -= heights[drop]
            drop  += 1
        if drop:
            del self._term[:drop]
            heights = heights[drop:]
            start = 0                      # scrolled: repaint every line
        else:
            start = len(self._term) - n_new
        y = 0
        for i in range(start):
            y += heights[i]
        x, w = self.print_x, self.width - self.print_x
        for i in range(start, len(self._term)):
            text, size, color = self._term[i]
            band = min(heights[i], self.height - y)
            if band <= 0:
                break
            # wipe the band first so a shorter line replaces a longer one
            self.fill_rect(x, y, w, band, self._bg)
            self.text(text, size=size, color=color, bg="auto", x=x, y=y,
                      native=self.print_native)
            y += heights[i]
        if drop and y < self.height:        # old lines below the new end
            self.fill_rect(x, y, w, self.height - y, self._bg)
        self._term_y = y
        return y

    # ── Named regions: define a box once, update it by name (DEV-41) ──────────

    def region(self, name, x, y, w, h, size=16, color=WHITE, bg="auto",
               align="left"):
        """
        Define (or redefine) a named rectangle on the screen. Nothing is drawn
        until d.set(name, ...) — which then wipes exactly this box and draws
        the new content into it, so a live value updates without flicker and
        without you tracking coordinates.

            d.region("clock", 0, 0, 80, 16, size=16, align="center")
            d.region("net", 62, 140, 18, 18)
            d.set("clock", text="12:34")
            d.set("net", icon="wifi")

        size / color / align are the defaults d.set() uses for this box; bg is
        the colour the box is wiped to ("auto" = the last clear() colour).
        align is "left", "center" or "right".

        The panel is 80 px wide: with the module's own font a character is
        `size` px wide, so 5 characters fit at size 16 (like "12:34" above) and
        only 2 at size 32.
        """
        x, y, w, h = self._clip(x, y, w, h)
        if w <= 0 or h <= 0:
            raise ValueError("region %r is off the panel" % name)
        self._regions[name] = {"x": x, "y": y, "w": w, "h": h, "size": int(size),
                               "color": color, "bg": bg, "align": align}
        return name

    def regions(self):
        """Names of the regions defined so far."""
        return list(self._regions.keys())

    def set(self, name, text=None, icon=None, image=None, size=None,
            color=None, align=None, bg=None):
        """
        Replace what a region shows. Give ONE of text / icon / image, or none
        to just wipe the box. size / color / align override the region's
        defaults for this update only.

            d.set("temp", text="22.5")
            d.set("temp", text="--", color=GREY)
            d.set("net", icon="wifi")            # scaled to the box's `size`
            d.set("art", image="/pics/cat.bmp")  # clipped to the box
            d.set("temp")                        # wipe
        """
        r = self._regions.get(name)
        if r is None:
            raise ValueError("no region %r — define it with d.region() first; "
                             "have: %s" % (name, ", ".join(self._regions.keys())))
        x, y, w, h = r["x"], r["y"], r["w"], r["h"]
        size  = r["size"]  if size  is None else int(size)
        color = r["color"] if color is None else color
        align = r["align"] if align is None else align
        bg    = r["bg"]    if bg    is None else bg
        # Regions are always opaque — that is what makes a replace-by-name
        # clean on a panel with no frame buffer. "auto" = last clear() colour.
        bg_col = self._bg if (bg is None or bg == "auto") else bg

        self.fill_rect(x, y, w, h, bg_col)      # wipe the box

        if text is not None:
            text = str(text)
            _, cell_w = self._route(text, size, None)
            first = text.split("\n")[0]
            cw = min(len(first) * cell_w, w)
            self.text(text, size=size, color=color, bg=bg_col,
                      x=x + self._align_offset(align, w, cw), y=y,
                      max_w=w, max_h=h)
        elif icon is not None:
            bm = icon if isinstance(icon, Bitmap) else icon_bitmap(icon)
            ih = min(size, h)
            iw = max(1, (bm.width * ih) // max(1, bm.height))
            iw = min(iw, w)
            self._blit_bitmap(bm, x + self._align_offset(align, w, iw), y,
                              iw, ih, color, bg_col)
        elif image is not None:
            bm = image if isinstance(image, Bitmap) else Bitmap.from_bmp(image)
            iw, ih = min(bm.width, w), min(bm.height, h)
            self._blit_bitmap(bm.cropped(iw, ih),
                              x + self._align_offset(align, w, iw), y,
                              iw, ih, color, bg_col)
        return True

    @staticmethod
    def _align_offset(align, box_w, content_w):
        """Left offset of content inside a box for align left/center/right."""
        if align == "center":
            return max(0, (box_w - content_w) // 2)
        if align == "right":
            return max(0, box_w - content_w)
        return 0

    # ── Role assignment cue (the app's "which screen is this?" step) ──────────

    def role_cue(self, on=True):
        """
        Make THIS display obviously identifiable while the app assigns roles.
        Uses only the always-available primitives (backlight + clear), so it
        works on any display firmware.
        """
        if on:
            self.backlight(1.0)
            self.clear(NOKNOK)
        else:
            self.clear(BLACK)
        return True

    def __repr__(self):
        i = self._info
        geo = ("%dx%d" % (i.width, i.height)) if i else "?"
        return "NoknokDisplay(addr=0x%02X, %s)" % (self.address, geo)


# ─────────────────────────────────────────────────────────────────────────────
class DisplayInfo:
    """
    Result of NoknokDisplay.info() — what the module says about itself.

    Attributes:
        width, height (int)  — panel size in pixels
        depth_code    (int)  — colour format code (0x10 = RGB565)
        depth         (str)  — human-readable colour format
        n_fonts       (int)  — built-in fonts the module can render itself
        n_icons       (int)  — built-in icons
    """
    __slots__ = ("width", "height", "depth_code", "depth", "n_fonts", "n_icons")

    _DEPTHS = {0x10: "RGB565", 0x08: "8-bit", 0x01: "1-bit"}

    def __init__(self, buf):
        self.width      = buf[0]
        self.height     = buf[1]
        self.depth_code = buf[2]
        self.depth      = self._DEPTHS.get(buf[2], "0x%02X" % buf[2])
        self.n_fonts    = buf[3]
        self.n_icons    = buf[4]

    def __repr__(self):
        return ("DisplayInfo(%dx%d, %s, fonts=%d, icons=%d)"
                % (self.width, self.height, self.depth, self.n_fonts, self.n_icons))


# ============================================================================
# USB modules (noknok LEDs, future USB modules) live in noknok_usb.py and are
# driven by the Conductor via enumerate_usb() / enumerate_all(). noknok_usb is
# LAZILY imported (only when a product uses USB modules) so I2C-only products
# don't load the USB stack. See noknok_usb.py for NoknokLEDs + discover().
# ============================================================================


