# SPDX-License-Identifier: MIT
# check_release.py - cold-reader check of a published brain image release (DEV-158).
#
# Downloads a GitHub Release of buildwithnoknok/brain-Pico (default: the latest) the way a
# customer would, into a temp folder, and checks:
#   - every expected file is attached (versioned recovery + -wipe .uf2, .sha256, .json,
#     and the fixed-name noknok-brain-recovery.uf2 / noknok-brain-wipe.uf2 + .sha256)
#   - each .uf2 matches its .sha256, and the fixed-name copies are byte-identical to the
#     versioned files
#   - each .uf2 is a valid RP2350 UF2 (magic numbers, one family, blocks numbered 0..N-1)
#   - the public-repo rule: the manifest's file list holds no /data, no wifi.json, no secrets,
#     and settings.toml is byte-identical to software/settings.toml at the release tag
# Images with two slots (DEV-223, noknok-brain-pico2w-<version>, since 0.131) have one manifest and no file list: there
# the drive inside each .uf2 is read. It may hold settings.toml and nothing else. The -wipe file must blank the Store,
# the other one must not touch it. The update image (-app.bin), if attached, must be the one in the manifest.
# Standard library only. Run:  python -I tools/image/check_release.py [--tag brain-0.56]
# Exit code 0 = PASS. Downloads ~7 MB.

import argparse
import hashlib
import json
import re
import struct
import sys
import tempfile
import urllib.request

REPO = "buildwithnoknok/brain-Pico"
UA = {"User-Agent": "noknok-release-check"}
FORBIDDEN = ("data/", "wifi.json", "secrets", ".env", "credentials", "password")
fails = []


def check(name, ok, detail=""):
    print("  %-66s %s %s" % (name, "PASS" if ok else "FAIL", "" if ok else detail))
    if not ok:
        fails.append(name)


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def uf2_ok(data):
    # 512-byte blocks, magic 0x0A324655 / 0x9E5D5157 / end 0x0AB16F30, one family, numbered 0..N-1
    if len(data) % 512:
        return False, "size not a multiple of 512"
    n = len(data) // 512
    fams = set()
    for i in range(n):
        b = data[i * 512:(i + 1) * 512]
        m0, m1, flags, _addr, _size, blk, total, fam = struct.unpack("<8I", b[:32])
        if m0 != 0x0A324655 or m1 != 0x9E5D5157 or struct.unpack("<I", b[508:])[0] != 0x0AB16F30:
            return False, "bad magic in block %d" % i
        if blk != i or total != n:
            return False, "block %d numbered %d/%d" % (i, blk, total)
        if flags & 0x2000:
            fams.add(fam)
    return len(fams) == 1, "families %s" % sorted(hex(f) for f in fams)


def two_slots(b, tag, assets, files, settings):
    """The checks for an image with two slots. Addresses: build_brain_pico_slots.py."""
    m = json.loads(files[b + ".json"])
    for n in (b + ".uf2", b + "-wipe.uf2") + ((b + "-app.bin",) if b + "-app.bin" in assets else ()):
        data = files.get(n) or get(assets[n])
        check("%s = the sha256 in the manifest" % n, m["sha256"].get(n) == hashlib.sha256(data).hexdigest())
    ref = json.loads(get("https://api.github.com/repos/%s/commits/%s" % (REPO, tag)))
    check("the manifest names the commit of the tag", m["brain_pico_commit"].strip() == ref["sha"])
    store, drive = (0x10000000 + int(m["layout"][k], 16) for k in ("store", "drive"))
    for n, wipe in ((b + ".uf2", False), (b + "-wipe.uf2", True)):
        flash = {}
        for i in range(0, len(files[n]), 512):
            addr, size = struct.unpack_from("<II", files[n], i + 12)
            flash[addr] = files[n][i + 32:i + 32 + size]
        saved = b"".join(d for a, d in sorted(flash.items()) if store <= a < drive)
        check("%s: %s the Store" % (n, "blanks" if wipe else "does not touch"),
              saved == (b"\xff" * (drive - store) if wipe else b""))
        fat = b"".join(d for a, d in sorted(flash.items()) if a >= drive)
        reserved, fats, roots = struct.unpack_from("<HBH", fat, 14)
        root = (reserved + fats * struct.unpack_from("<H", fat, 22)[0]) * 512
        names, start = [], None
        for at in range(root, root + roots * 32, 32):
            e = fat[at:at + 32]
            if e[0] in (0, 0xE5) or e[11] == 0x0F:        # free, deleted, part of a long name
                continue
            names.append(e[:11].decode("latin-1"))
            if names[-1].startswith("SETTIN"):
                start, size = struct.unpack_from("<H", e, 26)[0], struct.unpack_from("<I", e, 28)[0]
        check("%s: only settings.toml on the drive" % n, sorted(names) == ["CIRCUITPY  ", "FSEVEN~1   ", "SETTIN~1TOM"], names)
        at = root + roots * 32 + ((start or 2) - 2) * fat[13] * 512
        check("%s: settings.toml = the repo file at %s" % (n, tag), start is not None and fat[at:at + size] == settings)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tag", help="release tag, e.g. brain-0.56 (default: latest)")
    a = ap.parse_args()
    api = "https://api.github.com/repos/%s/releases/%s" % (REPO, ("tags/" + a.tag) if a.tag else "latest")
    rel = json.loads(get(api))
    tag = rel["tag_name"]
    assets = {x["name"]: x["browser_download_url"] for x in rel["assets"]}
    print("release %s (%s), %d files" % (tag, rel.get("name"), len(assets)))
    version = re.sub(r"-r\d+$", "", tag[len("brain-"):]).split("-cp")[0]      # brain-0.78-cp11.0.0-r2 -> 0.78
    slots = "noknok-brain-pico2w-%s" % version
    base = [n[:-4] for n in assets if (n.startswith("noknok-brain-%s-cp" % version) or n == slots + ".uf2")
            and n.endswith(".uf2") and not n.endswith("-wipe.uf2")]
    check("versioned recovery .uf2 attached", len(base) == 1, sorted(assets))
    if not base:
        return 1
    b = base[0]
    want = [b + ".uf2", b + ".uf2.sha256", b + ".json", b + "-wipe.uf2", b + "-wipe.uf2.sha256",
            "noknok-brain-recovery.uf2", "noknok-brain-recovery.uf2.sha256",
            "noknok-brain-wipe.uf2", "noknok-brain-wipe.uf2.sha256"] + ([] if b == slots else [b + "-wipe.json"])
    for n in want:
        check("attached: " + n, n in assets)
    if fails:
        return 1
    tmp = tempfile.mkdtemp(prefix="noknok-release-")
    files = {}
    for n in want:
        # the fixed names through the latest/download URL, as the support page links them
        url = assets[n]
        if not a.tag and n.startswith(("noknok-brain-recovery", "noknok-brain-wipe")):
            url = "https://github.com/%s/releases/latest/download/%s" % (REPO, n)
        files[n] = get(url)
        open("%s/%s" % (tmp, n), "wb").write(files[n])
    print("downloaded to", tmp)
    for u in (b + ".uf2", b + "-wipe.uf2", "noknok-brain-recovery.uf2", "noknok-brain-wipe.uf2"):
        h = hashlib.sha256(files[u]).hexdigest()
        line = files[u + ".sha256"].decode().split()
        check("%s matches its .sha256" % u, line[:1] == [h], "%s vs %s" % (h, line[:1]))
        ok, why = uf2_ok(files[u])
        check("%s is a valid single-family UF2" % u, ok, why)
    check("noknok-brain-recovery.uf2 == %s.uf2" % b, files["noknok-brain-recovery.uf2"] == files[b + ".uf2"])
    check("noknok-brain-wipe.uf2 == %s-wipe.uf2" % b, files["noknok-brain-wipe.uf2"] == files[b + "-wipe.uf2"])
    settings = get("https://raw.githubusercontent.com/%s/%s/software/settings.toml" % (REPO, tag))
    if b == slots:
        two_slots(b, tag, assets, files, settings)
    for j in () if b == slots else (b + ".json", b + "-wipe.json"):
        m = json.loads(files[j])
        paths = [f["path"] if isinstance(f, dict) else f for f in m["files"]]
        bad = [p for p in paths if any(x in p.lower() for x in FORBIDDEN)]
        check("%s: no /data, WiFi or secret files in the image" % j, not bad, bad)
        st = [f for f in m["files"] if isinstance(f, dict) and f.get("path") == "settings.toml"]
        check("%s: settings.toml = the repo file at %s" % (j, tag),
              len(st) == 1 and st[0].get("sha256") == hashlib.sha256(settings).hexdigest())
        check("%s: built from a clean commit" % j, m.get("dirty") is False)
    print("\n%s (%d failures)" % ("FAIL" if fails else "PASS", len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
