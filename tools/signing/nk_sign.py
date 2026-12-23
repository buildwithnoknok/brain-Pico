# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""nk_sign.py - sign noknok products and releases (DEV-397, ADR-018). Runs on a PC, never on a brain.

  python tools/signing/nk_sign.py testkey <folder>              TEST key without a passphrase
  python tools/signing/nk_sign.py keygen <folder> <name>        key with a passphrase (asked)
  python tools/signing/nk_sign.py sign <key.pem> <kind> <file>  writes <file>.sig, shows what it signs
  python tools/signing/nk_sign.py keysfile <seq> <product-pub> <release-pub> <file>
  python tools/signing/nk_sign.py verify <public-key> <file>    checks <file>.sig with the brain's code

kind: product (a manifest), release (release.json) or keys (keys.json).
<file>.sig is JSON: {"v":1,"alg":"ed25519","kid":"<8 hex>","kind":"product","sha256":"<hex>","sig":"<128 hex>"}

A PRIVATE KEY NEVER GOES INTO A REPOSITORY, CI, AN AGENT SESSION OR A CHAT. The tool refuses to write
one inside a git folder. A test key is for bench brains only (NOKNOK_TEST_KEY in their settings.toml);
the real keys are made by Christopher (DEV-401). Needs: pip install cryptography
"""
import getpass
import hashlib
import json
import os
import sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

KINDS = ("product", "release", "keys")
SOFTWARE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "software")


def refuse_repo(folder):
    d = os.path.abspath(folder)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            sys.exit("NOT WRITTEN: %s is inside a git repository (%s)" % (folder, d))
        up = os.path.dirname(d)
        if up == d:
            return
        d = up


def kid_of(pub):
    return hashlib.sha256(pub).hexdigest()[:8]


def envelope(kind, sha):
    return b"noknok-sig-v1\x00" + kind.encode() + b"\x00" + sha


def keygen(out_dir, name, passphrase=None):
    refuse_repo(out_dir)
    path = os.path.join(out_dir, name + ".pem")
    if os.path.exists(path):
        sys.exit("NOT WRITTEN: %s exists" % path)
    sk = Ed25519PrivateKey.generate()
    if passphrase is None:
        passphrase = getpass.getpass("Passphrase for %s: " % name)
        if passphrase != getpass.getpass("Again: "):
            sys.exit("passphrases differ")
    enc = (serialization.BestAvailableEncryption(passphrase.encode())
           if passphrase else serialization.NoEncryption())
    pem = sk.private_bytes(serialization.Encoding.PEM,
                           serialization.PrivateFormat.PKCS8, enc)
    pub = sk.public_key().public_bytes_raw()
    with open(path, "wb") as f:
        f.write(pem)
    print("private key :", path, "(keep offline, back it up)")
    print("public key  :", pub.hex())
    print("key id      :", kid_of(pub))
    return pub


def load(pem_path, passphrase=None):
    data = open(pem_path, "rb").read()
    if passphrase is None and b"ENCRYPTED" in data:
        passphrase = getpass.getpass("Passphrase: ")
    return serialization.load_pem_private_key(
        data, passphrase.encode() if passphrase else None)


def sign(pem_path, kind, file_path, passphrase=None):
    if kind not in KINDS:
        sys.exit("kind must be one of %s" % (KINDS,))
    sk = load(pem_path, passphrase)
    pub = sk.public_key().public_bytes_raw()
    data = open(file_path, "rb").read()
    sha = hashlib.sha256(data).digest()
    # show the human what is being signed: this is the approval gate
    print("signing", kind, file_path, len(data), "bytes, sha256", sha.hex())
    if kind == "release":
        m = json.loads(data)
        print("  noknok release", m.get("noknok"))
        for g in ("brain", "bootloaders", "modules"):
            for n, e in m.get(g, {}).items():
                print("   ", g, n, e.get("version"), e.get("sha256"))
    if kind == "product":
        try:
            m = json.loads(data)
            print("  product", m.get("id"), "version", m.get("version"))
            for f in m.get("files", []):
                print("   ", f.get("dest"), f.get("size"), f.get("sha256"))
        except ValueError:
            pass
    sig = sk.sign(envelope(kind, sha))
    out = {"v": 1, "alg": "ed25519", "kid": kid_of(pub), "kind": kind,
           "sha256": sha.hex(), "sig": sig.hex()}
    with open(file_path + ".sig", "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print("wrote", file_path + ".sig")


def verify(pub_hex, file_path):
    sys.path.insert(0, SOFTWARE)
    import noknok_sigverify as nv
    meta = json.load(open(file_path + ".sig"))
    data = open(file_path, "rb").read()
    ok = nv.verify_file(bytes.fromhex(pub_hex), bytes.fromhex(meta["sig"]),
                        meta["kind"].encode(), data)
    print("OK" if ok else "BAD SIGNATURE")
    return ok


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["keygen"] and len(a) == 3:
        keygen(a[1], a[2])
    elif a[:1] == ["testkey"] and len(a) == 2:
        pub = keygen(a[1], "noknok-TEST-key", "")
        print("bench brain, settings.toml:  NOKNOK_TEST_KEY = \"%s\"" % pub.hex())
    elif a[:1] == ["keysfile"] and len(a) == 5:
        for k in a[2:4]:
            if len(bytes.fromhex(k)) != 32:
                sys.exit("not a public key: %s" % k)
        with open(a[4], "w", newline="\n") as f:
            json.dump({"v": 1, "seq": int(a[1]), "product": a[2].lower(), "release": a[3].lower()}, f)
        print("wrote", a[4], "- sign it with the root key (kind keys)")
    elif a[:1] == ["sign"] and len(a) == 4:
        sign(a[1], a[2], a[3])
    elif a[:1] == ["verify"] and len(a) == 3:
        sys.exit(0 if verify(a[1], a[2]) else 1)
    else:
        print(__doc__ or "see header")
        sys.exit(2)
