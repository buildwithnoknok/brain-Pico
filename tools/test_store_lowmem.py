# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_store_lowmem.py - DEV-302, tier S (host Python, no hardware).
#
# The brain ran out of contiguous memory in two places:
#   1. every Store write (an event after each module update of the daily OTA pass)
#      built the ~4 KB record 4-6 times as separate str/bytes blocks -> MemoryError
#   2. product start read the whole 37 KB Smart Lamp Maxi source into ONE string
#      (exec(open().read())) -> MemoryError 26-35 KB, three times = parked
# This test proves the fixes on a host Python:
#   - Store records are plain JSON, read back by the unchanged decoder, and the
#     old encoder and the new one decode to the same data (no format change)
#   - a full event ring is trimmed to fit, every write succeeds, record <= cap
#   - a Store write allocates far less than one record (tracemalloc peak), the
#     old encode path for comparison allocates several records
#   - the product is started by import from its folder, runs, and the folder is
#     removed from sys.path again; a crash in it propagates (three strikes)
#
# Run from the repo root:   python -I tools/test_store_lowmem.py

import os
import sys
import tempfile
import tracemalloc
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


class _Nvm:
    """Like microcontroller.nvm: slice assignment takes any buffer without copying
    it first (a CPython bytearray copies a memoryview source, which would hide the
    point of this test)."""
    def __init__(self, n):
        self.b = bytearray(n)
    def __len__(self):
        return len(self.b)
    def __getitem__(self, k):
        return self.b[k]
    def __setitem__(self, k, v):
        memoryview(self.b)[k] = v


nvm = _Nvm(4096)
for name in ("busio", "board", "digitalio", "socketpool", "ssl"):
    stub(name)
stub("adafruit_requests", Session=_Any)
stub("microcontroller", nvm=nvm, cpu=types.SimpleNamespace(uid=bytes(range(8))))
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=_Any())
stub("adafruit_connection_manager", get_radio_socketpool=lambda r: _Any(),
     get_radio_ssl_context=lambda r: _Any())
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")
os.environ.pop("NOKNOK_FRAM", None)

import noknok as nk   # noqa: E402

fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-64s %s %s" % (name, "PASS" if cond else "FAIL", extra))
    if not cond:
        fails += 1


CAP = 4096 - nk.STORE_NVM_OFFSET


def fresh_store():
    return nk.Store()


def on_nvm():
    return nk.Store._decode(nvm[nk.STORE_NVM_OFFSET:])


print("T-BRAIN-302a  Store record format unchanged")
nvm.b[:] = bytes([0xFF]) * len(nvm)
st = fresh_store()
data = {"state": {"uid1": {"addr": 0x20, "type": "knob"}}, "roles": ["a", "b"],
        "wifi": {"ssid": "xä\"y", "product_id": "smart-lamp-maxi"},
        "settings": {"product": "p", "values": {"on": True, "b": 180, "f": 0.5, "n": None}}}
for k, v in data.items():
    check("set(%s) returns True" % k, st.set(k, v))
rec = on_nvm()
check("record on nvm decodes with the unchanged decoder", rec is not None)
check("decoded data == what was set", rec and rec[1] == data)
old = nk.Store._encode(7, data)
check("old encoder output still decodes to the same data", nk.Store._decode(old)[1] == data)
st2 = fresh_store()
check("a fresh Store re-reads the record", st2.get("wifi") == data["wifi"] and st2.get("roles") == ["a", "b"])

print("T-BRAIN-302b  full event ring is trimmed, writes never fail")
st = fresh_store()
line = "2026-12-01 11:09:00 [FW]    ledbutton   uid=0123456789ab bus=i2c  2.4.0 -> 2.4.1  OK (verified 2.4.1)"
ok = all(st.append("events", line + " #%d" % i, 40) for i in range(120))
rec = on_nvm()
n = len(nk.Store._encode(rec[0], rec[1])) if rec else 0
check("120 appends of ~110 B events all return True", ok)
check("record fits the nvm cap", 0 < n <= CAP, "%d <= %d B" % (n, CAP))
check("newest event kept", rec and rec[1]["events"][-1].endswith("#119"))
check("ring never longer than 40", rec and len(rec[1]["events"]) <= 40, len(rec[1]["events"]) if rec else "")

print("T-BRAIN-302c  a Store write allocates no record-sized block")
st = fresh_store()
st.get("events")                           # load (allocates the one buffer)
tracemalloc.start()
st.append("events", line + " #peak", 40)
_, peak_new = tracemalloc.get_traced_memory()
tracemalloc.stop()
tracemalloc.start()
nk.Store._encode(st._seq, st._data)        # what the old path did (once of its 4-6 times)
_, peak_old = tracemalloc.get_traced_memory()
tracemalloc.stop()
check("record is near full (realistic case)", len(nk.Store._encode(0, st._data)) > 3000,
      "%d B" % len(nk.Store._encode(0, st._data)))
# CPython counts every small object (memoryviews, ints, the event str) in the
# peak; what matters on the Pico is that nothing record-sized is allocated.
check("new write peak < 2 KB (no record-sized block)", peak_new < 2048, "%d B" % peak_new)
check("old single encode allocated > 4x the new write", peak_old > 4 * peak_new,
      "old %d B vs new %d B" % (peak_old, peak_new))

print("T-BRAIN-302d  product starts by import, not exec(read())")
src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
check("run_product no longer exec()s the whole source", "exec(open(product_script_path()).read()" not in src)
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)
tmp = tempfile.mkdtemp()
p = os.path.join(tmp, "product.py").replace("\\", "/")
with open(p, "w") as fh:
    fh.write("import builtins\nbuiltins._dev302_ran = __name__\n")
before = list(sys.path)
ns["_start_product"](p)
import builtins   # noqa: E402
check("product ran", getattr(builtins, "_dev302_ran", None) == "product", getattr(builtins, "_dev302_ran", None))
check("sys.path restored", sys.path == before)
with open(p, "w") as fh:
    fh.write("raise MemoryError('boom')\n")
try:
    ns["_start_product"](p)
    raised = False
except MemoryError:
    raised = True
check("a crash in the product propagates (three strikes still count)", raised)
check("sys.path restored after a crash", sys.path == before)

print("RESULT %s (%d failure(s))" % ("PASS" if not fails else "FAIL", fails))
sys.exit(1 if fails else 0)
