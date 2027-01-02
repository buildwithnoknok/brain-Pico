# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev227_candidate.py - DEV-227, tier S (host Python, no hardware, no network): a noknok release up to the signature.
#   make    - images + record + newest.json; the record is what the images are
#   refused - everything that must not reach a customer
#   signed  - with a key made for this run: verify, and the brain's own noknok_release.load() with signatures required
#   changed - an asset or the record changed after signing
#   repair  - DEV-59: a release that starts from a published one, brain code from a repair branch
# The images are made up, the module entries come from tools/fixtures/release/release.json. Needs an Ecosystem clone next to
# this repository (or its path as argument) and: pip install cryptography. Run from the repo root, without -I:
#   python tools/test_dev227_candidate.py [../Ecosystem]
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ECO = Path(sys.argv[1] if len(sys.argv) > 1 else REPO.parent / "Ecosystem")
sys.path[:0] = [str(REPO / "tools/image"), str(REPO / "tools/signing")]
import release_candidate as rc       # noqa: E402
import nk_sign                       # noqa: E402

T = Path(tempfile.mkdtemp())
VER, HEAD = rc.pico.code_version(), rc.pico.git("rev-parse", "HEAD")
FIX = json.loads((REPO / "tools/fixtures/release/release.json").read_text())
PUBLISHED = {}
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-78s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    fails += not cond


def run(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = rc.main([str(a) for a in args])
    return code, out.getvalue()


real_tool = rc.record_tool


def tool(eco):
    """The real release_record.py; only its downloads are replaced by the fixture."""
    rr = real_tool(str(ECO))
    rr.part_from_index = lambda name, url, commit=None: {k: v for k, v in dict(FIX["modules"], **FIX["bootloaders"])[name].items() if k != "bus"}
    return rr


rc.record_tool = tool
rc.published = PUBLISHED.get


def images(name, platform="esp32s3", version=VER, app=b"\xe9 image " * 5000, extra=None, entry=None, **man):
    d = T / name
    d.mkdir()
    tag = {"esp32s3": "brain-s3-", "pico2w": "brain-"}[platform] + version
    base = "noknok-brain-%s-%s-cp11.0.0" % (platform, version)
    files = {base + "-app.bin": app, "index.html": b"<p>repair</p>"} if platform == "esp32s3" else \
        {base + "-app.bin": app, base + ".uf2": b"uf2", base + "-wipe.uf2": b"uf2w"}
    settings = (REPO / "software/settings.toml").read_bytes()
    m = {"code_version": version, "brain_pico_commit": HEAD, "dirty": False,
         "files": [{"path": "settings.toml", "sha256": hashlib.sha256(settings).hexdigest()}]}
    m.update(man)
    files[base + ".json"] = json.dumps(m).encode()
    files.update(extra or {})
    e = {"version": version, "size": len(app), "sha256": hashlib.sha256(app).hexdigest(),
         "url": "https://github.com/buildwithnoknok/brain-Pico/releases/download/%s/%s-app.bin" % (tag, base)}
    e.update(entry or {})
    files["release-entry.json"] = json.dumps({platform: e}).encode()
    for n, data in files.items():
        (d / n).write_bytes(data)
    return d


def main():
    eco = T / "eco"
    (eco / "software").mkdir(parents=True)
    shutil.copy(ECO / "software/modules.json", eco / "software")
    s3, pico = images("s3"), images("pico", "pico2w")

    def make(out, *imgs, release="2.0.0", more=(), built_for=None):
        rc.pico.noknok_release = lambda: built_for or release        # DEV-59: tools/image/release.txt
        a = ["make", "--ecosystem", eco, "--release", release, "--out", T / out] + list(more)
        for i in imgs:
            a += ["--images", i]
        return run(*a)

    print("make")
    code, text = make("one", s3)
    check("S3 only: built, and says that the Pico is missing", code == 0 and "NOT COMPLETE: no image for pico2w" in text, text)
    check("  NEXT-STEPS.md says do not publish it", "do not publish" in (T / "one/NEXT-STEPS.md").read_text())
    code, text = make("two", s3, pico, more=["--severity", "security", "--notes", "Closes a gap.", "--min-app", "1.31.0"])
    rel = T / "two/ecosystem/software/releases"
    rec = json.loads((rel / "2.0.0/release.json").read_text())
    check("both images: complete", code == 0 and "NOT COMPLETE" not in text, text)
    check("severity, notes, min_app are in the record", (rec["severity"], rec["notes"], rec["min_app"]) ==
          ("security", "Closes a gap.", "1.31.0"))
    ok = True
    for e in rec["brain"].values():
        data = T.joinpath("two/assets", *e["url"].split("/")[-2:]).read_bytes()
        ok = ok and (len(data), hashlib.sha256(data).hexdigest()) == (e["size"], e["sha256"])
    check("size and sha256 of every image match its entry", ok)
    check("every module of the registry is in the record",
          set(rec["modules"]) == set(json.loads((eco / "software/modules.json").read_text())["modules"]))
    check("newest.json names it", json.loads((rel / "newest.json").read_text()) == {"format": 1, "newest": ["2.0.0"]})
    z = [p for p in (T / "two/assets").rglob("*.zip")]
    listed = {(e["tag"], n, e["sha256"]) for e in rec["downloads"] for n in e["files"]}
    there = {(p.parent.name, p.name, hashlib.sha256(p.read_bytes()).hexdigest()) for p in (T / "two/assets").rglob("*")
             if p.suffix in (".zip", ".uf2")}
    check("DEV-433: every file a customer installs by hand is in the record", there and listed == there, (listed, there))
    check("the S3 repair page is one zip", len(z) == 1 and "index.html" in zipfile.ZipFile(z[0]).namelist())
    check("nothing is signed", not list((T / "two").rglob("*.sig")))
    make("again", s3, pico, more=["--severity", "security", "--notes", "Closes a gap.", "--min-app", "1.31.0"])
    tree = lambda d: {p.relative_to(d).as_posix(): p.read_bytes() for p in d.rglob("*") if p.is_file()}   # noqa: E731
    check("the same input gives the same files", tree(T / "two") == tree(T / "again"))

    print("refused")
    key = b"-----BEGIN PRIVATE KEY-----\n" + b"A" * 60
    for i, (name, img, why) in enumerate((
            ("a test image (9.0.1)", images("r1", version="9.0.1"), "a test image"),
            ("an image from another commit", images("r2", brain_pico_commit="0" * 40), "another commit"),
            ("an image with uncommitted changes", images("r3", dirty=True), "uncommitted"),
            ("an entry with another sha256", images("r4", entry={"sha256": "0" * 64}), "not the file in its entry"),
            ("an entry that points somewhere else", images("r5", entry={"url": "https://example.com/x-app.bin"}), "not a release file"),
            ("a private key in a file", images("r6", extra={"x.bin": b"\0" + key}), "holds a private key"),
            ("a WiFi password in the image", images("r7", app=b'\0\nCIRCUITPY_WIFI_PASSWORD = "geheim"\n'), "holds a WiFi password"),
            ("a bench server in the settings", images("r8", app=b'\nNOKNOK_BENCH_RELEASES = "http://x"\n'), "holds a bench setting"),
            ("a personal file on the drive", images("r9", files=[{"path": "data/wifi.json", "sha256": ""}]), "must not be in a public"),
            ("somebody's own settings.toml", images("r10", files=[{"path": "settings.toml", "sha256": "0" * 64}]), "not one of this"))):
        code, text = make("no%d" % i, img)
        check(name, code == 1 and "REFUSED" in text and why in text and not (T / ("no%d" % i)).exists(), text)
    check("the words alone are fine (every image holds them)", make("words", images(
        "w", app=b'-----BEGIN PRIVATE KEY-----\0 ----\0NOKNOK_TEST_KEY\0CIRCUITPY_WIFI_PASSWORD = ""\n'))[0] == 0)
    PUBLISHED[rec["brain"]["esp32s3"]["url"]] = b"other bytes"
    code, text = make("tag", s3)
    check("a tag that already serves other bytes", code == 1 and "other bytes" in text, text)
    PUBLISHED[rec["brain"]["esp32s3"]["url"]] = b"\xe9 image " * 5000
    check("  the same bytes are fine (a second try)", make("tag2", s3)[0] == 0)
    PUBLISHED.clear()
    for n, mine, there, good in (("2.1.0", "2.0.0", False, False), ("2.1.0", "2.0.0", True, True), ("2.1.0", "2.2.0", True, False), ("3.0.0", "2.0.0", True, False)):
        if there:
            PUBLISHED[rec["brain"]["esp32s3"]["url"]] = b"\xe9 image " * 5000
        code, text = make("for%s-%s-%d" % (n, mine, there), s3, release=n, built_for=mine)
        check("images built for %s%s in release %s: %s" % (mine, ", already public," if there else "", n, "accepted" if good else "refused"),
              (code == 0) == good and (good or "release.txt" in text), text)
    for n in ("2.0.0", "3.1.0"):
        d = eco / "software/releases" / n
        d.mkdir(parents=True)
        (d / "release.json").write_text('{"brain": {}, "bootloaders": {}, "modules": {}}')
    for n, good in (("2.0.0", False), ("1.9.9", True), ("3.0.9", False), ("2.0.1", True), ("two", False)):
        code, text = make("n" + n, s3, release=n)
        check("2.0.0 and 3.1.0 are published, new number %s: %s" % (n, "accepted" if good else "refused"), (code == 0) == good, text)
    check("  newest.json keeps the other major", json.loads(
        (T / "n2.0.1/ecosystem/software/releases/newest.json").read_text())["newest"] == ["3.1.0", "2.0.1"])

    print("signed with a key made for this run")
    with contextlib.redirect_stdout(io.StringIO()):
        pub = nk_sign.keygen(str(T), "release", "only for this run").hex()
    path = rel / "2.0.0/release.json"

    def verify(*more):
        sys.modules.pop("noknok_signed", None)
        return run("verify", T / "two", *more)
    code, text = verify("--test-key", pub)
    check("not signed yet: refused", code == 1 and "not signed" in text, text)
    with contextlib.redirect_stdout(io.StringIO()):
        nk_sign.sign(str(T / "release.pem"), "release", str(path), "only for this run", ask=lambda q: "SIGN")
    code, text = verify("--test-key", pub)
    check("signed: PASS", code == 0, text)
    code, text = verify()
    check("a test key is not good for customers", code == 1 and "sig_key" in text, text)

    sys.modules.pop("noknok_signed", None)
    rules = rc.ci_verify.load_rules()
    rules.nk.signed_only = lambda: True
    shown = io.StringIO()
    with contextlib.redirect_stdout(shown):
        nk_sign.show("release", rec)
    check("DEV-433: the person who signs sees every image customers install by hand",
          all(n in shown.getvalue() and s in shown.getvalue() for _, n, s in listed))
    check("DEV-433: a damaged image list is not signed", "" != nk_sign.misfit("release", dict(rec, downloads=["x"]))
          and nk_sign.misfit("release", rec) == "")
    rules.nk.store().set(rules.KEYS_STORE, {"seq": 0, "product": pub, "release": pub})
    import noknok_release as nr
    data, sig = path.read_bytes(), path.with_name("release.json.sig").read_bytes()
    r = nr.load(data, sig)
    check("the brain takes the record, signature required", r["signed"] is True and r["noknok"] == "2.0.0")
    try:
        nr.load(data.replace(b"security", b"normal"), sig)
        check("the brain refuses a changed record", False)
    except nr.ReleaseError as e:
        check("the brain refuses a changed record", "sig_bad" in str(e), str(e))

    print("changed after signing")
    img = T.joinpath("two/assets", *rec["brain"]["pico2w"]["url"].split("/")[-2:])
    for name, p, why in (("one more byte in an image", img, "not the file in the signed"),
                         ("one more byte in a recovery file", img.with_name(img.name.replace("-app.bin", ".uf2")), "not the file in the signed"),
                         ("one more byte in the record", path, "not good")):
        old = p.read_bytes()
        p.write_bytes(old + b" ")
        code, text = verify("--test-key", pub)
        check(name, code == 1 and why in text, text)
        p.write_bytes(old)
    page = next((T / "two/assets").rglob("*-browser-repair.zip"))
    sums, old = page.with_name("SHA256SUMS"), page.read_bytes()
    lines = sums.read_text()
    page.write_bytes(old + b" ")
    sums.write_text(lines.replace(hashlib.sha256(old).hexdigest(), hashlib.sha256(old + b" ").hexdigest()), newline="\n")
    code, text = verify("--test-key", pub)
    check("DEV-433: repair page and its checksum changed together", code == 1 and "not the file in the signed" in text, text)
    page.write_bytes(old)
    sums.write_text(lines, newline="\n")
    page.with_name("extra.uf2").write_bytes(b"x")
    code, text = verify("--test-key", pub)
    check("DEV-433: an extra image next to the signed ones", code == 1 and "not in the signed record" in text, text)
    page.with_name("extra.uf2").unlink()
    check("back to normal: PASS", verify("--test-key", pub)[0] == 0)

    print("repair (DEV-59)")
    old = eco / "software/releases/2.0.0"
    shutil.copy(path, old)
    sys.modules.pop("noknok_signed", None)
    code, text = make("rep0", s3, pico, release="2.0.1", more=["--base", "2.0.0"])
    check("the old release is not signed: refused", code == 1 and "not signed" in text, text)
    shutil.copy(path.with_name("release.json.sig"), old)
    code, text = make("rep1", s3, pico, release="2.0.1", more=["--base", "2.0.0"])
    check("signed with a key that is not ours: refused", code == 1 and "sig_key" in text, text)
    rc.BASE_KEYS[rules.KEYS_STORE] = {"seq": 0, "product": pub, "release": pub}
    # A checkout as on release/2.0: older brain code, without release.txt
    src = T / "source"
    (src / "software/boards").mkdir(parents=True)
    (src / "software/noknok_main.py").write_text('CODE_VERSION = "%s.1"\n' % VER)
    shutil.copy(REPO / "software/settings.toml", src / "software")
    for cmd in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "fix"]):
        subprocess.run(["git", "-C", str(src)] + cmd, check=True, capture_output=True)
    head = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    fixed = [images("fix-" + p, p, version=VER + ".1", app=b"\xe9 fixed " * 5000, brain_pico_commit=head) for p in ("esp32s3", "pico2w")]
    for p in (src / ".git").rglob("*"):
        p.chmod(0o700)                                      # git's files are read-only: Windows could not delete them
    here = rc.pico.REPO, rc.pico.SW
    code, text = make("rep2", *fixed, release="2.0.1", more=["--base", "2.0.0", "--source", src])
    new = json.loads((T / "rep2/ecosystem/software/releases/2.0.1/release.json").read_text()) if code == 0 else {}
    check("brain code from the repair branch, modules and bootloaders as in 2.0.0", code == 0 and
          (new["modules"], new["bootloaders"]) == (rec["modules"], rec["bootloaders"])
          and {e["version"] for e in new["brain"].values()} == {VER + ".1"}, text)
    md = (T / "rep2/NEXT-STEPS.md").read_text() if code == 0 else ""
    check("  the person who signs sees what changed", "repair of release 2.0.0" in md and "%s -> %s.1" % (VER, VER) in md
          and md.count("CHANGED ") == 2 and md.count("unchanged ") == len(rec["modules"]) + len(rec["bootloaders"]), md)
    rc.pico.REPO, rc.pico.SW = here
    code, text = make("rep3", *fixed, release="2.0.1", more=["--base", "2.0.0"])
    check("  the same images without --source: refused", code == 1, text)
    for base, why in (("2.0.7", "not published"), ("../2.0.0", "not published")):
        code, text = make("rep-" + base.strip("./"), s3, pico, release="2.0.1", more=["--base", base])
        check("base %s: refused" % base, code == 1 and why in text, text)
    knob = json.loads((old / "release.json").read_text())["modules"]["knob"]["version"]
    FIX["modules"]["knob"]["version"] = "0.0.1"
    code, text = make("rep4", s3, pico, release="2.0.1", more=["--base", "2.0.0", "--take", "knob"])
    check("a named module that is older than the released one: refused", code == 1 and "knob 0.0.1 is older than %s" % knob in text, text)
    aside = eco / "software/releases/withdrawn"
    aside.mkdir()
    shutil.copytree(old, aside / "2.0.1")
    code, text = make("rep5", s3, pico, release="2.0.1", more=["--base", "2.0.0"])
    check("a withdrawn number: refused", code == 1 and "exists already" in text, text)


try:
    main()
finally:
    shutil.rmtree(T)
check("the key and all files are deleted", not T.exists())
print("ALL PASS (0 failures)" if not fails else "%d FAILURE(S)" % fails)
sys.exit(1 if fails else 0)
