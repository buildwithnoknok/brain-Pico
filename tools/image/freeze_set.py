#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# freeze_set.py - DEV-225: the noknok program as a set of files to freeze into CircuitPython.
#
#   python3 -I tools/image/freeze_set.py --board zero|pico2w --out DIR [--test-version 9.0.1] [--test-hang | --test-crash]
#
# DIR gets boot.py / code.py / safemode.py, every brain module of the drive image (same list:
# build_brain_uf2.LIBS, on the S3 + build_brain_s3.S3_LIBS), software/lib/ and:
#   noknok_image.py   FROZEN = True (noknok.own_image()), the version, the noknok release (release.txt), the module names nobody may
#                     shadow, and the board's default settings.toml
#   manifest.py       what CircuitPython's build freezes (tools/cpbuild/build_s3.sh, build_pico.sh)
# --test-version / --test-hang / --test-crash make images for the update tests. Never publish one.
import argparse
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_brain_uf2 as pico                # noqa: E402
import build_brain_s3 as s3                   # noqa: E402

# board: (brain modules, settings.toml). The Pico has no Bluetooth setup (ADR-001).
SETS = {name: (s3.S3_LIBS, b["settings"]) for name, b in s3.BOARDS.items()}
SETS["pico2w"] = (pico.LIBS + ("noknok_image_step",), "software/settings.toml")

SKIP = ("README.md", "microbit.py", "sphero.mpy", "hid.mpy", "device_info.mpy", "circuitpython.mpy")     # lib/ files no noknok code uses


SKIP_ON = {"pico2w": ("adafruit_ble",)}               # lib/ folders a board cannot use (DEV-470: no Bluetooth, ADR-001)


def lib_files(board):
    root = os.path.join(pico.SW, "lib")
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if d not in SKIP_ON.get(board, ()))
        for fn in sorted(fns):
            if fn not in SKIP:
                yield os.path.relpath(os.path.join(dp, fn), root).replace(os.sep, "/")


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def make(board, out, test_version=None, test_hang=False, test_crash=False):
    if os.path.isdir(out):
        shutil.rmtree(out)
    own = list(pico.CODE_FILES) + [m + ".py" for m in SETS[board][0]]
    lines = []
    for f in own:
        data = open(os.path.join(pico.SW, f), "rb").read().replace(b"\r\n", b"\n")
        if f == "code.py" and test_hang:
            data = b"print('test image: hangs now')\nwhile True:\n    pass\n"
        if f == "code.py" and test_crash:
            data = b"import microcontroller\nprint('test image: crashes now')\nmicrocontroller.reset()\n"
        write(os.path.join(out, f), data)
        lines.append('freeze(".", "%s", opt=1)' % f)
    libs = list(lib_files(board))
    for f in libs:
        write(os.path.join(out, "lib", f), open(os.path.join(pico.SW, "lib", f), "rb").read())
        lines.append('freeze("lib", "%s")' % f)
    version = test_version or pico.code_version()
    names = sorted({f.split("/")[0].rpartition(".")[0] or f.split("/")[0] for f in own + libs}
                   | {"noknok_image"})
    settings = open(os.path.join(pico.REPO, SETS[board][1]), "rb").read().decode()
    # comments stay out of the image; the full file is in the repo
    keep = [ln for ln in settings.replace("\r\n", "\n").split("\n") if ln and not ln.startswith("#")]
    write(os.path.join(out, "noknok_image.py"), (
        "# made by tools/image/freeze_set.py (DEV-225)\nFROZEN = True\nVERSION = %r\nRELEASE = %r\nMODULES = %r\n"
        "SETTINGS = %r\n" % (version, pico.noknok_release(), tuple(names), "\n".join(
            ["# noknok default settings, written by the brain (software/boards/)"] + keep) + "\n")).encode())
    lines.append('freeze(".", "noknok_image.py", opt=1)')
    write(os.path.join(out, "manifest.py"), ("\n".join(lines) + "\n").encode())
    return version, names


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Collect the noknok program to freeze (DEV-225).")
    ap.add_argument("--board", default="zero", choices=sorted(SETS))
    ap.add_argument("--out", required=True)
    ap.add_argument("--test-version")
    ap.add_argument("--test-hang", action="store_true")
    ap.add_argument("--test-crash", action="store_true")
    a = ap.parse_args()
    print(make(a.board, a.out, a.test_version, a.test_hang, a.test_crash)[0])
