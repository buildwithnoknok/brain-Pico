#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# build_brain_s3.py - DEV-322: the brain image for an ESP32-S3 brain, flashed from a BROWSER.
#
# An S3 brain uses its one USB port as a USB HOST (noknok USB modules), so it has no
# CIRCUITPY drive and no USB console. The way in that always works is the chip's ROM
# download mode (hold BOOT, tap RESET): no firmware on the chip is involved, so a crash
# loop, a corrupt code.py or a destroyed filesystem cannot block it. A web page with
# ESP Web Tools (Chrome / Edge, Web Serial) then writes this image. Nothing to install.
#
# The image = our CircuitPython build (brain-Pico tools/bench/s3rig/build_cp_usbhost.sh:
# unchanged upstream at a pinned commit + build flags, D-019/D-020) + a FAT filesystem
# with the noknok files, written as PARTS so the Store survives:
#
#   0x0000   bootloader + partition table   (from the CircuitPython firmware.bin)
#   0x9000   nvs = microcontroller.nvm = the noknok Store   NOT written (kept), except -wipe
#   0xe000   otadata, written to select ota_0. NOT blank: with a blank otadata the ESP-IDF
#            bootloader boots the FACTORY partition if there is one, and the S3-Zero's
#            partition table has one ("uf2" = TinyUF2) -> the board came up as a UF2 drive.
#   0x10000  ota_0 = CircuitPython           (from the CircuitPython firmware.bin)
#   user_fs  CIRCUITPY (FAT, built here)     used part only; the FAT marks the rest free
#
# CircuitPython's own firmware.bin is NOT used as one piece: it covers 0x0-0x10000 with
# 0xFF padding, so writing it whole would erase the Store (WiFi copy, settings, strikes).
#
# Usage (repo root, on the build host that has the CircuitPython tree):
#   python3 -I tools/image/build_brain_s3.py --board devkitc|zero --cp-bin <board>-<sha>-usbhost-uartcon.bin
#          --mpy-cross ~/build/circuitpython/mpy-cross/build/mpy-cross [--out DIR] [--settings FILE]
#          [--allow-dirty]
# Output DIR (default build/s3-<board>/) is a self-contained static web page: index.html,
# manifest-recovery.json, manifest-wipe.json (ESP Web Tools format), the part files, the
# build manifest <name>.json and SHA256SUMS. Serve it over HTTPS (or localhost) as it is.
#
# Background, customer steps and the bench test: tools/image/README.md, section "ESP32-S3".

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)                      # -I drops the script dir; the shared FAT builder lives here
import build_brain_uf2 as pico                # noqa: E402  (Fat16, collect helpers, git, code_version)

REPO = pico.REPO
SW = pico.SW

# ── Pinned CircuitPython (D-019), built by build_cp_usbhost.sh ──
# Since DEV-301 (13 Dec 2026) the official release tag 11.0.0: the first tag that contains both
# adafruit/circuitpython#12026 (USB host on for both boards, was the pin 22f8155) and #11995 (hashlib frees its
# PSA operation, so noknok_ble_session uses hashlib on it). A tag build says "11.0.0 on <date>" in its version
# string, a build from main "11.0.0-beta.0-64-g22f815517 on <date>": the checks below look for "<tag> on ".
CP_COMMIT = "490c2d0460ba38a6e25a71f16db35cf96d3fe7e5"   # = tag 11.0.0
CP_TAG = "11.0.0"

ESP32S3_CHIP_ID = 9                           # esp_image_header_t.chip_id
FLASH_SIZE_CODE = {"2MB": 1, "4MB": 2, "8MB": 3, "16MB": 4}

BOARDS = {
    # name: CircuitPython board, flash size of the BUILD, settings shipped in the image
    "devkitc": {"cp_board": "espressif_esp32s3_devkitc_1_n8r8", "flash": "8MB",
                "title": "ESP32-S3-DevKitC-1", "settings": "software/boards/esp32s3_devkitc/settings.toml"},
    "zero": {"cp_board": "waveshare_esp32_s3_zero", "flash": "4MB",
             "title": "Waveshare ESP32-S3-Zero", "settings": "software/boards/esp32s3_zero/settings.toml"},
    # DEV-225: two slots, the noknok program inside the image (tools/cpbuild/build_s3.sh)
    "zero-slots": {"cp_board": "noknok_s3_zero", "flash": "4MB", "frozen": True,
                   "cp": ("11.0.1", "228e03512682270807d8d6384144f4b55b30454d"),    # DEV-445, = build_s3.sh
                   "title": "Waveshare ESP32-S3-Zero",
                   "settings": "software/boards/esp32s3_zero/settings.toml"},
}

# The S3 brain additionally carries the Bluetooth setup carrier (DEV-274); compiled to .mpy like the rest.
S3_LIBS = pico.LIBS + ("noknok_ble", "noknok_ble_session", "x25519", "noknok_image_step")

PAGE = os.path.join(HERE, "s3", "index.html")


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def partitions(cp):
    """Parse the ESP-IDF partition table at 0x8000 of the CircuitPython firmware.bin."""
    pt = cp[0x8000:0x9000]
    out, md5_ok = {}, False
    for i in range(0, len(pt), 32):
        e = pt[i:i + 32]
        if e[:2] == b"\xAA\x50":
            typ, sub, off, size = struct.unpack("<BBII", e[2:12])
            out[e[12:28].rstrip(b"\0").decode()] = {"type": typ, "subtype": sub, "offset": off, "size": size}
        elif e[:2] == b"\xEB\xEB":
            md5_ok = hashlib.md5(pt[:i]).digest() == e[16:32]
            break
        else:
            break
    if not md5_ok:
        raise SystemExit("partition table at 0x8000: MD5 entry missing or wrong - not a CircuitPython firmware.bin?")
    return out


def check_image_header(blob, what, flash=None):
    """ESP app/bootloader image header: magic 0xE9, chip id ESP32-S3, flash size of the board."""
    if len(blob) < 24 or blob[0] != 0xE9:
        raise SystemExit("%s: no ESP image header (magic 0x%02X)" % (what, blob[0] if blob else 0))
    chip = struct.unpack("<H", blob[12:14])[0]
    if chip != ESP32S3_CHIP_ID:
        raise SystemExit("%s: built for chip id %d, not ESP32-S3 (%d)" % (what, chip, ESP32S3_CHIP_ID))
    if flash is not None and blob[3] >> 4 != FLASH_SIZE_CODE[flash]:
        raise SystemExit("%s: flash size code %d, the board needs %s" % (what, blob[3] >> 4, flash))


def otadata_select_ota0(size):
    """otadata (two 4 KB sectors) that makes the bootloader start ota_0, factory partition or not.
    Entry = esp_ota_select_entry_t: ota_seq=1 (-> ota_0), seq_label 20 x 0xFF, ota_state UNDEFINED,
    crc = crc32 of ota_seq, seeded 0xFFFFFFFF (as ESP-IDF otatool.py). Second sector stays erased."""
    import binascii
    seq = struct.pack("<I", 1)
    entry = seq + b"\xFF" * 20 + b"\xFF" * 4 + struct.pack("<I", binascii.crc32(seq, 0xFFFFFFFF) & 0xFFFFFFFF)
    return entry + b"\xFF" * (size - len(entry))


def build(board, cp_bin, mpy_cross, out_dir=None, settings_path=None, allow_dirty=False):
    b = BOARDS[board]
    cp_tag, cp_commit = b.get("cp", (CP_TAG, CP_COMMIT))
    settings_path = settings_path or os.path.join(REPO, b["settings"])
    out_dir = out_dir or os.path.join(REPO, "build", "s3-" + board)
    cp = open(cp_bin, "rb").read()

    # ── the CircuitPython build: right chip, right board, the pinned commit ──
    pt = partitions(cp)
    for need in ("nvs", "otadata", "ota_0"):
        if need not in pt:
            raise SystemExit("partition '%s' missing in %s" % (need, cp_bin))
    # CIRCUITPY = the first data/fat partition, as CircuitPython finds it (supervisor/internal_flash.c);
    # its name differs per board ("user_fs" on the DevKitC, "ffat" on the S3-Zero).
    fat_parts = [v for v in pt.values() if v["type"] == 1 and v["subtype"] == 0x81]
    if not fat_parts:
        raise SystemExit("no FAT (data/fat) partition in %s" % cp_bin)
    nvs, otadata, ota0, ufs = pt["nvs"], pt["otadata"], pt["ota_0"], fat_parts[0]
    if not (nvs["offset"] < ota0["offset"] and otadata["offset"] < ota0["offset"]):
        raise SystemExit("unexpected partition order (nvs/otadata must lie before ota_0)")
    check_image_header(cp[0:0x8000], "bootloader", b["flash"])
    app = cp[ota0["offset"]:]
    check_image_header(app, "CircuitPython app")
    if len(app) > ota0["size"]:
        raise SystemExit("CircuitPython app (%d B) is larger than ota_0 (%d B)" % (len(app), ota0["size"]))
    # "-dirty": build_s3.sh applies our patches to the pinned source without committing them
    if b"%s on " % cp_tag.encode() not in app and not (b.get("frozen") and b"%s-dirty on " % cp_tag.encode() in app):
        raise SystemExit("this CircuitPython build is not the pinned release %s (version string not found)" % cp_tag)
    if b["cp_board"].encode() not in app and b["cp_board"].split("_")[-1].encode() not in app:
        print("warning: board name %s not found in the app image" % b["cp_board"])
    frozen = b.get("frozen", False)
    if frozen:
        if ("noknok-" + pico.code_version()).encode() not in app:
            raise SystemExit("this build does not hold noknok %s" % pico.code_version())
        ver = "none (program frozen into CircuitPython)"
    else:
        ver = subprocess.run([mpy_cross, "--version"], capture_output=True, text=True).stdout.strip()
        if "CircuitPython %s on " % cp_tag not in ver:
            raise SystemExit("mpy-cross must come from the same CircuitPython tree (%s), got: %s" % (cp_tag, ver))

    commit = pico.git("rev-parse", "HEAD") or "unknown"
    dirty = bool(pico.git("status", "--porcelain", "--", "software", "tools/image"))
    if dirty and not allow_dirty:
        raise SystemExit("software/ or tools/image/ has uncommitted changes - commit first, "
                         "or pass --allow-dirty for a test build")
    epoch = int(pico.git("log", "-1", "--format=%ct") or "1767225600")

    # ── the filesystem: same file set as the Pico image + the BLE carrier ──
    saved = pico.LIBS
    pico.LIBS = S3_LIBS
    try:
        if frozen:                    # the drive holds the settings only, the program is in the slot
            data = open(settings_path, "rb").read()
            tree = {"settings.toml": data, ".fseventsd": {"no_log": b""}}
            files = [{"path": "settings.toml", "size": len(data), "sha256": sha256(data)},
                     {"path": ".fseventsd/no_log", "size": 0, "sha256": sha256(b"")}]
        else:
            tree, files = pico.collect(mpy_cross, settings_path)
    finally:
        pico.LIBS = saved
    vol_id = int(sha256(json.dumps(files, sort_keys=True).encode())[:8], 16)
    fs = pico.Fat16(ufs["size"], "CIRCUITPY", pico.fat_stamp(epoch), vol_id)
    fs.add_tree(tree)
    img = fs.image()
    used = -(-fs.used_bytes() // 4096) * 4096

    code = pico.code_version()
    name = "noknok-brain-s3-%s-%s-cp%s" % (board, code, cp_tag)
    parts = [
        ("boot", 0x0, cp[0:nvs["offset"]]),                         # bootloader + partition table
        ("otadata", otadata["offset"], otadata_select_ota0(otadata["size"])),  # boot ota_0, not factory
        ("app", ota0["offset"], app),                               # CircuitPython
        ("fs", ufs["offset"], img[:used]),                          # CIRCUITPY, used part
    ]
    wipe_part = ("nvs-blank", nvs["offset"], b"\xFF" * nvs["size"])  # erased nvs = empty Store

    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir)
    sums, plist = [], []
    for tag, off, data in parts + [wipe_part]:
        fn = "%s-%s.bin" % (name, tag)
        open(os.path.join(out_dir, fn), "wb").write(data)
        sums.append("%s  %s" % (sha256(data), fn))
        plist.append({"part": tag, "file": fn, "offset": "0x%x" % off, "size": len(data), "sha256": sha256(data)})

    def web_manifest(wipe):
        sel = parts + ([wipe_part] if wipe else [])
        sel = sorted(sel, key=lambda p: p[1])
        return {
            "name": "noknok brain %s (%s)%s" % (code, b["title"], " - factory reset" if wipe else ""),
            "version": code,
            "new_install_prompt_erase": False,      # never offer a whole-chip erase: it would kill the Store
            "builds": [{"chipFamily": "ESP32-S3",
                        "parts": [{"path": "%s-%s.bin" % (name, t), "offset": o} for t, o, _d in sel]}],
        }

    for kind, wipe in (("recovery", False), ("wipe", True)):
        fn = "manifest-%s.json" % kind
        txt = json.dumps(web_manifest(wipe), indent=2) + "\n"
        open(os.path.join(out_dir, fn), "w", newline="\n").write(txt)
        sums.append("%s  %s" % (sha256(txt.encode()), fn))

    if frozen:                        # this platform's entry in release.json (Ecosystem release-record.md)
        entry = {"esp32s3": {"version": code, "size": len(app), "sha256": sha256(app), "url":
                 "https://github.com/buildwithnoknok/brain-Pico/releases/download/brain-s3-%s/%s-app.bin" % (code, name)}}
        txt = json.dumps(entry, indent=2) + "\n"
        open(os.path.join(out_dir, "release-entry.json"), "w", newline="\n").write(txt)
        sums.append("%s  release-entry.json" % sha256(txt.encode()))

    manifest = {
        "image": name, "board": board, "code_version": code, "brain_pico_commit": commit, "dirty": dirty,
        "built_from_commit_time": epoch,
        "circuitpython": {"commit": cp_commit, "board": b["cp_board"], "firmware_bin_sha256": sha256(cp),
                          "flags": "upstream board config (USB host on), console UART0 GPIO43/44"},
        "mpy_cross": ver,
        "partitions": {k: {"offset": "0x%x" % v["offset"], "size": v["size"]} for k, v in pt.items()},
        "fs_partition": {"offset": "0x%x" % ufs["offset"], "size": ufs["size"]},
        "parts": plist,
        "recovery_writes": [p["part"] for p in plist if p["part"] != "nvs-blank"],
        "wipe_writes": [p["part"] for p in plist],
        "fat": "FAT%d, 1 FAT, %d clusters of %d B, %d KB written of %d KB" % (
            fs.bits, fs.clusters, pico.SECTOR * fs.SPC, used // 1024, ufs["size"] // 1024),
        "fs_image_sha256": sha256(img),
        "files": files,
    }
    open(os.path.join(out_dir, name + ".json"), "w", encoding="utf-8", newline="\n").write(
        json.dumps(manifest, indent=2) + "\n")
    page = open(PAGE, encoding="utf-8").read()
    page = page.replace("{{BOARD}}", b["title"]).replace("{{VERSION}}", code).replace("{{IMAGE}}", name)
    open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8", newline="\n").write(page)
    open(os.path.join(out_dir, "SHA256SUMS"), "w", newline="\n").write("\n".join(sums) + "\n")
    return out_dir, manifest, img


def main():
    ap = argparse.ArgumentParser(description="Build the browser-flashable ESP32-S3 brain image (DEV-322).")
    ap.add_argument("--board", required=True, choices=sorted(BOARDS))
    ap.add_argument("--cp-bin", required=True, help="CircuitPython firmware.bin from build_cp_usbhost.sh")
    ap.add_argument("--mpy-cross", help="mpy-cross from the same CircuitPython tree")
    ap.add_argument("--out", help="output dir (default build/s3-<board>/)")
    ap.add_argument("--settings", help="settings.toml to ship (default: software/boards/<board>/settings.toml)")
    ap.add_argument("--allow-dirty", action="store_true", help="test build from uncommitted files")
    a = ap.parse_args()
    if not a.mpy_cross and not BOARDS[a.board].get("frozen"):
        ap.error("--mpy-cross is needed for this board")
    out, m, _ = build(a.board, a.cp_bin, a.mpy_cross, a.out, a.settings, a.allow_dirty)
    print("wrote %s" % out)
    print("image %s from brain-Pico %s%s, CircuitPython %s, %s" % (
        m["image"], m["brain_pico_commit"][:7], " (DIRTY)" if m["dirty"] else "", BOARDS[a.board].get("cp", (CP_TAG,))[0], m["mpy_cross"]))
    print("filesystem: %d files, %s" % (len(m["files"]), m["fat"]))
    for p in m["parts"]:
        print("  %-9s @ %-9s %8d B  %s" % (p["part"], p["offset"], p["size"], p["sha256"][:16]))


if __name__ == "__main__":
    main()
