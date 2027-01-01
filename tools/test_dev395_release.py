# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev395_release.py - DEV-395, tier S (host Python, no hardware): noknok releases.
#   record  - load(): a good record, and every kind of bad one refused
#   differs - exactly the parts that differ: nothing, one module, brain image only, all; newer parts
#             are left alone; the real Conductor.firmware_report() supplies the rows
#   layout  - a module with another (or unknown) flash layout is blocked and never flashed
#   finish  - the number is stored last: a power cut at any step before keeps the old one
#   product - the manifest field `noknok`: too old, another major, unknown brain, maker's source
#   hello   - the number, or "unknown"
# fixtures/release/release.json: built by Ecosystem software/tools/release_record.py from the parts
# published on 23 Dec 2026; its two brain images are made up (DEV-225 builds the real ones).
# Run from the repo root:   python -I tools/test_dev395_release.py
import copy
import json
import os
import sys
import types

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


class PowerCut(BaseException):
    pass


class Nvm(bytearray):
    """nvm that loses power at write number `cut` (None = never)."""
    cut = None

    def __setitem__(self, k, v):
        if self.cut is not None:
            if self.cut == 0:
                raise PowerCut()
            self.cut -= 1
        bytearray.__setitem__(self, k, v)


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


for name in ("busio", "digitalio", "socketpool", "ssl", "adafruit_requests"):
    stub(name)
stub("board", board_id="raspberry_pi_pico2_w")
mc = stub("microcontroller", nvm=Nvm(4096), cpu=types.SimpleNamespace(uid=bytes(range(8)), temperature=25.0))
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=types.SimpleNamespace(ap_active=True, connected=False))
stub("adafruit_connection_manager")
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")

import noknok_main as nm      # noqa: E402  (real file)
import noknok as nk           # noqa: E402
lazy = "noknok_release" not in sys.modules
import noknok_release as nr   # noqa: E402
import noknok_install as ni   # noqa: E402
nm.log = nm.event = nk._print = lambda *a, **k: None
nm.load_wifi_credentials = lambda: None
nm._scan_cache = None
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-72s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    fails += not cond


with open(os.path.join(HERE, "fixtures", "release", "release.json"), "rb") as f:
    RAW = f.read()
REC = nr.load(RAW)
enc = lambda r: json.dumps(r).encode()


def after_restart():
    """What the brain reads after a power cut: a new Store from the same nvm."""
    v = nk.Store().get("release")
    return v


print("record")
check("the record of the published parts is accepted", REC["noknok"] == "2.0.0" and len(REC["modules"]) == 7)
check("it is under 8 KB (%d bytes)" % len(RAW), len(RAW) < 8 * 1024)
check("it says that its signature was not checked (DEV-397)", REC["signed"] is False)


def refused(name, change, word):
    r = json.loads(RAW)
    r = change(r) or r
    try:
        nr.load(r if isinstance(r, bytes) else enc(r))
        check(name, False, "accepted")
    except nr.ReleaseError as e:
        check(name, word in str(e), str(e))


refused("over 8 KB", lambda r: b" " * 8193, "larger")
refused("cut off", lambda r: RAW[:-20], "JSON")
refused("a list", lambda r: [1], "format")
refused("a newer format", lambda r: r.update(format=2), "format")
refused("no release number", lambda r: r.pop("noknok") and None, "release number")
refused("release number 2.0", lambda r: r.update(noknok="2.0"), "release number")
refused("no CircuitPython", lambda r: r.update(circuitpython=None), "CircuitPython")
refused("no modules list", lambda r: r.update(modules=None), "modules")
for k, v in (("version", "new"), ("size", 0), ("size", True), ("sha256", "00"), ("sha256", "G" * 64),
             ("crc32", None), ("url", "http://x/y"), ("layout", None), ("layout", "2"), ("bus", "spi")):
    refused("knob with %s = %.12r" % (k, v), lambda r: r["modules"]["knob"].update({k: v}), "bad " + k)
refused("a brain image without sha256", lambda r: r["brain"]["pico2w"].pop("sha256") and None, "bad sha256")
real, seen = nr.check_signature, []
nr.check_signature = lambda d, s: seen.append((d, s)) or True
check("the signature hook gets the raw bytes and the signature",
      nr.load(RAW, b"sig")["signed"] is True and seen == [(RAW, b"sig")])


def deny(d, s):
    raise nr.ReleaseError("signature")


nr.check_signature = deny
refused("a hook that refuses stops the record before it is read", lambda r: b"not json", "signature")
nr.check_signature = real

# -- a Conductor without a bus (as in test_layout_gate.py) ---------------------------------
LISTS = {"buzzer": "buzzer", "knob": "knob", "led_button": "ledbutton", "display": "display",
         "usb_leds": "leds", "usb_leds_16x": "leds16"}


class Rig(nk.Conductor):
    def __init__(self, mods):
        """mods: {uid: (type, version, bootloader tuple or None = never read)}"""
        for g in self._FW_GROUPS + self._USB_FW_GROUPS:
            if g[0] != "_picohub_fw":           # a property, read from self.picohub
                setattr(self, g[0], [])
        self.picohub = None
        self._registry, self.flashed, self.asked = {}, [], []
        for uid, (t, v, bl) in mods.items():
            m = types.SimpleNamespace(_uid_hex=uid, address=0x10, firmware_version=v, protocol_version=1)
            if bl:
                m.bootloader = bl
            self._registry[uid] = m
            getattr(self, LISTS[t]).append(m)

    def bootloader_version(self, entry):
        self.asked.append(entry["uid"])
        self._registry[entry["uid"]].bootloader = L2
        return L2

    def update_module(self, entry, image, progress=None):
        self.flashed.append(entry["uid"])
        self._registry[entry["uid"]].firmware_version = REC["modules"][entry["type"]]["version"]
        return True

    def enumerate_all(self, *a, **k):
        return 0


ver = lambda t: REC["modules"][t]["version"]
L2, L2OLD, L1 = (1, 1, 2, 0, 2), (1, 1, 1, 9, 2), (1, 1, 1, 0, 1)
NOW = {"b1": ("buzzer", ver("buzzer"), L2), "k1": ("knob", ver("knob"), L2), "u1": ("usb_leds_16x", ver("usb_leds_16x"), None)}
BRAIN = {"platform": "pico2w", "version": "0.90", "circuitpython": "11.0.0"}


def diff(brain={}, **mods):
    c = Rig({**NOW, **mods})
    d = nr.differs(REC, nr.collect(c, REC), {**BRAIN, **brain})
    return [(r["part"], r["name"], r["uid"]) for r in d], d


print("differs")
check("nothing", diff()[0] == [], diff()[0])
names, d = diff(k1=("knob", "2.3.0", L2))
check("one module, with both versions", names == [("module", "knob", "k1")] and d[0]["installed"] == "2.3.0"
      and d[0]["release"] == ver("knob") and d[0]["blocked"] is None, d)
check("one of two of a type", diff(k2=("knob", "2.3.0", L2))[0] == [("module", "knob", "k2")])
check("a USB module", diff(u1=("usb_leds_16x", "2.2.1", None))[0] == [("module", "usb_leds_16x", "u1")])
check("brain image only", diff({"version": "0.89"})[0] == [("brain", "pico2w", None)])
check("brain image: CircuitPython too old", diff({"circuitpython": "10.3.1"})[0] == [("brain", "pico2w", None)])
names, d = diff({"version": "0.89"}, b1=("buzzer", "3.3.1", L2), k1=("knob", "2.3.0", L2), u1=("usb_leds_16x", "2.2.1", None))
check("all, brain image last", names == [("module", "buzzer", "b1"), ("module", "knob", "k1"),
                                         ("module", "usb_leds_16x", "u1"), ("brain", "pico2w", None)], names)
check("newer parts are left alone", diff({"version": "0.91"}, k1=("knob", "2.9.0", L2))[0] == [])
check("an old bootloader is its own part", diff(k1=("knob", ver("knob"), L2OLD))[0] == [("bootloader", "knob", "k1")])
check("no image for this board: blocked", diff({"platform": None})[1][0]["blocked"] is not None)
check("module major gap: listed, blocked", "major" in (diff(k1=("knob", "1.9.0", L2))[1][0]["blocked"] or ""))
check("module without a version: listed, blocked", bool(diff(k1=("knob", None, L2))[1][0]["blocked"]))
slim = copy.deepcopy(REC)
del slim["modules"]["knob"]
d = nr.differs(slim, nr.collect(Rig(NOW), slim), BRAIN)
check("a type the release does not know: listed, blocked", len(d) == 1 and "not in release" in d[0]["blocked"], d)
s1 = nr.stage1_specs(REC)
check("bootloaders by layout, with chip", s1[2]["chip"] == "CH32V003" and s1[4]["chip"] == "CH32V203", s1)

print("layout")
names, d = diff(k1=("knob", "2.3.0", L1))
check("another layout: blocked, says so", len(d) == 1 and "layout 1" in d[0]["blocked"], d)
codes = [diff(k1=("knob", v, bl))[1][0]["code"] for v, bl in (("2.3.0", L1), ("2.3.0", (0, 0, 0, 0, 0)), ("2.3.0", (1, 1, 1, 0, 0)),
                                                                ("2.3.0", None), ("2.3.0", L2), ("1.9.0", L2), (None, L2))]
check("why it differs, for the app (DEV-505)", codes == ["bootloader"] * 3 + ["failed"] * 2 + ["unknown"] * 2, codes)
names, d = diff(k1=("knob", "2.3.0", None))
check("layout never read: blocked, not guessed", d[0]["blocked"] == "flash layout not known yet", d)
c = Rig({"k1": ("knob", "2.3.0", None)})
d = nr.differs(REC, nr.collect(c, REC, read_layout=True), BRAIN)
check("  ...read_layout asks the module, then it is free", c.asked == ["k1"] and d[0]["blocked"] is None, d)
c = Rig({"k1": ("knob", "2.3.0", L1), "k2": ("knob", "2.3.0", L2)})
c.update_all(nr.module_specs(REC), lambda e: b"img", logfn=lambda *a: None)
check("update_all with the record flashes only the matching module", c.flashed == ["k2"], c.flashed)

print("finish")
old = "1.9.0"
nk.store().set("release", old)
c = Rig({"b1": ("buzzer", "3.3.1", L2), "k1": ("knob", "2.3.0", L2)})
brain, kept = dict(BRAIN, version="0.89"), []
kept.append(bool(nr.finish(REC, nr.collect(c, REC), brain)) and after_restart() == old)
for step in ("b1", "k1"):
    c.update_module([r for r in nr.collect(c, REC) if r["uid"] == step][0], b"img")
    kept.append(bool(nr.finish(REC, nr.collect(c, REC), brain)) and after_restart() == old)
check("refused after every step but the last, old number kept", kept == [True] * 3, kept)
brain["version"] = "0.90"
snap, cuts, n = bytes(mc.nvm), [], 0
while True:                               # cut the power at every single nvm write of finish()
    bytearray.__setitem__(mc.nvm, slice(None), snap)
    nk._store = None
    mc.nvm.cut = n
    try:
        nr.finish(REC, nr.collect(c, REC), brain)
        mc.nvm.cut = None
        break
    except PowerCut:
        mc.nvm.cut = None
        cuts.append(after_restart())
        n += 1
check("power cut inside the save (%d places): old number" % len(cuts), cuts and set(cuts) == {old}, cuts)
check("everything installed: the new number is stored", after_restart() == "2.0.0" == nr.installed())
nk.store().set("release", old)
flush = nk.Store._flush
nk.Store._flush = lambda self: (_ for _ in ()).throw(OSError(5))
try:
    nr.finish(REC, nr.collect(c, REC), brain)
    check("a save that fails raises", False)
except OSError:
    check("a save that fails raises, the old number stays", nr.installed() == old)
nk.Store._flush = flush
check("a factory reset keeps the number", "release" not in nk.Conductor._RESET_KEYS)

print("product")
P = nr.product_problem
for need, have, want in ((None, "unknown", None), ("2.0", "2.0.0", None), ("2.0", "2.3.1", None),
                         ("2.1", "2.0.0", "release_too_old"), ("2.0.1", "2.0.0", "release_too_old"),
                         ("1.7", "2.0.0", "release_major"), ("3.0", "2.0.0", "release_major"),
                         ("2.0", "unknown", "release_unknown"), ("two", "2.0.0", "release_bad"),
                         (2, "2.0.0", "release_bad"), ("2", "2.0.0", "release_bad")):
    got = P(need, have)
    check("needs %r, brain %s: %s" % (need, have, want or "runs"), (got and got[0]) == want, got)
MAN = {"id": "t", "noknok": "2.1", "files": [{"dest": "product.py", "url": ni.POC_MAIN + "p.py", "size": 1, "sha256": "0" * 64}]}
SRC = ni.POC_MAIN + "manifests/p.json"


def plan(m, src=SRC):
    try:
        return len(ni.plan_manifest(m, src))
    except ni.InstallError as e:
        return str(e)


nk.store().set("release", "2.0.0")
check("installer: needs 2.1 on 2.0.0, readable reason", "needs noknok 2.1" in str(plan(MAN)) and "2.0.0" in str(plan(MAN)), plan(MAN))
check("installer: another major, readable reason", "noknok 3.x" in str(plan(dict(MAN, noknok="3.0"))))
check("installer: a manifest without the field installs as before",
      plan({k: v for k, v in MAN.items() if k != "noknok"}) == 1)
check("installer: a maker's own source is not checked", plan(MAN, "https://maker.example/p.json") == 1)
nk.store().set("release", "2.1.0")
check("installer: needs 2.1 on 2.1.0 installs", plan(MAN) == 1)
nk.store().set("release", "2.0.0")
nm.pending.clear()
r = nm._do_provision("Home", "pw", ni.POC_MAIN + "p.py", None, "t", manifest_url=SRC, noknok="2.1")
check("provision: needs a newer release: accepted, the install brings it (DEV-396)", r.get("accepted") is True, r)
nm.pending.clear()
r = nm._do_provision("Home", "pw", ni.POC_MAIN + "p.py", None, "t", manifest_url=SRC, noknok="3.0")
check("provision: another major refused with code, need and release", r.get("accepted") is False and r["reason"] == "release_major"
      and (r["needs"], r["release"]) == ("3.0", "2.0.0"), r)
check("  ...nothing handed to the WiFi join", not nm.pending.get("ready"))
r = nm._do_provision("Home", "pw", ni.POC_MAIN + "p.py", None, "t", manifest_url=SRC, noknok="2.0")
check("provision: a product that fits is accepted", r.get("accepted") is True, r)
nm.pending.clear()
r = nm._do_provision("Home", "pw", ni.POC_MAIN + "p.py", None, "t", manifest_url=SRC)
check("provision: an app that does not send it, as before", r.get("accepted") is True, r)

print("hello")
check("the stored number", nm._h_hello({}, {})["release"] == "2.0.0")
nk.store().delete("release")
check("never brought to a release: unknown", nm._h_hello({}, {})["release"] == "unknown" == nr.installed())
check("noknok_main does not load noknok_release at the start", lazy)
check("platform: Pico 2 W", nr.platform() == "pico2w", nr.platform())
nk._board.summary = lambda: {"id": "whatever", "family": "esp32s3"}
check("platform: ESP32-S3", nr.platform() == "esp32s3")
nk._board.summary = lambda: {"id": "raspberry_pi_pico_w", "family": "rp2040"}
check("platform: another board has none", nr.platform() is None)

print("\n%s (%d failures)" % ("FAIL" if fails else "ALL PASS", fails))
sys.exit(1 if fails else 0)
