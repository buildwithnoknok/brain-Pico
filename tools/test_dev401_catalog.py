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

    def yes(question):
        return "SIGN"

    def force(key, kind, path):
        """A signature that `sign` refuses to make, for what CI and brains must refuse."""
        ns.write_sig(ns.unlock((KEYS / (key + ".pem")).read_bytes(), False, PW), kind, path, path.read_bytes())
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
    ns.sign(str(KEYS / "test.pem"), "product", str(lamp), test_key=True)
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
    e = run("nk_sign.py", "catalog", POC, POC / "test.pem", "--test-key")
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
    force("product", "release", lamp)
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
    good_rec = {"format": 1, "noknok": "2.0.0", "circuitpython": "11.0.0", "brain": {}, "bootloaders": {}, "modules": {}}
    rec.write_text(json.dumps(good_rec))
    expect("report: unsigned record = warning", eco_ci(), 0, "1 not signed")
    expect("required: unsigned record = error", eco_ci("required"), 1)
    ns.sign(str(KEYS / "product.pem"), "release", str(rec), PW, ask=yes)
    expect("record signed with the product key", eco_ci(), 1, "sig_key")
    ns.sign(str(KEYS / "release.pem"), "release", str(rec), PW, ask=yes)
    expect("record signed with the release key", eco_ci("required"), 0, "1 signed")

    def keysfile(seq):
        run("nk_sign.py", "keysfile", seq, pub["product2"], pub["release"], kj)

    keysfile(1)
    expect("report: keys.json without signature = error", eco_ci(), 1, "not signed")
    ns.sign(str(KEYS / "product.pem"), "keys", str(kj), PW, ask=yes)
    expect("keys.json not signed by the root key", eco_ci(), 1, "sig_key")
    keysfile(0)
    force("root", "keys", kj)
    expect("keys.json with a number no brain takes", eco_ci(), 1, "does not take it over")
    keysfile(1)
    ns.sign(str(KEYS / "root.pem"), "keys", str(kj), PW, ask=yes)
    expect("good keys.json", eco_ci("required"), 0, "2 signed")
    expect("old product key is refused after the replacement", ci("report", "--ecosystem", ECO), 1, "sig_key")
    check("catalog refuses the old key, takes the new one", "not the product key" in sign_all(ecosystem=str(ECO))
          and sign_all("product2", ecosystem=str(ECO)) == "")
    expect("signed with the new key", ci("required", "--ecosystem", ECO), 0, "2 signed")

    print("DEV-424, DEV-438: passphrase and display")
    ns.need_keyboard = lambda: None                     # this process plays the person; the real check: below
    lamp_ok = lamp.read_bytes()
    for name, answers, text in (("empty", ["", ""], "is empty"), ("only spaces", ["  ", "  "], "is empty"),
                                ("two different ones", [PW, PW + "x"], "differ"),
                                ("of one letter", ["a", "a"], "too short"), ("of 15 characters", [PW[:15]] * 2, "too short"),
                                ("of 16 times one letter", ["a" * 16] * 2, "too simple"),
                                ("with a zero-width character", [PW + "\u200b"] * 2, "invisible"),
                                ("with an arrow key (Windows)", [PW + "\xe0H"] * 2, "invisible"),
                                ("with an arrow key (Linux)", [PW + "\x1b[A"] * 2, "invisible"),
                                ("with an accent", [PW + "\xfc"] * 2, "invisible"),
                                ("with two spaces in a row", [PW.replace(" ", "  ")] * 2, "two in a row"),
                                ("with a space at the end", [PW + " "] * 2, "at the start or end")):
        left = list(answers)
        ns.getpass.getpass = lambda q: left.pop(0)
        try:
            ns.keygen(str(KEYS), "real")
            why = ""
        except SystemExit as err:
            why = str(err)
        check("keygen, passphrase %s: refused, no file" % name, text in why and not (KEYS / "real.pem").exists()
              and (len(answers[0].strip()) < 2 or answers[0] not in why), why)
    ns.getpass.getpass = lambda q: PW[:16]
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
    r = run("nk_sign.py", "sign", KEYS / "test.pem", "product", lamp, "--test-key")
    check("sign product: the same", r[0] == 0 and clean(r[1].replace("\r\n", "\n")) and r[1].count("\\x1b[2K") == 3, repr(r[1]))
    m["files"][0]["url"] = "x\n::error::fake\x1b[2K"
    lamp.write_text(json.dumps(m))
    commit()
    r = ci()
    check("ci_verify: a manifest cannot write its own log line", r[0] == 1 and clean(r[1]) and "\n::error" not in r[1], repr(r[1]))
    r = run("nk_sign.py", "catalog", POC)
    check("catalog: nor through an error text", clean(r[1]) and "\n::error" not in r[1], repr(r[1]))
    rec.write_text(json.dumps(dict(good_rec, notes=evil, brain={evil: {"version": evil, "sha256": evil, evil: evil}})))
    r = run("nk_sign.py", "sign", KEYS / "test.pem", "release", rec, "--test-key")
    check("sign release: the same", r[0] == 0 and clean(r[1]) and r[1].count("\\x1b[2K") == 6, repr(r[1]))
    lamp.write_text("not json")
    lamp_sig.unlink()
    expect("sign: a manifest that cannot be shown is not signed", run("nk_sign.py", "sign", KEYS / "test.pem", "product", lamp, "--test-key"),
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

    print("DEV-438: sign asks before it signs")
    rec.write_text(json.dumps(dict(good_rec, downloads=[{"tag": "brain-9"}],
                                   modules={"knob": {"version": "2.4.0", "size": 7, "sha256": "ab" * 32}})))
    keysfile(7)
    said = []

    def go(kind, path, key, answer="SIGN", pw=PW, **kw):
        """`sign` with a person who answers `answer`. (what stopped it, everything in the order it happened)"""
        sig = path.with_name(path.name + ".sig")
        sig.unlink(missing_ok=True)
        said.clear()
        ns.print = lambda *a, **k: said.append(" ".join(str(x) for x in a))
        ns.getpass.getpass = lambda q: (said.append("<passphrase, .sig there: %s>" % sig.exists()), pw)[1]

        def ask(q):
            said.append("<question, .sig there: %s>" % sig.exists())
            return answer
        try:
            ns.sign(str(KEYS / (key + ".pem")), kind, str(path), ask=ask, **kw)
            why = ""
        except SystemExit as err:
            why = str(err)
        ns.print = lambda *a, **k: None
        return why, "\n".join(said), sig.exists()

    kid = {n: hashlib.sha256(bytes.fromhex(p)).hexdigest()[:8] for n, p in pub.items()}
    for kind, path, key, parts in (
            ("release", rec, "release", ["2.0.0", "knob", "2.4.0", "ab" * 32, "size: 7", "11.0.0", "brain-9"]),
            ("product", lamp, "product", ["lamp-v1", "1.0.1", "product.py", RAW + "scripts/lamp.py"]),
            ("keys", kj, "root", ["number: 7", kid["product2"], kid["release"], pub["product2"], pub["release"]])):
        why, text, there = go(kind, path, key)
        before = text.split("<question")[0]
        check("%s: the whole content and sha256 come first" % kind, why == "" and all(
            x in before for x in parts + [hashlib.sha256(path.read_bytes()).hexdigest()]), why + text)
        check("  then the question, then the passphrase, then the signature", there and text.count("there: False") == 2
              and text.index("<question") < text.index("<passphrase") < text.index("signed with key id " + kid[key]), text)
        for answer in ("", "sign", "y"):
            why, text, there = go(kind, path, key, answer)
            check("  answer %r: nothing signed, no passphrase asked" % answer,
                  why == "NOTHING SIGNED" and not there and "<passphrase" not in text, why + text)
    check("wrong passphrase: nothing signed", "wrong passphrase" in go("release", rec, "release", pw="x")[0] and not go(
        "release", rec, "release", pw="x")[2])
    for kind in ("product", "release", "keys"):
        for name, path in (("product", lamp), ("release", rec), ("keys", kj)):
            if name != kind:
                why, text, there = go(kind, path, "product")
                check("a %s file as %s: refused before any question" % (name, kind),
                      "not of the kind" in why and not there and "<" not in text, why + text)

    print("DEV-438: no keyboard, and the test key way")
    rs = rec.with_name("release.json.sig")
    for name, stdin in (("a pipe that says SIGN", {"input": b"SIGN\nSIGN\n"}), ("no input at all", {"stdin": subprocess.DEVNULL})):
        for cmd in (["sign", KEYS / "release.pem", "release", rec], ["keygen", KEYS, "piped"]):
            p = subprocess.run([sys.executable, str(BRAIN / "tools/signing/nk_sign.py")] + [str(c) for c in cmd],
                               capture_output=True, timeout=30, **stdin)
            check("%s with %s: refused" % (cmd[0], name), p.returncode == 1 and b"person at a keyboard" in p.stderr
                  and not rs.exists() and not (KEYS / "piped.pem").exists(), repr(p.stderr))
    lamp_sig.unlink(missing_ok=True)
    r = run("nk_sign.py", "catalog", POC, KEYS / "product2.pem", "--ecosystem", ECO, stdin="SIGN\n")
    check("catalog with a pipe that says SIGN: refused", r[0] == 1 and not lamp_sig.exists(), r[1])
    if os.name == "nt":
        made = at_console(["keygen", KEYS, "typed"], [PW, PW])
        check("keygen at a real Windows console: passphrase typed twice, key made", (KEYS / "typed.pem").exists(), made)
        text = at_console(["sign", KEYS / "release.pem", "release", rec], ["SIGN", PW])
        check("sign at a real Windows console: SIGN, then the passphrase", rs.exists() and eco_ci()[0] == 1
              and "wrote" in text and PW not in text, text)
        rs.unlink(missing_ok=True)
        for name, p, word in (("its public key", pub["release"], "OK, key"), ("another public key", pub["root"], "WRONG KEY")):
            text = at_console(["check", KEYS / "release.pem", p], [PW])
            check("check with %s: %s, nothing signed" % (name, word), word in text and not rs.exists(), text)
    expect("a real key with --test-key: refused", run("nk_sign.py", "sign", KEYS / "release.pem", "release", rec, "--test-key"),
           1, "only for keys made with `testkey`")
    expect("  also in catalog", run("nk_sign.py", "catalog", POC, KEYS / "product.pem", "--test-key"), 1, "only for keys made")
    expect("a test key without --test-key: refused", run("nk_sign.py", "sign", KEYS / "test.pem", "release", rec), 1, "no passphrase")
    expect("  also in catalog", run("nk_sign.py", "catalog", POC, KEYS / "test.pem"), 1, "no passphrase")
    trust(pub["root"], pub["product"], pub["test"])
    expect("a key that brains trust, without a passphrase: refused", run(
        "nk_sign.py", "sign", KEYS / "test.pem", "release", rec, "--test-key"), 1, "it is a real one")
    trust(pub["root"], pub["product"], pub["release"])
    check("  nothing was signed in any of these", not rs.exists() and not lamp_sig.exists())
    expect("the test key with --test-key: signs, no question", run(
        "nk_sign.py", "sign", KEYS / "test.pem", "release", rec, "--test-key"), 0, "TEST KEY")
    expect("  CI refuses that signature", eco_ci(), 1, "sig_key")

    print("bench test key")
    e = run("nk_sign.py", "catalog", POC, KEYS / "test.pem", "--test-key")
    expect("--test-key signs without a passphrase", e, 0, "only bench brains")
    expect("CI refuses test signatures", ci(), 1, "sig_key")

    print("the real repository")
    trust_lines = (REPO / "software/noknok_signed.py").read_text(encoding="utf-8")
    check("ROOT, PRODUCT, RELEASE are found where the tools expect them",
          all("\n%s = \"" % n in trust_lines for n in ("ROOT", "PRODUCT", "RELEASE")))


CONSOLE = """
import ctypes, runpy, sys
from ctypes import wintypes as w
class Key(ctypes.Structure):
    _fields_ = [("type", w.WORD), ("down", w.BOOL), ("n", w.WORD), ("vk", w.WORD), ("scan", w.WORD), ("ch", w.WCHAR),
                ("state", w.DWORD)]
log, lines, sys.argv = sys.argv[1], sys.argv[2].split("|"), sys.argv[3:]
k = ctypes.windll.kernel32
k.CreateFileW.restype = w.HANDLE
con = k.CreateFileW("CONIN$", 0xC0000000, 3, None, 3, 0, None)
text = "".join(x + chr(13) for x in lines)
keys = (Key * len(text))(*[Key(1, True, 1, 13 if c == chr(13) else 0, 0, c, 0) for c in text])
k.WriteConsoleInputW(w.HANDLE(con), keys, len(text), ctypes.byref(w.DWORD()))
sys.stdout = sys.stderr = open(log, "w", encoding="utf-8")
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def at_console(args, lines):
    """nk_sign.py in its own hidden Windows console, with `lines` typed on its keyboard. Returns the output."""
    log, start = T / "console.log", subprocess.STARTUPINFO()
    start.dwFlags, start.wShowWindow = subprocess.STARTF_USESHOWWINDOW, 0
    try:
        subprocess.run([sys.executable, "-c", CONSOLE, str(log), "|".join(lines), str(BRAIN / "tools/signing/nk_sign.py")]
                       + [str(x) for x in args], creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=start, timeout=30)
    except subprocess.TimeoutExpired:
        pass
    return log.read_text(encoding="utf-8") if log.exists() else "no output"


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
