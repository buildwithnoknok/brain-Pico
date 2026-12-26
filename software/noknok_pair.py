# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_pair.py  v1.1.0 - /rpc pairing and signed requests (DEV-35, ADR-018 decision R)
#
# Why: on the home WiFi, /rpc was open. Anyone on the same network could change settings,
# switch the product or reset the brain. Now a phone gets its own secret while the brain is in
# setup mode (protected hotspot, or Bluetooth with the setup code), and once a brain has at least
# one paired phone, every op except `hello` and `pair` needs a valid signature from one of them.
#
# Wire format (Device Protocol v1, carrier-agnostic):
#   pair (setup mode only)  -> {"op":"pair","args":{"phone":"<8-32 chars a-z0-9->","name":"Pixel 7"}}
#                           <- {"ok":true,"phone":"<id>","key":"<64 hex>","boot":"<16 hex>"}
#   hello (always open)     <- ... "auth": {"v":1,"boot":"<16 hex>","paired":true|false}
#   a signed request        -> {"id":7,"op":"settings.set",
#                               "argj":"<the args as a JSON string>",
#                               "auth":{"p":"<phone id>","b":"<boot>","c":<counter>,"m":"<64 hex>"}}
#   m = HMAC-SHA256(key, "nk-rpc-v1\n" + boot + "\n" + str(c) + "\n" + op + "\n" + argj)
#
# The args travel as a JSON STRING (argj) so the signature covers the exact bytes: Dart and
# Python would otherwise serialise the same dict differently. On a signed request the brain
# takes its args only from argj; a plain "args" next to it is ignored.
#
# Replay protection without writes (ADR-003, no runtime FS/nvm writes): `boot` is a random
# value made at every start of the brain and the signature covers it, so nothing signed before
# a restart is valid after it. Within one boot the counter of each phone must go up; the last
# counter per phone lives in RAM only. The app learns `boot` from hello and starts at 1; on a
# refusal with reason "counter" the reply carries `last` and the app continues from last + 1.
# So a normal request never writes to the brain's memory; only `pair` writes (once, in setup).
#
# Rules (the API doc, provisioning-http-api.md section "Pairing", is the contract):
#   - not paired yet (no phone in the Store, also every brain set up before DEV-35): open, as before
#   - setup mode (hotspot or setup Bluetooth): open; the setup code protects that link
#   - paired and on the home WiFi: every op except hello and pair needs a valid signature
#   - `pair` only in setup mode; up to MAX_PHONES phones, a new fifth one gets "pair_full";
#     the same phone id pairing again gets a new key (lost reply, re-setup)
#   - factory reset forgets every phone (Store key "pair" is in Conductor._RESET_KEYS, the second
#     copy goes with wifi.json; DEV-457: that copy brings the phones back when the Store was lost)
#   - the key never appears in a log, status or report (log line shows the phone id only)
#
# HMAC: CircuitPython has no hmac module; HMAC-SHA256 (RFC 2104) is built here on
# hashlib.new("sha256"), the only hashlib call both brains have (noknok_install note, DEV-336).

import json
import os

__version__ = "1.1.0"   # 1.1.0 = DEV-457: tells the brain when a phone was saved (second copy in wifi.json)

STORE_KEY  = "pair"
MAX_PHONES = 4
OPEN_OPS   = ("hello", "pair")
LABEL      = b"nk-rpc-v1"

BOOT = "".join("%02x" % b for b in os.urandom(8))   # new at every start: old signatures die

_store    = None        # noknok Store (get/set)
_in_setup = None        # fn() -> True while the brain is in setup mode
_log      = print
_saved    = None        # fn(), called after a phone was saved in the Store
_phones   = None        # cached [[id, key bytes, name], ...] from the Store
_last     = {}          # phone id -> last accepted counter (RAM only, this boot)


# -- HMAC-SHA256 -----------------------------------------------------------------------------

def _sha256(data):
    import hashlib
    h = hashlib.new("sha256")
    h.update(data)
    return h.digest()

def hmac_sha256(key, data):
    """RFC 2104 HMAC with SHA-256 (block size 64)."""
    if len(key) > 64:
        key = _sha256(key)
    key = key + bytes(64 - len(key))
    inner = _sha256(bytes(b ^ 0x36 for b in key) + data)
    return _sha256(bytes(b ^ 0x5C for b in key) + inner)

def _same(a, b):
    """Compare two byte strings in constant time (no early exit on the first difference)."""
    if len(a) != len(b):
        return False
    diff = 0
    for x, y in zip(a, b):
        diff |= x ^ y
    return diff == 0

def message(boot, counter, op, argj):
    """The bytes a phone signs. Shared with the bench client (tools/rpc_call.py) and the tests."""
    return b"\n".join((LABEL, boot.encode(), str(counter).encode(), op.encode(),
                       argj.encode() if isinstance(argj, str) else argj))

def sign(key, boot, counter, op, argj):
    return "".join("%02x" % b for b in hmac_sha256(key, message(boot, counter, op, argj)))


# -- Phones in the Store -----------------------------------------------------------------------

def _load():
    global _phones
    if _phones is None:
        rec = _store.get(STORE_KEY) if _store is not None else None
        out = []
        if isinstance(rec, dict):
            for row in rec.get("p") or []:
                try:
                    out.append([str(row[0]), bytes.fromhex(row[1]), str(row[2] or "")])
                except Exception:
                    pass                    # a broken row is skipped, never trusted
        _phones = out
    return _phones

def paired():
    """True once at least one phone is paired: from then on signatures are required."""
    return bool(_load())

def phones():
    """[{"phone", "name"}] for status / the app. Never the key."""
    return [{"phone": p[0], "name": p[2]} for p in _load()]

def secrets():
    """The keys as hex, for noknok_main's log filter (log.get must never send them)."""
    return ["".join("%02x" % b for b in p[1]) for p in _load()]

def hello_info():
    return {"v": 1, "boot": BOOT, "paired": paired()}

def _clean_id(v):
    if not isinstance(v, str) or not 8 <= len(v) <= 32:
        return None
    for ch in v:
        if not (ch.isdigit() or "a" <= ch <= "z" or ch == "-"):
            return None
    return v


# -- The ops and the check ---------------------------------------------------------------------

def _h_pair(args, msg):
    global _phones
    from noknok_rpc import RpcError
    if not (_in_setup is not None and _in_setup()):
        raise RpcError("pair_setup_only", "pairing is only possible while the device is in setup mode")
    pid = _clean_id(args.get("phone"))
    if pid is None:
        raise RpcError("bad phone", "phone: 8-32 characters a-z, 0-9, -")
    name = args.get("name")
    name = name[:32] if isinstance(name, str) else ""
    rows = [p for p in _load() if p[0] != pid]
    if len(rows) >= MAX_PHONES:
        raise RpcError("pair_full", "%d phones are paired; a factory reset forgets them" % MAX_PHONES)
    key = os.urandom(32)
    rows.append([pid, key, name])
    rec = {"v": 1, "p": [[p[0], "".join("%02x" % b for b in p[1]), p[2]] for p in rows]}
    if not _store.set(STORE_KEY, rec):
        raise RpcError("cannot save")
    _phones = rows
    _last.pop(pid, None)
    if _saved is not None:
        try:
            _saved()
        except Exception as e:              # the pairing is done; the next start copies it
            _log("[pair] second copy not written: %r" % (e,))
    _log("[pair] phone %s paired (%d of %d)" % (pid, len(rows), MAX_PHONES))
    return {"phone": pid, "key": "".join("%02x" % b for b in key), "boot": BOOT}

def _take_args(msg):
    """A signed request carries its args as the JSON string argj: parse it into msg["args"]."""
    argj = msg.get("argj")
    if argj is None:
        return True
    if not isinstance(argj, str):
        return {"reason": "bad argj"}
    try:
        msg["args"] = json.loads(argj) if argj else {}
    except Exception:
        return {"reason": "bad argj"}
    return True

def authorize(msg):
    """Dispatcher hook. True = go ahead; a dict = refused, merged into the "unauthorized" reply."""
    op = msg.get("op")
    if op in OPEN_OPS:
        return True
    if not paired() or (_in_setup is not None and _in_setup()):
        return _take_args(msg)              # open (legacy / setup): argj still works
    a = msg.get("auth")
    if not isinstance(a, dict):
        return {"reason": "not_signed"}
    pid, boot, c, m = a.get("p"), a.get("b"), a.get("c"), a.get("m")
    key = None
    for p in _load():
        if p[0] == pid:
            key = p[1]
    if key is None:
        return {"reason": "unknown_phone"}
    if boot != BOOT:
        return {"reason": "boot", "boot": BOOT}   # the brain restarted: hello, then start at 1
    if not isinstance(c, int) or isinstance(c, bool) or c < 1:
        return {"reason": "bad counter"}
    argj = msg.get("argj")
    if not isinstance(argj, str):
        return {"reason": "not_signed"}          # args must be covered by the signature
    if not isinstance(m, str) or len(m) != 64:
        return {"reason": "bad_signature"}
    try:
        got = bytes.fromhex(m)
    except Exception:
        return {"reason": "bad_signature"}
    if not _same(got, hmac_sha256(key, message(BOOT, c, op, argj))):
        return {"reason": "bad_signature"}
    last = _last.get(pid, 0)
    if c <= last:
        return {"reason": "counter", "last": last}   # replay or an old request
    ok = _take_args(msg)
    if ok is True:
        _last[pid] = c                           # only a valid, new request moves the counter
    return ok

def install(dispatcher, store, in_setup, logfn=print, saved=None):
    """Wire pairing into the brain: the `pair` op and the dispatcher's authorize hook."""
    global _store, _in_setup, _log, _phones, _saved
    _store, _in_setup, _log, _phones, _saved = store, in_setup, logfn, None, saved
    _last.clear()
    dispatcher.register("pair", _h_pair)
    dispatcher.authorize = authorize
