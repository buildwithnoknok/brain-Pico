#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# release_candidate.py - DEV-227: everything of one noknok release, ready to be signed. It publishes nothing.
#
#   python3 -I tools/image/release_candidate.py make --ecosystem DIR --release 2.0.0 --images DIR [--images DIR ...]
#           [--severity security] [--notes TEXT] [--min-app 1.31.0] [--source DIR] [--base 2.0.0 [--take knob@COMMIT ...]] --out DIR
#   python3 -I tools/image/release_candidate.py verify DIR [--test-key PUBLIC]
#
# make (the workflow brain-release runs it):
#   --images     a folder made by build_brain_s3.py (or the Pico's builder): it holds release-entry.json
#   --ecosystem  a checkout of the Ecosystem repository: modules.json, software/tools/release_record.py, earlier releases
#   --source     the checkout the images were built from, when it is not this one (a repair branch, DEV-59)
#   --base       a repair: every module and bootloader from that published, signed release. Main is not read.
#   --take       ... except this part: NAME (newest main) or NAME@COMMIT (a repair branch of the module)
#   OUT/assets/<tag>/                      the files of one GitHub release per platform: slot image, recovery files, checksums
#   OUT/ecosystem/software/releases/       <number>/release.json (NOT signed) and newest.json, as they go into Ecosystem
#   OUT/NEXT-STEPS.md                      how to sign and publish
# It refuses: test images, another version or commit than this checkout, an uncommitted build, a file that is not the
# one in the entry, anything that looks like a password, key or personal file, a number that is not newer than every
# published one of its major, a tag that already serves other bytes, and a part that is older than in an earlier release.
#
# verify: after signing. Every asset is the one in the record, and the signature passes the brain's own check.
# --test-key is for trying the pipeline: a signature that only bench brains accept.
#
# The tool never sees a private key (ADR-018): a person signs OUT/ecosystem/.../release.json on their own computer.
# Standard library only.
import argparse
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import re
import shutil
import sys
import urllib.error
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "signing")]
import build_brain_uf2 as pico       # noqa: E402  (git, code_version, sha256)
import ci_verify                     # noqa: E402
from check_release import FORBIDDEN  # noqa: E402

ASSET = re.compile(r"^https://github\.com/buildwithnoknok/brain-Pico/releases/download/([\w.-]+)/([\w.+-]+)$")
# Values, not the words: the image holds the words (its TLS library reads keys, the noknok code reads settings).
SECRETS = (("a private key", re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----\s+[A-Za-z0-9+/]{40}")),
           ("a WiFi password", re.compile(rb"(?m)^\s*CIRCUITPY_WIFI_PASSWORD\s*=\s*\"[^\"\r\n]+\"")),
           ("a GitHub token", re.compile(rb"\b(gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{50})")),
           ("a bench setting", re.compile(rb"(?m)^\s*NOKNOK_(TEST_KEY|BENCH_RELEASES)\s*=\s*\"[^\"\r\n]+\"")))


BASE_KEYS = {}                       # only the test puts its own key here


class Refused(Exception):
    pass


def need(ok, text):
    if not ok:
        raise Refused(text)


def read(*path):
    with open(os.path.join(*path), "rb") as f:
        return f.read()


def write(data, *path):
    path = os.path.join(*path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def record_tool(ecosystem):
    path = os.path.join(ecosystem, "software", "tools", "release_record.py")
    spec = importlib.util.spec_from_file_location("release_record", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def base_record(ecosystem, number):
    """The published record a repair starts from, only with a good signature."""
    path = os.path.join(ecosystem, "software", "releases", number, "release.json")
    need(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", number) and os.path.isfile(path), "release %s is not published" % number)
    rules = ci_verify.load_rules()
    ci_verify.use_replaced_keys(rules, ecosystem)
    rules.nk.store().update(BASE_KEYS)
    level, why = ci_verify.signature(rules, pathlib.Path(path), "release")
    need(level == "ok", "release %s: %s" % (number, why))
    rec = json.loads(read(path))
    need(rec["noknok"] == number, "release %s: its record says %s" % (number, rec["noknok"]))
    return rec


def changes(old, new):
    """One line per part: what the person who signs a repair has to look at."""
    out = []
    for g in ("brain", "bootloaders", "modules"):
        for n in sorted(set(old[g]) | set(new[g])):
            a, b = old[g].get(n), new[g].get(n)
            same = a and b and a["sha256"] == b["sha256"]
            out.append("%-10s %-11s %-13s %s" % ("unchanged" if same else "CHANGED", g, n, b["version"] if same else
                       "%s -> %s" % (a["version"] if a else "none", b["version"] if b else "none")))
    return out


def published(url):
    """The bytes behind a URL, None when there is nothing (replaced by the test)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "noknok-release"}), timeout=60) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def settings_files():
    """sha256 of every settings.toml in this repository: the only ones an image may hold."""
    out = {pico.sha256(read(pico.SW, "settings.toml"))}
    boards = os.path.join(pico.SW, "boards")
    for b in os.listdir(boards):
        p = os.path.join(boards, b, "settings.toml")
        if os.path.isfile(p):
            out.add(pico.sha256(read(p)))
    return out


def image(folder):
    """Check one build folder. Returns (brain entry for the record, tag, name, slot image file, {file: bytes})."""
    entries = json.loads(read(folder, "release-entry.json"))
    need(len(entries) == 1, "%s: release-entry.json must hold one platform" % folder)
    (platform, e), = entries.items()
    m = ASSET.match(str(e.get("url")))
    need(m, "%s: the url is not a release file of brain-Pico" % platform)
    tag, file = m.groups()
    need(file.endswith("-app.bin"), "%s: the slot image is not called ...-app.bin" % platform)
    name = file[:-len("-app.bin")]
    app = read(folder, file)
    need(len(app) == e["size"] and pico.sha256(app) == e["sha256"], "%s: %s is not the file in its entry" % (platform, file))
    man = json.loads(read(folder, name + ".json"))
    want = pico.code_version()
    need(e["version"] == want == man["code_version"], "%s: image %s, this checkout is %s (a test image?)"
         % (platform, e["version"], want))
    need(tag.endswith("-" + want), "%s: tag %s does not name version %s" % (platform, tag, want))
    need(man["brain_pico_commit"] == pico.git("rev-parse", "HEAD").strip(), "%s: built from another commit" % platform)
    need(not man.get("dirty"), "%s: built with uncommitted changes" % platform)
    allowed = settings_files()
    for f in man.get("files", ()):
        low = f["path"].lower()
        need(not any(x in low for x in FORBIDDEN), "%s: %s must not be in a public image" % (platform, f["path"]))
        if low.endswith("settings.toml"):
            need(f["sha256"] in allowed, "%s: its settings.toml is not one of this repository" % platform)
    files = {n: read(folder, n) for n in sorted(os.listdir(folder)) if n != "release-entry.json"}
    for n, data in files.items():
        for what, pattern in SECRETS:
            need(not pattern.search(data), "%s: %s holds %s" % (platform, n, what))
    return dict(e, platform=platform), tag, name, file, files


def pack(name, file, files):
    """The files of the GitHub release: slot image and manifest as they are, the browser page as one zip."""
    out = {n: d for n, d in files.items() if n in (file, name + ".json") or n.endswith(".uf2")}
    if "index.html" in files:
        tmp = io.BytesIO()
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for n, d in files.items():
                z.writestr(zipfile.ZipInfo(n, (2026, 1, 1, 0, 0, 0)), d)      # fixed time: same files, same zip
        out[name + "-browser-repair.zip"] = tmp.getvalue()
    out["SHA256SUMS"] = "".join("%s  %s\n" % (pico.sha256(d), n) for n, d in sorted(out.items())).encode()
    return out


def by_hand(assets, brains):
    """DEV-433: `downloads` of the record, the files a customer installs by hand (.uf2, repair page), so that a file
    somebody replaces on GitHub is noticed (check_images.py). The slot image is in `brain` already."""
    out = []
    for e in brains:
        tag, slot = ASSET.match(e["url"]).groups()
        for n, d in sorted(assets[tag].items()):
            if n != slot and not n.endswith(".json") and n != "SHA256SUMS":
                out.append({"platform": e["platform"], "version": e["version"], "tag": tag, "files": [n],
                            "size": len(d), "sha256": pico.sha256(d)})
    return out


def make(a):
    need(not os.path.exists(a.out) or not os.listdir(a.out), "%s is not empty" % a.out)
    if a.source:
        pico.REPO, pico.SW = os.path.abspath(a.source), os.path.join(os.path.abspath(a.source), "software")
    rr = record_tool(a.ecosystem)
    need(rr.SEMVER.match(a.release), "the release number must look like 2.0.0")
    number = tuple(int(x) for x in a.release.split("."))
    old = os.path.join(a.ecosystem, "software", "releases")
    newest = rr.newest(old) if os.path.isdir(old) else {"format": rr.FORMAT, "newest": []}
    for n in newest["newest"]:
        v = tuple(int(x) for x in n.split("."))
        need(v[0] != number[0] or v < number, "release %s is published, %s is not newer" % (n, a.release))
    for there in (os.path.join(old, a.release), os.path.join(old, rr.WITHDRAWN, a.release)):
        need(not os.path.exists(there), "release %s exists already" % a.release)
    base = base_record(a.ecosystem, a.base) if a.base else None

    brains, assets = [], {}
    for folder in a.images:
        e, tag, name, file, files = image(folder)
        there = published(e["url"])
        need(there is None or pico.sha256(there) == e["sha256"],
             "%s is published with other bytes: a new image needs a new code.py version" % e["url"])
        # DEV-59: a brain flashed by cable looks for the record of this number. Code before 0.140 knows none.
        mine = pico.noknok_release() if os.path.isfile(os.path.join(pico.REPO, "tools", "image", "release.txt")) else a.release
        need(mine == a.release or there and tuple(int(x) for x in mine.split(".")) < number and mine.split(".")[0] == a.release.split(".")[0],
             "the images are built for release %s, not %s: change tools/image/release.txt" % (mine, a.release))
        need(tag not in assets, "two images for tag %s" % tag)
        brains.append(e)
        assets[tag] = pack(name, file, files)
        print("image  %-8s %s, %d bytes%s" % (e["platform"], e["version"], e["size"], ", already published" if there else ""))

    with open(os.path.join(a.ecosystem, "software", "modules.json"), encoding="utf-8") as f:
        registry = json.load(f)
    try:
        rec = rr.build(a.release, a.circuitpython, registry, brains, a.severity, a.notes, a.min_app, by_hand(assets, brains),
                       base, a.take)
    except rr.RecordError as ex:
        raise Refused(str(ex))
    text = rr.dumps(rec).encode()
    bad = rr.problems(rec, len(text), online=False)
    bad = bad or (rr.older_parts(rec, old) if os.path.isdir(old) else [])
    need(not bad, "; ".join(bad))

    kept = [n for n in newest["newest"] if int(n.split(".")[0]) != number[0]] + [a.release]
    kept.sort(key=lambda n: [int(x) for x in n.split(".")], reverse=True)
    rel = os.path.join(a.out, "ecosystem", "software", "releases")
    write(text, rel, a.release, "release.json")
    write((json.dumps({"format": rr.FORMAT, "newest": kept}) + "\n").encode(), rel, "newest.json")
    for tag, files in assets.items():
        for n, d in files.items():
            write(d, a.out, "assets", tag, n)
    lacks = [p for p in rr.PLATFORMS if p not in rec["brain"]]
    diff = changes(base, rec) if base else []
    write(steps(a.release, sorted(assets), pico.sha256(text), lacks, a.base, diff).encode(), a.out, "NEXT-STEPS.md")
    for g in ("modules", "bootloaders"):
        for n, e in rec[g].items():
            print("%-11s %-13s %s" % (g, n, e["version"]))
    if base:
        print("repair of %s:" % a.base)
        print("\n".join("  " + x for x in diff))
    for p in lacks:
        print("NOT COMPLETE: no image for %s" % p)
    print("release.json: noknok %s, %d bytes, sha256 %s, not signed" % (a.release, len(text), pico.sha256(text)))


def steps(release, tags, sha, lacks, base=None, diff=()):
    commit = pico.git("rev-parse", "HEAD").strip()
    path = "ecosystem/software/releases/%s/release.json" % release
    out = ["# noknok release %s: next steps" % release, "",
           "Candidate from brain-Pico commit `%s`. Nothing is published yet." % commit, ""]
    if base:
        out += ["This is a **repair of release %s**. Compared with it:" % base, "", "```"] + list(diff) + ["```", ""]
    if lacks:
        out += ["**Not complete:** no image for %s. The Ecosystem check refuses such a record, so do not publish it."
                % ", ".join(lacks), ""]
    out += ["1. **Test it.** Install the images on bench brains (brain-Pico `tools/image/README.md`).",
            "2. **Sign it** (only the owner of the release key, on their own computer, never in CI or an agent session):", "",
            "   ```", "   python tools/signing/nk_sign.py sign <release key.pem> release %s" % path, "   ```", "",
            "   It shows the whole record first. Compare the sha256: it must be `%s`." % sha,
            "   Only then type `SIGN` and the passphrase. Any other answer signs nothing.",
            "3. **Check it:** `python -I tools/image/release_candidate.py verify <this folder>` must say PASS.",
            "4. **Publish the images** (after the owner's go). `--latest=false` keeps the Pico recovery links working:", "", "   ```"]
    out += ["   gh release create %s --repo buildwithnoknok/brain-Pico --target %s --latest=false --title \"noknok %s: %s\" "
            "--notes-file <notes.md> assets/%s/*" % (t, commit, release, t, t) for t in tags]
    out += ["   ```", "", "5. **Publish the record:** copy `ecosystem/` over an Ecosystem branch, commit `release.json`, "
            "`release.json.sig` and `newest.json` together, open a pull request. Merge it only when the checks",
            "   `release-record` (downloads every part again) and `signatures` are green. With the merge, customers can get it.", ""]
    return "\n".join(out)


def verify(a):
    rules = ci_verify.load_rules()
    if a.test_key:
        rules.nk.store().set(rules.KEYS_STORE, {"seq": 0, "product": a.test_key, "release": a.test_key})
        print("TEST KEY: customers' brains refuse this signature. Never publish it")
    eco = os.path.join(a.folder, "ecosystem")
    need(ci_verify.check_releases(rules, eco, "required") == 0, "the signature is missing or not good")
    rel = os.path.join(eco, "software", "releases")
    number = [n for n in os.listdir(rel) if os.path.isdir(os.path.join(rel, n))]
    need(len(number) == 1, "one release expected, found %s" % number)
    rec = json.loads(read(rel, number[0], "release.json"))
    need(rec["noknok"] == number[0] and number[0] in json.loads(read(rel, "newest.json"))["newest"],
         "folder, record and newest.json do not name the same release")
    need(rec["brain"], "the record has no brain image")
    for platform, e in rec["brain"].items():
        m = ASSET.match(e["url"])
        need(m, "%s: the url is not a release file of brain-Pico" % platform)
        data = read(a.folder, "assets", *m.groups())
        need(len(data) == e["size"] and hashlib.sha256(data).hexdigest() == e["sha256"],
             "%s: %s is not the file in the signed record" % (platform, m.group(2)))
        print("  ok       %s %s" % (platform, m.group(2)))
    signed = set()
    for e in rec.get("downloads", []):
        for n in e["files"]:
            data = read(a.folder, "assets", e["tag"], n)
            need(len(data) == e["size"] and hashlib.sha256(data).hexdigest() == e["sha256"],
                 "%s: %s is not the file in the signed record" % (e["platform"], n))
            signed.add((e["tag"], n))
            print("  ok       %s %s" % (e["platform"], n))
    signed |= {ASSET.match(e["url"]).groups() for e in rec["brain"].values()}
    for tag in os.listdir(os.path.join(a.folder, "assets")):
        for n in os.listdir(os.path.join(a.folder, "assets", tag)):
            need((tag, n) in signed or n.endswith(".json") or n == "SHA256SUMS", "%s: %s is not in the signed record" % (tag, n))
        lines = read(a.folder, "assets", tag, "SHA256SUMS").decode().splitlines()
        sums = {n: h for h, n in (ln.split("  ", 1) for ln in lines)}
        have = {n: pico.sha256(read(a.folder, "assets", tag, n)) for n in os.listdir(os.path.join(a.folder, "assets", tag))
                if n != "SHA256SUMS"}
        need(sums == have, "%s: the files are not those in SHA256SUMS" % tag)


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("--ecosystem", required=True)
    m.add_argument("--release", required=True)
    m.add_argument("--circuitpython", default="11.0.0")
    m.add_argument("--images", action="append", required=True)
    m.add_argument("--severity", choices=("normal", "security"))
    m.add_argument("--notes")
    m.add_argument("--min-app")
    m.add_argument("--source")
    m.add_argument("--base")
    m.add_argument("--take", action="append", default=[])
    m.add_argument("--out", required=True)
    v = sub.add_parser("verify")
    v.add_argument("folder")
    v.add_argument("--test-key")
    a = ap.parse_args(argv)
    try:
        (make if a.cmd == "make" else verify)(a)
    except (Refused, OSError, ValueError, KeyError) as ex:
        print("REFUSED: %s" % (ci_verify.safe(ex, 600) if isinstance(ex, Refused) else repr(ex)))
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
