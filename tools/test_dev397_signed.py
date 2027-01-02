# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev397_signed.py - DEV-397, tier S (host Python, no hardware): signed products and releases.
#   maths    - RFC 8032 vectors and refused variants (and the 'cryptography' library, if installed)
#   off      - NOKNOK_REQUIRE_SIGNED = 0: no .sig is asked for, no signing code is loaded
#   product  - good signature installs; missing, changed, other kind, unknown key, older version: refused
#              before any file is downloaded, each with its own code
#   approval - one unsigned manifest, byte for byte: in setup mode, or from a paired phone (DEV-35)
#   keys     - keys.json signed by the root key replaces a key; anything else is refused
#   release  - record without a good signature, older, or another one than asked for: no firmware;
#              a changed firmware/index.json has no effect; a part with a wrong sha256 is refused
# All keys are made at the start of the run and never written anywhere.
# Run from the repo root:   python -I tools/test_dev397_signed.py
import hashlib
import json
import os
import shutil
import sys
import tempfile
import types
import zlib

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostfs                     # noqa: E402
hostfs.sandbox()                  # the brain's /data is a temporary folder, never the PC's own
sys.path.insert(0, os.path.join(HERE, "..", "software"))


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m


for name in ("busio", "digitalio", "socketpool", "ssl", "adafruit_requests"):
    stub(name)
stub("board", board_id="raspberry_pi_pico2_w")
stub("microcontroller", nvm=bytearray(4096), cpu=types.SimpleNamespace(uid=bytes(range(8)), temperature=25.0))
stub("supervisor", reload=lambda: None, runtime=_Any())
radio = types.SimpleNamespace(ap_active=False, connected=True)
stub("wifi", radio=radio)
stub("adafruit_connection_manager")
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")

import noknok_main as nm          # noqa: E402  (real file)
import noknok as nk               # noqa: E402
import noknok_install as ni       # noqa: E402
import noknok_sigverify as sv     # noqa: E402
import noknok_fetch as nf         # noqa: E402
del sys.modules["noknok_sigverify"]
ENV, events = {}, []
nk.env = lambda k, d=None: ENV.get(k, d)
nk._print = nm.log = lambda *a, **k: None
nm.event = events.append
nm.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: 0.0)
nm._free_tls_room = lambda: None
nm.load_wifi_credentials = lambda: None
nm._scan_cache = None


class _W:
    def __enter__(self): return self
    def __exit__(self, *a): return False


nk.writable = _W
root = tempfile.mkdtemp().replace("\\", "/")
nk.ensure_dir = lambda p: os.makedirs(p.rsplit("/", 1)[0], exist_ok=True)
ni.SLOTS = (root + "/p0", root + "/p1")
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-72s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    fails += not cond


# -- a signer from the brain's own mathematics: keys live in RAM only -----------------------
class Key:
    def __init__(self, seed=None):
        h = hashlib.sha512(seed or os.urandom(32)).digest()
        a = int.from_bytes(h[:32], "little")
        self.a, self.prefix = (a & ((1 << 254) - 8)) | (1 << 254), h[32:]
        self.pub = self.mul(self.a)

    @staticmethod
    def mul(n):
        return bytes(sv._encode(sv._double_mul(n, sv.B, 0, sv.B)))

    def raw(self, msg):
        r = int.from_bytes(hashlib.sha512(self.prefix + msg).digest(), "little") % sv.L
        R = self.mul(r)
        k = int.from_bytes(hashlib.sha512(R + self.pub + msg).digest(), "little") % sv.L
        return R + ((r + k * self.a) % sv.L).to_bytes(32, "little")

    def sig(self, data, kind, named=None):
        s = self.raw(sv.envelope(kind.encode(), hashlib.sha256(data).digest()))
        return json.dumps({"v": 1, "alg": "ed25519", "kid": hashlib.sha256(self.pub).hexdigest()[:8],
                           "kind": named or kind, "sha256": hashlib.sha256(data).hexdigest(), "sig": s.hex()}).encode()


class Web:
    """A session: {url: bytes}; everything else is 404. Remembers what was asked for."""
    def __init__(self):
        self.files, self.asked = {}, []

    def get(self, url, timeout=0):
        self.asked.append(url)
        data = self.files.get(url)

        def chunks(chunk_size=1):
            return (data[i:i + chunk_size] for i in range(0, len(data), chunk_size))
        return types.SimpleNamespace(status_code=404 if data is None else 200, headers={}, close=lambda: None,
                                     iter_content=chunks, json=lambda: json.loads(data))


web = Web()
nm._session = lambda: (web, None)

print("maths")
H = bytes.fromhex
RFC = [("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
       ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00")]
for i, (seed, pub, msg, sig) in enumerate(RFC):
    k = Key(H(seed))
    check("RFC 8032 vector %d verifies, and this test's signer makes the same bytes" % (i + 1),
          sv.verify(H(pub), H(sig), H(msg)) and k.pub == H(pub) and k.raw(H(msg)) == H(sig))
pub, sig = H(RFC[1][1]), H(RFC[1][3])
s_big = (int.from_bytes(sig[32:], "little") + sv.L).to_bytes(32, "little")
check("refused: other message, other key, one bit, s + L, short", not any((
    sv.verify(pub, sig, b"x"), sv.verify(H(RFC[0][1]), sig, b"r"), sv.verify(pub, bytes([sig[0] ^ 1]) + sig[1:], b"r"),
    sv.verify(pub, sig[:32] + s_big, b"r"), sv.verify(pub, sig[:63], b"r"))))
check("the brain's own SHA-512 equals hashlib's", all(
    bytes(sv._sha512_py(b"a" * n)) == hashlib.sha512(b"a" * n).digest() for n in (0, 1, 111, 112, 127, 128, 200)))
try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    ok = []
    for n in range(20):
        sk = Ed25519PrivateKey.generate()
        m = os.urandom(n * 7)
        ok.append(sv.verify(sk.public_key().public_bytes_raw(), sk.sign(m), m))
    check("20 signatures of the 'cryptography' library verify", all(ok))
except ImportError:
    print("  ('cryptography' is not installed: cross-check left out)")

ROOT, PROD, REL, TEST, OTHER = (Key() for _ in range(5))
SRC = ni.POC_MAIN + "manifests/lamp.json"
BODY = b"print('lamp')\n"
FILE = ni.POC_MAIN + "scripts/lamp.py"


def manifest(version="1.1.0", pid="lamp-v1", base=ni.POC_MAIN):
    return json.dumps({"id": pid, "version": version, "files": [{
        "dest": "product.py", "url": base + "scripts/lamp.py", "size": len(BODY),
        "sha256": hashlib.sha256(BODY).hexdigest()}]}).encode()


def install(data, sig, src=SRC):
    """(installed?, last event, was a product file asked for?)"""
    web.files = {src: data, src.replace("manifests/lamp.json", "scripts/lamp.py"): BODY, **EXTRA}
    if sig:
        web.files[src + ".sig"] = sig
    web.asked, events[:] = [], []
    ok = nm.install_product(src)
    return ok, events[-1] if events else "", any(u.endswith("lamp.py") for u in web.asked)


EXTRA = {}
print("off (the default)")
M = manifest()
ok, ev, _ = install(M, None)
check("an unsigned product installs as before", ok, ev)
check("no .sig and no keys.json is asked for", not [u for u in web.asked if u.endswith((".sig", "keys.json"))], web.asked)
check("no signing code is loaded", not {"noknok_signed", "noknok_sigverify"} & set(sys.modules))
check("an older version still installs", install(manifest("1.0.0"), None)[0])
check("hello: signed_only false", nm._h_hello({}, {})["signed_only"] is False)
with open(os.path.join(HERE, "..", "software", "settings.toml"), encoding="utf-8") as f:
    t = f.read()
    check("the shipped settings.toml switches nothing off and has no test key",
          not [ln for ln in t.split("\n") if ln.startswith(("NOKNOK_REQUIRE_SIGNED", "NOKNOK_ALLOW_UNSIGNED"))] and "NOKNOK_TEST_KEY" not in t)

import noknok_signed as ns        # noqa: E402
import noknok_release as nr       # noqa: E402
BUILT_IN = (ns.ROOT, ns.PRODUCT, ns.RELEASE)      # DEV-422: none before the key session, then all three
check("the built-in keys: none, or three different ones, small hex letters, each a real key",
      not any(BUILT_IN) or (len(set(BUILT_IN)) == 3 and all(ns.is_hex(k, 64) and sv._decompress(bytes.fromhex(k)) for k in BUILT_IN)),
      BUILT_IN)

print("product")
ENV["NOKNOK_REQUIRE_SIGNED"] = 1
check("hello: signed_only true", nm._h_hello({}, {})["signed_only"] is True)
for v, want in ((0, False), ("0", False), ("", False), ("1", True), ("yes", True), ("off", True)):
    ENV["NOKNOK_REQUIRE_SIGNED"] = v
    check("setting %r: %s" % (v, "on" if want else "off"),
          (ns.required(), nm._signed_only(), bool(ni._signed_only(SRC))) == (want,) * 3)
ENV["NOKNOK_REQUIRE_SIGNED"] = 1
check("no key in the brain: a good signature is refused", "sig_key" in install(M, PROD.sig(M, "product"))[1])
ns.ROOT, ns.PRODUCT, ns.RELEASE = ROOT.pub.hex(), PROD.pub.hex(), REL.pub.hex()
nk.store().delete("pslot")
ok, ev, _ = install(M, PROD.sig(M, "product"))
check("a signed product installs", ok, ev)
running = nk.store().get("pslot")
damaged = json.loads(PROD.sig(M, "product"))
damaged["sig"] = "0" * 128
for name, data, sig, code in (
        ("no signature", M, None, "sig_missing"),
        ("manifest changed after signing", M.replace(b"lamp-v1", b"lamp-v2"), PROD.sig(M, "product"), "sig_bad"),
        ("signature bytes changed", M, json.dumps(damaged).encode(), "sig_bad"),
        ("signature file is not JSON", M, b"<html>", "sig_bad"),
        ("signature of another kind", M, PROD.sig(M, "release"), "sig_kind"),
        ("  ...with the kind renamed", M, PROD.sig(M, "release", "product"), "sig_bad"),
        ("unknown key", M, OTHER.sig(M, "product"), "sig_key"),
        ("the release key on a product", M, REL.sig(M, "product"), "sig_key"),
        ("the test key on a customer brain", M, TEST.sig(M, "product"), "sig_key"),
        ("older version", manifest("1.0.9"), PROD.sig(manifest("1.0.9"), "product"), "version")):
    ok, ev, asked = install(data, sig)
    check("refused before any download: %s" % name,
          not ok and "REFUSED" in ev and ("older" if code == "version" else code) in ev and not asked
          and nk.store().get("pslot") == running, (ok, ev, asked))
check("same version again installs (repair)", install(M, PROD.sig(M, "product"))[0])
nk.store().delete("pslot")                  # what a factory reset does
check("after a factory reset an older version installs", install(manifest("1.0.9"), PROD.sig(manifest("1.0.9"), "product"))[0])
ENV["NOKNOK_TEST_KEY"] = TEST.pub.hex()
check("bench brain: the test key is accepted", install(M, TEST.sig(M, "product"))[0])
del ENV["NOKNOK_TEST_KEY"]
ENV["NOKNOK_DEV_SOURCES"] = "https://maker.example/"
real_getenv, ni.os = ni.os.getenv, types.SimpleNamespace(**{k: getattr(os, k) for k in dir(os)})
ni.os.getenv = lambda k, d=None: ENV.get(k, d)
mk = "https://maker.example/"
check("a maker's own source needs no signature", install(manifest(base=mk), None, mk + "manifests/lamp.json")[0])

print("approval")
UNS = manifest("1.2.0", "maker-lamp-v1")
SHA = hashlib.sha256(UNS).hexdigest()


def provision(**kw):
    return nm._do_provision("Home", "pw", FILE, None, "maker-lamp-v1", manifest_url=SRC, **kw)


r = provision(approve_unsigned=SHA)
check("refused on the home WiFi", r.get("reason") == "approval_not_allowed" and nk.store().get("unsigned_ok") is None, r)
check("  ...the product stays refused", "sig_missing" in install(UNS, None)[1])
radio.ap_active = True
check("not a sha256: refused", provision(approve_unsigned="yes").get("reason") == "approval_bad")
check("accepted during setup", provision(approve_unsigned=SHA).get("accepted") is True)
check("  ...and the product installs", install(UNS, None)[0])
check("a changed manifest needs a new approval", "sig_missing" in install(UNS + b" ", None)[1])
check("the next setup without approval clears it", provision().get("accepted") and "sig_missing" in install(UNS, None)[1])
print("approval from a paired phone")
import noknok_pair as np          # noqa: E402
nm.rpc.defer = lambda fn: None    # no restart in the test
nk.store().delete("pslot")
nk.store().set("unsigned_ok", None)
nm.register_ops()
disp = nm.rpc.dispatcher()
ARGS = {"script_url": FILE, "manifest_url": SRC, "product_id": "maker-lamp-v1", "approve_unsigned": SHA}


def switch(args, key=None, phone="phone-0001", c=[0]):
    """provision over /rpc on the home WiFi, signed when a key is given."""
    argj, c[0] = json.dumps(args), c[0] + 1
    msg = {"id": 1, "op": "provision", "argj": argj}
    if key:
        msg["auth"] = {"p": phone, "b": np.BOOT, "c": c[0], "m": np.sign(key, np.BOOT, c[0], "provision", argj)}
    nk.store().delete("switch")
    return disp.dispatch(msg)


def finish(data):
    """What the next start does with the pending switch."""
    sw = nk.store().get("switch")
    nk.store().delete("switch")
    web.files, web.asked, events[:] = {SRC: data, FILE: BODY}, [], []
    return nm._install_switch(sw)


radio.ap_active = False
ENV["NOKNOK_APP_CONTROLS"] = "1"
r = switch(ARGS)
check("unpaired brain: refused, also with the app controls on",
      r.get("reason") == "approval_not_allowed" and not nk.store().get("switch"), r)
del ENV["NOKNOK_APP_CONTROLS"]
radio.ap_active = True
r = disp.dispatch({"id": 1, "op": "pair", "args": {"phone": "phone-0001", "name": "Test"}})
radio.ap_active = False
KEY = bytes.fromhex(r["key"])
for name, got in (("unsigned request", switch(ARGS)), ("wrong key", switch(ARGS, bytes(32))),
                  ("unknown phone", switch(ARGS, KEY, "phone-0002"))):
    check("paired brain: %s refused, nothing stored" % name,
          got.get("error") == "unauthorized" and not nk.store().get("switch") and not nk.store().get("unsigned_ok"), got)
check("paired phone: accepted", switch(ARGS, KEY).get("accepted") is True)
check("  ...the approval is not stored before the install", not nk.store().get("unsigned_ok"))
check("  ...a manifest changed since then is refused", not finish(UNS + b" ") and "sig_missing" in events[-1], events)
check("  ...and leaves no approval behind", not nk.store().get("unsigned_ok") and not install(UNS, None)[0])
switch(ARGS, KEY)
check("  ...the approved product installs", finish(UNS))
check("  ...and can be repaired later", install(UNS, None)[0])
OTHERM = manifest("1.0.0", "other-v1")
switch({k: v for k, v in ARGS.items() if k != "approve_unsigned"}, KEY)
check("failed switch without approval: the old product keeps its own",
      not finish(OTHERM) and nk.store().get("unsigned_ok") == SHA)
switch({k: v for k, v in ARGS.items() if k != "approve_unsigned"}, KEY)
web_sig = PROD.sig(M, "product")
sw = nk.store().get("switch")
web.files = {SRC: M, SRC + ".sig": web_sig, FILE: BODY}
check("switch to a signed product clears the approval", nm._install_switch(sw) and not nk.store().get("unsigned_ok"))
check("not a sha256: refused", switch(dict(ARGS, approve_unsigned="yes"), KEY).get("reason") == "approval_bad")
nk.store().delete("pair")

print("keys")
NEW, NEWREL = Key(), Key()


def keysfile(seq, signer, product=None):
    data = json.dumps({"v": 1, "seq": seq, "product": (product or NEW.pub.hex()), "release": NEWREL.pub.hex()}).encode()
    return {ns.KEYS_URL: data, ns.KEYS_URL + ".sig": signer.sig(data, "keys")}


nk.store().delete("pslot")
for name, extra in (("signed with the product key", keysfile(1, PROD)), ("signed with an unknown key", keysfile(1, OTHER)),
                    ("with a damaged key", keysfile(1, ROOT, "zz"))):
    EXTRA = extra
    check("refused: keys.json %s" % name, "sig_key" in install(M, NEW.sig(M, "product"))[1] and not nk.store().get("sigkeys"))
EXTRA = keysfile(2, ROOT)
check("signed with the root key: the new key works at once", install(M, NEW.sig(M, "product"))[0])
check("  ...and the old key is refused", "sig_key" in install(M, PROD.sig(M, "product"))[1])
nk._store = None
check("  ...also after a power cut", "sig_key" in install(M, PROD.sig(M, "product"))[1] and nk.store().get("sigkeys")["seq"] == 2)
check("  ...and after a factory reset", "sigkeys" not in nk.Conductor._RESET_KEYS)
EXTRA = keysfile(1, ROOT, PROD.pub.hex())
check("an older keys.json does not bring the old key back", "sig_key" in install(M, PROD.sig(M, "product"))[1])
EXTRA = {}
nk.store().delete("sigkeys")

print("release")
with open(os.path.join(HERE, "fixtures", "release", "release.json"), "rb") as f:
    R2 = f.read()
URL2 = nr.RECORD_URL % "2.0.0"
MF = {"knob": {"min": "2.1.0"}}
evil = {"module": "knob", "version": "9.9.9", "url": "https://x/evil.bin", "layout": 2, "size": 3000, "crc32": "00000000"}


def firmware(installed, files):
    nk.store().set("release", installed)
    web.files, web.asked = {**files, nm.MODULE_REGISTRY_URL: json.dumps(
        {"modules": {"knob": {"index": "https://x/index.json"}}}).encode(), "https://x/index.json": json.dumps(evil).encode()}, []
    return nm._resolve_module_firmware(web, MF)


specs, s1 = firmware("2.0.0", {URL2: R2, URL2 + ".sig": REL.sig(R2, "release")})
check("firmware comes from the signed record, only the product's types", list(specs) == ["knob"] and specs["knob"]["version"] == "2.4.0" and 2 in s1, specs)
check("firmware/index.json on main is not even read", not [u for u in web.asked if "index.json" in u or "modules.json" in u], web.asked)
for name, inst, files in (
        ("no release installed yet", "unknown", {URL2: R2, URL2 + ".sig": REL.sig(R2, "release")}),
        ("record without a signature", "2.0.0", {URL2: R2}),
        ("record changed after signing", "2.0.0", {URL2: R2.replace(b'"2.4.0"', b'"2.4.1"'), URL2 + ".sig": REL.sig(R2, "release")}),
        ("record signed with the product key", "2.0.0", {URL2: R2, URL2 + ".sig": PROD.sig(R2, "release")}),
        ("signed as a product", "2.0.0", {URL2: R2, URL2 + ".sig": REL.sig(R2, "product")}),
        ("an old signed record served as 2.1.0", "2.1.0", {nr.RECORD_URL % "2.1.0": R2, nr.RECORD_URL % "2.1.0" + ".sig": REL.sig(R2, "release")})):
    got = firmware(inst, files)
    check("no firmware at all: %s" % name, got == ({}, None), got)
nk.store().set("release", "2.1.0")
web.files = {URL2: R2, URL2 + ".sig": REL.sig(R2, "release")}
for number, code in (("2.0.0", "version_old"), ("3.0.0", "release_major")):
    try:
        nr.fetch(web, number)
        check("release %s on 2.1.0 is refused" % number, False)
    except nr.ReleaseError as e:
        check("release %s on 2.1.0 is refused (%s)" % (number, code), e.code == code, e.code)
ENV["NOKNOK_REQUIRE_SIGNED"] = 0
nk.store().delete("release")
web.files = {URL2: R2}
check("switch off: a record loads and says it was not checked", nr.fetch(web, "2.0.0")["signed"] is False)
web.files[nm.MODULE_REGISTRY_URL] = json.dumps({"modules": {"knob": {"index": "https://x/index.json"}}}).encode()
web.files["https://x/index.json"] = json.dumps(evil).encode()
check("switch off: versions come from index.json as before", nm._resolve_module_firmware(web, MF)[0]["knob"]["version"] == "9.9.9")

print("DEV-59: the brain software is part of the image")
ENV.pop("NOKNOK_REQUIRE_SIGNED")
im = sys.modules["noknok_image"] = types.ModuleType("noknok_image")
im.FROZEN, im.RELEASE, im.VERSION = True, "2.0.0", nm.CODE_VERSION
for env, want in (({}, True), ({"NOKNOK_REQUIRE_SIGNED": 0}, True), ({"NOKNOK_ALLOW_UNSIGNED": 1}, False),
                  ({"NOKNOK_ALLOW_UNSIGNED": "1"}, False), ({"NOKNOK_ALLOW_UNSIGNED": 0}, True), ({"NOKNOK_ALLOW_UNSIGNED": "yes"}, True),
                  ({"NOKNOK_ALLOW_UNSIGNED": 1, "NOKNOK_REQUIRE_SIGNED": 1}, True)):
    ENV.update(env)
    check("settings.toml %r: signatures %s" % (env, "required" if want else "off"),
          (nk.signed_only(), ns.required(), nm._signed_only(), bool(ni._signed_only(SRC)), nm._h_hello({}, {})["signed_only"]) == (want,) * 5)
    for k in env:
        del ENV[k]
im.FROZEN = False
check("without FROZEN nothing changes: off", nk.signed_only() is False)
im.FROZEN = True
GOOD = {URL2: R2, URL2 + ".sig": REL.sig(R2, "release")}
got = firmware("unknown", GOOD)[0]
check("on no release: module firmware comes from the release of the image", got and got["knob"]["version"] != "9.9.9" and got["knob"]["sha256"], got)
check("  ...index.json on main is not read", not [u for u in web.asked if "index.json" in u or "modules.json" in u], web.asked)
for name, files in (("not published yet", {}), ("without a signature", {URL2: R2}), ("signed with another key", {URL2: R2, URL2 + ".sig": PROD.sig(R2, "release")})):
    got = firmware("unknown", files)
    check("  ...record %s: no firmware at all" % name, got == ({}, None) and nm._image_record is None, got)
im.RELEASE = None
check("  ...an image without a number: no firmware at all", firmware("unknown", GOOD) == ({}, None))
im.RELEASE = "2.0.0"
ENV["NOKNOK_ALLOW_UNSIGNED"] = 1
check("  ...bench brain (NOKNOK_ALLOW_UNSIGNED = 1): index.json on main as before", firmware("unknown", GOOD)[0]["knob"]["version"] == "9.9.9")
del ENV["NOKNOK_ALLOW_UNSIGNED"]

REC = json.loads(R2)
ROWS, asked_c = [], []
nm.get_conductor = lambda *a, **k: asked_c.append(1) or object()
nr.collect = lambda c, rec, read_layout=False: ROWS
import noknok_update as nu        # noqa: E402
PLAT = "pico2w" if "pico2w" in REC["brain"] else sorted(REC["brain"])[0]
nu.brain_now = lambda env: {"platform": PLAT, "version": BRAIN[0], "circuitpython": REC["circuitpython"]}
BRAIN = [REC["brain"][PLAT]["version"]]


def after_check(rows, files=GOOD, installed="unknown", why=None):
    """One module check as check_and_flash_modules() does it; the number the brain has after it."""
    ROWS[:] = rows
    nk.store().delete("release")
    nk.store().delete("behind")
    firmware(installed, files)
    asked_c.clear()
    nm._hard_reset_why = why
    nm._store_image_release()
    nm._hard_reset_why = None
    return nm._release()


KNOB = {"type": "knob", "bus": "i2c", "uid": None, "installed": REC["modules"]["knob"]["version"], "needs_update": False}
check("every part at the release: the number is stored", after_check([KNOB]) == "2.0.0")
check("  ...also after a power cut", nk.store().get("release") == "2.0.0")
check("no module there: the number is stored", after_check([]) == "2.0.0")
check("a newer module is fine", after_check([dict(KNOB, installed="99.0.0")]) == "2.0.0")
check("an older module that could not be updated: stays unknown", after_check([dict(KNOB, installed="1.0.0", blocked="legacy bootloader")]) == "unknown")
check("  ...and the module is noted for the app (DEV-505)", nk.release_behind() == {"to": "2.0.0", "m": {"knob": ["knob", "1.0.0", KNOB["installed"], "failed"]}}, nk.release_behind())
check("a USB module waits for a restart: stays unknown, nothing is asked", after_check([KNOB], why="USB") == "unknown" and not asked_c)
BRAIN[0] = "0.1"
check("brain software older than the record: stays unknown", after_check([KNOB]) == "unknown")
BRAIN[0] = REC["brain"][PLAT]["version"]
check("no record: stays unknown, no search for modules", after_check([KNOB], {}) == "unknown" and not asked_c)
check("already on a release: nothing is stored again", after_check([KNOB], installed="2.0.0") == "2.0.0" and not asked_c)
nr.collect = lambda *a, **k: 1 / 0
check("an error never stops the start", after_check([KNOB]) == "unknown")
nk.store().delete("release")
del sys.modules["noknok_image"]
ENV["NOKNOK_REQUIRE_SIGNED"] = 0

IMG = os.urandom(3000)
web.files = {"https://x/i.bin": IMG}
nk.write_atomic = lambda p, t: open(p, "w").write(t)
nk.remove = lambda *p: [os.remove(x) for x in p if os.path.exists(x)]
spec = {"version": "1.0.0", "layout": 2, "size": 3000, "crc32": "%08x" % zlib.crc32(IMG), "sha256": hashlib.sha256(IMG).hexdigest()}
B, J = root + "/i.bin", root + "/i.json"
nf.fetch_to_cache(web, "https://x/i.bin", B, J, spec)
check("cache: a part with the right sha256 is stored with it", json.load(open(J))["sha256"] == spec["sha256"])
os.remove(B)
try:
    nf.fetch_to_cache(web, "https://x/i.bin", B, J, dict(spec, sha256="0" * 64))
    check("cache: right crc32 but wrong sha256 is refused", False)
except ValueError as e:
    check("cache: right crc32 but wrong sha256 is refused", "sha256" in str(e) and not os.path.exists(B), e)
nf.fetch_to_cache(web, "https://x/i.bin", B, J, {k: v for k, v in spec.items() if k != "sha256"})
check("cache: an index entry without sha256 works as before", "sha256" not in json.load(open(J)))
shutil.rmtree(root, ignore_errors=True)
print("\n%s (%d failures)" % ("FAIL" if fails else "ALL PASS", fails))
sys.exit(1 if fails else 0)
