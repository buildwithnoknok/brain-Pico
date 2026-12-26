# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev433_images.py - DEV-433 and DEV-440, tier S (host Python): check_images.py finds a replaced brain image. GitHub is made up.
# Run from the repo root:   python -I tools/test_dev433_images.py
import contextlib
import hashlib
import http.client
import io
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "image"))
import check_images as ci      # noqa: E402
import alert                   # noqa: E402

fails = 0
GOOD, WIPE, EVIL = b"recovery image" * 99, b"wipe image" * 99, b"another image" * 99
REC, WIP = "noknok-brain-recovery.uf2", "noknok-brain-wipe.uf2"


def check(name, ok, detail=""):
    global fails
    fails += not ok
    print("  %-78s %s %s" % (name, "PASS" if ok else "FAIL", "" if ok else detail))


def sha(b):
    return hashlib.sha256(b).hexdigest()


def entry(name, data, tag="brain-0.99"):
    return {"platform": "pico2w", "version": "0.99", "tag": tag, "files": [name], "size": len(data), "sha256": sha(data)}


def world():
    """One release as we published it."""
    return {"brain-0.99": {"pre": False, "files": {REC: GOOD, WIP: WIPE, REC + ".sha256": (sha(GOOD) + "  " + REC).encode(),
                                                   "noknok-brain-0.99.json": b"{}"}}}


def run(w, listed=None, records=None, mode="report"):
    """(number of errors, output)"""
    rels = [{"tag_name": t, "prerelease": r["pre"], "assets": [{"name": n, "browser_download_url": t + "/" + n} for n in r["files"]]}
            for t, r in w.items()]
    with tempfile.TemporaryDirectory() as d:
        p = Path(d, "published.json")
        p.write_text(json.dumps({"downloads": [entry(REC, GOOD), entry(WIP, WIPE)] if listed is None else listed}))
        for number, (rec, sig) in (records or {}).items():
            f = Path(d, "software", "releases", number, "release.json")
            f.parent.mkdir(parents=True)
            f.write_text(json.dumps(rec))
            if sig is not None:
                Path(str(f) + ".sig").write_text(sig)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            n = ci.check(d if records else None, mode, p, rels, lambda url: w[url.split("/")[0]]["files"][url.split("/")[1]])
    return n, out.getvalue()


def broken(name, change, want, **k):
    w = world()
    change(w)
    n, out = run(w, **k)
    check(name, n >= 1 and want in out, out)


F = "files"
n, out = run(world())
check("the release as we published it passes", n == 0 and out.count("ok ") == 2, out)
broken("a replaced image is reported", lambda w: w["brain-0.99"][F].update({REC: EVIL}), "REPLACED")
broken("  ...also with its .sha256 replaced too", lambda w: w["brain-0.99"][F].update({REC: EVIL, REC + ".sha256": sha(EVIL).encode()}), "REPLACED")
broken("the wipe image under the recovery name is reported", lambda w: w["brain-0.99"][F].update({REC: WIPE}), "REPLACED")
broken("a changed .sha256 file alone is reported", lambda w: w["brain-0.99"][F].update({REC + ".sha256": b"0" * 64}), "does not show")
broken("a deleted image is reported", lambda w: w["brain-0.99"][F].pop(WIP), "not in the release")
broken("a deleted release is reported", lambda w: w.clear(), "not in the release")
broken("an extra image in a normal release is reported", lambda w: w["brain-0.99"][F].update({"noknok-new.uf2": EVIL}), "on no list")
broken("  ...whatever its name says", lambda w: w["brain-0.99"][F].update({"noknok-brain.UF2.exe": EVIL}), "on no list")
broken("a new normal release on no list is reported", lambda w: w.update({"brain-9.9": {"pre": False, "files": {REC: EVIL}}}), "on no list")
w = world()
w["brain-1.0"] = {"pre": True, "files": {REC: EVIL}}
n, out = run(w)
check("a pre-release on no list is a test build, no error", n == 0 and "test build" in out, out)
w["brain-0.99"]["pre"] = True
w["brain-0.99"][F][REC] = EVIL
check("a listed image is checked in a pre-release too", run(w)[0] == 1)
broken("a finished release switched to pre-release: an added image is reported",
       lambda w: (w["brain-0.99"].update(pre=True), w["brain-0.99"][F].update({"noknok-new.uf2": EVIL})), "on no list")
broken("a damaged list entry is reported", lambda w: None, "bad sha256", listed=[dict(entry(REC, GOOD), sha256="x"), entry(WIP, WIPE)])

BRAIN = {"esp32s3": {"version": "0.99", "size": len(GOOD), "sha256": sha(GOOD),
                     "url": "https://github.com/buildwithnoknok/brain-Pico/releases/download/brain-0.99/s3-app.bin"}}
record = {"downloads": [entry(REC, GOOD), entry(WIP, WIPE)], "brain": BRAIN}
w = world()
w["brain-0.99"][F]["s3-app.bin"] = GOOD
n, out = run(w, listed=[], records={"2.0.0": (record, None)})
check("the list in a release record is used, brain image included", n == 0 and out.count("ok ") == 3 and "not signed" in out, out)
n, out = run(w, listed=[], records={"2.0.0": (record, None)}, mode="required")
check("--mode required: a record without a signature is refused", n >= 1 and "Not used" in out, out)
n, out = run(w, listed=[], records={"2.0.0": (record, "{}")})
check("a record with a wrong signature is refused in both modes", n >= 1 and "Not used" in out, out)
w["brain-0.99"][F]["s3-app.bin"] = EVIL
check("a replaced brain image of a record is reported", "REPLACED" in run(w, listed=[], records={"2.0.0": (record, None)})[1])
n, out = run(world(), records={"2.0.0": ({"downloads": [entry(REC, EVIL)], "brain": {}}, None)})
check("two lists that disagree are reported", n >= 1 and "disagree" in out, out)

with tempfile.TemporaryDirectory() as d:
    for f, data in (("a.uf2", GOOD), (REC, GOOD), ("a-wipe.uf2", WIPE)):
        Path(d, f).write_bytes(data)
    for j, img, data, dirty in (("a.json", "a.uf2", GOOD, False), ("a-wipe.json", "a-wipe.uf2", WIPE, False)):
        Path(d, j).write_text(json.dumps({"image": img, "sha256": sha(data), "code_version": "0.99", "dirty": dirty}))
    got = ci.entries(d, "brain-0.99")
    check("list: one entry per content, with every name", [e["files"] for e in got] == [["a-wipe.uf2"], ["a.uf2", REC]] and
          got[1]["sha256"] == sha(GOOD) and got[1]["version"] == "0.99", got)

    def refused(change):
        change()
        try:
            ci.entries(d, "brain-0.99")
        except SystemExit as e:
            return "NOTHING WRITTEN" in str(e)
    check("list: a file that is not from this build is refused", refused(lambda: Path(d, REC).write_bytes(EVIL)))
    Path(d, REC).write_bytes(GOOD)
    check("list: a build with uncommitted changes is refused", refused(lambda: Path(d, "a.json").write_text(
        json.dumps({"image": "a.uf2", "sha256": sha(GOOD), "code_version": "0.99", "dirty": True}))))
print("cut off or unreadable (DEV-440)")


def cannot(fetch, **k):
    """True if the check ends with exit code 2, not with a program error."""
    real = ci.urllib.request.urlopen, ci.time.sleep
    ci.urllib.request.urlopen, ci.time.sleep = fetch, lambda s: None
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            return ci.main(["check"]) == 2 and "COULD NOT CHECK" in out.getvalue()
    except Exception as e:
        print("  program error:", repr(e))
        return False
    finally:
        ci.urllib.request.urlopen, ci.time.sleep = real


class Answer(io.BytesIO):
    def __init__(self, data, cut=False):
        super().__init__(data)
        self.cut = cut

    def read(self, *a):
        if self.cut:
            raise http.client.IncompleteRead(super().read(), 100)
        return super().read(*a)


saved_output = os.environ.pop("GITHUB_OUTPUT", None)
check("a cut-off release list", cannot(lambda *a, **k: Answer(b"[{", cut=True)))
for name, data in (("an answer that is not JSON", b"<html>busy</html>"), ("an answer cut off without a trace", b'[{"tag_name": "a"'),
                   ("a JSON answer that is no list", b'{"message": "rate limit"}'), ("a list of something else", b'[{"a": 1}]')):
    check(name, cannot(lambda *a, **k: Answer(data)))
one = json.dumps([{"tag_name": "brain-0.56", "prerelease": False, "assets": [
    {"name": "noknok-brain-recovery.uf2", "browser_download_url": "https://x/a"}]}]).encode()
check("a cut-off image download", cannot(lambda req, **k: Answer(one, cut=not req.full_url.startswith("https://api."))))

print("alert (DEV-440)")
with tempfile.TemporaryDirectory() as d:
    os.environ["GITHUB_OUTPUT"] = str(Path(d, "out"))
    real_get = ci.releases
    ci.releases = lambda get=None: []        # every listed image is missing
    with contextlib.redirect_stdout(io.StringIO()):
        code = ci.main(["check"])
    ci.releases = real_get
    got = dict(line.split("=", 1) for line in Path(d, "out").read_text().splitlines())
    del os.environ["GITHUB_OUTPUT"]
if saved_output is not None:
    os.environ["GITHUB_OUTPUT"] = saved_output
body = alert.text(got["code"], got["differs"], "https://example/run")
check("the job output names what differs", code == 1 and got["code"] == "1" and
      "brain-0.56 noknok-brain-recovery.uf2: missing" in body and "https://example/run" in body, body)
check("  ...and nothing about our lists or hashes", "published.json" not in body and not ci.re.search("[0-9a-f]{64}", body), body)
check("no output of the check: 'could not run'", "could not run" in alert.text("", "", "u") and
      "could not run" in alert.text("2", "[]", "u"))
check("found something and then stopped: both are said", "a b: replaced" in alert.text("2", '["a b: replaced"]', "u") and
      "may be unchecked" in alert.text("2", '["a b: replaced"]', "u"))
check("an error about no single image", "no single image" in alert.text("1", "[]", "u"))
check("'could not check' and a changed image are told apart", "COULD NOT CHECK" in alert.text("2", "[]", "u") and
      "DIFFERS" not in alert.text("2", "[]", "u") and "COULD NOT CHECK" not in body and "IMAGE DIFFERS" in body)

print("test of the alarm (DEV-449)")
fine = [{"tag_name": e["tag"], "assets": [{"name": f, "browser_download_url": f} for f in e["files"]]}
        for e in json.loads(Path(ci.PUBLISHED).read_bytes())["downloads"][:1]]
one_list = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
json.dump({"downloads": [{"tag": fine[0]["tag_name"], "files": ["a.uf2", "b.uf2"], "size": len(GOOD), "sha256": sha(GOOD)}]}, one_list)
one_list.close()
fine[0]["assets"] = [{"name": n, "browser_download_url": n} for n in ("a.uf2", "b.uf2")]
found = []
with contextlib.redirect_stdout(io.StringIO()):
    good = ci.check(published=one_list.name, rels=fine, get=lambda u: GOOD)
    wrong = ci.check(published=one_list.name, rels=fine, get=lambda u: GOOD, differs=found, test="replaced")
os.remove(one_list.name)
check("test 'replaced': exactly one image differs, without it none", good == 0 and wrong == 1 and
      found == [fine[0]["tag_name"] + " a.uf2: replaced"], found)
with contextlib.redirect_stdout(io.StringIO()):
    code = ci.main(["check", "--test", "unreachable"])
check("test 'unreachable': exit code 2", code == 2)
check("the text says that it is a test", "test of the alarm" in alert.text("1", '["a b: replaced"]', "u", "replaced") and
      "test" not in alert.text("1", '["a b: replaced"]', "u"))


def issues(found, title=alert.TITLE):
    calls = []

    def api(method, path, body=None):
        calls.append((method, path, body))
        return found if method == "GET" else {"number": 8}
    return alert.report("o/r", "text", "someone", api, title), calls


n, calls = issues([])
check("no open issue: one is opened and assigned", n == 8 and calls[-1][:2] == ("POST", "/repos/o/r/issues")
      and calls[-1][2]["assignees"] == ["someone"] and "creator=github-actions" in calls[0][1], calls)
n, calls = issues([{"number": 3, "title": "something else"}, {"number": 5, "title": alert.TITLE}])
check("an open issue: a comment, no second issue", n == 5 and len(calls) == 2 and calls[-1][1] == "/repos/o/r/issues/5/comments", calls)
n, calls = issues([{"number": 5, "title": alert.TEST_TITLE}])
check("a real failure does not hide in an open test issue", calls[-1][1] == "/repos/o/r/issues" and calls[-1][2]["title"] == alert.TITLE)
n, calls = issues([{"number": 5, "title": alert.TITLE}], alert.TEST_TITLE)
check("a test does not write into a real issue", calls[-1][1] == "/repos/o/r/issues" and calls[-1][2]["title"] == alert.TEST_TITLE)

pub = json.loads(Path(ci.PUBLISHED).read_bytes())["downloads"]
check("published.json: every entry is well-formed", pub and not [e for e in pub if ci.entry_problem(e)])
print("RESULT", "FAIL %d" % fails if fails else "PASS")
sys.exit(1 if fails else 0)
