# noknok_usb.py - USB transport + USB module drivers for the noknok Conductor.
#
# Counterpart to the I2C side of noknok.py. USB modules (e.g. the noknok LEDs
# ring) attach to the brain as USB devices on its USB host port (pins from
# settings.toml: NOKNOK_USB_DP / NOKNOK_USB_DM). The port comes from the USB host
# shim in noknok_board (DEV-320): PIO-USB on the Pico (noknok PicoHub = GP0/GP1),
# the chip's own USB port on the ESP32-S3 (IO20/IO19, made a host by boot.py).
# This module is LAZILY imported by noknok.py's Conductor (enumerate_usb) only
# when a product actually uses USB modules, so I2C-only products never load the
# USB stack and pay no RAM/flash cost.
#
# Setup (Pico 2 W, RP2350, CircuitPython with USB host support):
#   - D+ / D- on the settings.toml pins (consecutive pair, D+ the lower pin); modules behind
#     a POWERED hub (the DataHub). discover() brings the host port up itself.
#
# Identity: each module reports a unique iSerialNumber built from its chip UID
# (firmware v1.6+) - the USB counterpart of the I2C hardware UID. The Conductor
# keys USB modules in its registry by this serial, exactly like I2C UIDs.
#
# Module TYPE: every noknok USB app shares one PID (0x4E4E), so the PID can NOT
# pick the driver. discover() asks each device 0xF0 (identity) and dispatches on
# the type byte of the [0x4E, 0x4E, type] reply - see _USB_TYPES below
# (DEV-46; Ecosystem software/enumeration.md).

import time
import struct

__version__ = "1.12"  # 1.12 = DEV-484: raw_devices(), what the USB host lists; 1.11 = DEV-388: discover(expected=) stops once the active set's USB modules are found; 1.10 = DEV-385: one owned usb.core.Device per module; old ones deinit()ed on purpose
# 1.9 = DEV-303: a stale device entry (listed, unreadable) power-cycles the USB port
# 1.8 = DEV-303: _send() retries a failed write once (re-finds the module when it went gone)
# 1.7 = DEV-320: the host port comes from the noknok_board shim (PIO / native)
# 1.6 = DEV-319: hot-plug (gone after 3 errors, re-find by serial,
#       replay the last colours), usb_stats(), ESP32-S3 native host port
# 1.5 = DEV-209: crc32() takes a file-backed image's known_crc32
# 1.4 = DEV-298: bootloader 0xB1 get_version(), flash_stage1(), boot_only()
                      # 1.3 = DEV-178: console output through noknok._print (never blocks)
                      # 1.2 = DEV-133: discover() notes bootloader devices, request_bootloader()
                      # 1.1 = DEV-46: LEDs 16x + dispatch on the 0xF0 type byte


def _print(*args, **kw):
    """noknok._print (console output that never blocks, DEV-178); plain print()
    when this file is used without noknok.py (host tests)."""
    try:
        import noknok
        noknok._print(*args, **kw)
    except ImportError:
        print(*args, **kw)

try:
    import usb.core
    import usb_host
    import board
    _USB_OK = True
except ImportError:
    _USB_OK = False

NOKNOK_VID = 0x1209

# DEV-385: CircuitPython 11 gives every usb.core.Device a finaliser. When the GC
# frees a Device object that did transfers, it closes ITS endpoints in TinyUSB -
# and TinyUSB keeps one endpoint entry per (device address, endpoint), shared by
# every Device object for that device. So a dropped, older Device object for the
# same module (a second discover(), a reconnect, an OTA) closed the endpoints the
# live object was using: "no endpoint 0x02", then "gone after 3 failed transfers",
# at a random later GC. CP 10.3.1 had no finaliser, so it never showed there.
# Rule: per module (USB serial) ONE Device object owns the endpoints. Before a new
# one does any transfer, the previous owner is deinit()ed right away (its close
# then happens before the new object opens anything), and a probed Device that
# is not kept is deinit()ed too. Owners are held here, so the GC never frees one.
_owners = {}            # key (serial lower-case, or "pid:XXXX") -> usb.core.Device

def _deinit(dev):
    """Close a Device object's endpoints NOW (CP 10.3.1 and 11 both have deinit())."""
    try:
        dev.deinit()
    except Exception:
        pass

def _claim(key, dev):
    """Make `dev` the one owner for `key`. Call BEFORE dev's first transfer."""
    old = _owners.get(key)
    if old is not None and old is not dev:
        _deinit(old)
    _owners[key] = dev

def _owner(key):
    return _owners.get(key)

def _release(key, dev):
    """`dev` was probed for `key` but is not kept: close its endpoints now."""
    if _owners.get(key) is dev:
        del _owners[key]
    _deinit(dev)

# PIO-USB host pins come ONLY from settings.toml (NOKNOK_USB_DP / NOKNOK_USB_DM;
# D+ must be the lower GPIO number of a consecutive pair). No default in code
# (DEV-74): without them the USB host port stays off. See noknok.pin_config().
def _pins():
    if not _USB_OK:
        return None, None
    try:
        from noknok import pins
        return pins("usb") or (None, None)
    except ImportError:
        return None, None

DEFAULT_DP, DEFAULT_DM = _pins()


def _clamp(v):
    v = int(v)
    return 0 if v < 0 else 255 if v > 255 else v


class NoknokLEDs:
    """
    Driver for the noknok LEDs module (8x WS2812b RGB) over USB.

    The module is a USB CDC device; the Pico drives it as a USB host via
    CircuitPython's usb.core (raw bulk writes to the data endpoint). The API
    mirrors the I2C module drivers so it feels the same to use.

        leds.set_all(255, 0, 0)            # all red
        leds.set_pixel(3, 0, 255, 0)       # LED 3 green
        leds.set_brightness(128)           # half brightness
        leds.set_led(0xFF, 255, 0, 0, brightness=128, duration_ms=1000)  # all red 1 s
        leds.play_preset(leds.PRESET_RAINBOW, speed=40)                  # rainbow
        leds.off()

    Normally you don't construct these directly - the Conductor's enumerate_usb()
    discovers them. For a quick one-off, NoknokLEDs.find() grabs the first one.
    """

    LED_COUNT   = 8
    MODULE_TYPE = 0x04
    PID         = 0x4E4E
    ROLE_SELECT = "output"   # role assignment via cue-and-confirm (output-only module)
    _EP_OUT     = 0x02     # CDC data OUT  (host -> module: commands)
    _EP_IN      = 0x83     # CDC data IN   (module -> host: responses)

    # Preset animation ids, run autonomously on the module.
    PRESET_RAINBOW = 1          # firmware v1.6+
    PRESET_BREATHE = 2          # firmware v1.6+
    PRESET_CHASE   = 3          # firmware v1.6+
    PRESET_WIPE    = 4          # firmware v1.6+
    PRESET_TWINKLE = 5          # firmware v1.6+
    PRESET_SUNDOWN = 6          # firmware v1.8.1+ - one-shot eased fade to off, see below

    # Hot-plug (DEV-319). A module that is unplugged (or resets) makes every USB
    # transfer fail. After _GONE_AFTER failed transfers IN A ROW the module counts
    # as gone: calls no longer touch the bus (no exception reaches the product, so
    # an unplug never crashes it or adds a strike). Every later call looks for the
    # module again - by its serial, at most every _REFIND_S seconds - and when it
    # is back, rebinds this SAME object (the product keeps its reference) and
    # replays the last colours / brightness / preset, because the module came back
    # dark. A product that draws every frame therefore sees the module return
    # within about one enumeration (~1-3 s). Counters: usb_stats().
    _GONE_AFTER = 3
    _REFIND_S   = 0.5
    _ERR_BACKOFF_S = 0.03   # TinyUSB needs ~20 ms after a USBError to clear its state

    def __init__(self, device):
        self._dev = device
        self._uid_hex = None            # USB serial (set by discover()); the identity
        self.protocol_version = None
        self.firmware_version = None
        self._present = True
        self._err_run = 0               # failed transfers in a row
        self._next_find = 0.0
        self._replay = []               # [(key, bytes)] last state-setting commands, in order
        self._stats = {"errors": 0, "gone": 0, "reconnects": 0, "dropped": 0, "retried": 0,
                       "port_cycles": 0}
        self._gone_at = 0.0

    # -- discovery -------------------------------------------------------------

    @classmethod
    def find(cls, vid=NOKNOK_VID, pid=PID, dp=None, dm=None):
        """
        Convenience: bring up the host port and return the FIRST LED module found
        (or None). For multiple modules use the Conductor's enumerate_usb().
        """
        ensure_host_port(dp, dm)
        # Every noknok USB app shares the PID, so check the 0xF0 type byte too:
        # NoknokLEDs.find() must not return a 16x ring, nor the other way round.
        for dev in usb.core.find(find_all=True):
            try:
                if dev.idVendor != vid or dev.idProduct != pid:
                    continue
            except Exception:
                continue
            try:
                key = dev.serial_number.lower()
            except Exception:
                key = "pid:%04x" % pid
            _claim(key, dev)                    # DEV-385
            try:
                dev.set_configuration()
            except Exception:
                pass  # often already configured by the host stack
            if _probe_type(dev) == cls.MODULE_TYPE:
                m = cls(dev)
                if not key.startswith("pid:"):
                    m._uid_hex = key
                return m
            _release(key, dev)
        return None

    # -- LED control -----------------------------------------------------------

    def off(self):
        """Turn all LEDs off."""
        self._send((0x00,))

    def set_all(self, r, g, b):
        """Set all 8 LEDs to one colour. R, G, B each 0-255."""
        self._send((0x01, _clamp(r), _clamp(g), _clamp(b)))

    def set_pixel(self, index, r, g, b):
        """Set a single LED (0-7) to a colour."""
        self._send((0x02, int(index) & 0xFF, _clamp(r), _clamp(g), _clamp(b)))

    def set_brightness(self, brightness):
        """Global brightness 0-255, applied on top of the per-LED colours."""
        self._send((0x03, _clamp(brightness)))

    def fill(self, hex_color):
        """Set all LEDs to a 24-bit hex colour, e.g. fill(0xFF8800)."""
        self.set_all((hex_color >> 16) & 0xFF, (hex_color >> 8) & 0xFF, hex_color & 0xFF)

    def set_all_pixels(self, pixels):
        """
        Set all 8 LEDs at once. `pixels` is an iterable of up to 8 (r, g, b)
        tuples; any missing LEDs are turned off.
        """
        data = bytearray((0x04,))
        for px in list(pixels)[:self.LED_COUNT]:
            data += bytes((_clamp(px[0]), _clamp(px[1]), _clamp(px[2])))
        while len(data) < 1 + self.LED_COUNT * 3:
            data += b"\x00\x00\x00"
        self._send(data)

    def show(self):
        """Explicit show (setters already auto-show; here for completeness)."""
        self._send((0x05,))

    def set_led(self, index, r, g, b, brightness=255, duration_ms=0):
        """
        Full control of one LED (or all) in a single command (firmware v1.6+):
        colour, brightness and an optional auto-off duration.

            index       : 0-7 for one LED, or 0xFF / "all" for all 8
            r, g, b     : colour 0-255
            brightness  : global brightness 0-255
            duration_ms : 0 = hold indefinitely; otherwise the LED(s) turn off
                          automatically after this many milliseconds (max 65535)

        The module runs the timing itself (non-blocking), so this is fire-and-forget.
        """
        idx = 0xFF if index == "all" else (int(index) & 0xFF)
        d = int(duration_ms) & 0xFFFF
        self._send((0x10, idx, _clamp(r), _clamp(g), _clamp(b),
                    _clamp(brightness), d & 0xFF, (d >> 8) & 0xFF))

    def play_preset(self, preset, speed=0, r=0, g=0, b=0):
        """
        Run one of the built-in animations on the module, fire-and-forget: the
        module animates on its own until the next command.

            preset : 1-6 (PRESET_RAINBOW/BREATHE/CHASE/WIPE/TWINKLE/SUNDOWN)
            speed  : ms per animation step (0 = module default ~40 ms)
                     ** EXCEPT for PRESET_SUNDOWN (6, firmware v1.8.1+), where
                     `speed` instead means MINUTES for the total fade duration
                     (0 = default 30 min) - a single ms/step byte can't encode
                     a useful multi-minute duration, so this preset repurposes
                     the field. See module-usb-led/firmware/readme.md. **
            r,g,b  : base colour (ignored by the rainbow preset)

        PRESET_SUNDOWN is also the only ONE-SHOT preset: it fades from full
        brightness to off (quadratic ease-out - fast dim at the start, slow
        crawl to zero at the end) over `speed` minutes and then stops itself
        with the LEDs off, instead of looping forever like the other presets.
        Typical use: leds.play_preset(leds.PRESET_SUNDOWN, speed=30, b=255)
        for a 30-minute blue wind-down light.

        Any other LED command (set_all, set_led, off, ...) stops the animation.
        """
        self._send((0x20, int(preset) & 0xFF, int(speed) & 0xFF,
                    _clamp(r), _clamp(g), _clamp(b)))

    def role_cue(self, on=True):
        """Role-assignment cue (output module): light up bright white to identify
        THIS physical module during cue-and-confirm. on=False clears it."""
        if on:
            self.set_all(255, 255, 255)
        else:
            self.off()

    def identify(self):
        """
        Send the identity query (0xF0) and check for the [0x4E,0x4E,0x04] reply.
        Returns True if the module identifies correctly.
        """
        # CircuitPython usb.core.read() needs a buffer to read INTO and returns
        # the byte count (unlike desktop PyUSB's size-int form); _query does that.
        return self._query(0xF0, 3) == bytes((0x4E, 0x4E, self.MODULE_TYPE))

    def version(self):
        """
        Send GET_VERSION (0xB1) and return (protocol, major, minor, patch),
        or None on error. Requires module firmware v1.5+.
        """
        r = self._query(0xB1, 4)
        return tuple(r) if r is not None and len(r) == 4 else None

    # -- low level -------------------------------------------------------------

    # Commands whose effect must come back after a replug (see _remember).
    _FRAME_OPS = (0x00, 0x01, 0x04, 0x10, 0x20,     # 8x: off, all, all pixels, set_led, preset
                  0x11, 0x14, 0x18, 0x21)           # 16x: all, all pixels, set_led, preset
    _PIXEL_OPS = (0x02, 0x12)                       # set_pixel (8x, 16x)
    _BRIGHT_OP = 0x03

    def _send(self, data):
        """Raw bulk OUT to the CDC data endpoint (no CDC line-coding needed).
        Returns True when the module took it, False when it is gone or the
        transfer failed. Never raises: an unplugged module must not crash a
        product (DEV-319)."""
        data = bytes(data)
        self._remember(data)
        if not self._present and not self._reconnect():
            self._stats["dropped"] += 1
            return False
        # DEV-303: one failed write is retried once before it counts as lost. A
        # transient USBError (cheap bus-powered hubs, DEV-190) then costs one
        # frame at most; _fail() has already waited the TinyUSB back-off. If the
        # failure marked the module gone, the retry first looks for it again.
        for attempt in (0, 1):
            try:
                self._dev.write(self._EP_OUT, data, timeout=1000)
            except Exception as e:
                self._fail(e)
                if attempt or not (self._present or self._reconnect_now()):
                    return False
                continue
            self._err_run = 0
            if attempt:
                self._stats["retried"] += 1
            return True
        return False

    def _reconnect_now(self):
        """The retry path: look for the module right now (ignores the rate limit once)."""
        self._next_find = 0.0
        return self._reconnect()

    def _query(self, cmd, n, timeout=300):
        """Send a one-byte query and read up to `n` reply bytes. Returns the
        bytes read (possibly fewer than n), or None on error/timeout/gone."""
        if not self._send((cmd,)):
            return None
        try:
            buf = bytearray(n)
            got = self._dev.read(self._EP_IN, buf, timeout=timeout)
            return bytes(buf[:got])
        except Exception as e:
            self._fail(e)
            return None

    def _fail(self, e):
        """Count a failed transfer; the _GONE_AFTER-th in a row marks the module gone."""
        self._stats["errors"] += 1
        self._err_run += 1
        if self._present and self._err_run >= self._GONE_AFTER:
            self._present = False
            self._dev = None
            self._stats["gone"] += 1
            self._gone_at = time.monotonic()
            self._next_find = time.monotonic() + self._REFIND_S
            _print("[usb] %s gone after %d failed transfers (%r)"
                   % (self._uid_hex or self.__class__.__name__, self._err_run, e))
        else:
            time.sleep(self._ERR_BACKOFF_S)

    def _remember(self, data):
        """Keep the last state-setting commands so a replugged (dark) module can be
        brought back to what the product last showed. A whole-ring command
        replaces everything except the brightness; set_pixel / set_led on one LED
        is kept per LED; timed set_led (auto-off) is not replayed."""
        if not data:
            return
        op = data[0]
        if op in (0x10, 0x18):
            if data[-1] or data[-2]:
                return                          # timed: it has (or will have) ended
            if data[1] != 0xFF:
                key = ("px", data[1])
            else:
                key = "frame"
        elif op in self._FRAME_OPS:
            key = "frame"
        elif op in self._PIXEL_OPS:
            key = ("px", data[1])
        elif op == self._BRIGHT_OP:
            key = "bright"
        else:
            return                              # queries, show(), identity
        if key == "frame":
            self._replay = [kv for kv in self._replay if kv[0] == "bright"]
        else:
            self._replay = [kv for kv in self._replay if kv[0] != key]
        self._replay.append((key, data))

    def _reconnect(self):
        """Look for this module again (rate-limited). True when it is back."""
        now = time.monotonic()
        if now < self._next_find:
            return False
        self._next_find = now + self._REFIND_S
        try:
            devs = list(usb.core.find(find_all=True))
        except Exception:
            return False
        stale = False
        for d in devs:
            try:
                if d.idVendor != NOKNOK_VID or d.idProduct != APP_PID:
                    continue
            except Exception:
                continue
            if self._uid_hex is not None:
                try:
                    s = d.serial_number
                except Exception:
                    stale = True        # listed but unreadable: see _cycle_port()
                    continue
                if not s or s.lower() != self._uid_hex:
                    continue
            key = self._uid_hex or ("pid:%04x" % APP_PID)
            _claim(key, d)          # DEV-385: the old Device closes its endpoints first
            try:
                d.set_configuration()
            except Exception:
                pass
            if _probe_type(d) != self.MODULE_TYPE:
                _release(key, d)
                continue
            self._dev = d
            self._present = True
            self._err_run = 0
            self._stats["reconnects"] += 1
            for _key, cmd in self._replay:
                try:
                    d.write(self._EP_OUT, cmd, timeout=1000)
                except Exception:
                    pass
            _print("[usb] %s back (reconnect #%d, %d command(s) replayed)"
                   % (self._uid_hex or self.__class__.__name__,
                      self._stats["reconnects"], len(self._replay)))
            return True
        if stale and now - self._gone_at >= _STALE_AFTER_S and _cycle_port():
            self._stats["port_cycles"] += 1
        return False

    @property
    def present(self):
        """False while the module is unplugged (between 'gone' and 'back')."""
        return self._present

    def usb_stats(self):
        """Hot-plug counters: errors (failed transfers), gone, reconnects, dropped
        (commands not sent while the module was away), present."""
        d = dict(self._stats)
        d["present"] = self._present
        return d


class NoknokLEDs16(NoknokLEDs):
    """
    Driver for the noknok LEDs 16x module (16x SK6812 RGBW) over USB.

    Same API as NoknokLEDs (8x), so code written for the 8x ring runs here too,
    plus a white channel and a status read:

        leds.set_all(255, 120, 0)              # all amber (white off)
        leds.set_all(0, 0, 0, w=255)           # neutral white from the white die
        leds.set_pixel(12, 0, 0, 255, w=40)    # inner LED 12: blue + a bit of white
        leds.set_all_pixels([(255, 0, 0, 0)] * 12 + [(0, 0, 0, 255)] * 4)
        leds.play_preset(leds.PRESET_SUNDOWN, speed=30, w=255)   # 30-min white fade
        leds.temperature()                     # -> 42.6  (chip temperature, deg C)
        leds.status()                          # -> dict, see status()

    LED layout: 0-11 = outer ring clockwise, 12-15 = the 4 inner LEDs
    anti-clockwise (looking at the LED side). Every colour call takes an
    optional w= (white die, 0-255); leave it out and the call behaves exactly
    like the 8x (white off). Needs firmware 2.2.0+ (the 0x06 type byte).
    Protocol: module-usb-led-16x/firmware/readme.md.
    """

    LED_COUNT   = 16
    MODULE_TYPE = 0x06

    # -- LED control (RGBW) ----------------------------------------------------

    def set_all(self, r, g, b, w=0):
        """Set all 16 LEDs to one colour. R, G, B, W each 0-255."""
        self._send((0x11, _clamp(r), _clamp(g), _clamp(b), _clamp(w)))

    def set_pixel(self, index, r, g, b, w=0):
        """Set a single LED (0-15) to a colour."""
        self._send((0x12, int(index) & 0xFF, _clamp(r), _clamp(g), _clamp(b), _clamp(w)))

    def fill(self, hex_color, w=0):
        """Set all LEDs to a 24-bit hex colour (+ optional white), e.g. fill(0xFF8800)."""
        self.set_all((hex_color >> 16) & 0xFF, (hex_color >> 8) & 0xFF,
                     hex_color & 0xFF, w)

    def white(self, level=255):
        """All LEDs pure white from the white die only (0-255). Cooler and more
        efficient than mixing R+G+B."""
        self.set_all(0, 0, 0, level)

    def set_all_pixels(self, pixels):
        """
        Set all 16 LEDs at once. `pixels` is an iterable of up to 16 tuples,
        either (r, g, b) or (r, g, b, w); missing LEDs are turned off.
        """
        data = bytearray((0x14,))
        for px in list(pixels)[:self.LED_COUNT]:
            w = px[3] if len(px) > 3 else 0
            data += bytes((_clamp(px[0]), _clamp(px[1]), _clamp(px[2]), _clamp(w)))
        while len(data) < 1 + self.LED_COUNT * 4:
            data += b"\x00\x00\x00\x00"
        self._send(data)

    def set_led(self, index, r, g, b, brightness=255, duration_ms=0, w=0):
        """Like NoknokLEDs.set_led() (index 0-15 or 0xFF/"all"), plus white."""
        idx = 0xFF if index == "all" else (int(index) & 0xFF)
        d = int(duration_ms) & 0xFFFF
        self._send((0x18, idx, _clamp(r), _clamp(g), _clamp(b), _clamp(w),
                    _clamp(brightness), d & 0xFF, (d >> 8) & 0xFF))

    def play_preset(self, preset, speed=0, r=0, g=0, b=0, w=0):
        """Like NoknokLEDs.play_preset() (same presets, same SUNDOWN minutes
        rule), plus a white base colour - e.g. sundown in warm white."""
        self._send((0x21, int(preset) & 0xFF, int(speed) & 0xFF,
                    _clamp(r), _clamp(g), _clamp(b), _clamp(w)))

    def role_cue(self, on=True):
        """Role-assignment cue: white die only (bright, but half the current of
        R+G+B white). on=False clears it."""
        if on:
            self.white(255)
        else:
            self.off()

    # -- status (power governor + temperature, firmware 2.1+) -------------------

    # 0x30 GET_STATUS reply, layout v1 (16 bytes, little-endian):
    #   u8 version | i16 temp 0.1 C | u16 VBUS mV | u16 CC1 mV | u16 CC2 mV |
    #   u16 LED budget mA | u16 est. LED mA | u8 flags | u8 thermal % | u8 VBUS %
    _STATUS_FMT = "<BhHHHHHBBB"

    def status(self):
        """
        Read the module's power/temperature status (GET_STATUS 0x30). Returns a
        dict, or None if the module didn't answer:

            temp_c        chip (die) temperature, deg C (NOT housing/air)
            vbus_mv       USB supply voltage, mV
            cc1_mv/cc2_mv USB-C CC pin voltages (tell the source's current limit)
            budget_ma     LED current budget (0 = LED power cut)
            led_ma        estimated LED current of what is shown now
            led_power     LED rail on
            thermal_cut   LED power cut because the chip is too hot
            vbus_cut      LED power cut because VBUS sagged too low
            factory_cal   temperature uses the factory calibration word
            thermal_pct   thermal dimming factor (100 = not dimmed)
            vbus_pct      VBUS dimming factor (100 = not dimmed)
            limited       True when heat is limiting the LEDs (cut or < 100 %)
            layout        reply layout version (1)

        Cheap (one USB round trip): fine every few seconds, not every frame.
        """
        raw = self._query(0x30, 16)
        if raw is None or len(raw) < 16:
            return None
        (layout, temp, vbus, cc1, cc2, budget, led_ma,
         flags, therm, vbus_pct) = struct.unpack(self._STATUS_FMT, raw)
        # Layout v1 is the stable promise; a later layout may only APPEND bytes,
        # so the first 16 still parse the same way.
        return {
            "layout":      layout,
            "temp_c":      round(temp / 10, 1),
            "vbus_mv":     vbus,
            "cc1_mv":      cc1,
            "cc2_mv":      cc2,
            "budget_ma":   budget,
            "led_ma":      led_ma,
            "led_power":   bool(flags & 0x01),
            "thermal_cut": bool(flags & 0x02),
            "vbus_cut":    bool(flags & 0x04),
            "factory_cal": bool(flags & 0x08),
            "thermal_pct": therm,
            "vbus_pct":    vbus_pct,
            "limited":     bool(flags & 0x02) or therm < 100,
        }

    def temperature(self):
        """Chip temperature in deg C (one decimal), or None if no answer."""
        s = self.status()
        return s["temp_c"] if s else None


def _probe_type(dev, timeout=300):
    """
    Ask a noknok USB app its module type: send 0xF0, expect [0x4E, 0x4E, type].
    Returns the type byte, or None if the device didn't answer (yet) or answered
    something that isn't a noknok identity reply.

    Asked up to _SYNC_TRIES times on the SAME Device object (DEV-385): when
    endpoints are closed and opened again (a deinit(), or a soft reload of the
    brain) the host restarts the USB data toggle and the module does not, so the
    first OUT packet and then the first reply are silently dropped. The third
    try gets through. Never deinit() between these tries: that starts it again.
    """
    buf = bytearray(3)
    for _ in range(_SYNC_TRIES):
        try:
            dev.write(NoknokLEDs._EP_OUT, b"\xF0", timeout=1000)
            n = dev.read(NoknokLEDs._EP_IN, buf, timeout=timeout)
        except Exception:
            continue
        if n == 3 and buf[0] == 0x4E and buf[1] == 0x4E:
            return buf[2]
    return None


def _sync_bootloader(dev):
    """DEV-385: the same data-toggle sync for a module in its bootloader, before
    a command that must not get lost (ERASE, WRITE, ...). STATUS (0x03) changes
    nothing and every bootloader answers it with [state, err]."""
    buf = bytearray(2)
    for _ in range(_SYNC_TRIES):
        try:
            dev.write(NoknokLEDs._EP_OUT, b"\x03", timeout=1000)
            if dev.read(NoknokLEDs._EP_IN, buf, timeout=300) == 2:
                return True
        except Exception:
            pass
    return False


# Module type byte (0xF0 reply) -> (driver class, type_name). Add future USB
# modules here. NOT keyed by PID: every noknok USB app shares PID 0x4E4E.
_USB_TYPES = {
    NoknokLEDs.MODULE_TYPE:   (NoknokLEDs,   "noknokleds"),     # 0x04 LEDs 8x
    NoknokLEDs16.MODULE_TYPE: (NoknokLEDs16, "noknokleds16"),   # 0x06 LEDs 16x
}

APP_PID = 0x4E4E   # every noknok USB application (the bootloader is 0x4E42)
BL_PID  = 0x4E42   # the noknok USB bootloader (same chip-UID serial as the app)
_SYNC_TRIES = 4    # DEV-385: see _probe_type (3 are needed after a reopen, 1 spare)

_host_port = None

# Serials (lower-case) of the noknok USB modules the last discover() saw sitting
# in their bootloader (PID 4E42). discover() does not return them (they have no
# driver), but the Conductor's USB firmware pass flashes them (DEV-133): this is
# how a module left in its bootloader by an update gets its app back.
last_bootloaders = []

# DEV-303: a cheap hub can drop its devices in a way the PIO-USB host never notices
# (bench 4 Dec, rev 1.0 PicoHub): they stay LISTED by usb.core.find() but every read
# fails, so a gone module is never found again. Only a power cycle of the USB port
# (PicoHub J2) clears that. The Conductor hands a function for it here when it has a
# PicoHub; a module gone for _STALE_AFTER_S whose re-find sees such a stale entry
# calls it, at most once per _CYCLE_EVERY_S for all modules. A module that was really
# unplugged is not listed at all, so it never cycles the port (other modules on it
# would blink).
_port_cycler = None
_last_cycle = None
_STALE_AFTER_S = 3.0
_CYCLE_EVERY_S = 30.0

def set_port_cycler(fn):
    """fn() power-cycles the USB host port (None = no way to, the default)."""
    global _port_cycler
    _port_cycler = fn

def _cycle_port():
    """Power-cycle the USB port if allowed now. True when it was done."""
    global _last_cycle
    now = time.monotonic()
    if _port_cycler is None or (_last_cycle is not None and now - _last_cycle < _CYCLE_EVERY_S):
        return False
    _last_cycle = now
    _print("[usb] stale USB device entry: power-cycling the USB port")
    try:
        _port_cycler()
    except Exception as e:
        _print("[usb] port cycle failed: %r" % (e,))
        return False
    return True


def available():
    """True if this CircuitPython build has USB host support (usb.core + usb_host).
    Lets the Conductor skip USB enumeration cleanly on I2C-only builds."""
    return _USB_OK


def raw_devices(limit=6):
    """DEV-484: every device the USB host lists now, noknok or not: [{"vid", "pid", "serial"}] (hex, lower case).
    None while the host port was never started. Reads only descriptors (about 6 ms per device on a Pico 2 W), opens no
    endpoint, so the drivers in use are not disturbed. serial None = listed, but it does not answer (or has none)."""
    if not _USB_OK or _host_port is None:
        return None
    out = []
    for d in usb.core.find(find_all=True):
        if len(out) >= limit:
            break
        try:
            row = {"vid": "%04x" % d.idVendor, "pid": "%04x" % d.idProduct, "serial": None}
        except Exception:
            continue
        try:
            row["serial"] = (d.serial_number or "").lower()[:32] or None
        except Exception:
            pass
        out.append(row)
    return out


def ensure_host_port(dp=None, dm=None):
    """Bring up the brain's USB host port once (idempotent). Returns the Port.
    DEV-320: through the noknok_board shim (PIO-USB on the Pico, the port boot.py
    made a host on the ESP32-S3); plain usb_host.Port() without noknok_board."""
    global _host_port
    if not _USB_OK:
        raise RuntimeError(
            "usb.core / usb_host not available - need a CircuitPython build with "
            "USB host support.")
    if _host_port is None:
        dp, dm = dp or DEFAULT_DP, dm or DEFAULT_DM
        if dp is None or dm is None:
            raise RuntimeError(
                "USB host pins not set: add NOKNOK_USB_DP / NOKNOK_USB_DM to settings.toml")
        try:
            import noknok_board
        except ImportError:
            noknok_board = None
        if noknok_board is not None:
            _host_port = noknok_board.usb_host_port(dp, dm)   # explains its own errors
            return _host_port
        try:
            _host_port = usb_host.Port(dp, dm)
        except RuntimeError as e:
            # ESP32-S2/S3: the one USB controller is a device unless boot.py made
            # it a host (DEV-319). boot.py does that when NOKNOK_USB_DP/DM are set.
            raise RuntimeError("USB host port not available (%s). On an ESP32-S3 "
                               "brain boot.py must start it: check NOKNOK_USB_DP / "
                               "NOKNOK_USB_DM and power-cycle." % e)
    return _host_port


def discover(dp=None, dm=None, settle_sec=3, max_sec=20, empty_grace=6, expected=None):
    """
    Bring up the USB host port and discover every noknok USB module on the bus.
    Returns a list of (serial_hex_lower, type_name, module_instance) - empty if
    no USB modules are connected (e.g. an I2C-only assembly), so the caller skips
    USB cleanly.

    Modules enumerate sequentially through a hub (~3 s each). Timing:
      - wait up to `empty_grace` s for the FIRST module to appear; if none does,
        assume there are no USB modules and stop (fast skip for I2C-only setups);
      - once at least one is found, stop `settle_sec` s after the last NEW module;
      - hard cap at `max_sec` s.
    Each module's serial (chip-UID hex) is the stable identity; the Conductor
    keys its registry by it, exactly like an I2C UID.

    `expected` (DEV-388): the serials of the active set. Given, discovery stops as
    soon as every expected serial has been found; an empty set means one find()
    pass and return (no empty_grace wait). None = the timing above.
    """
    global last_bootloaders
    ensure_host_port(dp, dm)
    found = {}                          # serial(lower) -> (type_name, module)
    skipped = set()                     # serials that answered an unknown type
    in_bl = set()                       # serials seen in their bootloader (PID 4E42)
    start = time.monotonic()
    last_new = None
    while True:
        now = time.monotonic()
        if now - start >= max_sec:
            break
        if last_new is None:
            if now - start >= empty_grace:
                break                   # nothing appeared -> no USB modules
        elif now - last_new >= settle_sec:
            break                       # found some, settled
        for d in usb.core.find(find_all=True):
            try:
                if d.idVendor != NOKNOK_VID:
                    continue            # not ours
                if d.idProduct == BL_PID:
                    s = d.serial_number         # same chip-UID serial as its app
                    if s:
                        in_bl.add(s.lower())
                    continue            # no driver; the USB firmware pass handles it
                if d.idProduct != APP_PID:
                    continue
            except Exception:
                continue
            try:
                serial = d.serial_number
            except Exception:
                serial = None
            if not serial:
                continue
            key = serial.lower()
            if key in found or key in skipped:
                continue
            # DEV-385: a module an earlier discover() already bound keeps its
            # Device object (the old driver objects stay valid and nothing new
            # opens endpoints). Only when that one no longer answers is it
            # replaced - and deinit()ed before the new one does any transfer.
            old = _owner(key)
            mtype = _probe_type(old) if old is not None else None
            if mtype is not None:
                d = old
            else:
                _claim(key, d)
                try:
                    d.set_configuration()
                except Exception:
                    pass
                # The type byte picks the driver (the PID can't - it's shared).
                mtype = _probe_type(d)
            if mtype is None:
                _release(key, d)
                continue                # no answer yet - retried on the next pass
            entry = _USB_TYPES.get(mtype)
            if entry is None:
                _print("  USB module %s: unknown module type 0x%02X - skipped "
                      "(newer module than this noknok_usb.py?)" % (key, mtype))
                skipped.add(key)
                continue
            cls, type_name = entry
            mod = cls(d)
            mod._uid_hex = key
            v = mod.version()
            if v:
                mod.protocol_version = v[0]
                mod.firmware_version = "%d.%d.%d" % (v[1], v[2], v[3])
            found[key] = (type_name, mod)
            last_new = now
        if expected is not None and set(expected) <= set(found):
            break                       # DEV-388: every expected module is here
        time.sleep(0.3)
    last_bootloaders = sorted(in_bl)
    return [(k, t, m) for k, (t, m) in found.items()]


# ============================================================================
# USB OTA flasher — re-flash a noknok USB module's application over USB via the
# noknok USB bootloader (module-USB-bootloader). The USB counterpart of the I2C
# ModuleFlasher (module_flasher.py); the flow mirrors it deliberately.
#
# ONE fundamental difference from I2C: the module's USB PID CHANGES across the
# OTA, so the device re-enumerates and the old usb.core handle goes stale:
#
#     app (PID 4E4E) --0xB0--> bootloader (PID 4E42) --flash+BOOT--> app (4E4E)
#
# The I2C flasher holds one bus for the whole flow; this one cannot hold one
# device handle. Instead it RE-FINDS the device (usb.core.find again) at every
# transition, matching the module's chip-UID SERIAL — which the bootloader
# reports identically to the app — so the right physical module is targeted even
# with several USB modules on the bus.
#
# The .bin you pass is the OFFSET-LINKED application image (linked at 0x2000 via
# app.ld) — exactly what `make build` produces in module-usb-led/firmware/src.
#
# Bootloader CDC protocol (host waits for each [state, err] reply on EP 0x83):
#   0x01 ERASE                      app region + metadata
#   0x02 WRITE n <n bytes>          one chunk (n <= 32)
#   0x03 READ_STATUS                -> [state, err]
#   0x04 VERIFY crc32(4 LE)         -> writes the validity marker; state==READY
#   0x05 BOOT                       jump to the app (no reply; device resets)
#   state: 0 IDLE 1 BUSY 2 READY 3 ERROR ; err: 0 ok, 5 CRC mismatch, 6 region
# Bootloader 2.0.0 (flash layout 4: frozen stage-0 + self-updating stage-1, DEV-237):
#   0xB1 GET_VERSION                -> [proto, major, minor, patch, layout] (5 bytes;
#                                      1.x ignores it: no reply at all)
#   0x06 VERIFY_STAGE1 crc32(4 LE)  -> arms stage-0 to install the staged stage-1 at
#                                      the next BOOT; err 8 = not a V203 layout-4
#                                      stage-1, err 4 = too big for the stage-1 region
#   BOOT with no valid app stays in the bootloader (err 6); 1.x jumped blind.
#
# A running app is flipped into the bootloader with CDC command 0xB0.
# CRC32 = zlib (poly 0xEDB88320, init/final 0xFFFFFFFF) to match the bootloader.
# ============================================================================


def crc32(data):
    """zlib CRC32 (poly 0xEDB88320). Matches the bootloader and binascii.crc32."""
    # DEV-209: a noknok_fetch.CachedImage (file-backed, read page by page) supports
    # slices only; its CRC32 was already streamed and checked against the sidecar.
    known = getattr(data, "known_crc32", None)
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


class UsbFlashError(Exception):
    pass


class UsbModuleFlasher:
    """
    OTA flasher for noknok USB modules over the noknok USB bootloader.

        from noknok_usb import UsbModuleFlasher
        f = UsbModuleFlasher()                       # brings up the host port
        with open("noknok_leds.bin", "rb") as fh:
            f.flash(fh.read())                       # auto: app->0xB0->BL or blank BL

    Pass `serial=` (a module's chip-UID hex, lower-case) to target ONE specific
    module when several USB modules are on the bus.
    """

    PID_APP        = 0x4E4E
    PID_BOOTLOADER = 0x4E42
    APP_CMD_ENTER  = 0xB0     # CDC command: app resets into the bootloader

    CMD_ERASE   = 0x01
    CMD_WRITE   = 0x02
    CMD_STATUS  = 0x03
    CMD_VERIFY  = 0x04
    CMD_BOOT    = 0x05
    CMD_VERIFY_STAGE1 = 0x06  # bootloader >= 2.0.0 (layout 4)
    CMD_GET_VERSION   = 0xB1  # bootloader >= 2.0.0; 1.x does not answer

    ST_IDLE, ST_BUSY, ST_READY, ST_ERROR = 0, 1, 2, 3
    CHUNK = 32                # bootloader WRITE accepts up to 32 bytes per chunk

    _EP_OUT = 0x02            # CDC data OUT (host -> module: commands)
    _EP_IN  = 0x83            # CDC data IN  (module -> host: [state, err])

    _ERRMSG = {0: "none", 4: "image too big for the stage-1 region", 5: "CRC mismatch",
               6: "region overflow / no valid app",
               8: "wrong image (not a stage-1 for this chip and layout)"}

    def __init__(self, dp=None, dm=None):
        ensure_host_port(dp, dm)     # raises if this build has no USB host support
        self._dp, self._dm = dp, dm

    # ── device discovery (re-run at every PID transition) ────────────────────
    def _find(self, pid, serial=None):
        """Return the configured usb.core device for (NOKNOK_VID, pid), optionally
        matching a chip-UID serial, or None. set_configuration() is idempotent."""
        for d in usb.core.find(find_all=True):
            try:
                if d.idVendor != NOKNOK_VID or d.idProduct != pid:
                    continue
                if serial is not None:
                    s = d.serial_number
                    if not s or s.lower() != serial.lower():
                        continue
            except Exception:
                continue
            # DEV-385: app and bootloader report the same serial, so one key per
            # module: whichever is used now owns the endpoints, the other closes.
            try:
                key = d.serial_number.lower()
            except Exception:
                key = "pid:%04x" % pid
            _claim(key, d)
            try:
                d.set_configuration()
            except Exception:
                pass        # usually already configured by the host stack
            # DEV-385: the caller's first command (0xB0, ERASE) must arrive.
            if pid == self.PID_BOOTLOADER:
                _sync_bootloader(d)
            else:
                _probe_type(d)
            return d
        return None

    def _wait_for(self, pid, serial=None, timeout=8.0):
        """Poll the bus until the device with `pid` (re-)appears. The PIO-USB host
        re-enumeration after a PID change is the known risk this loop rides out."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            d = self._find(pid, serial)
            if d is not None:
                return d
            time.sleep(0.25)
        return None

    # ── low-level CDC helpers ────────────────────────────────────────────────
    def _send(self, dev, data):
        dev.write(self._EP_OUT, bytes(data), timeout=1000)

    def _read_status(self, dev, timeout=3000):
        """Read the 2-byte [state, err] reply, or None on timeout. `timeout` ms."""
        buf = bytearray(2)
        try:
            n = dev.read(self._EP_IN, buf, timeout=timeout)
        except Exception:
            return None
        if n < 2:
            return None
        return buf[0], buf[1]

    def _check(self, st, what):
        if st is None:
            raise UsbFlashError("%s: no reply from bootloader" % what)
        state, err = st
        if err != 0:
            raise UsbFlashError("%s: bootloader error %s (code %d, state %d)"
                                % (what, self._ERRMSG.get(err, "unknown"), err, state))
        return state

    # ── high-level steps ─────────────────────────────────────────────────────
    def present(self, serial=None):
        """True if a noknok USB bootloader (PID 4E42) is on the bus."""
        return self._find(self.PID_BOOTLOADER, serial) is not None

    def request_bootloader(self, serial):
        """Send 0xB0 to the running app with this serial and do NOT wait for the
        bootloader to appear (DEV-133). The Pico PIO-USB host does not reliably
        see a device re-enumerate within one host session (DEV-45), so the
        caller hard-resets the brain and flashes the module on the next boot,
        when a fresh host finds it at PID 4E42. Returns True if the app was found
        and the command was sent. The bootloader has no timeout: the module waits
        there until it is flashed or loses power."""
        app = self._find(self.PID_APP, serial)
        if app is None:
            return False
        try:
            self._send(app, [self.APP_CMD_ENTER])
        except Exception:
            pass        # the module resets immediately; the write need not complete
        return True

    def enter_bootloader(self, serial=None, timeout=8.0):
        """Flip a running app into the bootloader: find it (PID 4E4E), send 0xB0,
        then re-find it as the bootloader (PID 4E42). Returns the bootloader dev."""
        app = self._find(self.PID_APP, serial)
        if app is None:
            raise UsbFlashError("running app (PID 4E4E) not found to enter bootloader")
        # Lock onto this module's serial so we re-find the SAME physical module
        # after it resets (matters when several USB modules are present).
        if serial is None:
            try:
                serial = (app.serial_number or "").lower() or None
            except Exception:
                serial = None
        try:
            self._send(app, [self.APP_CMD_ENTER])
        except Exception:
            pass        # the module resets immediately; the write need not complete
        bl = self._wait_for(self.PID_BOOTLOADER, serial, timeout=timeout)
        if bl is None:
            raise UsbFlashError("bootloader (PID 4E42) did not appear after 0xB0")
        return bl, serial

    def erase(self, bl):
        self._send(bl, [self.CMD_ERASE])
        self._check(self._read_status(bl, timeout=3000), "ERASE")   # ~300 ms+

    def write_chunk(self, bl, data):
        n = len(data)
        self._send(bl, bytes([self.CMD_WRITE, n]) + bytes(data))
        self._check(self._read_status(bl, timeout=1000), "WRITE")

    def verify(self, bl, crc):
        """VERIFY is crc32 only (4 LE) — unlike I2C, no length field; the
        bootloader knows app_len from the bytes written. state must be READY."""
        pkt = bytes([self.CMD_VERIFY,
                     crc & 0xFF, (crc >> 8) & 0xFF,
                     (crc >> 16) & 0xFF, (crc >> 24) & 0xFF])
        self._send(bl, pkt)
        state = self._check(self._read_status(bl, timeout=3000), "VERIFY")
        if state != self.ST_READY:
            raise UsbFlashError("VERIFY: app not accepted (state %d, expected READY)"
                                % state)

    def boot(self, bl):
        """Jump to the freshly-flashed app. No reply — the module resets and
        re-enumerates back to the application PID (4E4E)."""
        try:
            self._send(bl, [self.CMD_BOOT])
        except Exception:
            pass        # device resets into the app; the write need not complete

    # ── bootloader self-update (layout 4, DEV-237 / DEV-298) ─────────────────
    # These work on a module that is ALREADY in its bootloader (PID 4E42). On the
    # Pico the brain never waits for a re-enumeration (DEV-45/DEV-133): the
    # Conductor's usb_fw_pass() calls them on the boot after the 0xB0, and the
    # brain hard-resets afterwards.
    def _bootloader(self, serial):
        bl = self._find(self.PID_BOOTLOADER, serial)
        if bl is None:
            raise UsbFlashError("bootloader (PID 4E42) %s not on the bus" % (serial or ""))
        return bl

    def _drain(self, dev):
        """Drop any reply bytes still queued (e.g. a late 0xB1 answer), so the
        next [state, err] read belongs to the next command."""
        buf = bytearray(8)
        for _ in range(4):
            try:
                if dev.read(self._EP_IN, buf, timeout=50) <= 0:
                    return
            except Exception:
                return

    def get_version(self, serial=None, tries=3):
        """0xB1 GET_VERSION -> (proto, major, minor, patch, layout), or None for
        a bootloader 1.x (it ignores 0xB1). Asked up to `tries` times: right after
        the bootloader enumerates the first read can come back empty (DEV-237
        bench, 26 Nov 2026), and one miss must not read as "1.x"."""
        bl = self._bootloader(serial)
        buf = bytearray(5)
        for i in range(tries):
            try:
                self._send(bl, [self.CMD_GET_VERSION])
                n = bl.read(self._EP_IN, buf, timeout=500)
            except Exception:
                n = 0
            if n == 5:
                return tuple(buf)
            time.sleep(0.2)
        return None

    def flash_stage1(self, data, serial=None, progress=None):
        """Install a new stage-1 bootloader on a module in its bootloader (2.0.0+):
        ERASE -> WRITE xN -> 0x06 VERIFY_STAGE1 -> BOOT. The image is staged in the
        app region (so the app is gone afterwards); BOOT resets the module, the
        frozen stage-0 copies the new stage-1 into place and the module comes back
        IN ITS BOOTLOADER, without an app: push the app next. No wait here (the
        Pico host will not see it re-enumerate). Raises UsbFlashError on any
        refusal; the module then stays in its (old) bootloader, nothing armed."""
        total = len(data)
        if total == 0:
            raise UsbFlashError("empty stage-1 image")
        bl = self._bootloader(serial)
        self._drain(bl)
        self.erase(bl)
        off = 0
        while off < total:
            self.write_chunk(bl, data[off:off + self.CHUNK])
            off += self.CHUNK
            if progress:
                progress(min(off, total), total)
        crc = crc32(data)
        self._send(bl, bytes([self.CMD_VERIFY_STAGE1, crc & 0xFF, (crc >> 8) & 0xFF,
                              (crc >> 16) & 0xFF, (crc >> 24) & 0xFF]))
        state = self._check(self._read_status(bl, timeout=3000), "VERIFY_STAGE1")
        if state != self.ST_READY:
            raise UsbFlashError("VERIFY_STAGE1: not armed (state %d, expected READY)" % state)
        self.boot(bl)
        return True

    def boot_only(self, serial=None):
        """Leave the bootloader without writing anything (after a version read).
        With a valid app the module starts it; a 2.0.0 bootloader without one
        stays put (err 6) and the next boot's rescue pushes the app."""
        self.boot(self._bootloader(serial))
        return True

    # ── orchestration (mirrors module_flasher.ModuleFlasher.flash) ───────────
    def flash(self, data, serial=None, progress=None, confirm_app=True):
        """
        Flash an offset-linked app image (bytes) to a noknok USB module.

        serial      : chip-UID hex of the target module; None = first one found.
        progress    : optional callback(done_bytes, total_bytes).
        confirm_app : after BOOT, wait for the module to re-enumerate as the app
                      (PID 4E4E) and return its usb.core device (or None). Set
                      False to skip the wait.

        Returns the re-enumerated app device if confirm_app, else True.
        """
        total = len(data)
        if total == 0:
            raise UsbFlashError("empty image")

        # 1. Get to the bootloader (directly if already there, else via 0xB0).
        bl = self._find(self.PID_BOOTLOADER, serial)
        if bl is None:
            bl, serial = self.enter_bootloader(serial)
        elif serial is None:
            try:
                serial = (bl.serial_number or "").lower() or None
            except Exception:
                serial = None
        time.sleep(0.2)
        self._drain(bl)               # a late 0xB1 reply must not pose as ERASE's status

        # 2. Erase.
        self.erase(bl)

        # 3. Stream the image in <=32-byte chunks.
        off = 0
        while off < total:
            self.write_chunk(bl, data[off:off + self.CHUNK])
            off += self.CHUNK
            if progress:
                progress(min(off, total), total)

        # 4. Verify (writes the validity marker only on a CRC match).
        self.verify(bl, crc32(data))

        # 5. Boot into the app.
        self.boot(bl)

        if confirm_app:
            return self._wait_for(self.PID_APP, serial, timeout=8.0)
        return True
