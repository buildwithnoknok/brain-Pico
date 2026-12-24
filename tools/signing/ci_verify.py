# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""ci_verify.py - are all published files signed by noknok? (DEV-401, ADR-018). CI of poc and Ecosystem runs it.

  python -I tools/signing/ci_verify.py products <poc folder> [--mode report|required] [--ecosystem <folder>]
  python -I tools/signing/ci_verify.py releases <Ecosystem folder> [--mode report|required]

products: every manifests/**.json except manifests/catalog.json, and size + sha256 of every file it lists.
releases: every software/releases/**/release.json, and software/keys.json.

--mode report (default): a missing signature is a warning. For the time until the real keys exist.
--mode required:         a missing signature is an error.
Always an error, in both modes: a signature that is wrong, damaged, for another kind of file or from a key
the brains do not trust; a listed file that does not match its manifest; a .sig without its file.

It runs the brain's own check, software/noknok_signed.py with the public keys in it, so CI and brain cannot
disagree. --ecosystem: also use the replaced keys of <folder>/software/keys.json, as a brain does.
Needs only Python, no packages, and holds no secret. Exit code: 0 good, 1 errors, 2 wrong call.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import types
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
POC_URL = re.compile(r"^https://raw\.githubusercontent\.com/buildwithnoknok/poc/main/([\w./-]+)$")


def safe(value, limit=120):
    """Text from a file, fit to be shown: a manifest must not move the cursor, wipe or fake a line of the list a
    person approves, or give GitHub Actions a command. Everything but visible ASCII and single spaces is escaped."""
    out, last = [], ""
    for c in str(value):
        plain = "!" <= c <= "~" or (c == " " and last != " ")
        out.append(c if plain else c.encode("unicode_escape", "surrogatepass").decode() if c != " " else "\\x20")
        last = c
    text = "".join(out)
    return text if len(text) <= limit else "%s... (%d characters)" % (text[:limit], len(text))


class _Store(dict):
    """Stands in for the brain's store: here it only remembers replaced keys."""
    def set(self, key, value):
        self[key] = value
        return True


def load_rules():
    """The brain's noknok_signed module. It needs four things from noknok.py, given here. No test key:
    env() always answers with the default."""
    store = _Store()
    nk = types.ModuleType("noknok")
    nk.env = lambda key, default=None: default
    nk.store = lambda: store
    nk._print = lambda *a: print(" ", safe(" ".join(str(x) for x in a), 400))
    sys.modules["noknok"] = nk
    sys.path.insert(0, os.path.join(HERE, "..", "..", "software"))
    import noknok_signed
    return noknok_signed


class _Files:
    """A web session for the brain code that serves software/keys.json from a folder."""
    def __init__(self, rules, folder):
        self.rules, self.folder = rules, Path(folder, "software")

    def get(self, url, timeout=0):
        path = self.folder / url.rsplit("/", 1)[1]
        data = path.read_bytes() if path.is_file() else None
        return types.SimpleNamespace(status_code=404 if data is None else 200, close=lambda: None,
                                     iter_content=lambda chunk_size=512: [data])


def signature(rules, path, kind):
    """(level, text) of one file: ("ok" | "missing" | "error", why)."""
    sig = path.with_name(path.name + ".sig")
    if not sig.is_file():
        return "missing", "it is not signed"
    raw = sig.read_bytes()
    if len(raw) > rules.MAX_SIG:
        return "error", "its signature file is larger than %d bytes" % rules.MAX_SIG
    try:
        rules.check(path.read_bytes(), raw, kind)
    except rules.SignError as e:
        return "error", "%s (%s)" % (e.args[1], e.args[0])
    return "ok", ""


def use_replaced_keys(rules, ecosystem):
    """Take over software/keys.json as a brain does. Returns (level, text), or None without the file."""
    path = Path(ecosystem, "software", "keys.json")
    if not path.is_file():
        return None
    level, text = signature(rules, path, "keys")
    if level != "ok":
        return "error", text                # published keys without a good root signature: never right
    if not rules.update_keys(_Files(rules, ecosystem)):
        return "error", "signed, but a brain does not take it over (seq, product or release is wrong)"
    return "ok", ""


def manifests(poc):
    top = Path(poc, "manifests")
    return sorted(p for p in top.rglob("*.json") if p != top / "catalog.json")


def listed_files(poc, manifest):
    """[(entry, path)] of the manifest's files[], and a list of problems."""
    try:
        files = json.loads(manifest.read_bytes())["files"]
        entries = [(f, str(f["url"])) for f in files]
    except (ValueError, KeyError, TypeError) as e:
        return [], ["not a product manifest: %r" % (e,)]
    out, bad = [], [] if entries else ["it lists no files"]
    for f, url in entries:
        m = POC_URL.match(url)
        if not m or ".." in url:
            bad.append("%s is not in this repository, so it cannot be checked" % url)
            continue
        path = Path(poc, m.group(1))
        if not path.is_file():
            bad.append("%s does not exist" % m.group(1))
            continue
        data = path.read_bytes()
        if f.get("size") != len(data) or f.get("sha256") != hashlib.sha256(data).hexdigest():
            bad.append("%s is not the file the manifest describes (size or sha256)" % m.group(1))
        out.append((f, path))
    return out, bad


class Report:
    def __init__(self, root, mode):
        self.root, self.mode = Path(root), mode
        self.good = self.missing = self.errors = 0

    def add(self, path, level, text=""):
        name, text = safe(path.relative_to(self.root).as_posix(), 200), safe(text, 400)
        if level == "ok":
            self.good += 1
            print("  ok       %s" % name)
        elif level == "missing" and self.mode == "report":
            self.missing += 1
            print("  WARNING  %s: %s" % (name, text))
        else:
            self.errors += 1
            print("  ERROR    %s: %s" % (name, text))
            if os.environ.get("GITHUB_ACTIONS"):
                print("::error file=%s::%s" % (name, text))

    def orphans(self, folder):
        for sig in sorted(Path(self.root, folder).rglob("*.sig")):
            if not sig.with_suffix("").is_file():
                self.add(sig, "error", "a signature without its file")

    def end(self):
        if self.missing and os.environ.get("GITHUB_ACTIONS"):
            print("::warning::%d file(s) not signed yet (mode report)" % self.missing)
        print("%s: %d signed, %d not signed, %d error(s), mode %s"
              % ("FAILED" if self.errors else "PASSED", self.good, self.missing, self.errors, self.mode))
        return 1 if self.errors else 0


def check_products(rules, poc, mode, ecosystem=None):
    rep = Report(poc, mode)
    if ecosystem:
        state = use_replaced_keys(rules, ecosystem)
        if state and state[0] != "ok":
            rep.errors += 1
            print("  ERROR    Ecosystem software/keys.json: %s" % state[1])
    found = manifests(poc)
    if not found:
        rep.errors += 1
        print("  ERROR    no manifests in %s" % poc)
    for path in found:
        for text in listed_files(poc, path)[1]:
            rep.add(path, "error", text)
        rep.add(path, *signature(rules, path, "product"))
    rep.orphans("manifests")
    return rep.end()


def check_releases(rules, ecosystem, mode):
    rep = Report(ecosystem, mode)
    if not Path(ecosystem, "software").is_dir():
        rep.errors += 1
        print("  ERROR    no software folder in %s" % ecosystem)
    state = use_replaced_keys(rules, ecosystem)
    if state:
        rep.add(Path(ecosystem, "software", "keys.json"), *state)
    records = sorted(Path(ecosystem, "software", "releases").rglob("release.json"))
    for path in records:
        rep.add(path, *signature(rules, path, "release"))
    if not records:
        print("  no release record published yet")
    rep.orphans("software")
    return rep.end()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("products", "releases"))
    ap.add_argument("folder")
    ap.add_argument("--mode", choices=("report", "required"), default="report")
    ap.add_argument("--ecosystem")
    a = ap.parse_args(argv)
    rules = load_rules()
    if a.what == "products":
        return check_products(rules, a.folder, a.mode, a.ecosystem)
    return check_releases(rules, a.folder, a.mode)


if __name__ == "__main__":
    sys.exit(main())
