# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-384 - every call a product uses on the settings, the feeds and the third-party boards has a docstring. The maker
# agent guide (Ecosystem software/tools/build_agent_guide.py) is made from them; without one it shows only the name.
#   python -I tools/test_dev384_docstrings.py
import ast
import sys
from pathlib import Path

SW = Path(__file__).resolve().parent.parent / "software"
HOOKS = {"identify", "setup", "verify"}         # called by attach(), never by a product
missing, seen = [], 0


def look(path, only=None, methods=None):
    global seen
    for c in ast.parse(path.read_text(encoding="utf-8")).body:
        if not isinstance(c, ast.ClassDef) or c.name.startswith("_") or (only and c.name not in only):
            continue
        nodes = [m for m in c.body if isinstance(m, ast.FunctionDef) and not m.name.startswith("_") and m.name not in HOOKS
                 and (methods is None or m.name in methods)]
        for n in [c] * (methods is None) + nodes:
            seen += 1
            if len(ast.get_docstring(n) or "") < 20:
                missing.append("%s %s.%s" % (path.name, c.name, n.name))


look(SW / "noknok.py", {"Settings"}, {"defaults", "get", "set", "update", "all", "info", "on_change", "reset"})
look(SW / "noknok_feeds.py", {"Feeds", "FeedError"})
look(SW / "noknok_thirdparty.py", {"ThirdPartyModule", "UnknownDevice"})
drivers = [p for p in sorted(SW.glob("noknok_tp_*.py")) if p.name not in ("noknok_tp_info.py", "noknok_tp_rpc.py")]
for p in drivers:
    look(p)
for m in missing:
    print("  no text: " + m)
bad = len(missing) + (len(drivers) < 7) + (seen < 45)
print("%d calls and classes in %d drivers + 3 libraries looked at" % (seen, len(drivers)))
print("ALL PASS (0 failures)" if not bad else "FAILED (%d)" % bad)
sys.exit(1 if bad else 0)
