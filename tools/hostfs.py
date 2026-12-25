#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# hostfs.py - DEV-441: a host test must never read or write the PC's own /data or /wifi.json (C:\data on
# Windows). The brain's paths are absolute ("/data/wifi.json"), so on a PC they name real files, and one
# of them can hold a real WiFi password.
#
# In a test, BEFORE the brain files are imported:
#     sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
#     import hostfs
#     hostfs.sandbox()     # brain paths now live in a new empty folder; a real access fails the test
#
# All host tests, each one watched even if it forgot the lines above:
#     python -I tools/hostfs.py                 every tools/test_*.py, in parallel
#     python -I tools/hostfs.py test_x.py ...   only these
import atexit
import builtins
import io
import os
import re
import shutil
import sys
import tempfile

# the brain's own places: /, /data, /lib, /sd and files in the root of its drive
_BRAIN = re.compile(r"^/((data|lib|sd)(/.*)?|[^/]+\.(json|py|mpy|toml|txt|bin|tmp|log|old|bak|new))?$")
_REAL_DATA = os.path.normcase(os.path.abspath("/data"))
_REAL_TOP = os.path.normcase(os.path.abspath("/"))

root = None          # the test's own drive, set by sandbox()
hits = []            # real paths somebody tried to use: any entry fails the test


def _is_real(path):
    """True for the PC's /data and the brain's files in the root of the PC's drive."""
    if isinstance(path, bytes):
        path = os.fsdecode(path)
    if not isinstance(path, (str, os.PathLike)):
        return False                                     # a file descriptor
    p = os.path.normcase(os.path.abspath(os.fspath(path)))
    if p == _REAL_DATA or p.startswith(_REAL_DATA + os.sep):
        return True
    name = os.path.basename(p)
    return os.path.dirname(p) == _REAL_TOP and re.match(r"(wifi|settings|product|manifest)\b", name) is not None


def _refuse(path):
    hits.append(os.fspath(path))
    raise PermissionError("hostfs: a host test may not touch %s" % os.fspath(path))


def _audit(event, args):
    if event in ("open", "os.listdir", "os.scandir", "os.remove", "os.rename", "os.mkdir", "os.rmdir"):
        for a in args[:2 if event == "os.rename" else 1]:
            if _is_real(a):
                _refuse(a)


def _verdict():
    if root:
        shutil.rmtree(root, ignore_errors=True)
    if hits:
        print("FAIL hostfs: the test tried to use the PC's own files: %s" % sorted(set(hits)), flush=True)
        sys.stderr.flush()
        os._exit(1)      # also when the test caught the error or had already decided to pass


def guard():
    """Block and record every use of the PC's own brain paths."""
    if getattr(guard, "on", False):
        return
    guard.on = True
    sys.addaudithook(_audit)
    real_stat = os.stat

    def stat(path, *a, **k):                             # stat has no audit event
        if _is_real(path):
            _refuse(path)
        return real_stat(path, *a, **k)

    os.stat = stat
    atexit.register(_verdict)


def _map(path):
    if isinstance(path, str):
        q = path.replace("\\", "/")
        if _BRAIN.match(q):
            return root + q
    return path


def _moved(fn, count=1):
    def call(*args, **kw):
        return fn(*[_map(a) if i < count else a for i, a in enumerate(args)], **kw)
    return call


def sandbox():
    """Give this test its own empty brain drive and guard the PC's real one. Returns the folder."""
    global root
    if root:
        return root
    guard()
    root = tempfile.mkdtemp(prefix="hostfs-").replace("\\", "/")
    os.mkdir(root + "/data")
    builtins.open = io.open = _moved(builtins.open)
    for name in ("stat", "lstat", "listdir", "scandir", "remove", "unlink", "mkdir", "rmdir", "utime", "statvfs"):
        if hasattr(os, name):
            setattr(os, name, _moved(getattr(os, name)))
    os.rename = _moved(os.rename, 2)
    os.replace = _moved(os.replace, 2)
    return root


def _run_all(names):
    import concurrent.futures
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    names = names or sorted(n for n in os.listdir(here) if n.startswith("test_") and n.endswith(".py"))

    def one(name):
        path = os.path.join(here, os.path.basename(name))
        r = subprocess.run([sys.executable, "-X", "utf8", os.path.abspath(__file__), "--one", path],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=900)
        return os.path.basename(path), r.returncode, r.stdout + r.stderr

    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        results = list(pool.map(one, names))
    sys.stdout.reconfigure(errors="replace")        # a Windows console cannot print every character
    failed = [(n, c, o) for n, c, o in results if c]
    for name, code, out in failed:
        print("==== %s: exit %s\n%s" % (name, code, "\n".join(out.strip().splitlines()[-15:])))
    print("RESULT %d of %d host tests passed%s" % (len(results) - len(failed), len(results),
                                                   "" if not failed else ": FAIL " + " ".join(n for n, _, _ in failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--one"]:
        # one test, guarded, as if started directly. "hostfs" in the test must be this very module.
        import runpy
        sys.modules["hostfs"] = sys.modules["__main__"]
        target = sys.argv[2]
        sys.argv = [target]
        sys.path.insert(0, os.path.dirname(target))
        guard()
        runpy.run_path(target, run_name="__main__")
    else:
        sys.exit(_run_all(sys.argv[1:]))
