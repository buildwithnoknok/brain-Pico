# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# noknok_ble.py - Device Protocol v1 over Bluetooth LE: the BLE setup carrier (DEV-274).
#
# A second CARRIER for the existing noknok_rpc Dispatcher, next to the HTTP carrier:
# the same JSON ops (hello, wifi.scan, provision, ...) travel over the Nordic UART
# Service (NUS) instead of POST /rpc. Framing: one JSON object per line ("\n"-terminated)
# in both directions; replies are split into notification chunks here and re-joined by
# the app at the "\n".
#
# Only boards whose CircuitPython has native _bleio (ESP32-S3: yes; Pico W / Pico 2 W:
# no) can use it. available() decides at runtime, so ONE codebase serves both brain
# types: BLE where present, the setup hotspot everywhere.
#
# Security (wire format: noknok_ble_session.py; review: DEV-277):
# - A new link always starts in plaintext. Only PLAINTEXT_OPS (hello) and the handshake
#   session.start are answered in plaintext. EVERY other op (provision, factory_reset,
#   reboot, settings.*, roles.*, wifi.scan ...) needs the encrypted session.
#   (Re-implementation of PR #4, which refused only `provision` in plaintext.)
#   Plaintext hello is dispatched without its args (no DEV-141 ack outside the session).
# - The session key includes the setup code (PoP). A wrong code is only seen at the
#   first frame (bad MAC): the link is dropped and the next session.start is refused for
#   a growing lockout (2, 4, 8 ... 60 s), so an attacker posing as the APP needs days for
#   a 4-digit code. NOT so an attacker posing as the BRAIN (fake advert): it gets the real
#   app's first frame and tests every short code offline in milliseconds. The lockout does
#   not protect the code against that; see noknok_ble_session.py and DEV-277.
# - push() sends an unsolicited, encrypted event line (no "id", has "event") to an app
#   with an open session: the brain uses it to report the Wi-Fi join result, including
#   "connected" just before its reset (DEV-274 design point from the PR #4 bench).
#
# Rules from the exploration bench (Jira DEV-274 comments, Nov 2026):
# - NEVER disable the adapter (`_bleio.adapter.enabled = False` + soft reload hard-faults
#   CP 11 as soon as a characteristic exists). stop() only stops advertising.
# - A central that goes quiet keeps the link forever and blocks setup for everyone:
#   drop it after IDLE_S without a byte.
# - BluetoothError from the stack is reported to the caller (poll raises); the caller
#   resets the brain when the stack stays dead (noknok_main._serve_setup).

import json
import time

__version__ = "2.0.1"      # 2.0.1: DEV-493, odd args in session.start get an answer. 2.0.0: wire format v2 (CTR IV layout, label noknok-ble-v2), DEV-277

PLAINTEXT_OPS = ("hello",)   # everything else needs the encrypted session

MAX_REQUEST = 2048          # bytes of one request line; longer = protocol error
CHUNK = 20                  # safe notification payload for the default ATT MTU (23)
IDLE_S = 120                # seconds without app traffic before the brain drops the link
LOCK_MAX_S = 60             # longest lockout after wrong setup codes


def available():
    """True when this CircuitPython build has a usable native BLE adapter."""
    try:
        import _bleio
        return _bleio.adapter is not None
    except Exception:
        return False


class BleCarrier:
    """poll()-driven like noknok_rpc's HTTP carrier: call poll() from the service loop."""

    def __init__(self, disp, name, logfn=print, pop=b""):
        from adafruit_ble import BLERadio
        from adafruit_ble.advertising import Advertisement
        from adafruit_ble.advertising.standard import ProvideServicesAdvertisement
        from adafruit_ble.services.nordic import UARTService
        self._disp = disp
        self._log = logfn
        self.name = name
        self.radio = BLERadio()
        self.radio.name = name
        self.uart = UARTService()
        self._adv = ProvideServicesAdvertisement(self.uart)     # flags + 128-bit NUS UUID
        self._scan_resp = Advertisement()
        self._scan_resp.complete_name = name                    # name in the scan response
        self._buf = b""
        self._was_connected = False
        self._last_rx = 0.0
        self._pop = pop
        self._bad = 0               # wrong-code frames in a row (any link)
        self._lock_until = 0.0
        self.session = None
        self.stats = {"requests": 0, "bytes_in": 0, "bytes_out": 0, "connects": 0,
                      "encrypted": 0, "rejected": 0, "idle_drops": 0, "locked": 0,
                      "pushed": 0}

    # ── link control ──────────────────────────────────────────────────────────
    def start(self):
        if not self.radio.advertising:
            self.radio.start_advertising(self._adv, self._scan_resp)
            self._log("[ble] advertising '%s' (NUS)" % self.name)

    def stop(self):
        """Stop advertising and drop links. Never disables the adapter (see header)."""
        try:
            if self.radio.advertising:
                self.radio.stop_advertising()
            self._drop()
        except Exception as e:
            self._log("[ble] stop: %r" % (e,))

    def _drop(self):
        for c in self.radio.connections:
            c.disconnect()
        self.session = None

    @property
    def secure(self):
        """True while an app is connected with an encrypted session."""
        return self.session is not None and self.radio.connected

    # ── output ────────────────────────────────────────────────────────────────
    def _send(self, obj):
        data = json.dumps(obj).encode() + b"\n"
        for i in range(0, len(data), CHUNK):
            self.uart.write(data[i:i + CHUNK])
        self.stats["bytes_out"] += len(data)

    def push(self, obj):
        """Send an unsolicited event (dict with "event") over the encrypted session.
        Returns False (and sends nothing) without one: events can carry setup state."""
        if not self.secure:
            return False
        try:
            self._send(self.session.seal(json.dumps(obj).encode()))
            self.stats["pushed"] += 1
            return True
        except Exception as e:
            self._log("[ble] push failed: %r" % (e,))
            return False

    # ── input ─────────────────────────────────────────────────────────────────
    def poll(self):
        connected = self.radio.connected
        if connected and not self._was_connected:
            self.stats["connects"] += 1
            self._buf = b""
            self.session = None              # a new link always starts unencrypted
            self._last_rx = time.monotonic()
            self._log("[ble] app connected")
        if not connected:
            if self._was_connected:
                self._log("[ble] app disconnected")
                self.session = None
            self._was_connected = False
            self.start()                     # advertising stops on connect; resume
            return
        self._was_connected = True
        n = self.uart.in_waiting
        if not n:
            idle = time.monotonic() - self._last_rx
            if idle > IDLE_S:
                self.stats["idle_drops"] += 1
                self._log("[ble] idle %ds, dropping link" % idle)
                self._drop()
                self._last_rx = time.monotonic()
            return
        self._last_rx = time.monotonic()
        chunk = self.uart.read(n)
        self.stats["bytes_in"] += len(chunk)
        self._buf += chunk
        while b"\n" in self._buf:
            line, _, self._buf = self._buf.partition(b"\n")
            line = line.strip()
            if not line:
                continue
            self.stats["requests"] += 1
            try:
                msg = json.loads(line)
            except ValueError:
                self._send({"id": None, "ok": False, "error": "bad json"})
                continue
            self._handle(msg)
            if not self.radio.connected:
                return                       # link dropped by _handle (wrong code)
        if len(self._buf) > MAX_REQUEST:
            self._buf = b""
            self._send({"id": None, "ok": False, "error": "request too large"})

    def _handle(self, msg):
        if not isinstance(msg, dict):
            self._send({"id": None, "ok": False, "error": "bad message"})
            return
        mid = msg.get("id")
        # 1. Handshake (plaintext by nature), refused during a wrong-code lockout.
        if msg.get("op") == "session.start":
            wait = self._lock_until - time.monotonic()
            if wait > 0:
                self.stats["locked"] += 1
                self._send({"id": mid, "ok": False, "error": "locked",
                            "retry_s": int(wait) + 1})
                return
            from noknok_ble_session import Session
            args = msg.get("args")
            args = args if isinstance(args, dict) else {}       # DEV-493: no answer at all before
            s = Session(self._pop)
            try:
                t = time.monotonic()
                res = s.start(args.get("pub", ""), args.get("nonce", ""))
            except Exception as e:
                self._send({"id": mid, "ok": False, "error": "handshake", "detail": str(e)})
                return
            self.session = s
            res.update({"id": mid, "ok": True, "ms": int((time.monotonic() - t) * 1000)})
            self._log("[ble] encrypted session up (%d ms, pop=%s)" % (res["ms"], res["pop"]))
            self._send(res)
            return
        # 2. Encrypted frame: open -> dispatch -> seal.
        if "e" in msg:
            if self.session is None:
                self._send({"id": None, "ok": False, "error": "no session"})
                return
            try:
                inner = json.loads(self.session.open(msg))
            except Exception as e:
                self._wrong_code(e)
                return
            self._bad = 0
            self.stats["encrypted"] += 1
            reply = self._disp.dispatch(inner)
            self._send(self.session.seal(json.dumps(reply).encode()))
            return
        # 3. Plaintext request: only PLAINTEXT_OPS, and WITHOUT its args. hello's args.ack
        #    (DEV-141) changes setup state (ends the hotspot grace) and the join_id it needs is
        #    in plaintext hello's own reply, so anyone in range could send it (DEV-277).
        #    The app acks inside the encrypted session.
        if msg.get("op") not in PLAINTEXT_OPS:
            self.stats["rejected"] += 1
            self._send({"id": mid, "ok": False, "error": "encryption required"})
            return
        self._send(self._disp.dispatch({"id": mid, "op": msg.get("op"), "args": {}}))

    def _wrong_code(self, e):
        """A frame that does not open: wrong setup code, tampering or replay. Answer,
        drop the link, and lock session.start for 2^n s (n = wrong frames in a row)."""
        self.stats["rejected"] += 1
        self._bad += 1
        lock = min(LOCK_MAX_S, 2 ** self._bad)
        self._lock_until = time.monotonic() + lock
        self._log("[ble] frame rejected (%s) - link dropped, locked %d s" % (e, lock))
        try:
            self._send({"id": None, "ok": False, "error": "bad frame", "retry_s": lock})
            time.sleep(0.2)                  # let the reply leave before the drop
        except Exception:
            pass
        self._drop()
