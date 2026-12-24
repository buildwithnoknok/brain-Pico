# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev401_catalog.py - DEV-401, tier S (host Python, no hardware): sign the whole catalog, check it in CI.
#   report / required  - missing signatures: warning or error; wrong ones: always an error
#   catalog            - lists, asks, signs all; refuses the wrong key, a wrong passphrase, uncommitted or changed files
#   tampered           - changed manifest, changed product file, other kind, unknown key, damaged or orphan .sig
#   keys               - a key replaced by software/keys.json, as on a brain
#   releases           - release records and keys.json in Ecosystem
# Works on copies in a temp folder, with keys made during the run and deleted at the end.
# Needs git and:  pip install cryptography
# Run from the repo root, without -I (it would hide a package installed for one user):   python tools/test_dev401_catalog.py
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import cryptography  # noqa: F401
except ImportError:
    sys.exit("needs: python -m pip install cryptography")
REPO = Path(__file__).resolve().parent.parent
T = Path(tempfile.mkdtemp())
BRAIN, POC, ECO, KEYS = T / "brain", T / "poc", T / "eco", T / "keys"
RAW = "https://raw.githubusercontent.com/buildwithnoknok/poc/main/"
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-78s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    fails += not cond


def run(*args, stdin=""):
    """The real command line. (exit code, output)"""
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"}
    isolated = ["-I"] if args[0] == "ci_verify.py" else []          # as CI starts it
    p = subprocess.run([sys.executable] + isolated + [str(BRAIN / "tools/signing" / args[0])] + [str(a) for a in args[1:]],
                       input=stdin, capture_output=True, text=True, env=env)
    return p.returncode, p.stdout + p.stderr


def expect(name, result, code, text=""):
    check(name, result[0] == code and text in result[1], "\n" + result[1])


def ci(mode="report", *more):
    return run("ci_verify.py", "products", POC, "--mode", mode, *more)


def eco_ci(mode="report"):
    return run("ci_verify.py", "releases", ECO, "--mode", mode)


def git(*args):
    subprocess.run(("git", "-C", str(POC), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "core.autocrlf=false") + args, check=True, capture_output=True)


def commit():
    git("add", "-A")
    git("commit", "-q", "-m", "test")


def product(name, version="1.0.0"):
    code = ("# %s %s\n" % (name, version)).encode()
    (POC / "scripts" / (name + ".py")).write_bytes(code)
    m = {"id": name + "-v1", "version": version,
         "files": [{"dest": "product.py", "url": RAW + "scripts/%s.py" % name, "size": len(code),
                    "sha256": hashlib.sha256(code).hexdigest()}]}
    (POC / "manifests" / (name + ".json")).write_bytes(json.dumps(m, indent=1).encode())


def trust(root="", prod="", release=""):
    """Public keys into the copy of noknok_signed.py: what the key session does in the real one."""
    s = (REPO / "software/noknok_signed.py").read_text(encoding="utf-8").splitlines(keepends=True)
    new = {"ROOT": root, "PRODUCT": prod, "RELEASE": release}
    for i, line in enumerate(s):
        name = line.split(" = ")[0]
        if name in new:
            s[i] = '%s = "%s"\n' % (name, new.pop(name))
    assert not new
    (BRAIN / "software/noknok_signed.py").write_text("".join(s), encoding="utf-8", newline="\n")


def sigs():
    return sorted(p.name for p in (POC / "manifests").rglob("*.sig"))


def put(path, change):
    """Change a file for one check. Returns the undo."""
    old = path.read_bytes()
    path.write_bytes(change(old))
    return lambda: path.write_bytes(old)


def main():
    (BRAIN / "software").mkdir(parents=True)
    shutil.copytree(REPO / "tools/signing", BRAIN / "tools/signing", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(REPO / "software/noknok_sigverify.py", BRAIN / "software")
    for d in (POC / "manifests/more", POC / "scripts", ECO / "software/releases/2.0.0", KEYS):
        d.mkdir(parents=True)
    git("init", "-q")
    product("lamp")
    product("game")
    os.replace(POC / "manifests/game.json", POC / "manifests/more/game.json")
    (POC / "manifests/catalog.json").write_text('{"products": []}')
    commit()

    sys.path.insert(0, str(BRAIN / "tools/signing"))
    import nk_sign as ns
    ns.print = lambda *a, **k: None
    PW = "only for this run"
    pub = {n: ns.keygen(str(KEYS), n, PW).hex() for n in ("root", "product", "release", "product2")}
    pub["test"] = ns.keygen(str(KEYS), "test", test=True).hex()
    lamp, game = POC / "manifests/lamp.json", POC / "manifests/more/game.json"
    lamp_sig = POC / "manifests/lamp.json.sig"

    def sign_all(key="product", answer="SIGN", pw=PW, **kw):
        """The catalog command with the passphrase given, because getpass needs a real console. '' or the refusal."""
        sys.modules.pop("noknok_signed", None)          # read the keys again
        try:
            ns.catalog(str(POC), str(KEYS / (key + ".pem")), ask=lambda q: answer, passphrase=pw, **kw)
            return ""
        except SystemExit as e:
            return str(e)

    print("before the real keys exist")
    trust()
    expect("report: nothing signed = warnings, passes", ci(), 0, "0 signed, 2 not signed, 0 error(s)")
    expect("required: nothing signed = fails", ci("required"), 1, "2 error(s)")
    check("catalog refuses to sign without a product key in the brain code",
          "no product key yet" in sign_all() and not sigs())
    ns.sign(str(KEYS / "test.pem"), "product", str(lamp))
    expect("report: signed with a key nobody trusts = fails", ci(), 1, "sig_key")
    lamp_sig.unlink()

    print("catalog command")
    trust(pub["root"], pub["product"], pub["release"])
    r = run("nk_sign.py", "catalog", POC)
    expect("without a key it lists product, version and files", r, 0, "2 of 2 products need a signature")
    check("  id, version, file and sha256 are shown", all(x in r[1] for x in (
        "product lamp-v1, version 1.0.0", "product.py", hashlib.sha256(lamp.read_bytes()).hexdigest())), r[1])
    check("any answer but SIGN signs nothing", sign_all(answer="y") == "NOTHING SIGNED" and not sigs())
    check("wrong passphrase signs nothing", "wrong passphrase" in sign_all(pw="x") and not sigs())
    check("release key instead of product key signs nothing", "not the product key" in sign_all("release") and not sigs())
    undo = put(lamp, lambda b: b.replace(b"\n", b"\r\n"))
    check("CRLF or uncommitted manifest signs nothing", "not the committed file" in sign_all() and not sigs())
    undo()
    undo = put(POC / "scripts/lamp.py", lambda b: b + b"#")
    commit()
    check("a file that does not match its manifest signs nothing", "not the file the manifest" in sign_all() and not sigs())
    undo()
    commit()
    shutil.copy(KEYS / "test.pem", POC / "test.pem")
    e = run("nk_sign.py", "catalog", POC, POC / "test.pem", "--test-key", stdin="SIGN\n")
    expect("a key inside a git folder is refused", e, 1, "inside a git repository")
    (POC / "test.pem").unlink()
    check("signs everything, also in subfolders", sign_all() == "" and sigs() == ["game.json.sig", "lamp.json.sig"])
    commit()
    expect("required: all signed = passes", ci("required"), 0, "2 signed, 0 not signed, 0 error(s)")
    expect("nothing left to sign", run("nk_sign.py", "catalog", POC), 0, "0 of 2 products need")

    print("tampered")
    for name, path, change, text in (
            ("manifest changed by one space", lamp, lambda b: b + b" ", "sig_bad"),
            ("product file changed after signing", POC / "scripts/lamp.py", lambda b: b + b"#", "not the file"),
            (".sig damaged", lamp_sig, lambda b: b[:50], "sig_bad"),
            (".sig empty", lamp_sig, lambda b: b"", "sig_missing"),
            (".sig too large for a brain", lamp_sig, lambda b: b + b" " * 1024, "larger than"),
            ("one digit of the signature changed", lamp_sig,
             lambda b: b[:-3] + (b"0" if b[-3:-2] != b"0" else b"1") + b[-2:], "sig_bad"),
            ("the signature of another product", lamp_sig,
             lambda b: game.with_name("game.json.sig").read_bytes(), "sig_bad")):
        undo = put(path, change)
        for mode in ("report", "required"):
            expect("%s: %s" % (mode, name), ci(mode), 1, text)
        undo()
    good = lamp_sig.read_bytes()
    ns.sign(str(KEYS / "product.pem"), "release", str(lamp), PW)
    expect("signed as another kind", ci(), 1, "sig_kind")
    lamp_sig.write_bytes(good.replace(b'"product"', b'"release"'))
    expect("kind renamed in the .sig", ci(), 1, "sig_kind")
    lamp_sig.write_bytes(good)
    (POC / "manifests/old.json.sig").write_bytes(good)
    expect("a .sig without its file", ci(), 1, "without its file")
    (POC / "manifests/old.json.sig").unlink()
    product("lamp", "1.0.1")
    commit()
    expect("new version, old signature", ci(), 1, "sig_bad")
    r = run("nk_sign.py", "catalog", POC)
    expect("catalog lists only the changed product", r, 0, "1 of 2 products need")
    check("one command signs it again", sign_all() == "" and ci("required")[0] == 0)
    commit()

    print("release records and replaced keys")
    expect("no record published yet = passes, also required", eco_ci("required"), 0, "no release record")
    rec, kj = ECO / "software/releases/2.0.0/release.json", ECO / "software/keys.json"
    rec.write_text('{"noknok": "2.0.0"}')
    expect("report: unsigned record = warning", eco_ci(), 0, "1 not signed")
    expect("required: unsigned record = error", eco_ci("required"), 1)
    ns.sign(str(KEYS / "product.pem"), "release", str(rec), PW)
    expect("record signed with the product key", eco_ci(), 1, "sig_key")
    ns.sign(str(KEYS / "release.pem"), "release", str(rec), PW)
    expect("record signed with the release key", eco_ci("required"), 0, "1 signed")

    def keysfile(seq):
        run("nk_sign.py", "keysfile", seq, pub["product2"], pub["release"], kj)

    keysfile(1)
    expect("report: keys.json without signature = error", eco_ci(), 1, "not signed")
    ns.sign(str(KEYS / "product.pem"), "keys", str(kj), PW)
    expect("keys.json not signed by the root key", eco_ci(), 1, "sig_key")
    keysfile(0)
    ns.sign(str(KEYS / "root.pem"), "keys", str(kj), PW)
    expect("keys.json with a number no brain takes", eco_ci(), 1, "does not take it over")
    keysfile(1)
    ns.sign(str(KEYS / "root.pem"), "keys", str(kj), PW)
    expect("good keys.json", eco_ci("required"), 0, "2 signed")
    expect("old product key is refused after the replacement", ci("report", "--ecosystem", ECO), 1, "sig_key")
    check("catalog refuses the old key, takes the new one", "not the product key" in sign_all(ecosystem=str(ECO))
          and sign_all("product2", ecosystem=str(ECO)) == "")
    expect("signed with the new key", ci("required", "--ecosystem", ECO), 0, "2 signed")

    print("DEV-424: passphrase and display")
    lamp_ok = lamp.read_bytes()
    for name, answers, text in (("empty", ["", ""], "is empty"), ("only spaces", ["  ", "  "], "is empty"),
                                ("two different ones", ["a", "b"], "differ")):
        left = list(answers)
        ns.getpass.getpass = lambda q: left.pop(0)
        try:
            ns.keygen(str(KEYS), "real")
            why = ""
        except SystemExit as err:
            why = str(err)
        check("keygen, passphrase %s: refused, no file" % name, text in why and not (KEYS / "real.pem").exists(), why)
    ns.getpass.getpass = lambda q: PW
    ns.keygen(str(KEYS), "real")
    check("keygen with a passphrase: the file is encrypted", b"BEGIN ENCRYPTED" in (KEYS / "real.pem").read_bytes())
    r = run("nk_sign.py", "testkey", KEYS)
    expect("testkey still needs no passphrase", r, 0, "NOKNOK_TEST_KEY")

    evil = "1.0\r\x1b[2K\x1b[1A\x9b2K\n  product good\u202e\u2028\x00\x7f\u0430" + " " * 90 + "sha256 fake"
    m = json.loads(lamp_ok)
    m["version"] = m["id"] = evil
    m["files"][0]["dest"] = evil
    lamp.write_text(json.dumps(m))
    commit()

    def clean(text):
        return all(" " <= c <= "~" or c == "\n" for c in text) and "\n  product good" not in text and " " * 60 not in text
    r = run("nk_sign.py", "catalog", POC)
    check("catalog: control characters, line breaks and padding are shown escaped",
          r[0] == 0 and clean(r[1]) and r[1].count("\\x1b[2K") == 3, repr(r[1]))
    r = run("nk_sign.py", "sign", KEYS / "test.pem", "product", lamp)
    check("sign product: the same", r[0] == 0 and clean(r[1].replace("\r\n", "\n")) and r[1].count("\\x1b[2K") == 3, repr(r[1]))
    m["files"][0]["url"] = "x\n::error::fake\x1b[2K"
    lamp.write_text(json.dumps(m))
    commit()
    r = ci()
    check("ci_verify: a manifest cannot write its own log line", r[0] == 1 and clean(r[1]) and "\n::error" not in r[1], repr(r[1]))
    r = run("nk_sign.py", "catalog", POC)
    check("catalog: nor through an error text", clean(r[1]) and "\n::error" not in r[1], repr(r[1]))
    rec.write_text(json.dumps({"noknok": evil, "notes": evil, "brain": {evil: {"version": evil, "sha256": evil}}}))
    r = run("nk_sign.py", "sign", KEYS / "test.pem", "release", rec)
    check("sign release: the same", r[0] == 0 and clean(r[1]) and r[1].count("\\x1b[2K") == 5, repr(r[1]))
    lamp.write_text("not json")
    lamp_sig.unlink()
    expect("sign: a manifest that cannot be shown is not signed", run("nk_sign.py", "sign", KEYS / "test.pem", "product", lamp),
           1, "NOTHING SIGNED")
    check("  no signature file", not lamp_sig.exists())
    lamp.write_bytes(lamp_ok)
    sub = POC / "manifests/more/catalog.json"
    sub.write_bytes(lamp_ok)
    commit()
    expect("catalog.json in a subfolder is a product: checked", ci(), 1, "more/catalog.json")
    expect("  and listed", run("nk_sign.py", "catalog", POC), 0, "more/catalog.json")
    sub.unlink()
    commit()

    print("bench test key")
    e = run("nk_sign.py", "catalog", POC, KEYS / "test.pem", "--test-key", stdin="SIGN\n")
    expect("--test-key signs without a passphrase", e, 0, "only bench brains")
    expect("CI refuses test signatures", ci(), 1, "sig_key")

    print("the real repository")
    trust_lines = (REPO / "software/noknok_signed.py").read_text(encoding="utf-8")
    check("ROOT, PRODUCT, RELEASE are found where the tools expect them",
          all("\n%s = \"" % n in trust_lines for n in ("ROOT", "PRODUCT", "RELEASE")))


def writable(func, path, exc):                          # git makes its objects read-only on Windows
    os.chmod(path, stat.S_IWRITE)
    func(path)


try:
    main()
finally:
    shutil.rmtree(T, onerror=writable)
check("keys and copies are deleted", not T.exists())
print("ALL PASS (0 failures)" if not fails else "%d FAILURE(S)" % fails)
sys.exit(1 if fails else 0)
