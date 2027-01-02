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
Third copy (DEV-507, Pico 2 W image only): a flash sector of its own, module noknok_keep. It survives the -wipe
file and a power cut that empties the Store, so the code on the label stays valid. Form, at most 256 bytes:
"NKC1", length, code, 8 bytes SHA-256 over all before. Anything else there counts as "no code".
"""

import hashlib
import os

__version__ = "1.1.0"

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


KEEP_MAGIC = b"NKC1"


def _keep():
    try:
        import noknok_keep
        return noknok_keep
    except ImportError:                  # other boards, older images: no such place
        return None


def _keep_record(code):
    head = KEEP_MAGIC + bytes([len(code)]) + code.encode()
    return head + _sha(b"noknok-code-v1", head)[:8]


def kept_code():
    """The code in its own flash sector, or None."""
    keep = _keep()
    if keep is None:
        return None
    raw = bytes(keep.read())
    try:
        code = raw[5:5 + raw[4]].decode()
    except UnicodeError:
        return None
    return code if code_ok(code) and raw.startswith(_keep_record(code)) else None


def keep_code(code):
    """Bring that sector in line: `code`, or None = erase it. Writes only when something changes. Never
    raises: a start must not fail here. False = the flash refused it (tried again at the next start)."""
    keep = _keep()
    if keep is None:
        return True
    try:
        if code is None:
            if any(b != 0xFF for b in keep.read()):
                keep.write(b"")
        elif code_ok(code) and kept_code() != code:
            keep.write(_keep_record(code))
        return True
    except OSError:
        return False


def setup_code(env, store, event):
    """This brain's setup code, or None (then the hotspot is open, as before DEV-398).
    `NOKNOK_SETUP_CODE = ""` removes a stored code; a missing line does not.
    Order of the copies: settings.toml, Store, own sector. Each call repairs what is missing. Written one after
    the other, Store first: a power cut can destroy the one being written, never both."""
    kept = store.get(CODE_KEY)
    code = env("NOKNOK_SETUP_CODE")
    if code is not None:
        code = str(code).strip()
        if not code:
            keep_code(None)              # first: a cut after the Store alone would bring the code back
            if kept:
                store.delete(CODE_KEY)
            return None
        if code_ok(code):
            if code != kept:
                store.set(CODE_KEY, code)
            keep_code(code)
            return code
        event("[CFG] NOKNOK_SETUP_CODE ignored: it needs 8 to 63 letters or digits")
    if kept:
        keep_code(kept)
        return kept
    kept = kept_code()
    if kept:
        store.set(CODE_KEY, kept)
        event("[CFG] the saved setup code was lost - restored from its own place")
    return kept
