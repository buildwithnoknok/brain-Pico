#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""check_images.py - are the brain images customers download still the ones we built? (DEV-433)

  python -I tools/image/check_images.py check [--ecosystem <folder>] [--mode report|required]
  python -I tools/image/check_images.py list <build folder> <release tag>      writes <build folder>/downloads.json

A customer copies a recovery image (.uf2) to the brain by hand, so the brain's signature check never sees it, and
everybody with write access can replace a file of a release. `check` downloads every image of the brain-Pico releases
and compares it with what was written down when it was built:

  1. `downloads` and `brain` in the signed release records (Ecosystem software/releases/*/release.json and releases/withdrawn/*/; needs --ecosystem)
  2. tools/image/published.json, for releases that belong to no release record

Reported as an error: another file under a known name, also in its .sha256 file; a listed image or release that is gone;
an image on no list in a normal (not pre-) release, or in any release that has listed images; two lists that disagree; a record with a wrong signature.
Images on no list in a pre-release with no listed image are test builds: shown, no error.
(A finished release that was switched to pre-release has listed images, so an added file is still an error.)
--mode required: a record without a signature is an error too. For the time after the real keys exist (DEV-401).

`list` is for a new image: it reads the files of OUR build, never the uploaded ones. Its output goes into the release
record (release_record.py build --downloads) or into published.json, in the same step as the release.
Standard library only. Exit code: 0 good, 1 errors, 2 could not check (network, cut-off or unreadable answer).
In a GitHub job it also writes what differs to $GITHUB_OUTPUT, for alert.py.
--test replaced | unreachable: a trial of the alarm (DEV-449). The expected value of one image is made wrong in memory, or
GitHub "does not answer". It always fails and changes nothing.
"""
import argparse
import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "signing"))
import ci_verify as cv      # noqa: E402

REPO = "buildwithnoknok/brain-Pico"
API = "https://api.github.com/repos/%s/releases?per_page=%d&page=%d"
PAGE = 30       # GitHub needs 10 s and more for 100 releases, and gives up at times (HTTP 504)
PUBLISHED = os.path.join(HERE, "published.json")
HARMLESS = (".json", ".sha256", ".txt", "sha256sums")     # everything else in a release can end up on a brain
ASSET = re.compile(r"https://github\.com/%s/releases/download/([\w.-]+)/([\w.-]+)" % re.escape(REPO))
TAG, FILE = re.compile(r"[A-Za-z0-9][\w.-]*"), re.compile(r"[A-Za-z0-9][\w.-]*")


class CannotCheck(Exception):
    pass


def get(url):
    head = {"User-Agent": "noknok-image-check"}
    if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
        head["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    for attempt in (1, 2, 3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=60) as r:
                return r.read()
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:     # the last: cut off in the middle
            why = e
            if attempt < 3:
                time.sleep(5 * attempt)
    raise CannotCheck("%s: %s" % (url, why))


def releases(get=get):
    out, page = [], 1
    while True:
        url = API % (REPO, PAGE, page)
        try:
            part = json.loads(get(url))
            out += [r for r in part if not r.get("draft")]
            for r in part:      # everything compare() reads, so that a strange answer ends here
                r["tag_name"], [(a["name"], a["browser_download_url"]) for a in r["assets"]]
        except (ValueError, AttributeError, KeyError, TypeError):
            raise CannotCheck("%s: not a list of releases" % url)
        if len(part) < PAGE:
            return out
        page += 1


def entry_problem(e):
    """What is wrong with one entry of a `downloads` list, or None."""
    if not isinstance(e, dict):
        return "not an entry"
    if not TAG.fullmatch(str(e.get("tag"))):
        return "bad tag"
    if not isinstance(e.get("files"), list) or not e["files"] or not all(FILE.fullmatch(str(f)) for f in e["files"]):
        return "bad files"
    if type(e.get("size")) is not int or e["size"] <= 0:
        return "bad size"
    if not re.fullmatch(r"[0-9a-f]{64}", str(e.get("sha256"))):
        return "bad sha256"
    return None


def expected(sources, say):
    """{(tag, file): (sha256, size, source)} of [(source, downloads list)]."""
    want = {}
    for source, entries in sources:
        if not isinstance(entries, list):
            say("ERROR", "%s: downloads is not a list" % source)
            continue
        for e in entries:
            why = entry_problem(e)
            if why:
                say("ERROR", "%s: an entry has a %s" % (source, why) if why != "not an entry" else "%s: %s" % (source, why))
                continue
            for f in e["files"]:
                new, old = (e["sha256"], e["size"], source), want.get((e["tag"], f))
                if old and old[:2] != new[:2]:
                    say("ERROR", "%s %s: %s and %s disagree" % (e["tag"], f, old[2], source))
                want.setdefault((e["tag"], f), new)
    return want


def records(ecosystem, mode, say):
    """[(source, downloads list)] of every release record whose signature is not wrong."""
    out, rules = [], cv.load_rules()
    state = cv.use_replaced_keys(rules, ecosystem)
    if state and state[0] != "ok":
        say("ERROR", "software/keys.json: %s" % state[1])
    top = Path(ecosystem, "software", "releases")       # withdrawn/: taken back (DEV-59), but its files are still on GitHub
    for path in sorted(top.glob("*/release.json")) + sorted(top.glob("withdrawn/*/release.json")):
        name = "release record %s" % path.parent.name
        level, why = cv.signature(rules, path, "release")
        if level == "error" or (level == "missing" and mode == "required"):
            say("ERROR", "%s: %s. Not used" % (name, why))
            continue
        if level == "missing":
            say("warning", "%s: %s" % (name, why))
        try:
            rec = json.loads(path.read_bytes())
            out.append((name, rec.get("downloads", [])))
            for e in rec["brain"].values():         # the image a brain installs itself, when it is one of our releases
                m = ASSET.fullmatch(e["url"])
                if m:
                    out.append((name, [{"tag": m[1], "files": [m[2]], "size": e["size"], "sha256": e["sha256"]}]))
        except (ValueError, AttributeError, KeyError, TypeError):
            say("ERROR", "%s: not a record" % name)
    return out


def compare(want, rels, say, get=get, differs=None):
    seen = set()
    listed = {tag for tag, _ in want}

    def bad(tag, name, what, text):
        say("ERROR", text)
        if differs is not None:     # for the public alert: which image and what kind, nothing else
            differs.append("%s %s: %s" % (cv.safe(tag), cv.safe(name), what))

    for r in rels:
        tag, pre = r["tag_name"], bool(r.get("prerelease"))
        assets = {a["name"]: a["browser_download_url"] for a in r["assets"]}
        for name in sorted(assets):
            key = (tag, name)
            if key not in want:
                if not name.lower().endswith(HARMLESS):
                    text = "%s %s: on no list" % (cv.safe(tag), cv.safe(name))
                    if pre and tag not in listed:
                        say("note", text + " (test build)")
                    else:
                        bad(tag, name, "on no list", text + ". Nobody wrote down that we published it")
                continue
            seen.add(key)
            sha, size, source = want[key]
            data = get(assets[name])
            have = hashlib.sha256(data).hexdigest()
            if have != sha or len(data) != size:
                bad(tag, name, "replaced", "%s %s: REPLACED. sha256 is %s, %s says %s" % (tag, name, have, source, sha))
                continue
            if name + ".sha256" in assets:
                line = get(assets[name + ".sha256"]).decode("ascii", "replace").split()
                if line[:1] != [sha]:
                    bad(tag, name + ".sha256", "does not fit the image",
                        "%s %s.sha256: does not show the sha256 of %s" % (tag, name, source))
                    continue
            say("ok", "%s %s (%s)" % (tag, name, source))
    for tag, name in sorted(set(want) - seen):
        bad(tag, name, "missing", "%s %s: listed in %s, but not in the release" % (tag, name, want[(tag, name)][2]))


def check(ecosystem=None, mode="report", published=PUBLISHED, rels=None, get=get, differs=None, test=None):
    """Number of errors."""
    errors = []

    def say(level, text):
        print("%-8s%s" % (level, text))
        if level == "ERROR":
            errors.append(text)

    sources = [("published.json", json.loads(Path(published).read_bytes())["downloads"])]
    if ecosystem:
        sources += records(ecosystem, mode, say)
    want = expected(sources, say)
    if test == "unreachable":
        raise CannotCheck("this is a test")
    if test == "replaced":
        key = min(want)
        want[key] = ("0" * 64, want[key][1], "a wrong value on purpose (test)")
    compare(want, releases(get) if rels is None else rels, say, get, differs)
    print("\n%s: %d images on the lists, %d errors" % ("FAIL" if errors else "PASS", len(want), len(errors)))
    return len(errors)


def entries(folder, tag):
    """The `downloads` entries of the .uf2 files in a build folder. Files with the same content share one entry."""
    if not TAG.fullmatch(tag):
        sys.exit("bad tag")
    by_sha, version = {}, {}
    for j in sorted(Path(folder).glob("*.json")):
        m = json.loads(j.read_bytes())
        if isinstance(m, dict) and m.get("sha256") and str(m.get("image", "")).endswith(".uf2"):
            if m.get("dirty") is not False:
                sys.exit("NOTHING WRITTEN: %s was not built from a clean commit" % m["image"])
            version[m["sha256"]] = m.get("code_version")
    for f in sorted(Path(folder).glob("*.uf2")):
        data = f.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        if sha not in version:
            sys.exit("NOTHING WRITTEN: %s fits no build description (.json) in this folder" % f.name)
        e = by_sha.setdefault(sha, {"platform": "pico2w", "version": version[sha], "tag": tag, "files": [],
                                    "size": len(data), "sha256": sha})
        e["files"].append(f.name)
    if not by_sha:
        sys.exit("NOTHING WRITTEN: no .uf2 in %s" % folder)
    return sorted(by_sha.values(), key=lambda e: e["files"])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="check_images.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--ecosystem")
    c.add_argument("--mode", choices=("report", "required"), default="report")
    c.add_argument("--test", choices=("replaced", "unreachable"))
    n = sub.add_parser("list")
    n.add_argument("folder")
    n.add_argument("tag")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        out = Path(a.folder, "downloads.json")
        text = json.dumps(entries(a.folder, a.tag), indent=1) + "\n"
        out.write_bytes(text.encode())
        print(text + "wrote %s" % out)
        return 0
    differs, code = [], 2
    try:
        code = 1 if check(a.ecosystem, a.mode, differs=differs, test=a.test) else 0
    except CannotCheck as e:
        print("COULD NOT CHECK: %s" % e)
    finally:        # also after a program error: what was found so far goes into the alert
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                f.write("code=%d\ndiffers=%s\n" % (code, json.dumps(differs)))
    return code


if __name__ == "__main__":
    sys.exit(main())
