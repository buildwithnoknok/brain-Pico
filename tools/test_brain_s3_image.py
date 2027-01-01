#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_brain_s3_image.py - DEV-225, host tests of the ESP32-S3 brain image.
#   python -I tools/test_brain_s3_image.py              the frozen set, boot.py and lock_fs() (no build needed)
#   python3 -I tools/test_brain_s3_image.py RECOVERY    + a built recovery folder (build_brain_s3.py --board zero-slots)
import ast
import contextlib
import hashlib
import io
import json
import os
import struct
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "image"))
import build_brain_uf2 as pico                # noqa: E402
import build_brain_s3 as s3                   # noqa: E402
import freeze_set                             # noqa: E402

bad = []


def check(what, ok):
    print("%s  %s" % ("ok  " if ok else "FAIL", what))
    if not ok:
        bad.append(what)


# -- the frozen set ------------------------------------------------------------------------
tmp = tempfile.TemporaryDirectory()
D = os.path.join(tmp.name, "f")
version, names = freeze_set.make("zero", D)
man = open(os.path.join(D, "manifest.py")).read()
for m in s3.S3_LIBS:
    check("frozen: %s" % m, '"%s.py"' % m in man and m in names)
check("boot.py, code.py, safemode.py frozen", all('"%s"' % f in man for f in pico.CODE_FILES))
check("libraries frozen", 'adafruit_requests.mpy' in man and 'adafruit_httpserver/server.mpy' in man)
local = {f[:-3] for f in os.listdir(pico.SW) if f.endswith(".py")}
used = set()                                  # every brain module a frozen file imports is frozen too
for f in os.listdir(D):
    if f.endswith(".py") and f != "manifest.py":
        for n in ast.walk(ast.parse(open(os.path.join(D, f), encoding="utf-8").read())):
            if isinstance(n, ast.Import):
                used |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module:
                used.add(n.module.split(".")[0])
check("no import of a brain module that is not frozen: %s" % sorted((used & local) - set(names)),
      not (used & local) - set(names))
im = types.ModuleType("noknok_image")
exec(open(os.path.join(D, "noknok_image.py")).read(), im.__dict__)
check("noknok_image: FROZEN, version, settings", im.FROZEN is True and im.VERSION == pico.code_version() and im.RELEASE == pico.noknok_release()
      and 'NOKNOK_USB_DP = "IO20"' in im.SETTINGS and "PASSWORD" not in im.SETTINGS.upper())

# -- boot.py -------------------------------------------------------------------------------
BOOT = open(os.path.join(pico.SW, "boot.py"), encoding="utf-8").read()


def boot(settings, image=True, drive=()):
    """Run boot.py in an empty folder. (what storage was asked, output, settings afterwards)."""
    calls, old = [], os.getcwd()
    with tempfile.TemporaryDirectory() as d:
        os.chdir(d)
        try:
            for f in drive:
                open(f, "w").close()
            if settings is not None:
                open("settings.toml", "w").write(settings)

            def getenv(k, default=None):
                try:
                    for ln in open("settings.toml"):
                        a, eq, b = ln.partition("=")
                        if eq and a.strip() == k:
                            return b.strip().strip('"')
                except OSError:
                    pass
                return default
            st = types.ModuleType("storage")
            st.disable_usb_drive = lambda: calls.append("hide")
            st.remount = lambda p, readonly: calls.append("ro" if readonly else "rw")
            nb = types.ModuleType("noknok_board")
            nb.usb_host_at_boot = lambda: calls.append("host")
            fake = {"storage": st, "noknok_board": nb}
            fake["noknok_image"] = im if image else None
            sys.modules.update(fake)
            real, os.getenv = os.getenv, getenv
            out = io.StringIO()
            try:
                with contextlib.redirect_stdout(out):
                    exec(compile(BOOT, "boot.py", "exec"), {"__name__": "__main__"})
            finally:
                os.getenv = real
                for k in fake:
                    sys.modules.pop(k, None)
            after = open("settings.toml").read() if os.path.exists("settings.toml") else None
            kept = open("settings.old").read() if os.path.exists("settings.old") else None
            return calls, out.getvalue(), after, kept
        finally:
            os.chdir(old)


own = 'NOKNOK_USB_DRIVE = 0\nNOKNOK_I2C_SDA = "IO5"\n'
c, o, a, k = boot(None)
check("image, empty drive: settings written, drive hidden, read-only", a == im.SETTINGS and c == ["hide", "ro", "host"])
c, o, a, k = boot("")
check("image, empty settings.toml (CircuitPython makes one): default settings", a == im.SETTINGS and k is None)
c, o, a, k = boot(own)
check("image, own settings stay as they are", a == own and c == ["hide", "ro", "host"])
c, o, a, k = boot("garbage\n")
check("image, damaged settings: replaced, a copy is kept", a == im.SETTINGS and k == "garbage\n")
c, o, a, k = boot(own, image=False)
check("no image, no code.py: drive stays visible (fail open)", c == [] and "fail-open" in o)
c, o, a, k = boot(own, image=False, drive=("code.py", "noknok.mpy", "noknok_rpc.mpy", "noknok_main.mpy"))
check("no image, files on the drive: as before", c == ["hide", "ro", "host"])
c, o, a, k = boot(None, image=False, drive=("code.py", "noknok.py", "noknok_rpc.py", "noknok_main.py"))
check("no image, no settings: nothing written", a is None and c == ["host"])

# -- lock_fs() (DEV-421) --------------------------------------------------------------------
src = open(os.path.join(pico.SW, "noknok.py"), encoding="utf-8").read()
fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "lock_fs")


def lock(readonly, visible=False, depth=0):
    st = {"ro": readonly}
    env = {"_write_depth": depth, "usb_drive_visible": lambda: visible, "_fs_readonly": lambda: st["ro"],
           "storage": types.SimpleNamespace(remount=lambda p, readonly: st.update(ro=readonly))}
    exec(compile(ast.Module([fn], []), "lock_fs", "exec"), env)
    return env["lock_fs"](), st["ro"]


check("lock_fs: open filesystem becomes read-only", lock(False) == (True, True))
check("lock_fs: already read-only, nothing done", lock(True) == (False, True))
check("lock_fs: maker mode (drive visible) untouched", lock(False, visible=True) == (False, False))
check("lock_fs: host Python (unknown state) untouched", lock(None) == (False, None))
m = open(os.path.join(pico.SW, "noknok_main.py"), encoding="utf-8").read()
body = m[m.index("\ndef main():"):]
check("main() locks before the program", body.index("nk.lock_fs()") < body.index("_main()\n"))

# -- a built recovery folder ----------------------------------------------------------------
if len(sys.argv) > 1:
    R = sys.argv[1]
    mf = json.load(open([os.path.join(R, f) for f in os.listdir(R) if f.startswith("noknok-brain") and f.endswith(".json")][0]))
    part = {p["part"]: (int(p["offset"], 16), open(os.path.join(R, p["file"]), "rb").read(), p) for p in mf["parts"]}
    want = {"nvs": (0x9000, 20), "otadata": (0xE000, 8), "ota_0": (0x10000, 1856), "ota_1": (0x1E0000, 1856), "user_fs": (0x3B0000, 320)}
    got = {k: (int(v["offset"], 16), v["size"] // 1024) for k, v in mf["partitions"].items()}
    check("partition table %s" % got, got == want)
    check("every part has its sha256", all(hashlib.sha256(d).hexdigest() == p["sha256"] for _o, d, p in part.values()))
    app = part["app"][1]
    check("slot has 100 KB free (%d)" % (1856 * 1024 - len(app)), 1856 * 1024 - len(app) >= 100 * 1024)
    check("app version = noknok-%s" % pico.code_version(), app[32 + 16:32 + 48].rstrip(b"\0").decode() == "noknok-" + pico.code_version())
    check("app image hash is right", hashlib.sha256(app[:-32]).digest() == app[-32:])
    check("otadata starts slot 0, not marked as new", struct.unpack("<I", part["otadata"][1][:4])[0] == 1
          and part["otadata"][1][24:28] == b"\xff" * 4)
    man = {k: json.load(open(os.path.join(R, "manifest-%s.json" % k))) for k in ("recovery", "wipe")}
    spans = lambda k: [(p["offset"], p["offset"] + os.path.getsize(os.path.join(R, p["path"]))) for p in man[k]["builds"][0]["parts"]]
    check("repair never touches the Store", all(e <= 0x9000 or b >= 0xE000 for b, e in spans("recovery")))
    check("wipe erases the Store", (0x9000, 0xE000) in spans("wipe"))
    check("drive holds only the settings", {f["path"] for f in mf["files"]} == {"settings.toml", ".fseventsd/no_log"})
    e = json.load(open(os.path.join(R, "release-entry.json")))["esp32s3"]
    check("release entry", e["size"] == len(app) and e["sha256"] == hashlib.sha256(app).hexdigest()
          and e["version"] == pico.code_version() and e["url"].startswith("https://"))

print("RESULT %s" % ("FAIL: %d" % len(bad) if bad else "PASS"))
sys.exit(1 if bad else 0)
