# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_release.py - DEV-395: the noknok release this brain is on, and what a release contains.
#
# A release is one tested set: the brain image, CircuitPython and the firmware of every module. One
# file, release.json, lists every part (format: Ecosystem software/release-record.md).
#
#   rec  = fetch(session, "2.1.0")       download, check and read a release record
#   rec  = load(data, sig)              the same for bytes that are already here
#   rows = collect(c, rec)              the modules that are there, as rows
#   todo = differs(rec, rows, brain)    the parts that are not at the release; [] = nothing to do
#   finish(rec, rows, brain)            LAST step of an install: stores the release number, and
#                                       refuses while a part still differs
#   settle(rec, rows, brain)            finish(), and when only modules are left: note which ones
#                                       stayed behind (DEV-505)
#   product_problem(need, have)         can a product with this `noknok` field run here?
#
# Nothing here installs (noknok_update.py does, DEV-396). The signature is checked in check_signature(), and only on a brain
# that asks for signatures (noknok.signed_only(), noknok_signed.py): see rec["signed"].
#
# Imported only where a product or a release is installed, never on a normal start (ADR-016).

import json
import noknok as nk

__version__ = "1.4.0"   # 1.4.0 = DEV-505: settle(), why a module differs (row["code"])

FORMAT = 1
MAX_RECORD = 8 * 1024           # a 7 KB manifest once failed to download for lack of memory
RECORD_URL = "https://raw.githubusercontent.com/buildwithnoknok/Ecosystem/main/software/releases/%s/release.json"
BENCH_KEY = "NOKNOK_BENCH_RELEASES"  # settings.toml, bench only: another folder for the records (http too)
KEY = "release"                 # Store; not in Conductor._RESET_KEYS: a factory reset keeps the parts
UNKNOWN = "unknown"


class ReleaseError(Exception):
    """str() = the reason; .code = its short name when it has one."""
    def __init__(self, text, code=None):
        super().__init__(text)
        self.code = code


# -- version numbers ----------------------------------------------------------------------

def vtuple(v, least=2):
    """"2.1" -> (2, 1, 0), "2.1.3" -> (2, 1, 3). None if it is not a version number."""
    if not isinstance(v, str):
        return None
    p = v.split(".")
    if not least <= len(p) <= 3:
        return None
    for x in p:
        if not 1 <= len(x) <= 4 or any(ch not in "0123456789" for ch in x):
            return None
    return tuple([int(x) for x in p] + [0] * (3 - len(p)))


def installed():
    """The release number this brain is on, or "unknown" (never brought to a release)."""
    v = nk.store().get(KEY)
    return v if vtuple(v, 3) else UNKNOWN


def product_problem(need, have):
    """None = a product with the manifest field `noknok` = `need` runs on release `have`, else
    (code, text). No field = no demand. Same major, and at least the release it names."""
    if need is None:
        return None
    n = vtuple(need)
    if n is None:
        return "release_bad", "the product's noknok field is not a release number: %r" % (need,)
    h = vtuple(have, 3)
    if h is None:
        return "release_unknown", ("the product needs noknok %s and this brain does not know its "
                                   "release: update the brain first" % need)
    if n[0] != h[0]:
        return "release_major", ("the product is made for noknok %d.x and this brain is on %s"
                                 % (n[0], have))
    if h < n:
        return "release_too_old", ("the product needs noknok %s and this brain is on %s: update "
                                   "the brain first" % (need, have))
    return None


# -- the record ---------------------------------------------------------------------------

def check_signature(data, sig):
    """DEV-397: True if `sig` (bytes of release.json.sig) is a good release signature, ReleaseError
    if not. False = this brain does not ask for signatures (noknok.signed_only()): not checked."""
    import noknok_signed as ns
    if not ns.required():
        return False
    try:
        return ns.check(data, sig, "release")
    except ns.SignError as e:
        raise ReleaseError("release record refused: %s (%s)" % (e.args[1], e.args[0]), e.args[0])


def _bench():
    """DEV-226: base address of a local update server, or "" (every customer brain). The signature
    of a record is checked all the same."""
    return str(nk.env(BENCH_KEY, "") or "").strip()


def fetch(session, number, keep=None):
    """Download and check the record of release `number`. ReleaseError when it is refused: not signed
    (see check_signature), not the release asked for, older than the installed one, another major.
    `keep` (dict) gets the bytes: "data" and "sig"."""
    import noknok_signed as ns
    want, have = vtuple(number, 3), vtuple(installed(), 3)
    if want is None:
        raise ReleaseError("bad release number")
    if have and want < have:
        raise ReleaseError("release %s is older than the installed %s" % (number, installed()), "version_old")
    if have and want[0] != have[0]:
        raise ReleaseError("release %s is another major than %s" % (number, installed()), "release_major")
    url = RECORD_URL % number
    if _bench():
        url = _bench() + url.rsplit("/releases", 1)[1]
        nk._print("[release] BENCH address %s" % url)
    data = ns.get(session, url, MAX_RECORD)
    if data is None:
        raise ReleaseError("release %s is not published" % number)
    sig = None
    if ns.required():
        ns.update_keys(session)
        sig = ns.get(session, url + ".sig", ns.MAX_SIG)
    rec = load(data, sig)
    if rec["noknok"] != number:                     # an old signed record served as a new one
        raise ReleaseError("asked for release %s, got %s" % (number, rec["noknok"]), "version_old")
    if keep is not None:
        keep["data"], keep["sig"] = data, sig
    return rec


def _part(name, e, layout):
    if not isinstance(e, dict):
        raise ReleaseError("%s: not an entry" % name)
    if vtuple(e.get("version")) is None:
        raise ReleaseError("%s: bad version" % name)
    size = e.get("size")
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise ReleaseError("%s: bad size" % name)
    for k, n in (("sha256", 64), ("crc32", 8)):
        v = e.get(k)
        if k == "crc32" and not layout:
            continue                                # only modules and bootloaders use it
        if not isinstance(v, str) or len(v) != n or any(ch not in "0123456789abcdef" for ch in v):
            raise ReleaseError("%s: bad %s" % (name, k))
    if not isinstance(e.get("url"), str) or not (e["url"].startswith("https://") or
                                               _bench() and e["url"].startswith(_bench())):
        raise ReleaseError("%s: bad url" % name)
    if layout:
        lay = e.get("layout", 0)
        if lay is None and e.get("bus") == "usb":
            return                                  # USB apps: one flash layout so far
        if not isinstance(lay, int) or isinstance(lay, bool) or lay <= 0:
            raise ReleaseError("%s: bad layout" % name)


def load(data, sig=None):
    """The record in `data` (the bytes of release.json) as a dict, every entry checked. Raises
    ReleaseError. rec["signed"] says whether the signature was checked."""
    if len(data) > MAX_RECORD:
        raise ReleaseError("record larger than %d bytes" % MAX_RECORD)
    signed = check_signature(data, sig) is True     # before the content is looked at
    try:
        rec = json.loads(bytes(data).decode("utf-8"))
    except ValueError:
        raise ReleaseError("record is not JSON")
    if not isinstance(rec, dict) or rec.get("format") != FORMAT:
        raise ReleaseError("record format is not %d" % FORMAT)
    if vtuple(rec.get("noknok"), 3) is None:
        raise ReleaseError("bad release number")
    if vtuple(rec.get("circuitpython"), 3) is None:
        raise ReleaseError("bad CircuitPython version")
    for group in ("brain", "bootloaders", "modules"):
        g = rec.get(group)
        if not isinstance(g, dict):
            raise ReleaseError("no %s list" % group)
        for name in g:
            _part("%s %s" % (group, name), g[name], group != "brain")
    for name in rec["modules"]:
        if rec["modules"][name].get("bus") not in ("i2c", "usb"):
            raise ReleaseError("modules %s: bad bus" % name)
    rec["signed"] = signed
    return rec


def module_specs(rec):
    """{type: spec} in the shape firmware_report(), update_all() and the cache take."""
    return rec["modules"]


def stage1_specs(rec):
    """{layout: spec} in the shape of noknok_main._resolve_stage1()."""
    out = {}
    for chip in rec["bootloaders"]:
        s = dict(rec["bootloaders"][chip])
        s["chip"] = chip
        out[s["layout"]] = s
    return out


# -- what differs -------------------------------------------------------------------------

def platform():
    """This brain's key in the record's `brain` list, or None (no image for this board)."""
    b = getattr(nk, "_board", None)
    s = b.summary() if b is not None else {}
    if s.get("family") == "esp32s3":
        return "esp32s3"
    return "pico2w" if s.get("id") == "raspberry_pi_pico2_w" else None


def collect(c, rec, read_layout=False):
    """One row per module that is there: firmware_report() with the strict flash-layout gate, plus
    the bootloader version when it is known. read_layout=True asks a module for an unknown layout
    (slow, it visits its bootloader)."""
    rows = c.firmware_report(module_specs(rec), read_layout=read_layout, strict_layout=True)
    for r in rows:
        m = c.by_uid(r["uid"]) if r.get("uid") else None
        r["bootloader"] = getattr(m, "bootloader", None)
    return rows


def _row(part, name, have, want, uid=None, blocked=None, code="failed"):
    """`code`: why a module is not at the release. "bootloader" = its bootloader cannot take the new
    firmware (cable needed), "unknown" = the brain cannot tell what is installed or has nothing for it,
    "failed" = not installed (yet), another try may help."""
    return {"part": part, "name": name, "uid": uid, "installed": have, "release": want,
            "blocked": blocked, "code": code}


def differs(rec, rows, brain):
    """The parts that are not at release `rec`, brain image last (the install order). `brain` =
    {"platform", "version", "circuitpython"}. A row with "blocked" (plain text) must not be
    installed. A part NEWER than the release is left alone: within a major everything is backward
    compatible, and a downgrade is never done here. Modules that are not there are not judged."""
    out, boots = [], stage1_specs(rec)
    for r in rows:
        bl = r.get("bootloader")
        spec = boots.get(bl[4]) if bl and len(bl) > 4 else None
        if spec and tuple(bl[1:4]) < vtuple(spec["version"]):
            out.append(_row("bootloader", r["type"], "%d.%d.%d" % tuple(bl[1:4]), spec["version"],
                            r.get("uid")))
        spec = rec["modules"].get(r["type"])
        if spec is None:
            out.append(_row("module", r["type"], r.get("installed"), None, r.get("uid"),
                            "this module type is not in release %s" % rec["noknok"], "unknown"))
            continue
        have = vtuple(r.get("installed"))
        want = vtuple(spec["version"])
        if have is not None and have >= want:
            continue
        why, code = r.get("blocked"), "failed"
        if why and (r.get("bus") != "i2c" or r.get("layout_read")):
            code = "bootloader"                     # it was asked, and it cannot run this image
        if not why and not r.get("needs_update"):
            why, code = r.get("reason") or "cannot be updated", "unknown"
        if r.get("bus") == "i2c" and r.get("layout_installed") is None and not r.get("layout_read"):
            why, code = "flash layout not known yet", "failed"
        if not why and r.get("bus") == "i2c" and r.get("layout_installed") != spec["layout"]:
            why = "flash layout %s, image is layout %s" % (r.get("layout_installed"), spec["layout"])
            code = "bootloader"
        out.append(_row("module", r["type"], r.get("installed"), spec["version"], r.get("uid"), why, code))
    e = rec["brain"].get(brain.get("platform"))
    if e is None:
        out.append(_row("brain", brain.get("platform"), brain.get("version"), None, None,
                        "release %s has no image for this brain" % rec["noknok"]))
    else:
        have, cp = vtuple(brain.get("version")), vtuple(brain.get("circuitpython"))
        if have is None or have < vtuple(e["version"]) or cp is None \
                or cp < vtuple(rec["circuitpython"]):
            out.append(_row("brain", brain["platform"], brain.get("version"), e["version"]))
    return out


def finish(rec, rows, brain):
    """Store the release number: the LAST step, with `rows` read again after the install. Returns
    [] when stored, else the parts that still differ (the old number stays). OSError if the Store
    did not take it."""
    left = differs(rec, rows, brain)
    if left:
        return left
    old = installed()
    if old != rec["noknok"] and not nk.store().set(KEY, rec["noknok"]):
        nk.store().stage(KEY, old)                  # RAM must not claim what flash does not hold
        raise OSError("release number not saved")
    return []


# -- modules that stayed behind (DEV-505) --------------------------------------------------------

def settle(rec, rows, brain, lost=()):
    """finish(), and when the brain is at release `rec` but modules are not: note them for the app
    (Store key noknok.BEHIND_KEY) instead of the number. `lost` = rows of modules that stopped
    answering. Returns the parts that differ. The note goes when every part matches."""
    left = list(lost) + differs(rec, rows, brain)
    old = nk.release_behind()
    if old:                                         # noted earlier and silent now: that is no repair
        here = [r.get("uid") for r in rows] + [r["uid"] for r in lost]
        mine = nk.active_set().get("m") or {}       # a replaced module is no longer in there
        for uid, e in old["m"].items():
            if uid in mine and uid not in here:
                spec = rec["modules"].get(e[0]) or {}
                left.insert(0, _row("module", e[0], e[1], spec.get("version"), uid, "does not answer", e[3]))
    if not left:
        finish(rec, rows, brain)
        if old:
            nk.store().delete(nk.BEHIND_KEY)
        return left
    if left[-1]["part"] == "brain":                 # not the software of this release: no note
        if old and old["to"] == rec["noknok"]:      # older software was put on by cable since
            nk.store().delete(nk.BEHIND_KEY)
        return left
    mods = {}
    for r in left:
        uid = str(r["uid"] or r["name"])
        if r["part"] == "module":
            mods[uid] = [r["name"], r["installed"], r["release"], r["code"]]
        elif uid not in mods:                       # only its bootloader: no firmware versions to show
            mods[uid] = [r["name"], None, None, r["code"]]
    nk.store().set(nk.BEHIND_KEY, {"to": rec["noknok"], "m": mods})
    return left


def unfit(rec, left, too_old):
    """Can the brain software of `rec` run with the modules in `left` on their old firmware? None = yes,
    else the reason. Two rules that exist anyway: within a major everything stays backward compatible
    (release-record.md), and a product names the oldest module firmware it runs with (`min`;
    `too_old` = rows of noknok_fit.check())."""
    mods = [r for r in left if r["part"] == "module"]
    if not mods:
        return None
    b = nk.release_behind()
    have = vtuple(b["to"] if b else installed(), 3) or vtuple(nk.image_release(), 3)
    if have is None or have[0] != vtuple(rec["noknok"])[0]:
        return "%s stays on old firmware (%s), and release %s is another major than %s" % (
            mods[0]["name"], mods[0]["blocked"] or "not installed", rec["noknok"],
            "%d.%d.%d" % have if have else UNKNOWN)
    need = {r["uid"]: r["need"] for r in too_old}
    for r in mods:
        if r["uid"] in need:
            return "%s stays on old firmware %s (%s), and the product needs %s" % (
                r["name"], r["installed"], r["blocked"] or "not installed", need[r["uid"]])
    return None
