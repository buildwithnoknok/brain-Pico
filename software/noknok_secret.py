# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""
noknok_secret - the stored WiFi password and the setup code (DEV-398, ADR-018 decisions B and C).

WiFi password: saved encrypted, in wifi.json and in the Store copy, with a key made from the chip's
own ID. This HIDES it, it does not make it safe: whoever can run code on the brain (USB access, or
any product) can read it back, and so can whoever has the file AND the chip's ID, which is not a
secret (`hello` names it). What it does: nobody reads the password by looking at the file, a log or a
screenshot, and the file does not work on another brain. So treat a copy of wifi.json as the password.

  saved form   {"ssid": .., "password": "", "pw": "<hex: nonce 8 + check 8 + text>", ...}
  plain form   {"ssid": .., "password": "<text>", ...}   as before; converted at the next start.
               A plain password always wins over "pw", so a bench tool may simply write one.

Cipher: the text XOR a SHA-256 counter stream, with a check value over it. Only hashlib is needed
(every brain has it), and the key is no secret anyway, see above.

Setup code: password of the setup hotspot and code of the setup Bluetooth. settings.toml
NOKNOK_SETUP_CODE, with a copy in the Store: if settings.toml is lost, the hotspot must not open up.
"""

import hashlib
import os

__version__ = "1.0.0"

CODE_KEY = "setup_code"          # Store key. Not in noknok._RESET_KEYS: a factory reset keeps it


def _sha(*parts):
    h = hashlib.new("sha256")
    for p in parts:
        h.update(p)
    return h.digest()


def _key():
    import microcontroller
    return _sha(b"noknok-wifi-v1", bytes(microcontroller.cpu.uid))


def _xor(key, nonce, data):
    out = bytearray(data)
    for i in range(0, len(out), 32):
        block = _sha(key, b"s", nonce, bytes([i // 32]))
        for j in range(i, min(i + 32, len(out))):
            out[j] ^= block[j - i]
    return bytes(out)


def seal(text):
    key, nonce = _key(), os.urandom(8)
    ct = _xor(key, nonce, text.encode())
    return (nonce + _sha(key, b"c", nonce, ct)[:8] + ct).hex()


def unseal(value):
    """The text, or None: damaged, or written by another brain."""
    try:
        raw = bytes.fromhex(value)
        nonce, check, ct = raw[:8], raw[8:16], raw[16:]
        key = _key()
        if len(check) != 8 or _sha(key, b"c", nonce, ct)[:8] != check:
            return None
        return _xor(key, nonce, ct).decode()
    except (ValueError, TypeError, UnicodeError):
        return None


def sealed(creds):
    """The form to save. An open network (no password) has nothing to hide."""
    out = dict(creds)
    out.pop("pw", None)
    if out.get("password"):
        out["pw"] = seal(out["password"])
        out["password"] = ""
    return out


def is_plain(creds):
    return isinstance(creds, dict) and bool(creds.get("password"))


def opened(creds):
    """The form to use (password in plain text), or None when "pw" cannot be read on this brain."""
    out = dict(creds)
    pw = out.pop("pw", None)
    if pw and not out.get("password"):
        out["password"] = unseal(pw)
        if out["password"] is None:
            return None
    return out


def code_ok(code):
    """What a WPA2 hotspot accepts: 8 to 63 printable ASCII characters."""
    return 8 <= len(code) <= 63 and all(32 < ord(c) < 127 for c in code)


def setup_code(env, store, event):
    """This brain's setup code, or None (then the hotspot is open, as before DEV-398).
    `NOKNOK_SETUP_CODE = ""` removes a stored code; a missing line does not."""
    kept = store.get(CODE_KEY)
    code = env("NOKNOK_SETUP_CODE")
    if code is not None:
        code = str(code).strip()
        if not code:
            if kept:
                store.delete(CODE_KEY)
            return None
        if code_ok(code):
            if code != kept:
                store.set(CODE_KEY, code)
            return code
        event("[CFG] NOKNOK_SETUP_CODE ignored: it needs 8 to 63 letters or digits")
    return kept or None
