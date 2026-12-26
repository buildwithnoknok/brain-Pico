# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""nk_sign.py - sign noknok products and releases (DEV-397, ADR-018). Runs on a PC, never on a brain.

  python tools/signing/nk_sign.py testkey <folder>              TEST key without a passphrase
  python tools/signing/nk_sign.py keygen <folder> <name>        key with a passphrase (asked, at least 16 characters)
  python tools/signing/nk_sign.py check <key.pem> <public-key>  tries key file and passphrase, signs nothing
  python tools/signing/nk_sign.py sign <key.pem> <kind> <file>  shows the file, asks, writes <file>.sig
  python tools/signing/nk_sign.py catalog <poc folder>          lists the products that need a signature
  python tools/signing/nk_sign.py catalog <poc folder> <product key.pem>     ... and signs them all
  python tools/signing/nk_sign.py keysfile <seq> <product-pub> <release-pub> <file>
  python tools/signing/nk_sign.py verify <public-key> <file>    checks <file>.sig with the brain's code

catalog shows every file it is about to sign and asks once. It signs only what is committed, and only with the
product key the brains trust. What comes from a file is shown escaped (\\x1b), so it cannot change the list. Options: --ecosystem <folder> after a key was replaced (its software/keys.json),
--test-key for a bench brain.

sign and catalog show everything first, then you type SIGN, and only then the passphrase is asked. Both need a person at
a keyboard. --test-key (sign and catalog) asks nothing and takes only a key made with testkey, never one with a
passphrase; never push those signatures.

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
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ci_verify import safe      # noqa: E402

KINDS = ("product", "release", "keys")
GROUPS = ("brain", "bootloaders", "modules")
MIN_PASSPHRASE = 16
SOFTWARE = os.path.join(HERE, "..", "..", "software")


def crypto():
    """The signing library. Imported late: listing and checking work without it."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
    except ImportError:
        sys.exit("The Python package 'cryptography' is missing. Run:  python -m pip install cryptography")
    return Ed25519PrivateKey, serialization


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


def need_keyboard():
    """Only a person at a keyboard may approve or type a passphrase: no pipe, no agent, no CI."""
    ok = sys.stdin is not None and sys.stdin.isatty()
    if ok and os.name == "nt":                          # isatty() is also true for the NUL device
        import ctypes
        import msvcrt
        ok = bool(ctypes.windll.kernel32.GetConsoleMode(
            ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno())), ctypes.byref(ctypes.c_ulong())))
    if not ok:
        sys.exit("STOPPED, nothing written: this needs a person at a keyboard. Run it in a PowerShell or terminal window")


def approve(question, ask=None):
    """The person types SIGN, or nothing is signed. `ask` stands in for the keyboard in the host tests."""
    if ask is None:
        need_keyboard()
        ask = input
    try:
        answer = ask(question + " Type SIGN to sign: ")
    except EOFError:
        answer = ""
    if answer.strip() != "SIGN":
        sys.exit("NOTHING SIGNED")


def weak(passphrase):
    """Why this passphrase is not good enough, or "". Never shows the passphrase."""
    if not passphrase.strip():
        return "the passphrase is empty. Whoever finds the file could sign with it"
    if not all("!" <= c <= "~" or c == " " for c in passphrase):
        return ("the passphrase has a character that is invisible or not on every keyboard (an arrow key, an accent?). "
                "Use plain letters, digits, signs and single spaces")
    if passphrase != " ".join(passphrase.split()):
        return "the passphrase has a space at the start or end, or two in a row"
    if len(passphrase) < MIN_PASSPHRASE or len(set(passphrase)) < 8:
        return ("the passphrase is too short or too simple: at least %d characters, 8 different ones. Take five or six "
                "random words" % MIN_PASSPHRASE)
    return ""


def keygen(out_dir, name, passphrase=None, test=False):
    """Only a test key may be without a passphrase."""
    refuse_repo(out_dir)
    path = os.path.join(out_dir, name + ".pem")
    if os.path.exists(path):
        sys.exit("NOT WRITTEN: %s exists" % path)
    Ed25519PrivateKey, serialization = crypto()
    if test:
        enc = serialization.NoEncryption()
    else:
        again = passphrase
        if passphrase is None:
            need_keyboard()
            print("Passphrase: five or six RANDOM words with single spaces (dice or a password manager, not a sentence "
                  "you know).\nAt least %d characters. You do not see what you type." % MIN_PASSPHRASE)
            passphrase = again = getpass.getpass("Passphrase for %s: " % name)
            if not weak(passphrase):
                again = getpass.getpass("Again: ")
        if weak(passphrase):
            sys.exit("NOT WRITTEN: " + weak(passphrase))
        if passphrase != again:
            sys.exit("NOT WRITTEN: the passphrases differ")
        enc = serialization.BestAvailableEncryption(passphrase.encode())
    sk = Ed25519PrivateKey.generate()
    pem = sk.private_bytes(serialization.Encoding.PEM,
                           serialization.PrivateFormat.PKCS8, enc)
    pub = sk.public_key().public_bytes_raw()
    with open(path, "wb") as f:
        f.write(pem)
    print("private key :", path, "(keep offline, back it up)")
    print("public key  :", pub.hex())
    print("key id      :", kid_of(pub))
    return pub


def key_file(pem_path, test_key):
    """The bytes of a key file that may be used this way, checked before anything is asked. A key without a passphrase
    is a test key and works only with --test-key; a key with one, or a key brains trust, never does."""
    refuse_repo(os.path.dirname(os.path.abspath(pem_path)))
    serialization = crypto()[1]
    try:
        with open(pem_path, "rb") as f:
            data = f.read()
    except OSError as e:
        sys.exit("cannot read the key: %s" % e)
    try:
        sk = serialization.load_pem_private_key(data, None)
    except TypeError:                                   # it has a passphrase
        if test_key:
            sys.exit("NOTHING SIGNED: --test-key is only for keys made with `testkey`. This one has a passphrase")
        return data
    except ValueError:
        sys.exit("NOTHING SIGNED: not a key file")
    if not test_key:
        sys.exit("NOTHING SIGNED: this key has no passphrase, so it is a test key. For a bench brain use --test-key")
    with open(os.path.join(SOFTWARE, "noknok_signed.py"), encoding="utf-8") as f:
        real = re.findall(r'^(?:ROOT|PRODUCT|RELEASE) = "([0-9a-f]{64})"', f.read(), re.M)
    if sk.public_key().public_bytes_raw().hex() in real:
        sys.exit("NOTHING SIGNED: brains trust this key, so it is a real one. It must not be without a passphrase")
    return data


def unlock(data, test_key, passphrase=None):
    if test_key:
        passphrase = None
    elif passphrase is None:
        need_keyboard()
        passphrase = getpass.getpass("Passphrase: ")
    try:
        return crypto()[1].load_pem_private_key(data, passphrase.encode() if passphrase else None)
    except (ValueError, TypeError):
        sys.exit("NOTHING SIGNED: wrong passphrase, or not a key file")


def write_sig(sk, kind, file_path, data):
    pub = sk.public_key().public_bytes_raw()
    sha = hashlib.sha256(data).digest()
    out = {"v": 1, "alg": "ed25519", "kid": kid_of(pub), "kind": kind,
           "sha256": sha.hex(), "sig": sk.sign(envelope(kind, sha)).hex()}
    with open(str(file_path) + ".sig", "w") as f:
        json.dump(out, f, separators=(",", ":"))


def parsed(data):
    try:
        m = json.loads(data)
    except ValueError:
        m = None
    if not isinstance(m, dict):
        sys.exit("NOTHING SIGNED: the file is not JSON, so its content cannot be shown")
    return m


def misfit(kind, m):
    """Why `m` is not a file of this kind, or ""."""
    def entries(x):
        return isinstance(x, dict) and all(isinstance(e, dict) for e in x.values())
    if kind == "product":
        files = m.get("files")
        ok = (all(isinstance(m.get(k), str) for k in ("id", "version")) and isinstance(files, list) and files
              and all(isinstance(f, dict) for f in files))
        return "" if ok else "a product manifest has id, version and files"
    if kind == "release":
        ok = (m.get("format") == 1 and re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", str(m.get("noknok")))
              and all(entries(m.get(g)) for g in GROUPS)
              and isinstance(m.get("downloads", []), list) and all(isinstance(e, dict) for e in m.get("downloads", [])))
        return "" if ok else "a release record has format 1, a number like 2.0.0 and the lists %s" % ", ".join(GROUPS)
    seq = m.get("seq")
    ok = (set(m) == {"v", "seq", "product", "release"} and m["v"] == 1 and type(seq) is int and seq > 0
          and all(re.fullmatch("[0-9a-f]{64}", str(m[k])) for k in ("product", "release")))
    return "" if ok else "keys.json has v 1, a number from 1 up and two public keys, nothing else"


def show(kind, m):
    """The whole content, escaped: this is what the person approves."""
    def fields(e, skip, indent):
        for k, v in e.items():
            if k not in skip:
                print("%s%s: %s" % (indent, safe(k), safe(v if isinstance(v, str) else json.dumps(v), 3000)))
    if kind == "keys":
        print("  THIS REPLACES BOTH KEYS ON EVERY BRAIN")
        print("  number: %d" % m["seq"])
        for k in ("product", "release"):
            print("  new %s key: id %s, %s" % (k, kid_of(bytes.fromhex(m[k])), m[k]))
    elif kind == "release":
        print("  noknok release", m["noknok"])
        fields(m, GROUPS + ("noknok", "downloads"), "  ")
        for g in GROUPS:
            for n, e in m[g].items():
                print("  %s %s  version %s" % (g, safe(n), safe(e.get("version"))))
                fields(e, ("version",), "      ")
        for e in m.get("downloads", []):                # DEV-433: images customers install by hand
            print("  download %s  version %s" % (safe(e.get("platform")), safe(e.get("version"))))
            fields(e, ("platform", "version"), "      ")
    else:
        print("  product %s, version %s" % (safe(m["id"]), safe(m["version"])))
        fields(m, ("id", "version", "files"), "  ")
        for e in m["files"]:
            print("  file %s" % safe(e.get("dest")))
            fields(e, ("dest",), "      ")


def sign(pem_path, kind, file_path, passphrase=None, ask=None, test_key=False):
    """Show the whole file, let the person type SIGN, only then ask for the passphrase.
    test_key: no questions, only for a key made with `testkey`."""
    if kind not in KINDS:
        sys.exit("kind must be one of %s" % (KINDS,))
    key = key_file(pem_path, test_key)
    with open(file_path, "rb") as f:
        data = f.read()
    m = parsed(data)
    if misfit(kind, m):
        sys.exit("NOTHING SIGNED: this file is not of the kind %s: %s" % (kind, misfit(kind, m)))
    print("%s: %s, %d bytes\n  sha256 %s" % (kind, safe(file_path, 300), len(data), hashlib.sha256(data).hexdigest()))
    show(kind, m)
    if not test_key:
        approve("Your signature makes every brain accept this file.", ask)
    sk = unlock(key, test_key, passphrase)
    write_sig(sk, kind, file_path, data)                # the bytes that were shown, not a second read
    print("signed with key id %s, wrote %s.sig" % (kid_of(sk.public_key().public_bytes_raw()), safe(file_path, 300)))
    if test_key:
        print("TEST KEY: only bench brains accept this signature. Do not push it")


def check_key(pem_path, pub_hex, passphrase=None):
    """For a backup: does the passphrase open this key file, and is it the key with this public half?"""
    sk = unlock(key_file(pem_path, False), False, passphrase)
    ok = sk.public_key().public_bytes_raw().hex() == pub_hex.strip().lower()
    print("OK, key and passphrase work" if ok else "WRONG KEY: the public key does not belong to this file")
    return ok


def verify(pub_hex, file_path):
    sys.path.insert(0, SOFTWARE)
    import noknok_sigverify as nv
    meta = json.load(open(file_path + ".sig"))
    data = open(file_path, "rb").read()
    ok = nv.verify_file(bytes.fromhex(pub_hex), bytes.fromhex(meta["sig"]),
                        meta["kind"].encode(), data)
    print("OK" if ok else "BAD SIGNATURE")
    return ok


def git(folder, *args):
    p = subprocess.run(("git", "-C", str(folder)) + args, capture_output=True)
    return p.stdout if p.returncode == 0 else None


def catalog(poc, pem_path=None, ecosystem=None, test_key=False, ask=None, passphrase=None):
    """List every product whose signature is missing or no longer fits; with a key, sign them all.
    Returns the number of products that still need a signature."""
    import ci_verify as cv
    rules = cv.load_rules()
    if ecosystem:
        state = cv.use_replaced_keys(rules, ecosystem)
        if state and state[0] != "ok":
            sys.exit("NOTHING SIGNED: software/keys.json: %s" % state[1])
    sk = None
    if pem_path:
        key = key_file(pem_path, test_key)
        if test_key:                                    # trust this key, for this run only
            sk = unlock(key, True)
            pub = sk.public_key().public_bytes_raw().hex()
            rules.nk.store().set(rules.KEYS_STORE, {"seq": 0, "product": pub, "release": pub})
        elif not rules.keys("product"):
            sys.exit("NOTHING SIGNED: software/noknok_signed.py has no product key yet, so no brain would "
                     "accept the signatures. Paste the public keys there first")
    found = cv.manifests(poc)
    if not found:
        sys.exit("no manifests in %s" % poc)
    todo, bad = [], []
    for path in found:
        level, why = cv.signature(rules, path, "product")
        if level == "ok":
            continue
        name = path.relative_to(poc).as_posix()
        files, problems = cv.listed_files(poc, path)
        for p in [path] + [f[1] for f in files]:
            rel = p.relative_to(poc).as_posix()
            if git(poc, "show", "HEAD:./" + rel) != p.read_bytes():
                problems.append("%s is not the committed file (commit it first; line endings must be LF)" % rel)
        bad += ["%s: %s" % (safe(name, 200), safe(t, 400)) for t in problems]
        todo.append((path, path.read_bytes()))
        print("\n%s  (%s)" % (safe(name, 200), safe(why, 400)))
        if files:
            m = json.loads(todo[-1][1])
            print("  product %s, version %s" % (safe(m.get("id")), safe(m.get("version"))))
            print("  sha256 %s" % hashlib.sha256(todo[-1][1]).hexdigest())
        for f, _ in files:
            print("    %-28s %7s bytes  %s" % tuple(safe(f.get(k)) for k in ("dest", "size", "sha256")))
    print("\n%d of %d products need a signature" % (len(todo), len(found)))
    if bad:
        sys.exit("NOTHING SIGNED:\n  " + "\n  ".join(bad))
    if not todo or not pem_path:
        return len(todo)
    branch = (git(poc, "rev-parse", "--abbrev-ref", "HEAD") or b"?").decode().strip()
    commit = (git(poc, "rev-parse", "--short", "HEAD") or b"?").decode().strip()
    print("branch %s, commit %s" % (safe(branch), commit))
    if not test_key:
        approve("Your signature lets every brain install these %d products." % len(todo), ask)
    if sk is None:
        sk = unlock(key, False, passphrase)
        if sk.public_key().public_bytes_raw() not in rules.keys("product"):
            sys.exit("NOTHING SIGNED: this is not the product key the brains trust (key id %s). Another key "
                     "file, or a replaced key (--ecosystem)?" % kid_of(sk.public_key().public_bytes_raw()))
    for path, data in todo:                             # the bytes that were shown, not a second read
        write_sig(sk, "product", path, data)
        level, why = cv.signature(rules, path, "product")
        if level != "ok":
            sys.exit("STOP: %s.sig does not check out: %s" % (path, why))
    print("signed and checked: %d products" % len(todo))
    if test_key:
        print("TEST KEY: only bench brains accept these signatures. Do not push them")
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["keygen"] and len(a) == 3:
        keygen(a[1], a[2])
    elif a[:1] == ["testkey"] and len(a) == 2:
        pub = keygen(a[1], "noknok-TEST-key", test=True)
        print("bench brain, settings.toml:  NOKNOK_TEST_KEY = \"%s\"" % pub.hex())
    elif a[:1] == ["catalog"]:
        import argparse
        ap = argparse.ArgumentParser(prog="nk_sign.py catalog")
        ap.add_argument("poc")
        ap.add_argument("key", nargs="?")
        ap.add_argument("--ecosystem")
        ap.add_argument("--test-key", action="store_true")
        o = ap.parse_args(a[1:])
        catalog(o.poc, o.key, o.ecosystem, o.test_key)
    elif a[:1] == ["keysfile"] and len(a) == 5:
        for k in a[2:4]:
            if len(bytes.fromhex(k)) != 32:
                sys.exit("not a public key: %s" % k)
        with open(a[4], "w", newline="\n") as f:
            json.dump({"v": 1, "seq": int(a[1]), "product": a[2].lower(), "release": a[3].lower()}, f)
        print("wrote", a[4], "- sign it with the root key (kind keys)")
    elif a[:1] == ["check"] and len(a) == 3:
        sys.exit(0 if check_key(a[1], a[2]) else 1)
    elif a[:1] == ["sign"] and len(a) - ("--test-key" in a) == 4:
        t = "--test-key" in a
        a = [x for x in a if x != "--test-key"]
        sign(a[1], a[2], a[3], test_key=t)
    elif a[:1] == ["verify"] and len(a) == 3:
        sys.exit(0 if verify(a[1], a[2]) else 1)
    else:
        print(__doc__ or "see header")
        sys.exit(2)
