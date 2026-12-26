# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev226_image_step.py - DEV-226, tier S (host Python): new brain software as the last part of a
# release. Whole starts of the real noknok_main._main() (harness of test_dev396_update.py) with a made-up
# two-slot flash that behaves like the ESP-IDF bootloader: not confirmed = the old slot at the next reset.
#   ok       - modules first, then the image, self-test, confirm, release number last
#   refused  - bad signature, wrong sha256, wrong size, wrong version: no switch
#   back     - crash, module missing, no WiFi, Store broken: old version, reason in hello.image, 3 attempts
#   setup    - DEV-436: the WiFi data cannot be read = old version; never set up or reset = confirmed as usual
#   net      - stalled / dripping / offline: ends in time, nothing left busy
#   cuts     - power cut at every write and at every flash block
# Run from the repo root:   python -I tools/test_dev226_image_step.py
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "test_dev396_update.py"), encoding="utf-8").read()
head = src.split("\nprint(\"first install\")", 1)[0]
assert head != src, "harness marker moved"
exec(compile(head, os.path.join(HERE, "test_dev396_update.py"), "exec"))
import noknok_image_step as st        # noqa: E402
import noknok_signed as ns            # noqa: E402

os.rename = os.replace                # CircuitPython replaces an existing file, Windows refuses
OLD, NEW = "0.98", "0.99"


class Bank:
    """The two slots and the bootloader."""
    def __init__(self):
        self.slots = [[OLD, "confirmed", b""], [None, "unknown", b""]]
        self.run, self.next, self.written = 0, None, None

    def flash(self, block, offset=0):
        tick()
        if self.slots[self.run][1] == "pending":
            raise RuntimeError("Firmware is not confirmed")
        if offset == 0:
            assert len(block) > 288
            if st._text(block[48:80]) == "noknok-" + self.slots[self.run][0]:
                raise RuntimeError("Firmware is duplicate")
            self.written = bytearray()
        assert offset == len(self.written)
        self.written += block

    def switch(self):
        tick()
        spare = 1 - self.run
        self.slots[spare] = [st._text(self.written[48:80])[7:], "new", bytes(self.written)]
        self.next = spare

    def confirm(self):
        tick()
        self.slots[self.run][1] = "confirmed"

    def info(self):
        def one(i):
            v = self.slots[i][0]
            return ("ota_%d" % i, v and "noknok-" + v, self.slots[i][1])
        return one(self.run), one(1 - self.run)

    def reset(self):
        """What the bootloader does at a hard reset or after a power cut."""
        if self.slots[self.run][1] == "pending":
            self.slots[self.run][1] = "aborted"
            self.run = 1 - self.run
        elif self.next is not None:
            self.run, self.next = self.next, None
            self.slots[self.run][1] = "pending"


bank = None
MODE = {"crash": False, "wifi": True, "gone": None, "blind": False}
im = types.ModuleType("noknok_image")
im.FROZEN, im.MODULES, im.SETTINGS = True, (), ""
import noknok_install              # noqa: E402
noknok_install.drive_damaged = lambda: None     # DEV-443: not the drive of this computer
sys.modules["noknok_image"] = im
db = types.ModuleType("dualbank")
for f in ("flash", "switch", "confirm", "info"):
    setattr(db, f, (lambda f: lambda *a, **k: getattr(bank, f)(*a, **k))(f))
sys.modules["dualbank"] = db
nr.platform = lambda: "esp32s3"
_by_uid, _boot = Conductor.by_uid, boot
Conductor.by_uid = lambda self, uid: None if uid == MODE["gone"] and bank.slots[bank.run][1] == "pending" else _by_uid(self, uid)
Conductor.enumerate_all = lambda self: len(MODS)
nk._board = types.SimpleNamespace(profile=lambda: {"family": "esp32s3", "board": "x"}, summary=lambda: {"family": "esp32s3"})
_store_get = nk.Store.get


def _get_seen(self, key, *a):              # "blind": only the new version cannot read the WiFi data
    if key == "wifi" and MODE["blind"] and im.VERSION == NEW:
        return None
    return _store_get(self, key, *a)


nk.Store.get = _get_seen
TRACE = []
SEARCH = {"now": False, "bad": 0}


def _searched(self):
    SEARCH["now"] = True


_get = Web.get


def _web_get(self, url, timeout=30):
    SEARCH["bad"] += SEARCH["now"]
    return _get(self, url, timeout)


Conductor.__init__, Web.get = _searched, _web_get


def boot(net=True):                                                # noqa: F811
    im.VERSION = bank.slots[bank.run][0]
    trial = bank.slots[bank.run][1] == "pending"
    t, SEARCH["now"] = CLK.t, False
    if trial and MODE["crash"]:
        end = "cut"
    else:
        end = _boot(net=net and (MODE["wifi"] or not trial))
    TRACE.append((end, CLK.t - t, trial))
    if end in ("restart", "cut"):
        bank.reset()
        nk._store = None                                           # RAM is gone
    return end



def image(ver, size=60000):
    return b"\xe9" + bytes(47) + ("noknok-" + ver).encode().ljust(32, b"\0") + bytes(range(256)) * (size // 256)


def publish(ver=NEW, data=None, **change):
    release("2.1.0", {"knob": "2.5.0", "buzzer": "3.7.0", "usb_leds_16x": "2.4.0"}, brain=NEW)
    url = nr.RECORD_URL % "2.1.0"
    rec = json.loads(WEB[url])
    data = data or image(ver)
    e = {"version": NEW, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "url": "https://example.org/brain.bin"}
    e.update(change)
    rec["brain"] = {"esp32s3": e}
    WEB[url], WEB[e["url"]] = json.dumps(rec).encode(), data


def start(**k):
    """A brain with a product on release 2.0.0, ordered: 2.1.0 with brain software 0.99."""
    global bank
    bank = Bank()
    MODE.update(crash=False, wifi=True, gone=None, blind=False)
    cold()
    publish(**k)
    order()
    TRACE.clear()


def told():
    boot.ns["_image_told"] = None
    return boot.ns["_image_info"]()


def order():
    no.save({"release": {"to": "2.1.0", "at": 0, "due": 1}})


def later_again():
    """An hour later: the running product marks the order due again."""
    rec = no.load()
    if "release" in rec:
        rec["release"]["due"] = 1
        rec["release"].pop("at", None)
        rec["release"]["at"] = 0
        no.save(rec)
    return "release" in rec


KEEP = ("wifi", "roles", "settings", "pslot", "state")


def kept():
    return json.dumps([nk.store().get(k) for k in KEEP], sort_keys=True)


print("ok")
start()
was = kept()
end, n = run()
i = told()
check("the product runs on the new software, confirmed", end == "product" and bank.info()[0] == ("ota_1", "noknok-0.99", "confirmed"), (end, n, bank.info(), boot.events))
check("modules came first, release number last", len(FLASH) == 2, FLASH)
check("release 2.1.0 stored, order gone", now("release") == "2.1.0" and "release" not in now("orders"), now("orders"))
check("hello.image says updated", i and i["last"] == {"result": "updated", "to": NEW, "why": None} and i["confirmed"], i)
check("WiFi, settings, roles unchanged", kept() == was)
check("the new image was downloaded once", ASKED.count("https://example.org/brain.bin") == 1, ASKED)
check("the image never went onto the drive", not any(f.endswith("brain.bin") for _, _, fs in os.walk(root) for f in fs))
check("no download after a module search in the same start", SEARCH["bad"] == 0, SEARCH)

print("refused")
start(sha256="0" * 64)
end, n = run()
check("wrong sha256: no switch, old version, product runs", end == "product" and bank.run == 0 and bank.next is None and now("release") == "2.0.0", bank.info())
check("  ...hello.image says refused", told()["last"]["result"] == "refused" and "sha256" in told()["last"]["why"], told())
start(ver="0.97")
run()
check("another version in the file: refused at the first block", bank.written is None and "0.97" in told()["last"]["why"], told())
start(size=70000)
run()
check("file shorter than the record says: no switch", bank.run == 0 and bank.next is None and told()["last"]["result"] == "failed", told())
start(size=20000)
run()
check("file longer than the record says: refused", bank.next is None and told()["last"]["result"] == "refused", told())
start()
ENV["NOKNOK_REQUIRE_SIGNED"] = "1"
end, n = run()
check("no / bad signature: refused before any download", end == "product" and bank.written is None
      and not [u for u in ASKED if u.endswith(".bin")] and "sign" in now("orders")["last"][2], (now("orders"), ASKED))
del ENV["NOKNOK_REQUIRE_SIGNED"]

print("back")
for name, set_, want in (("crash or hang at the start", {"crash": True}, "did not finish"), ("a module is missing", {"gone": "k1"}, "not found"),
                         ("WiFi does not join", {"wifi": False}, "WiFi does not join"),
                         ("the saved WiFi data cannot be read (DEV-436)", {"blind": True}, "WiFi data")):
    start()
    was = kept()
    MODE.update(set_)
    end, n = run()
    i = told()
    check("%s: the old version runs the product" % name, end == "product" and bank.run == 0 and bank.slots[1][1] == "aborted", (end, bank.info()))
    check("  ...hello.image says fell back and why", i["last"]["result"] == "fell back" and want in i["last"]["why"], i)
    check("  ...settings unchanged, no strikes, release still 2.0.0", kept() == was and boot.ns["_crash_count"]() == 0 and now("release") == "2.0.0")
    check("  ...the order is kept for the next attempt", "release" in now("orders"), now("orders"))
    check("  ...trial shorter than 45 s", all(t < 45 for _, t, trial in TRACE if trial), TRACE)
    MODE.update(crash=False, wifi=True, gone=None, blind=False)
    later_again()
    end, n = run()
    check("  ...an hour later the same image installs", end == "product" and bank.info()[0][1:] == ("noknok-0.99", "confirmed") and now("release") == "2.1.0", bank.info())
start()
MODE["crash"] = True
tries = 0
while later_again() and tries < 9:
    run()
    tries += 1
check("always bad: dropped after 3 attempts", tries == 3 and now("orders")["last"][1] == "dropped", (tries, now("orders")))

print("setup")


def by_hand():
    """The new image sits in the other slot without an order (flashed at the bench or in the factory)."""
    bank.slots[1] = [NEW, "new", image(NEW)]
    bank.next = 1
    bank.reset()


def wiped():
    """What a factory reset deletes from the Store."""
    for k in nk.Conductor._RESET_KEYS:
        nk.store().delete(k)


start()
wiped()
by_hand()
end, n = run()
check("never set up: the new software is confirmed, setup mode", end == "setup" and bank.info()[0][1:] == ("noknok-0.99", "confirmed"), (end, bank.info()))
end, n = run()
check("  ...and stays", end == "setup" and bank.run == 1, (end, bank.info()))
for when in ("before the download", "between switch and first start", "during the first start", "after the confirm"):
    start()
    wifi = now("wifi")
    while True:
        img = (now("img") or {}).get("st")
        if (when == "before the download" and img == "get") or (when != "before the download" and bank.slots[bank.run][1] == "pending"):
            break
        boot()
    if when == "after the confirm":
        run()
    wiped()
    if when == "during the first start":
        bank.reset()                             # the reset ends in a restart, nothing was confirmed
    end, n = run()
    ok = end == "setup" and bank.slots[bank.run][1] == "confirmed" and not (now("orders") or {}).get("release")
    check("customer resets %s: setup mode on software that stays" % when, ok, (end, n, bank.info(), now("orders")))
    check("  ...and the next start is the same", run() == ("setup", 1) and bank.slots[bank.run][1] == "confirmed", bank.info())
    if bank.run == 0:
        nk.store().set("wifi", wifi)
        end, n = run()
        nk.store().set("release", "2.0.0")
        publish()
        order()
        end, n = run()
        check("  ...set up again, the update installs", end == "product" and bank.info()[0][1:] == ("noknok-0.99", "confirmed"), (end, bank.info(), now("orders")))
print("net")
for name, change in (("the server stalls", {"stall": "brain.bin"}), ("drips", {"drip": 60})):
    start()
    if "drip" in change:
        while not (now("img") or {}).get("st") == "get":
            boot()
    NET.update(change)
    end, n = run()
    check("%s: ends within 8 minutes, old version, product runs" % name, end == "product" and bank.run == 0 and bank.next is None
          and max(t for _, t, _ in TRACE) < 490, (end, TRACE))
start()
while (now("img") or {}).get("st") != "get":
    boot()
end, n = run(net=False)
check("offline before the download: product runs, order waits", end == "product" and now("orders")["release"].get("wait") and now("img")["st"] == "get", now("orders"))
rec = no.load()
rec["release"].pop("wait")
rec["release"]["due"] = 1
no.save(rec)
end, n = run()
check("  ...online again: installed", now("release") == "2.1.0" and bank.info()[0][1] == "noknok-0.99", (end, now("orders")))

print("cuts")
start()
total = 0
while True:
    CUT["at"] = None
    CUT["n"] = 0
    e = boot()
    total += CUT["n"]
    if e == "product":
        break
bad, cuts = [], 0
for at in range(1, total + 1):
    start()
    CUT["at"], CUT["left"] = None, at
    for _ in range(40):                          # one cut, at write number `at` counted over all starts
        CUT["at"] = CUT["left"] if CUT["left"] and CUT["left"] > 0 else None
        e = boot()
        if CUT["at"] is not None:
            CUT["left"] = None if e == "cut" else CUT["left"] - CUT["n"]
            cuts += e == "cut"
        if e == "product" and not later_again():
            break
    CUT["at"] = None
    if e != "product" or now("release") != "2.1.0" or bank.info()[0][1:] != ("noknok-0.99", "confirmed"):
        bad.append((at, e, now("orders"), bank.info()))
check("one power cut at each of %d writes: always ends on the new release" % total, not bad and cuts == total, (cuts, bad[:2]))
print("RESULT", "FAIL %d" % fails if fails else "PASS")
sys.exit(1 if fails else 0)
