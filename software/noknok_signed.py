# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_signed.py - DEV-397: is this product manifest or release record signed by noknok? (ADR-018)
#
#   required()                         does this brain refuse unsigned files? (settings.toml)
#   check(data, sig, kind)             raises SignError unless `sig` (bytes of <file>.sig) is good
#   fetch_and_check(session, url, data, kind)   downloads <url>.sig first
#   update_keys(session)               takes over new public keys signed with the root key
#
# Switch: NOKNOK_REQUIRE_SIGNED in settings.toml. Off (0, the default) = nothing here runs and
# everything installs as before. It goes on for customers only when every catalog product is signed.
# Exempt: manifests from a maker's own source (NOKNOK_DEV_SOURCES), one manifest approved in setup or by a paired phone.
#
# Only PUBLIC keys are in here. A private key never goes into a repository, CI or a brain.
# Imported only while installing (ADR-016). The mathematics is in noknok_sigverify.py.

import json
import noknok as nk

__version__ = "1.0.3"

# The three public keys, 64 hex digits each, made in the key session (DEV-422). ROOT signs only keys.json, which replaces the other two.
ROOT = "3ac8590896a9c39aaa7231c6921d2bce327db84c3762d71034f98267afd52463"
PRODUCT = "0a4288f92eac581a062c44a95972566e719acdc0bfe344e9cdf7c4a8b3404421"
RELEASE = "76a98e37062fcf734ce189440cde330691289d69b88340a6470f4d89c6b12839"

KEYS_URL = "https://raw.githubusercontent.com/buildwithnoknok/Ecosystem/main/software/keys.json"
KEYS_STORE = "sigkeys"          # {"seq", "product", "release"}; a factory reset keeps it
APPROVED = "unsigned_ok"        # sha256 of the one unsigned manifest the customer approved
MAX_SIG = 1024
MAX_KEYS = 1024


class SignError(Exception):
    """args = (code, text)."""


def required():
    """Anything but 0 or nothing switches it on: a typing error must not switch it off."""
    return str(nk.env("NOKNOK_REQUIRE_SIGNED", "0")).strip() not in ("", "0")


def is_hex(s, n):
    return isinstance(s, str) and len(s) == n and all(ch in "0123456789abcdef" for ch in s)


def sha256(data):
    import hashlib
    h = hashlib.new("sha256")           # the only form CircuitPython has (DEV-336)
    h.update(data)
    return h.digest()


def _hex(b):
    return "".join("%02x" % x for x in b)


def _stored():
    v = nk.store().get(KEYS_STORE)
    if isinstance(v, dict) and isinstance(v.get("seq"), int) and is_hex(v.get("product"), 64) \
            and is_hex(v.get("release"), 64):
        return v
    return {"seq": 0, "product": PRODUCT, "release": RELEASE}


def keys(kind):
    """The public keys trusted for `kind`. NOKNOK_TEST_KEY (settings.toml, bench brains only) counts
    for every kind; a customer brain has none."""
    out = [ROOT if kind == "keys" else _stored()[kind]]
    test = str(nk.env("NOKNOK_TEST_KEY", "") or "").strip().lower()
    if test:
        nk._print("[sign] TEST KEY trusted (NOKNOK_TEST_KEY): bench brain only")
        out.append(test)
    return [bytes.fromhex(k) for k in out if is_hex(k, 64)]


def check(data, sig, kind):
    """True if `sig`, the content of the .sig file, is a good signature of `data` for `kind`
    ("product", "release", "keys"). Else SignError."""
    if not sig:
        raise SignError("sig_missing", "it is not signed")
    try:
        s = json.loads(bytes(sig).decode("utf-8"))
        ok = s["v"] == 1 and s["alg"] == "ed25519" and is_hex(s["sig"], 128) and is_hex(s["kid"], 8)
        named = s["kind"]
    except (ValueError, KeyError, TypeError):
        ok = False
    if not ok:
        raise SignError("sig_bad", "its signature file is damaged")
    if named != kind:
        raise SignError("sig_kind", "its signature is for something else (%s)" % str(named)[:16])
    pub = [k for k in keys(kind) if _hex(sha256(k))[:8] == s["kid"]]
    if not pub:
        raise SignError("sig_key", "it is signed with a key this brain does not trust")
    import noknok_sigverify as sv
    for k in pub:
        if sv.verify(k, bytes.fromhex(s["sig"]), sv.envelope(kind.encode(), sha256(data))):
            return True
    raise SignError("sig_bad", "it was changed after it was signed")


def get(session, url, limit, timeout=20):
    """The bytes at `url`, None when the file does not exist. OSError for anything else."""
    import time
    end = time.monotonic() + 2 * timeout            # DEV-396: also a trickle ends
    resp = session.get(url, timeout=timeout)
    try:
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise OSError("HTTP %d" % resp.status_code)
        buf = bytearray()
        for chunk in resp.iter_content(chunk_size=512):
            buf.extend(chunk)
            if time.monotonic() > end:
                raise OSError("download too slow")
            if len(buf) > limit:
                raise OSError("file larger than %d bytes" % limit)
        return bytes(buf)
    finally:
        try:
            resp.close()
        except Exception:
            pass


def update_keys(session):
    """Take over keys.json when it is newer than the keys here and signed with the ROOT key. True if
    the keys changed. Never raises: without the file the brain keeps the keys it has."""
    try:
        data = get(session, KEYS_URL, MAX_KEYS)
        if data is None:
            return False
        new = json.loads(data.decode("utf-8"))
        seq = new["seq"]
        if not isinstance(seq, int) or isinstance(seq, bool) or seq <= _stored()["seq"]:
            return False                        # also an old file served again
        check(data, get(session, KEYS_URL + ".sig", MAX_SIG), "keys")
        if not is_hex(new["product"], 64) or not is_hex(new["release"], 64):
            raise ValueError("bad key")
        ok = nk.store().set(KEYS_STORE, {"seq": seq, "product": new["product"], "release": new["release"]})
        nk._print("[sign] new public keys, number %d%s" % (seq, "" if ok else " (NOT saved)"))
        return True
    except Exception as e:
        nk._print("[sign] key update refused: %r" % (e,))
        return False


def fetch_and_check(session, url, data, kind):
    """Download <url>.sig and check `data` with it. New keys are looked for first, so a replaced
    key stops working at the next install."""
    update_keys(session)
    return check(data, get(session, url + ".sig", MAX_SIG), kind)


def approved(data, now=None):
    """True for the one unsigned manifest the customer approved, byte for byte: the stored approval,
    or `now`, the one sent with the product switch that is being installed."""
    h = _hex(sha256(data))
    return h in (nk.store().get(APPROVED), now)
