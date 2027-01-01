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
#   again    - DEV-458: a download that breaks off goes on in the same start, a refused file is not tried again
#   cuts     - power cut at every write and at every flash block, also during a repeated try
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
        self.open = False                   # ESP32-S3: esp_ota_begin() once per start

    def flash(self, block, offset=0):
        tick()
        assert not (offset == 0 and self.open), "a second start at byte 0: the ESP32-S3 adds it behind the first"
        assert offset % 4096 == 0, "the Pico wants whole blocks"
        self.open = True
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
        self.open = False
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
ENV["NOKNOK_ALLOW_UNSIGNED"] = 1          # DEV-59: the files of this test are not signed, like on a bench brain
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
# DEV-458, for the image only. "faults": what happens to its next downloads, one entry each:
#   ("silent",) no answer / ("break", n) / ("quiet", n) / ("end", n) = error, silence, clean end after n bytes /
#   ("http", code) / ("bytes", data) another file / None = good. The rest is good.
LINE = {"faults": [], "range": True, "length": True, "router": True, "joins": 0, "left": [], "pings": 0, "ranges": [], "open": False, "held": 0, "runs": 0}
IMAGE = "https://example.org/brain.bin"


class Part:
    """An answer of the server. Not read to its end and not really closed, it spoils the next request."""
    def __init__(self, data, code, headers, stop):
        self.data, self.status_code, self.headers, self.stop = data, code, headers, stop
        LINE["open"] = True

    def iter_content(self, chunk_size=1):
        kind, at = self.stop or (None, None)
        for i in range(0, len(self.data), 1460):                # pieces as they come from the network
            if kind and i + 1460 > at:
                CLK.t += 20 if kind == "quiet" else 0
                if kind == "end":
                    yield self.data[i:at]
                    return
                raise OSError(116 if kind == "quiet" else 104, "E")
            CLK.t += NET["drip"]
            yield self.data[i:i + 1460]
        LINE["open"] = False

    def close(self): pass                   # like the library: only marked as free


class Join:
    """What connect_wifi() says: good at the start, no `joins` times (15 s each) after the WiFi was left."""
    def __bool__(self):
        if LINE["left"] and LINE["joins"]:
            LINE["joins"] -= 1
            CLK.t += 15
            return False
        return True


def _hung_up(*a, **k):
    LINE["open"] = False


sys.modules["adafruit_connection_manager"].connection_manager_close_all = _hung_up


def _ping(ip, timeout=0.5):
    LINE["pings"] += 1
    CLK.t += 0 if LINE["router"] else timeout
    return 0.01 if LINE["router"] else None


sys.modules["wifi"].radio = types.SimpleNamespace(ping=_ping, ipv4_gateway="192.168.8.1", stop_station=lambda: LINE["left"].append(CLK.t))


def _web_get(self, url, timeout=30, headers=None):
    SEARCH["bad"] += SEARCH["now"]
    if url != IMAGE or NET["stall"]:
        return _get(self, url, timeout)
    ASKED.append(url)
    LINE["ranges"].append((headers or {}).get("Range"))
    LINE["held"] += TLS["held"]
    assert not LINE["open"], "the last connection was not closed: its rest is read as this answer"
    fault = LINE["faults"].pop(0) if LINE["faults"] else None
    data, code, head = WEB[url], 200, {}
    if fault and fault[0] == "silent":
        CLK.t += 2 * timeout
        raise OSError(12, "ENOMEM")
    if fault and fault[0] == "http":
        return Part(b"error", fault[1], {}, None)
    if fault and fault[0] == "bytes":
        data = fault[1]
    total = len(data)
    if headers and LINE["range"]:
        n = int(headers["Range"][6:-1])
        data, code = data[n:], 206
        head["content-range"] = "bytes %d-%d/%d" % (n, total - 1, total)
    if LINE["length"]:
        head["content-length"] = str(len(data))
    return Part(data, code, head, fault if fault and fault[0] in ("break", "quiet", "end") else None)


Conductor.__init__, Web.get = _searched, _web_get


def boot(net=True):                                                # noqa: F811
    im.VERSION = bank.slots[bank.run][0]
    trial = bank.slots[bank.run][1] == "pending"
    LINE["open"] = False
    LINE["runs"] += mc.nvm[25] != 0                                # a start that takes the block for HTTPS
    t, SEARCH["now"] = CLK.t, False
    if trial and MODE["crash"]:
        end = "cut"
    else:
        end = _boot(net=Join() if net and (MODE["wifi"] or not trial) else False)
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
    LINE.update(faults=[], range=True, length=True, router=True, joins=0, left=[], pings=0, ranges=[])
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
check("the block for HTTPS was held in this update and is free at the image download", LINE["runs"] and not LINE["held"], LINE)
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
check("file shorter than the record says: refused", bank.written is None and bank.next is None and told()["last"]["result"] == "refused", told())
start(size=20000)
run()
check("file longer than the record says: refused", bank.next is None and told()["last"]["result"] == "refused", told())
start()
del ENV["NOKNOK_ALLOW_UNSIGNED"]        # DEV-59: signatures are required without any setting
end, n = run()
check("no / bad signature: refused before any download", end == "product" and bank.written is None
      and not [u for u in ASKED if u.endswith(".bin")] and "sign" in now("orders")["last"][2], (now("orders"), ASKED))
ENV["NOKNOK_ALLOW_UNSIGNED"] = 1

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

print("again")
FULL = image(NEW)


def broken(*faults, **line):
    """An update whose image download meets `faults`. Returns (downloads, seconds of the longest start)."""
    start()
    LINE.update(line, faults=list(faults))
    end, _ = run()
    return end, ASKED.count(IMAGE), max(t for _, t, _ in TRACE)


def installed():
    return bank.info()[0][1:] == ("noknok-0.99", "confirmed") and now("release") == "2.1.0" and bank.slots[1][2] == FULL


for name, fault in (("no answer at all", ("silent",)), ("the line breaks", ("break", 30000)), ("nothing more comes", ("quiet", 30000)),
                    ("the server ends early", ("end", 30000)), ("  ...exactly between two blocks", ("end", 28672)),
                    ("breaks before the first block", ("break", 100)), ("HTTP 503", ("http", 503))):
    for mode, line in (("", {}), (", server without Range", {"range": False}), (", no length told", {"length": False})):
        end, asked, t = broken(fault, **line)
        check("%s%s: installed in the same start, 2 downloads" % (name, mode), end == "product" and installed() and asked == 2,
              (end, asked, bank.info(), now("img"), now("orders")))
        check("  ...the order used one attempt", not (now("orders") or {}).get("release") and not any("failed" in x or "attempt" in x for x in boot.events), boot.events)
end, asked, t = broken(("break", 30000))
check("the second try goes on where the first one stopped", LINE["ranges"] == [None, "bytes=28672-"], LINE["ranges"])
end, asked, t = broken(("break", 30000), ("quiet", 9000))
check("two faults: installed with the third try", installed() and asked == 3 and LINE["ranges"][2] == "bytes=36864-", (asked, LINE["ranges"]))
for name, faults, line, words in (
        ("three times no answer", [("silent",)] * 3, {}, "the server did not answer"),
        ("three times broken off", [("break", 9000)] * 3, {}, "the internet connection broke off"),
        ("three times HTTP 503", [("http", 503)] * 3, {}, "HTTP 503"),
        ("the router is gone", [("silent",)] * 3, {"router": False}, "the WiFi connection was lost")):
    end, asked, t = broken(*faults, **line)
    why = told()["last"]
    check("%s: over after 3 tries, old version runs" % name, end == "product" and asked == 3 and bank.run == 0 and bank.next is None, (end, asked))
    check("  ...the reason in words, complete, no ENOMEM", why["result"] == "failed" and words in why["why"] and "ENOMEM" not in why["why"]
          and why["why"].endswith("3 tries"), why)
    check("  ...inside the time limit", t < st.LIMIT + 30, t)
    print("     " + why["why"])
end, asked, t = broken(("silent",))
check("the router answers: the WiFi is left alone", LINE["left"] == [] and LINE["pings"] == 1, LINE)
end, asked, t = broken(("break", 30000), router=False)
check("it does not answer: joined again before the next try", len(LINE["left"]) == 1 and installed(), LINE["left"])

end, asked, t = broken(("break", 30000), router=False, joins=2)
check("a dropout of half a minute: joined at the third go, installed", installed() and asked == 2 and len(LINE["left"]) == 3, (asked, LINE["left"]))
end, asked, t = broken(*[("silent",)] * 3, router=False, joins=99)
check("WiFi stays away: ends inside the time limit, old version runs", end == "product" and bank.run == 0 and t < st.LIMIT + 30, (end, t))

for name, faults, k in (("wrong sha256", [], {"sha256": "0" * 64}), ("wrong size", [], {"size": 70000}), ("wrong version", [], {"ver": "0.97"}),
                        ("HTTP 404", [("http", 404)], {})):
    start(**k)
    LINE["faults"] = list(faults)
    run()
    check("%s: one download, not tried again" % name, ASKED.count(IMAGE) == 1 and bank.next is None and bank.run == 0, (ASKED.count(IMAGE), told()))
    print("     " + told()["last"]["why"])
other = bytearray(FULL)
other[-5000] ^= 1
end, asked, t = broken(("break", 30000), ("bytes", bytes(other)))
check("another file of the same size after the break: wrong sha256, refused", bank.next is None and told()["last"]["result"] == "refused", told())
end, asked, t = broken(("break", 30000), ("bytes", b"<html>please log in</html>"))
check("a login page after the break: not written, the next try installs", installed() and asked == 3, (asked, told()))
_flash = Bank.flash


def _bad_flash(self, block, offset=0):
    if offset == 8192:
        raise RuntimeError("Update failed")
    _flash(self, block, offset)


Bank.flash = _bad_flash
end, asked, t = broken()
check("the flash refuses a block: one download, the reason says writing", asked == 1 and told()["last"]["why"] == "writing: Update failed", (asked, told()))
Bank.flash = _flash
good_get, Web.get = Web.get, lambda self, url, timeout=30, headers=None: None if url == IMAGE else good_get(self, url, timeout)
end, asked, t = broken()
check("an error in our own program: not called a network problem, the old version runs", end == "product" and bank.run == 0
      and "server" not in told()["last"]["why"] and "attribute" in told()["last"]["why"], told())
Web.get = good_get

print("cuts")
for title, faults in (("", ()), (" with two broken tries before", (("break", 30000), ("quiet", 9000)))):
    start()
    LINE["faults"] = list(faults)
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
        LINE["faults"] = list(faults)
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
        if e != "product" or not installed():
            bad.append((at, e, now("orders"), bank.info()))
    check("one power cut at each of %d writes%s: always ends on the new release" % (total, title), not bad and cuts == total, (cuts, bad[:2]))
print("RESULT", "FAIL %d" % fails if fails else "PASS")
sys.exit(1 if fails else 0)
