# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_download_stream.py - DEV-139, tier S (host Python, no hardware).
#
# The parked brain's product.py check (_park_refetch + noknok_fetch.same_as_file):
#   - unchanged upstream script: no filesystem write at all, stays parked
#   - changed / longer / shorter script: saved, strikes reset, reload
#   - truncated, HTTP error, broken script: stays parked, old product.py kept
#   - neither copy is read whole
#
# Run from the repo root:   python -I tools/test_park_refetch.py

import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


class Response:
    def __init__(self, body, length=None, status=200, fail_after=None):
        self.status_code = status
        self.body = body
        self.headers = {} if length is None else {"content-length": str(length)}
        self.fail_after = fail_after
        self.closed = False

    @property
    def text(self):
        raise AssertionError("DEV-139: response.text must not be used")

    def iter_content(self, chunk_size=1):
        for i in range(0, len(self.body), chunk_size):
            if self.fail_after is not None and i >= self.fail_after:
                raise OSError("ETIMEDOUT")
            yield self.body[i:i + chunk_size]

    def close(self):
        self.closed = True


class Session:
    queue = []

    def __init__(self, *a, **k): pass

    def get(self, url, timeout=None):
        return Session.queue.pop(0)


for name in ("busio", "board", "digitalio", "socketpool", "ssl"):
    stub(name)
stub("adafruit_requests", Session=Session)
stub("microcontroller", nvm=bytearray(4096),
     cpu=types.SimpleNamespace(uid=bytes([0x82, 0x32, 0xA3, 0x24])))  # DEV-294/DEV-328: code.py names its hotspot by the id
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=_Any())
stub("adafruit_connection_manager", get_radio_socketpool=lambda r: _Any(),
     get_radio_ssl_context=lambda r: _Any(),
     connection_manager_close_all=lambda *a, **k: None)
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")

src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read().rstrip()
assert not src.endswith("main()"), "noknok_main.py must not call main() itself: the code.py stub does (DEV-283)"
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)
logs = []
ns["log"] = lambda msg: logs.append(msg)
ns["time"] = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: 0.0)


class _Writable:
    readonly = False

    def __enter__(self):
        if _Writable.readonly:
            raise OSError(30, "Read-only filesystem")
        return self

    def __exit__(self, *a):
        return False


os.rename = os.replace      # CircuitPython's rename replaces the target; Windows' does not
ns["nk"].writable = _Writable
ns["nk"].ensure_dir = lambda p: None

d = tempfile.mkdtemp()
PRODUCT = os.path.join(d, "product.py")
ns["PRODUCT_SCRIPT_FILE"] = PRODUCT
GOOD = ("x = 1\n" + "# filler line for size\n" * 2000).encode()   # ~46 KB
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-62s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    if not cond:
        fails += 1


def run(*responses):
    Session.queue = list(responses)
    logs.clear()
    return ns["download_and_save_script"]("https://x/p.py")


import builtins
import noknok_fetch

writes, reloads, strikes = [], [], []


class _Counting(_Writable):
    def __enter__(self):
        writes.append("writable")
        return _Writable.__enter__(self)


ns["nk"].writable = _Counting
ns["product_script_path"] = lambda: PRODUCT
ns["event"] = lambda msg: None
ns["_set_crash_count"] = strikes.append
ns["supervisor"] = types.SimpleNamespace(reload=lambda: reloads.append(1))

reads = []


def _spy_open(path, mode="r", *a, **k):
    fh = builtins.open(path, mode, *a, **k)
    if "r" in mode:
        real = fh.read
        fh.read = lambda n=-1: (reads.append(n), real(n))[1]
    return fh


noknok_fetch.open = _spy_open


def park(*responses, old=GOOD):
    with open(PRODUCT, "wb") as f:
        f.write(old)
    Session.queue = list(responses)
    for lst in (logs, writes, reloads, strikes, reads):
        lst.clear()
    ns["_park_refetch"]({"script_url": "https://x/p.py"})


def kept(old=GOOD):
    return (open(PRODUCT, "rb").read() == old and not reloads and not strikes
            and not os.path.exists(PRODUCT + ".tmp"))


print("parked re-fetch (DEV-199)")
park(Response(GOOD, len(GOOD)))
check("unchanged: no filesystem write, stays parked", kept() and not writes, writes)
check("  ...says identical", any("identical" in m for m in logs), logs)
check("  ...file only read in pieces",
      reads and all(0 < n <= noknok_fetch.FETCH_CHUNK for n in reads), max(reads))

NEW = GOOD.replace(b"x = 1", b"x = 2")
for name, new in (("same size, one byte differs", NEW), ("longer", GOOD + b"y = 1\n"),
                  ("shorter", GOOD[:5006])):
    park(Response(new, len(new)), Response(new, len(new)))
    check("changed (%s): saved, strikes reset, reload" % name,
          open(PRODUCT, "rb").read() == new and strikes == [0] and reloads == [1], logs)

park(*[Response(GOOD[:4096], len(GOOD)) for _ in range(3)])
check("truncated x3: not a change, nothing written", kept() and not writes, logs[-1])
park(Response(GOOD, len(GOOD), fail_after=4096), Response(GOOD, len(GOOD)))
check("connection drop then complete: identical, nothing written", kept() and not writes)
park(*[Response(b"not found", 9, status=404) for _ in range(3)])
check("HTTP 404: nothing written, stays parked", kept() and not writes, logs[-1])
BAD = b"def broken(:\n"
park(Response(BAD, len(BAD)), Response(BAD, len(BAD)))
check("published script does not compile: old kept, stays parked", kept(), logs[-1])

print("\n%s (%d failure%s)" % ("PASS" if not fails else "FAIL", fails, "" if fails == 1 else "s"))
sys.exit(1 if fails else 0)
