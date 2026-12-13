#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright 2026 noknok (Christopher Houben)
#
# test_dev344_boot_only_unload.py - DEV-344 (code.py 0.76): before the product starts, the brain drops
# the libraries only its boot needs (BOOT_ONLY_MODULES in noknok_main.py) from sys.modules, so their code
# no longer sits in the product's heap. That is only safe and only useful when:
#   1. noknok_main imports each of them inside functions, never at the top (a top-level name would keep
#      the module alive and a later call would use the dropped copy),
#   2. no library that stays loaded while a product runs (noknok, noknok_rpc, noknok_usb, ...) imports
#      one of them at its top level,
#   3. each of them keeps no state at module level (a re-import must behave the same), and
#   4. run_product() unloads before _start_product(), and survives a failure of the unload.
# Static checks on the sources (Python 3 standard library only):  python tools/test_dev344_boot_only_unload.py
import ast
import os
import sys

SW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "software")
STAYS_LOADED = ["noknok.py", "noknok_rpc.py", "noknok_usb.py", "noknok_clock.py", "noknok_feeds.py",
                "noknok_thirdparty.py", "noknok_board.py"]
OK_TOP = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.ClassDef, ast.Expr, ast.If, ast.Try)

fails = []


def check(cond, what):
    print(("ok    " if cond else "FAIL  ") + what)
    if not cond:
        fails.append(what)


def tree(name):
    with open(os.path.join(SW, name), encoding="utf-8") as f:
        return ast.parse(f.read())


def top_imports(t):
    out = set()
    for node in t.body:
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
    return out


main = tree("noknok_main.py")
boot_only = None
for node in main.body:
    if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "BOOT_ONLY_MODULES":
        boot_only = ast.literal_eval(node.value)
check(bool(boot_only), "noknok_main.py defines BOOT_ONLY_MODULES: %r" % (boot_only,))
boot_only = boot_only or ()

# 1 + 2: lazy imports only
check(not (top_imports(main) & set(boot_only)),
      "noknok_main.py imports none of them at the top: %s" % sorted(top_imports(main) & set(boot_only)))
for lib in STAYS_LOADED:
    if os.path.exists(os.path.join(SW, lib)):
        hit = top_imports(tree(lib)) & set(boot_only)
        check(not hit, "%s imports none of them at the top%s" % (lib, (": %s" % sorted(hit)) if hit else ""))

# 3: no module-level state (only imports, defs, classes, docstrings and UPPER_CASE / dunder constants)
for mod in boot_only:
    path = os.path.join(SW, mod + ".py")
    if not os.path.exists(path):
        print("skip  %s (not part of brain-Pico: a CircuitPython bundle library)" % mod)
        continue
    bad = []
    for node in tree(mod + ".py").body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = []
            for tg in targets:
                names += list(tg.elts) if isinstance(tg, ast.Tuple) else [tg]
            for tg in names:
                n = getattr(tg, "id", "")
                if not (n.isupper() or (n.startswith("__") and n.endswith("__")) or
                        (n.startswith("_") and n[1:].isupper())):
                    bad.append(n or ast.dump(tg)[:40])
        elif not isinstance(node, OK_TOP):
            bad.append(type(node).__name__)
    check(not bad, "%s keeps no module-level state%s" % (mod, (": %s" % bad) if bad else ""))

# 4: order in run_product
fn = next((n for n in main.body if isinstance(n, ast.FunctionDef) and n.name == "run_product"), None)
calls = []
if fn:
    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            calls.append((node.lineno, node.func.id))
calls.sort()
names = [c for _, c in calls]
check("_unload_boot_only" in names and "_start_product" in names and
      names.index("_unload_boot_only") < names.index("_start_product"),
      "run_product() calls _unload_boot_only() before _start_product()")
guarded = False
if fn:
    for node in ast.walk(fn):
        if isinstance(node, ast.Try):
            inner = [c.func.id for c in ast.walk(ast.Module(body=node.body, type_ignores=[]))
                     if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)]
            if inner == ["_unload_boot_only"] and node.handlers:
                guarded = True
check(guarded, "a failing unload is caught (the product still starts)")

print("\n%d problem(s)" % len(fails) if fails else "\nALL OK")
sys.exit(1 if fails else 0)
