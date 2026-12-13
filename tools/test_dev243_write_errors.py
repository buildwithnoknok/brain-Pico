# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev243_write_errors.py - DEV-243 item 1.3, tier S (host Python, no hardware).
#
# A product download that could not be written was always logged as "filesystem read-only", whatever
# the real OSError was, and any other open error was retried as if the network had failed. Proves
# (code 0.75), on the real _stream_to_tmp() / download_and_save_script() with an in-memory filesystem:
#   erofs     - open fails with EROFS (30): "readonly", the read-only log line, no retry
#   enospc    - open fails with ENOSPC (28): "cannot write: ... 28", logged with the errno, no retry,
#               and NOT called read-only (the old code said read-only)
#   midwrite  - the write breaks after the open: "download interrupted", .tmp removed, retried
#   rename    - the rename into place fails with EIO (5): logged as "rename failed ... 5", not read-only
#   ok        - a good download is saved as product.py
#
# Run from the repo root:   python -I tools/test_dev243_write_errors.py

import io
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


mc = types.ModuleType("microcontroller")
mc.nvm = bytearray(b"\xff" * 4096)
mc.reset = lambda: None
mc.cpu = types.SimpleNamespace(uid=bytes([0x82, 0x32, 0xA3, 0x24]))
sys.modules["microcontroller"] = mc
sv = types.ModuleType("supervisor")
sv.runtime = types.SimpleNamespace(safe_mode_reason=None)
sv.reload = lambda: None
sys.modules["supervisor"] = sv
for name in ("busio", "board", "digitalio", "socketpool", "ssl", "adafruit_requests",
             "adafruit_connection_manager"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["wifi"] = types.SimpleNamespace(radio=_Any(), AuthMode=_Any())
m = types.ModuleType("adafruit_httpserver")
m.Server, m.Request, m.Response, m.POST = _Any, _Any, _Any, "POST"
sys.modules["adafruit_httpserver"] = m

fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-70s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    if not cond:
        fails += 1


src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read().rstrip()
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)
check("CODE_VERSION is 0.75 or newer", tuple(int(x) for x in ns["CODE_VERSION"].split(".")) >= (0, 75),
      ns["CODE_VERSION"])

logs = []
ns["log"] = logs.append
ns["_free_tls_room"] = lambda: None
ns["time"] = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: 0.0)

# ── in-memory filesystem that fails on demand ─────────────────────────────────
FS = {}
fault = {"open": None, "write": None, "rename": None}


class _File(io.BytesIO):
    def __init__(self, path, mode):
        self.path, self.mode = path, mode
        super().__init__(FS.get(path, b"") if "r" in mode else b"")

    def write(self, b):
        if fault["write"] is not None:
            raise OSError(fault["write"])
        return super().write(b)

    def read(self, *a):
        data = super().read(*a)
        return data.decode() if "b" not in self.mode else data

    def close(self):
        if "w" in self.mode:
            FS[self.path] = self.getvalue()
        super().close()

    def __exit__(self, *a):
        self.close()


def fake_open(path, mode="r"):
    if "w" in mode and fault["open"] is not None:
        raise OSError(fault["open"])
    if "r" in mode and path not in FS:
        raise OSError(2)
    return _File(path, mode)


def fake_rename(a, b):
    if fault["rename"] is not None:
        raise OSError(fault["rename"])
    FS[b] = FS.pop(a)


def fake_remove(p):
    FS.pop(p, None)


class _W:
    def __enter__(self): return self
    def __exit__(self, *a): return False


ns["open"] = fake_open
ns["os"] = types.SimpleNamespace(rename=fake_rename, sync=lambda: None, remove=fake_remove,
                                 stat=lambda p: (0,) * 7)
ns["_remove_quiet"] = fake_remove
ns["nk"] = types.SimpleNamespace(ensure_dir=lambda p: None, writable=_W, _print=lambda *a: None)

BODY = b"print('hello from the product')\n" * 4


class Resp:
    status_code = 200

    def __init__(self):
        self.headers = {"content-length": str(len(BODY))}

    def iter_content(self, chunk_size=1024):
        for i in range(0, len(BODY), 16):
            yield BODY[i:i + 16]

    def close(self):
        pass


gets = []


class Session:
    def __init__(self, *a): pass

    def get(self, url, timeout=30):
        gets.append(url)
        return Resp()


ns["adafruit_connection_manager"] = types.SimpleNamespace(
    get_radio_socketpool=lambda r: None, get_radio_ssl_context=lambda r: None)
ns["adafruit_requests"] = types.SimpleNamespace(Session=Session)
PRODUCT = ns["PRODUCT_SCRIPT_FILE"]
TMP = PRODUCT + ".tmp"


def run(open_err=None, write_err=None, rename_err=None):
    FS.clear(); logs.clear(); gets.clear()
    fault.update(open=open_err, write=write_err, rename=rename_err)
    r = ns["download_and_save_script"]("https://example.invalid/p.py")
    return r, "\n".join(logs)


# stream level
fault.update(open=30, write=None, rename=None)
ok, got, exp, err = ns["_stream_to_tmp"](Resp(), TMP)
check("erofs: _stream_to_tmp says readonly", (ok, err) == (False, "readonly"), err)
fault.update(open=28)
ok, got, exp, err = ns["_stream_to_tmp"](Resp(), TMP)
check("enospc: _stream_to_tmp says cannot write with errno 28",
      not ok and err.startswith("cannot write") and "28" in err, err)

# whole download
r, out = run(open_err=30)
check("erofs: download fails, logged read-only, no retry",
      r is False and "read-only" in out and len(gets) == 1, out)
r, out = run(open_err=28)
check("enospc: download fails, errno 28 logged, no retry",
      r is False and "cannot write" in out and "28" in out and len(gets) == 1, out)
check("enospc: NOT called read-only (the old label)", "read-only" not in out, out)
r, out = run(write_err=5)
check("midwrite: download interrupted, retried 3 times, no .tmp left",
      r is False and len(gets) == 3 and "interrupted" in out and TMP not in FS, out)
r, out = run(rename_err=5)
check("rename: logged with errno 5, not read-only",
      r is False and "rename failed" in out and "5" in out and "read-only" not in out, out)
r, out = run(rename_err=30)
check("rename EROFS: still the read-only hint", r is False and "read-only" in out, out)
r, out = run()
check("ok: saved as product.py", r is True and FS.get(PRODUCT) == BODY and TMP not in FS, out)

print("RESULT %s (%d failed)" % ("PASS" if fails == 0 else "FAIL", fails))
sys.exit(1 if fails else 0)
