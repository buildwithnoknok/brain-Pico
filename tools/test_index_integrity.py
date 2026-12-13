# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_index_integrity.py - DEV-377, tier S (host Python, no hardware). Docs-vs-code review, 13 Dec 2026.
#
# The README promises "Downloads are checked against index.json size/crc32 before touching a
# module". Until code.py 0.77 the resolver only LOGGED a firmware index without size or crc32 and
# installed the image unchecked (noknok_fetch and _verify_image skip a check whose value is None).
# Now such an index is skipped like one without version/url: no unchecked image reaches a module.
# Drives the REAL _resolve_module_firmware(); only the HTTP fetch is faked.
#
# Run from the repo root:   python -I tools/test_index_integrity.py

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)

fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-66s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    if not cond:
        fails += 1


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


for name in ("busio", "board", "digitalio", "socketpool", "ssl"):
    stub(name)
stub("adafruit_requests", Session=lambda pool, ctx: object())
stub("microcontroller", nvm=bytearray(4096), cpu=types.SimpleNamespace(uid=bytes(range(8)), temperature=25.0))
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=_Any())
stub("adafruit_connection_manager", get_radio_socketpool=lambda r: object(),
     get_radio_ssl_context=lambda r: object())
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")

src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)

LOGS = []
ns["log"] = lambda m: LOGS.append(str(m))
REG = {"format": 1, "modules": {t: {"index": "https://example.invalid/%s/index.json" % t}
                                for t in ("buzzer", "knob", "led_button", "display")}}
FULL = {"version": "3.5.0", "url": "https://example.invalid/fw.bin", "layout": 2, "size": 16000, "crc32": "0a1b2c3d"}
INDEX = {
    "buzzer": dict(FULL),
    "knob": {k: v for k, v in FULL.items() if k != "crc32"},
    "led_button": {k: v for k, v in FULL.items() if k != "size"},
    "display": dict(FULL, crc32=None),
}


def fake_json(session, url, timeout=20):
    if url == ns["MODULE_REGISTRY_URL"]:
        return REG
    for t, idx in INDEX.items():
        if "/%s/" % t in url:
            return idx
    raise OSError("no route")


ns["_download_json"] = fake_json
resolved, _ = ns["_resolve_module_firmware"](None, {t: {"min": "1.0.0"} for t in INDEX})
check("complete index (size + crc32) is resolved", "buzzer" in resolved and resolved["buzzer"]["crc32"] == "0a1b2c3d")
check("index without crc32 is skipped (no unchecked image)", "knob" not in resolved, str(sorted(resolved)))
check("index without size is skipped", "led_button" not in resolved)
check("index with crc32 = null is skipped", "display" not in resolved)
check("the skip is logged with the reason", any("knob" in l and "size/crc32" in l and "skipping" in l for l in LOGS))

print("\nFAILED: %d" % fails if fails else "\nALL PASS (0 failed)")
sys.exit(1 if fails else 0)
