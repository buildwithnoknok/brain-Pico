# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev120_install.py - DEV-120, tier S (host Python, no hardware).
#
# noknok_install installs a product's files[] into the free slot folder and flips the Store
# key "pslot" only when every required file is in and checked:
#   - plan: reviewed sources only (poc main, NOKNOK_DEV_SOURCES), name rules, limits
#   - install: both slots alternate, the running slot is never touched
#   - a 404 / wrong sha256 / wrong size / syntax error / foreign .mpy on a required file:
#     refused, the old product keeps running; an optional file is only left out
#   - power cut in the middle (an exception that escapes): old product intact, the record
#     unchanged, the next install succeeds
#   - noknok_main: provision refuses foreign sources (source_not_allowed), a manifest
#     product runs from its slot only, never from another product's slot
#
#   - DEV-367: the manifest's fixed board addresses end up in the record ("boards"); bad
#     entries are left out; the next product's record never keeps them
#
# Run from the repo root:   python -I tools/test_dev120_install.py

import hashlib
import json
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
    def __init__(self, body, status=200, fail_after=None, length=True):
        self.status_code = status
        self.body = body
        self.headers = {"content-length": str(len(body))} if length else {}
        self.fail_after = fail_after

    def iter_content(self, chunk_size=1):
        assert chunk_size <= 1024, chunk_size
        for i in range(0, len(self.body), chunk_size):
            if self.fail_after is not None and i >= self.fail_after:
                raise self.fail_after_exc
            yield self.body[i:i + chunk_size]

    def close(self):
        pass


class Cut(BaseException):
    """A power cut: nothing after it runs (escapes every `except Exception`)."""


class Session:
    def __init__(self, files=None, *a, **k):
        self.files = files or {}

    def get(self, url, timeout=None):
        r = self.files.get(url)
        if callable(r):
            return r()
        return r if r is not None else Response(b"not found", 404)


for name in ("busio", "board", "digitalio", "socketpool", "ssl"):
    stub(name)
stub("microcontroller", nvm=bytearray(4096),
     cpu=types.SimpleNamespace(uid=bytes([0x82, 0x32, 0xA3, 0x24])))
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=_Any())
stub("adafruit_requests", Session=Session)
stub("adafruit_connection_manager", get_radio_socketpool=lambda r: _Any(),
     get_radio_ssl_context=lambda r: _Any(),
     connection_manager_close_all=lambda *a, **k: None)
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")

import noknok as nk          # noqa: E402
import noknok_install as ni  # noqa: E402

ni.drive_broken = lambda: None   # DEV-437: the host has no brain drive; tested in test_dev437_power_cut.py

os.rename = os.replace       # CircuitPython's rename replaces the target; Windows' does not


class _Writable:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


nk.writable = _Writable
nk.ensure_dir = lambda p: os.makedirs(p.rsplit("/", 1)[0], exist_ok=True)
nk._print = lambda *a, **k: None

root = tempfile.mkdtemp().replace("\\", "/")
ni.SLOTS = (root + "/p0", root + "/p1")
logs = []
log = logs.append
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-66s %s %s" % (name, "PASS" if cond else "FAIL", extra if not cond else ""))
    if not cond:
        fails += 1


POC = ni.POC_MAIN
PRODUCT = b"import helper\nhelper.go()\n"
HELPER = b"def go():\n    return 1\n"
DATA = b'{"stops": [1, 2]}\n'


def sha(b):
    return hashlib.new("sha256", b).hexdigest()   # works with the CircuitPython-like hashlib too (DEV-336)


def entry(dest, body, required=True, **over):
    e = {"dest": dest, "url": POC + "scripts/" + dest, "version": "1.0.0",
         "required": required, "size": len(body), "sha256": sha(body)}
    e.update(over)
    return e


def manifest(*entries):
    return {"id": "t", "files": list(entries)}


def served(*pairs):
    return {POC + "scripts/" + d: (lambda b=b: Response(b)) for d, b in pairs}


def refused(m, why):
    try:
        ni.plan_manifest(m)
        return False
    except ni.InstallError as e:
        return why in str(e)


def slot_files(n):
    try:
        return sorted(os.listdir(ni.SLOTS[n]))
    except OSError:
        return []


print("plan (sources, names, limits)")
good = manifest(entry("product.py", PRODUCT), entry("helper.py", HELPER),
                entry("stops.json", DATA, required=False))
plan = ni.plan_manifest(good)
check("good manifest -> 3 entries, product.py required",
      [e["dest"] for e in plan] == ["product.py", "helper.py", "stops.json"]
      and plan[0]["required"] and not plan[2]["required"])
check("no product.py -> refused", refused(manifest(entry("helper.py", HELPER)), "no product.py"))
check("foreign source -> refused",
      refused(manifest(entry("product.py", PRODUCT, url="https://evil.example/p.py")), "source"))
check("fork of poc -> refused",
      refused(manifest(entry("product.py", PRODUCT,
                             url="https://raw.githubusercontent.com/someone/poc/main/p.py")), "source"))
check("path trick in the URL -> refused",
      refused(manifest(entry("product.py", PRODUCT, url=POC + "../x/p.py")), "source"))
for bad, why in (("noknok_x.py", "reserved"), ("adafruit_y.py", "reserved"), ("code.py", "reserved"),
                 ("json.py", "already a module"), ("os.mpy", "already a module"),
                 ("../x.py", "lower-case"), ("Helper.py", "lower-case"), ("1x.py", "lower-case"),
                 ("x.exe", "type"), ("sub/x.py", "lower-case")):
    check("dest %r -> refused (%s)" % (bad, why),
          refused(manifest(entry("product.py", PRODUCT), entry(bad, HELPER)), why))
check("same dest twice -> refused",
      refused(manifest(entry("product.py", PRODUCT), entry("helper.py", HELPER),
                       entry("helper.py", HELPER)), "twice"))
check("9 files -> refused", refused(manifest(entry("product.py", PRODUCT),
                                             *[entry("h%d.py" % i, HELPER) for i in range(8)]),
                                    "more than"))
check("over 128 KB -> refused", refused(manifest(entry("product.py", PRODUCT, size=140000)), "limit"))
check("bad sha256 field -> refused", refused(manifest(entry("product.py", PRODUCT, sha256="abc")), "sha256"))
os.environ["NOKNOK_DEV_SOURCES"] = "https://raw.githubusercontent.com/ada/poc/ , nonsense"
check("NOKNOK_DEV_SOURCES adds a maker's own source",
      ni.url_ok("https://raw.githubusercontent.com/ada/poc/dev/p.py")
      and not ni.url_ok("https://raw.githubusercontent.com/bob/poc/dev/p.py"))
del os.environ["NOKNOK_DEV_SOURCES"]
check("...and is gone without the setting",
      not ni.url_ok("https://raw.githubusercontent.com/ada/poc/dev/p.py"))
print("\nDEV-365: size and sha256 are required")
for dest in ("product.py", "helper.py", "stops.json"):
    for k in ("sha256", "size"):
        for how in ("missing", "null"):
            m = manifest(entry("product.py", PRODUCT), entry("helper.py", HELPER),
                         entry("stops.json", DATA, required=False))
            e = [x for x in m["files"] if x["dest"] == dest][0]
            if how == "missing":
                del e[k]
            else:
                e[k] = None
            check("%s without %s (%s) -> refused" % (dest, k, how),
                  refused(m, "%s: no %s in the manifest" % (dest, k)))
check("size true / text -> refused",
      refused(manifest(entry("product.py", PRODUCT, size=True)), "bad size")
      and refused(manifest(entry("product.py", PRODUCT, size="26")), "bad size"))
MAKER = "https://raw.githubusercontent.com/ada/poc/dev/product.py"
os.environ["NOKNOK_DEV_SOURCES"] = "https://raw.githubusercontent.com/ada/poc/"
check("a maker's source: with hashes fine, without refused",
      len(ni.plan_manifest(manifest(entry("product.py", PRODUCT, url=MAKER)))) == 1
      and refused(manifest(entry("product.py", PRODUCT, url=MAKER, sha256=None)), "no sha256"))
del os.environ["NOKNOK_DEV_SOURCES"]

print("\ninstall")
SRC_A = POC + "manifests/a.json"
SRC_B = POC + "manifests/b.json"
nk.store().delete(ni.SLOT_KEY)
ok, why = ni.install(Session(served(("product.py", PRODUCT), ("helper.py", HELPER),
                                    ("stops.json", DATA))), plan, SRC_A, log)
rec = ni.record()
check("first install -> slot p0, record points at it", ok and rec["n"] == 0 and rec["src"] == SRC_A,
      (why, rec))
check("  ...all three files in p0", slot_files(0) == ["helper.py", "product.py", "stops.json"],
      slot_files(0))
check("  ...product_path(src) = p0/product.py",
      ni.product_path(SRC_A) == (True, ni.SLOTS[0] + "/product.py"))
check("  ...another product's src -> no product", ni.product_path(SRC_B) == (True, None))
check("  ...fingerprint stored", rec["fp"] == ni.fingerprint(plan))

PRODUCT2 = PRODUCT + b"# v2\n"
plan2 = ni.plan_manifest(manifest(entry("product.py", PRODUCT2), entry("helper.py", HELPER)))
ok, why = ni.install(Session(served(("product.py", PRODUCT2), ("helper.py", HELPER))), plan2, SRC_B, log)
check("second install -> slot p1, p0 untouched", ok and ni.record()["n"] == 1
      and slot_files(1) == ["helper.py", "product.py"] and len(slot_files(0)) == 3)
check("  ...fingerprint differs from the first product", ni.record()["fp"] != rec["fp"])


# DEV-367: fixed addresses of third-party boards
tpb = dict(manifest(entry("product.py", PRODUCT)),
           modules_required=[{"type": "buzzer", "count": 1}],
           modules_optional=[{"type": "soldered_pir", "count": 1, "thirdparty": True, "address": "0x30"},
                             {"type": "msa311", "count": 1, "thirdparty": True, "address": "0x62"},
                             {"type": "tmp102", "count": 1, "thirdparty": True},
                             {"type": "display", "count": 1, "address": "0x20"},
                             {"type": "x", "thirdparty": True, "address": "zz"},
                             {"type": "x", "thirdparty": True, "address": 48},
                             {"type": "x", "thirdparty": True, "address": "0x7f"}, "junk", None])
keep = dict(ni.record())
want = {"30": "soldered_pir", "62": "msa311"}
check("boards: only third-party entries with a good address", ni.manifest_boards(tpb) == want, ni.manifest_boards(tpb))
check("boards: no lists / broken lists -> none", ni.manifest_boards({}) == {}
      and ni.manifest_boards({"modules_required": "x", "modules_optional": {"a": 1}}) == {})
for _ in range(2):                  # twice: the slot order for the tests below stays the same
    ok, why = ni.install(Session(served(("product.py", PRODUCT))), ni.plan_manifest(tpb), SRC_A, log)
    check("boards: in the record after the install", ok and ni.record().get("boards") == want, ni.record())
for _ in range(2):
    ok, why = ni.install(Session(served(("product.py", PRODUCT2), ("helper.py", HELPER))), plan2, SRC_B, log)
    check("boards: gone with the next product", ok and "boards" not in ni.record(), ni.record())
check("boards: record as before", ni.record() == keep, (ni.record(), keep))


def refused_install(name, files, plan_, why_part):
    before = dict(ni.record())
    p1 = slot_files(1)
    ok, why = ni.install(Session(files), plan_, SRC_A, log)
    check(name, not ok and why_part in (why or "") and ni.record() == before
          and slot_files(1) == p1 and slot_files(0) == [], why)


refused_install("required helper 404 -> refused, old slot runs, new slot emptied",
                served(("product.py", PRODUCT)), plan, "HTTP 404")
refused_install("wrong sha256 -> refused",
                served(("product.py", PRODUCT), ("helper.py", HELPER + b"#evil\n")),
                ni.plan_manifest(manifest(entry("product.py", PRODUCT),
                                          entry("helper.py", HELPER, size=len(HELPER) + 6))), "sha256")
refused_install("wrong size -> refused",
                served(("product.py", PRODUCT), ("helper.py", HELPER)),
                ni.plan_manifest(manifest(entry("product.py", PRODUCT),
                                          entry("helper.py", HELPER, size=3))), "size")
BAD = b"def broken(:\n"
refused_install("helper does not compile -> refused",
                served(("product.py", PRODUCT), ("helper.py", BAD)),
                ni.plan_manifest(manifest(entry("product.py", PRODUCT), entry("helper.py", BAD))),
                "compile")
ni._mpy_header = lambda: b"C\x06"
refused_install("foreign .mpy (other version) -> refused",
                served(("product.py", PRODUCT), ("drv.mpy", b"C\x05xxxx")),
                ni.plan_manifest(manifest(entry("product.py", PRODUCT), entry("drv.mpy", b"C\x05xxxx"))),
                ".mpy")
ok, why = ni.install(Session(served(("product.py", PRODUCT), ("drv.mpy", b"C\x06xxxx"))),
                     ni.plan_manifest(manifest(entry("product.py", PRODUCT), entry("drv.mpy", b"C\x06xxxx"))),
                     SRC_A, log)
check("matching .mpy -> installed into p0", ok and slot_files(0) == ["drv.mpy", "product.py"], why)
ok, why = ni.install(Session(served(("product.py", PRODUCT))),
                     ni.plan_manifest(manifest(entry("product.py", PRODUCT),
                                               entry("stops.json", DATA, required=False))), SRC_A, log)
check("optional file 404 -> installed without it (p1)",
      ok and ni.record()["n"] == 1 and slot_files(1) == ["product.py"] and "stops.json" not in slot_files(1)
      and any("optional stops.json" in m for m in logs), why)

# DEV-243: the drive takes no file: the real reason, "read-only" only for EROFS
real_rename = os.rename
for errno, part in ((30, "read-only"), (28, "28")):
    def no_rename(a, b, errno=errno):
        raise OSError(errno, "x")
    os.rename = no_rename
    refused_install("rename fails with errno %d -> old slot runs, reason says %r" % (errno, part),
                    served(("product.py", PRODUCT2), ("helper.py", HELPER)), plan2, part)
    os.rename = real_rename

print("\npower cut in the middle of an install")
before = dict(ni.record())
old = slot_files(1)
cut = Response(HELPER * 200)
cut.fail_after = 512
cut.fail_after_exc = Cut()
plan3 = ni.plan_manifest(manifest(entry("product.py", PRODUCT), entry("helper.py", HELPER * 200)))
try:
    ni.install(Session({POC + "scripts/product.py": lambda: Response(PRODUCT),
                        POC + "scripts/helper.py": lambda: cut}), plan3, SRC_B, log)
    check("cut escapes the install", False)
except Cut:
    pass
check("after the cut: record unchanged, old slot intact",
      ni.record() == before and slot_files(1) == old, (ni.record(), slot_files(1)))
check("  ...the new slot holds only debris", ni.record()["n"] == 1 and "product.py" in slot_files(0))
ok, why = ni.install(Session(served(("product.py", PRODUCT), ("helper.py", HELPER * 200))),
                     plan3, SRC_B, log)
check("next install wipes the debris and succeeds",
      ok and ni.record()["n"] == 0 and slot_files(0) == ["helper.py", "product.py"], why)

print("\nnoknok_main (code.py 0.66)")
src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read().rstrip()
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)
ns["log"] = log
ns["event"] = log
ns["wifi"] = types.SimpleNamespace(radio=types.SimpleNamespace(ap_active=True, connected=False))
creds = {"ssid": "Home", "script_url": POC + "scripts/p.py", "manifest_url": SRC_B}
ns["load_wifi_credentials"] = lambda: creds
nk.DATA_DIR = root                     # the slots of this test live under root
r = nk.store().get("pslot")
check("product_script_path(): the slot of THIS product",
      ns["product_script_path"](creds) == "%s/p%d/product.py" % (root, r["n"]), r)
check("product_script_path(): another product's slot is never run",
      ns["product_script_path"](dict(creds, manifest_url=SRC_A)) is None)
res = ns["_do_provision"]("Home", "pw", POC + "scripts/p.py", None, "x", None, True,
                          None, None, "https://evil.example/m.json")
check("provision with a foreign manifest_url -> source_not_allowed",
      res.get("reason") == "source_not_allowed" and res.get("url") == "https://evil.example/m.json", res)
res = ns["_do_provision"]("Home", "pw", "https://evil.example/p.py", None, "x", None, True,
                          None, None, SRC_B)
check("provision with a foreign script_url -> source_not_allowed",
      res.get("reason") == "source_not_allowed", res)
res = ns["_do_provision"]("Home", "pw", POC + "scripts/p.py", None, "x", None, True,
                          None, None, SRC_B)
check("provision with poc sources -> accepted, manifest_url kept for the join",
      res.get("accepted") and ns["pending"]["manifest_url"] == SRC_B, res)
check("switch and first boot install through install_product",
      src.count("_attempt_install(switch.get(\"manifest_url\"), switch.get(\"approve\"))") == 1
      and src.count("_attempt_install(creds.get(\"manifest_url\"))") == 1)

print("\nDEV-365: no manifest, no install (code.py 0.87)")
store = nk.store()
for ap in (True, False):                # setup hotspot, then a running product on the home WiFi
    ns["wifi"].radio.ap_active = ap
    ns["pending"]["ready"] = False
    store.delete(ns["SWITCH_STORE_KEY"])
    for name, murl in (("script_url only", None), ("empty manifest_url", ""), ("not text", 7)):
        res = ns["_do_provision"]("Home", "pw", POC + "scripts/p.py", None, "x", None, True,
                                  None, None, murl)
        check("%s, %s -> manifest_required, nothing changes" % ("setup" if ap else "switch", name),
              res == {"accepted": False, "reason": "manifest_required"} and not ns["pending"]["ready"]
              and store.get(ns["SWITCH_STORE_KEY"]) is None, res)
ns["wifi"].radio.ap_active = True

legacy = root + "/product.py"
with open(legacy, "wb") as fh:
    fh.write(PRODUCT)
ns["PRODUCT_SCRIPT_FILE"] = legacy
old_creds = {"ssid": "Home", "script_url": POC + "scripts/p.py"}
check("a product set up with a script_url only still runs from /data/product.py",
      ns["product_script_path"](old_creds) == legacy)
logs.clear()
ns["supervisor"] = types.SimpleNamespace(reload=lambda: logs.append("RELOAD"))
ns["_park_refetch"](old_creds)
check("  ...parked: no re-fetch, no restart, file untouched",
      "RELOAD" not in logs and open(legacy, "rb").read() == PRODUCT
      and any("without a manifest" in m for m in logs), logs)
logs.clear()
ns["_free_tls_room"] = lambda: None
check("  ...nothing to install it from -> refused with an event",
      ns["install_product"](None) is False and any("install REFUSED - no manifest_url" in m for m in logs), logs)
nohash = manifest(entry("product.py", PRODUCT, sha256=None))
asked = []


class _S(Session):
    def get(self, url, timeout=None):
        asked.append(url)
        return Response(json.dumps(nohash).encode())


ns["_session"] = lambda: (_S(), None)
ns["time"] = types.SimpleNamespace(sleep=lambda s: None)
before = dict(ni.record())
logs.clear()
check("a published manifest without sha256 -> event, only the manifest was read, old slot stays",
      ns["install_product"](SRC_B) is False and asked == [SRC_B] and ni.record() == before
      and "[CFG] install REFUSED - product.py: no sha256 in the manifest" in logs, (asked, logs))
check("noknok_install is imported only where it is used (no boot cost)",
      not any(l.startswith(("import noknok_install", "from noknok_install")) for l in src.splitlines()))

print("\n%s (%d failure%s)" % ("PASS" if not fails else "FAIL", fails, "" if fails == 1 else "s"))
sys.exit(1 if fails else 0)
