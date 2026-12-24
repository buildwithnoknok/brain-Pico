# module_flasher.py — noknok I2C OTA flasher (Pico / CircuitPython)
#
# Re-flashes a CH32V003 noknok module's APPLICATION over the I2C bus, talking to
# the shared noknok bootloader (module-I2C-bootloader). No SWDIO cable needed.
#
# The .bin you pass is the OFFSET-LINKED application image (linked at the app base via
# app.ld) — i.e. exactly what `make build` produces in a module's firmware/src.
# It is flashed at app-relative offset 0 — the bootloader adds the base, so the host never
# knows it (0x1000 under the legacy monolithic bootloader, 0x1400 under stage-0/stage-1).
#
# Bootloader protocol @ 0x7E:
#   write [0x01]                          ERASE app region + metadata
#   write [0x02, offHi, offLo, <64 B>]    WRITE_CHUNK (one 64-byte page)
#   write [0x04, len(4 LE), crc32(4 LE)]  VERIFY  -> writes validity marker
#   write [0x05]                          BOOT (jump to app if valid; or, if a
#                                         stage-1 update is armed, reset so
#                                         stage-0 installs it)
#   write [0x06, len(4 LE), crc32(4 LE)]  VERIFY_STAGE1 -> arms a bootloader
#                                         self-update (stage-0/stage-1 only)
#   write [0xB1], then read 5 bytes       GET_VERSION -> [proto, major, minor,
#                                         patch, layout] (stage-0/stage-1 only;
#                                         layout byte = 0 before stage-1 1.2.0)
#   read  2 bytes -> [state, last_error]  state: 0 IDLE 1 BUSY 2 READY 3 ERROR
#
# A running app is flipped into the bootloader with app command 0xB0.
#
# Bootloader self-update (DEV-31): the transfer is IDENTICAL to an app update —
# same ERASE / WRITE_CHUNK into the same staging area — only the closing command
# differs (VERIFY_STAGE1 instead of VERIFY). The app is destroyed in the process
# (staging IS the app region) and must be re-pushed afterwards; flash_stage1()
# does not do that for you.
#
# GET_VERSION is also the fleet discriminator: the legacy monolithic bootloader
# does not implement 0xB1 - but it does NOT stay silent either: it ACKs every
# byte and answers any read with its 2-byte status [state, last_error], padded
# with 0x00. So after 0xB1 a fresh legacy bootloader reads (0, 0, 0, 0, 0).
# get_version() therefore only accepts a reply that starts with the bootloader
# protocol byte and a stage-1 major >= 1, and returns None (legacy / old world /
# not self-updatable) for anything else (DEV-155).
#
# CRC32 = zlib (poly 0xEDB88320, init/final 0xFFFFFFFF) to match the bootloader.

import time

BL_ADDR        = 0x7E    # bootloader flash-mode address
APP_CMD_ENTER  = 0xB0    # app command: reset into bootloader

CMD_ERASE          = 0x01
CMD_WRITE          = 0x02
CMD_VERIFY         = 0x04
CMD_BOOT           = 0x05
CMD_VERIFY_STAGE1  = 0x06   # DEV-31
CMD_GET_VERSION    = 0xB1   # DEV-31 (same shape as the app's GET_VERSION)
BL_PROTOCOL        = 0x01   # byte 0 of every stage-1 0xB1 reply (stage-1 1.0.0 onwards)


def is_stage1_reply(v):
    """True if `v` (an 0xB1 reply read at 0x7E) comes from a stage-0/stage-1
    bootloader: protocol byte 0x01 and a stage-1 major >= 1. The legacy
    monolithic bootloader answers its status [state, err] + zero padding, which
    is (0, 0, 0, 0, 0) on a fresh entry - never a valid stage-1 version (DEV-155)."""
    return (v is not None and len(v) >= 4
            and v[0] == BL_PROTOCOL and v[1] >= 1)
CMD_GET_UID        = 0xB3   # DEV-31 hardening D: 8-byte chip UID

ST_IDLE, ST_BUSY, ST_READY, ST_ERROR = 0, 1, 2, 3

PAGE = 64

# Human-readable bootloader error codes (last_error byte).
_ERRMSG = {
    0: "none",
    1: "bad WRITE_CHUNK length",
    2: "bad VERIFY length",
    3: "write offset out of range",
    4: "verify length invalid",
    5: "CRC mismatch",
    6: "BOOT with no valid app",
    7: "app unhealthy - stage-1 stopped booting it after 3 failed attempts",
    8: "VERIFY_STAGE1: staged image is not a stage-1 for this layout (bad header)",
    9: "VERIFY: image is not an app for this chip / flash layout (no matching app header)",
}


def crc32(data):
    """zlib CRC32 (poly 0xEDB88320). Matches the bootloader's crc32_buf()."""
    known = getattr(data, "known_crc32", None)   # DEV-205: file-backed image, CRC already checked
    if known is not None:
        return known
    try:
        import binascii
        return binascii.crc32(data) & 0xFFFFFFFF
    except (ImportError, AttributeError):
        pass
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xEDB88320 if (crc & 1) else (crc >> 1)
    return crc ^ 0xFFFFFFFF


class FlashError(Exception):
    pass


class ModuleFlasher:
    """
    OTA flasher sharing an existing busio.I2C bus (e.g. the Conductor's).

        from module_flasher import ModuleFlasher
        f = ModuleFlasher(conductor.i2c)
        with open("keyboard_firmware.bin", "rb") as fh:
            f.flash(fh.read(), runtime_addr=0x0A)   # 0x0A = the running module
    """

    def __init__(self, i2c):
        self.i2c = i2c

    # ── low-level bus helpers ────────────────────────────────────────────────
    def _write(self, addr, data):
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.writeto(addr, bytes(data))
            return True
        except OSError:
            return False
        finally:
            self.i2c.unlock()

    def _read_status(self):
        """Return (state, last_error), or None if the bootloader isn't answering."""
        buf = bytearray(2)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.readfrom_into(BL_ADDR, buf)
            return buf[0], buf[1]
        except OSError:
            return None
        finally:
            self.i2c.unlock()

    def present(self):
        """True if the bootloader answers at 0x7E. NOTE: i2c.scan() can't see
        0x7E (reserved address, outside CircuitPython's 0x08-0x77 scan range),
        so we probe it by a direct read."""
        return self._read_status() is not None

    def _wait_ready(self, timeout=5.0):
        """Poll status until READY. Raise FlashError on ERROR/timeout. On an ESP32-S3 one read blocks
        for 2 s when the module is busy with its flash (DEV-225): a limit near 2 s ran out before the
        second look, and every module update failed at VERIFY."""
        deadline = time.monotonic() + timeout
        while True:
            late = time.monotonic() >= deadline     # there is always one look after a slow read
            st = self._read_status()
            if st is not None:
                state, err = st
                if state == ST_READY:
                    return
                if state == ST_ERROR:
                    raise FlashError("bootloader error: %s (code %d)" %
                                     (_ERRMSG.get(err, "unknown"), err))
            if late:
                raise FlashError("timeout waiting for READY")
            time.sleep(0.002)   # no answer, IDLE or BUSY - keep waiting

    # ── high-level steps ─────────────────────────────────────────────────────
    def enter_bootloader(self, runtime_addr, settle=0.20):
        """Tell a running module (at runtime_addr) to reset into the bootloader."""
        self._write(runtime_addr, [APP_CMD_ENTER])
        time.sleep(settle)   # warm reset + bootloader I2C bring-up (immediate, no enum backoff)

    def enter_and_wait(self, runtime_addr):
        """0xB0 to a running module, then wait for 0x7E - asking TWICE (DEV-316).

        DEV-147: a healthy module sometimes misses the first 0xB0 (2-3 of ~12
        passes on the bench); Conductor.bootloader_version() already asked twice,
        flash() and flash_stage1() asked once. A module already at 0x7E does not
        hear the second 0xB0 at its runtime address: harmless. The error says
        whether anything ACKed the 0xB0, so a wrong bus or address (nothing
        ACKs) reads differently from a module that ACKed and did not come up."""
        acked = self._write(runtime_addr, [APP_CMD_ENTER])
        time.sleep(0.20)
        try:
            return self.wait_for_bootloader()
        except FlashError:
            pass
        acked2 = self._write(runtime_addr, [APP_CMD_ENTER])
        time.sleep(0.20)
        try:
            return self.wait_for_bootloader()
        except FlashError:
            raise FlashError("bootloader did not appear at 0x%02X (0xB0 to 0x%02X %s, asked twice)" %
                             (BL_ADDR, runtime_addr,
                              "ACKed" if (acked or acked2) else "NOT acknowledged - wrong bus or address?"))

    def wait_for_bootloader(self, timeout=2.0):
        """Block until 0x7E answers. Returns True, or raises FlashError on timeout."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._read_status() is not None:
                return True
            time.sleep(0.02)
        raise FlashError("bootloader did not appear at 0x%02X" % BL_ADDR)

    def erase(self):
        if not self._write(BL_ADDR, [CMD_ERASE]):
            raise FlashError("ERASE not acknowledged")
        # V003: 11 KB; the PicoHub's CH32X035 erases its whole 57 KB app region
        # (57 x 1 KB), during which its I2C ISR stalls too (DEV-124).
        self._wait_ready(timeout=10.0)

    def write_chunk(self, offset, data):
        """Program one ≤64-byte page at app-relative offset (0xFF-padded to 64)."""
        page = bytes(data) + b"\xff" * (PAGE - len(data))
        pkt  = bytes([CMD_WRITE, (offset >> 8) & 0xFF, offset & 0xFF]) + page
        if not self._write(BL_ADDR, pkt):
            raise FlashError("WRITE_CHUNK @0x%04X not acknowledged" % offset)
        self._wait_ready()

    def verify(self, length, crc):
        pkt = bytes([CMD_VERIFY,
                     length & 0xFF, (length >> 8) & 0xFF,
                     (length >> 16) & 0xFF, (length >> 24) & 0xFF,
                     crc & 0xFF, (crc >> 8) & 0xFF,
                     (crc >> 16) & 0xFF, (crc >> 24) & 0xFF])
        if not self._write(BL_ADDR, pkt):
            raise FlashError("VERIFY not acknowledged")
        self._wait_ready()

    def boot(self):
        """Jump to the freshly-flashed app. No status afterwards (module re-enumerates)."""
        self._write(BL_ADDR, [CMD_BOOT])

    # ── DEV-31: bootloader self-update ───────────────────────────────────────
    def get_version(self):
        """Bootloader version: write 0xB1, read [proto, major, minor, patch, layout].
        Returns the 5-tuple, or None for the legacy monolithic bootloader (not
        self-updatable): it either does not answer, or answers its status bytes
        padded with zeros, which is_stage1_reply() rejects (DEV-155).

        Byte 4 is the flash layout the bootloader installs apps for (stage-1
        v1.2.0+). A stage-1 older than that returns 0 there — "did not say" —
        and the Conductor treats that as unknown, never as a guess. (The app's
        own 0xB1 reply is still 4 bytes; that is a different address.)"""
        if not self._write(BL_ADDR, [CMD_GET_VERSION]):
            return None
        buf = bytearray(5)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.readfrom_into(BL_ADDR, buf)
        except OSError:
            return None
        finally:
            self.i2c.unlock()
        v = tuple(buf)
        return v if is_stage1_reply(v) else None

    def get_uid(self):
        """Chip UID of the module in the bootloader: write 0xB3, read 8 bytes.
        Returns the lower-case hex string — the SAME format the app reports
        during enumeration and the Conductor keys its registry by — so a module
        parked at 0x7E can be matched to the type it enumerated as. None if the
        bootloader doesn't answer (legacy, no 0xB3)."""
        if not self._write(BL_ADDR, [CMD_GET_UID]):
            return None
        buf = bytearray(8)
        while not self.i2c.try_lock():
            pass
        try:
            self.i2c.readfrom_into(BL_ADDR, buf)
            return bytes(buf).hex()
        except OSError:
            return None
        finally:
            self.i2c.unlock()

    def verify_stage1(self, length, crc):
        """Same payload as VERIFY, different opcode. READY means the staged image
        passed its CRC and the control block is written: stage-0 will install it
        on the next reset (which boot() triggers)."""
        pkt = bytes([CMD_VERIFY_STAGE1,
                     length & 0xFF, (length >> 8) & 0xFF,
                     (length >> 16) & 0xFF, (length >> 24) & 0xFF,
                     crc & 0xFF, (crc >> 8) & 0xFF,
                     (crc >> 16) & 0xFF, (crc >> 24) & 0xFF])
        if not self._write(BL_ADDR, pkt):
            raise FlashError("VERIFY_STAGE1 not acknowledged")
        self._wait_ready()

    def wait_for_bootloader_gone(self, timeout=2.0):
        """Block until 0x7E STOPS answering — the module has reset into stage-0.
        Essential after boot() on a stage-1 update: the OLD stage-1 is still at
        0x7E for a moment, so wait_for_bootloader() alone would return at once
        with the old one and the caller would never see the new version."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._read_status() is None:
                return True
            time.sleep(0.01)
        raise FlashError("bootloader never went away after BOOT")

    def flash_stage1(self, data, runtime_addr=None, progress=None):
        """
        Replace the module's stage-1 bootloader over I2C (DEV-31).

        Same transfer as flash(), closed with VERIFY_STAGE1 instead of VERIFY;
        then BOOT hands off to stage-0, which installs the new stage-1 and reboots
        into it. Returns (version_before, version_after) as get_version()
        5-tuples [proto, major, minor, patch, layout].

        The module is left in the bootloader with NO valid app — the staging area
        is the app region. Re-push the application with flash(app, runtime_addr=None).

        Raises FlashError if the module has no stage-0/stage-1 (legacy bootloader,
        no 0xB1) — such modules cannot self-update and need SWD.
        """
        total = len(data)
        if total == 0:
            raise FlashError("empty stage-1 image")

        if runtime_addr is not None:
            self.enter_and_wait(runtime_addr)       # DEV-316: 0xB0 asked twice
        else:
            self.wait_for_bootloader()

        before = self.get_version()
        if before is None:
            raise FlashError("legacy bootloader (no GET_VERSION) — cannot self-update, needs SWD")

        self.erase()
        off = 0
        while off < total:
            self.write_chunk(off, data[off:off + PAGE])
            off += PAGE
            if progress:
                progress(min(off, total), total)

        self.verify_stage1(total, crc32(data))
        self.boot()
        self.wait_for_bootloader_gone(timeout=2.0)
        self.wait_for_bootloader(timeout=5.0)

        after = self.get_version()
        if after is None:
            raise FlashError("new stage-1 did not answer GET_VERSION after install")
        return before, after

    # ── orchestration ────────────────────────────────────────────────────────
    def flash(self, data, runtime_addr=None, progress=None):
        """
        Flash an offset-linked app image (bytes).

        runtime_addr : if given, first send 0xB0 to that running module to drop it
                       into the bootloader. If None, assume the module is already
                       in the bootloader (e.g. a blank board, app invalid).
        progress     : optional callback(done_bytes, total_bytes).
        """
        total = len(data)
        if total == 0:
            raise FlashError("empty image")

        if runtime_addr is not None:
            self.enter_and_wait(runtime_addr)       # DEV-316: 0xB0 asked twice
        else:
            self.wait_for_bootloader()

        self.erase()

        off = 0
        while off < total:
            self.write_chunk(off, data[off:off + PAGE])
            off += PAGE
            if progress:
                progress(min(off, total), total)

        self.verify(total, crc32(data))
        self.boot()
        return True
