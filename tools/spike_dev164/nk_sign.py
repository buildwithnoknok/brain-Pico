# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# nk_sign.py - DEV-164 SPIKE: the PC side of signing (proposal, not final).
# Runs on the signer's PC only (CPython + 'cryptography'). The private key
# NEVER goes into a repo, CI secret, agent session or chat.
#
#   python nk_sign.py keygen <out-dir> <name>     new key pair (passphrase asked)
#   python nk_sign.py sign <key.pem> <kind> <file> writes <file>.sig, shows what it signs
#   python nk_sign.py verify <pub-hex> <file>      checks <file>.sig with the brain code
#
# kind: product | release | keys
# .sig file (JSON, about 300 bytes), served next to the file it signs:
#   {"v":1,"alg":"ed25519","kid":"<8 hex>","kind":"product",
#    "sha256":"<hex of the file>","sig":"<128 hex>"}
# The brain only trusts "sig" checked against a public key in its own code;
# "kid" picks the key, "sha256" is a convenience for humans and logs.
import sys, os, json, hashlib, getpass
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

KINDS = ("product", "release", "keys")


def kid_of(pub):
    return hashlib.sha256(pub).hexdigest()[:8]


def envelope(kind, sha):
    return b"noknok-sig-v1\x00" + kind.encode() + b"\x00" + sha


def keygen(out_dir, name, passphrase=None):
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
    path = os.path.join(out_dir, name + ".pem")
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
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import nk_sigverify as nv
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
    elif a[:1] == ["sign"] and len(a) == 4:
        sign(a[1], a[2], a[3])
    elif a[:1] == ["verify"] and len(a) == 3:
        sys.exit(0 if verify(a[1], a[2]) else 1)
    else:
        print(__doc__ or "see header")
        sys.exit(2)
