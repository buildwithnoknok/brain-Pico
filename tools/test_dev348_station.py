# SPDX-FileCopyrightText: 2027 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev348_station.py - DEV-348, tier S (host Python, no hardware, no network).
#
# The station that gives a brain its setup code and label (tools/setup_label). The on-brain programs
# really run here, against a fake brain with a Store and a settings.toml. Proves:
#   - a -wipe image is refused by its content, under any name, and never reaches a board
#   - a labelled brain keeps its code through the station, whatever way it was plugged in
#   - a code is replaced only after "no" AND the brain's own name
#   - no label without the brain's yes and a protected hotspot; a stop in between leaves no label
#   - no code on the screen, in the log or in an error text; no start in an agent's session
#   - the QR code reads back (own reader, written from the standard), the printer data is complete
#
#   python tools/test_dev348_station.py [folder with real .uf2 images]     (needs Pillow; -I would hide a user install)

import contextlib
import glob
import io
import os
import struct
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "setup_label"))
sys.dont_write_bytecode = True
import label                                        # noqa: E402
import station as S                                 # noqa: E402

S.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=S.time.monotonic, strftime=S.time.strftime)
bad = []


def check(what, ok, note=""):
    print("%s  %s  %s" % ("PASS" if ok else "FAIL", what, note))
    if not ok:
        bad.append(what)


def uf2(addresses, family=S.RP2350):
    return b"".join(struct.pack("<8I", 0x0A324655, 0x9E5D5157, 0x2000, a, 256, i, len(addresses), family)
                    + bytes(476) + struct.pack("<I", 0x0AB16F30) for i, a in enumerate(addresses))


GOOD = uf2([0x10000000, 0x10002000, 0x101D2000, 0x103A3000])
WIPES = {"two-slot": uf2([0x10000000, 0x103A2000, 0x103A3000]), "old layout": uf2([0x10000000, 0x10180F00]),
         "last bytes": uf2([0x103A1F80]),
         "the code's own sector": uf2([0x10000000, 0x103A1000])}


class Brain:
    """A fake Pico 2 W + the computer's USB side."""
    spot = None                     # a fixed answer for the hotspot, None = the real state

    def __init__(self, code=None, blank=False, button=False, wifi=False, uid="a324"):
        self.store = {} if code is None else {"setup_code": code}
        if wifi:
            self.store["wifi"] = {"ssid": "x"}
        self.files = {"/data/wifi.json": {"ssid": "x"}, "/data/product.py": "x"} if wifi else {}
        self.stuck = False              # True = the drive refuses to delete
        self.toml = "NOKNOK_USB_DRIVE = 0\n" + ('NOKNOK_SETUP_CODE = "%s"\n' % code if code else "")
        self.mode = "drive" if blank or button else "console"
        self.uid, self.image, self.state = uid, None if blank else "0.1", "confirmed"
        self.serial, self.flashed, self.ran, self.extra = None, [], [], 0
        self.break_write = self.break_match = False
        self.sector = ...               # DEV-507: what the own sector holds; ... = software without one

    def consoles(self):
        return [("COM%d" % n, "SN%d" % n) for n in range(int(self.mode == "console") + self.extra)]

    def drives(self):
        return ["E:"] if self.mode == "drive" else []

    def copy(self, drive, data):
        self.flashed.append(data)
        for at in range(0, len(data), 512):         # what the flash would do
            if 0x103A1000 <= struct.unpack_from("<I", data, at + 12)[0] < 0x103A3000:
                self.store = {}
        self.toml, self.image, self.mode = "NOKNOK_USB_DRIVE = 0\n", "9.9", "console"

    def gone(self, limit=10):
        return True

    def hotspot(self, limit):
        if self.files.get("/data/wifi.json"):       # it joins its WiFi and opens no hotspot
            return None
        return self.spot or ("noknok-setup-" + self.uid, bool(self.store.get("setup_code")))

    def run(self, program, answer=True):
        self.ran.append(program)
        if "RunMode.UF2" in program:
            self.mode = "drive"
            return {}
        if program == S.RESTART:
            return {}
        brain = self

        class Nvm:
            def __setitem__(self, k, v):
                brain.store = {}

        class Store:
            get = staticmethod(lambda k: brain.store.get(k))

            @staticmethod
            def set(k, v):
                if not brain.break_write:
                    brain.store[k] = v

        def env(key):
            for ln in brain.toml.split("\n"):
                if ln.startswith(key):
                    return ln.split('"')[1]

        def write_atomic(path, text):
            brain.toml = text

        def remove(*paths):
            for f in paths if not brain.stuck else ():
                brain.files.pop(f, None)
        reset = types.SimpleNamespace(_RESET_FILES=("/data/wifi.json", "/data/product.py", "wifi.json"))
        mods = {"microcontroller": types.SimpleNamespace(nvm=Nvm()),
                "dualbank": types.SimpleNamespace(info=lambda: (("slot_b", "v", brain.state),)),
                "noknok": types.SimpleNamespace(store=Store, env=env, write_atomic=write_atomic, _store=None,
                                                read_json=lambda f: brain.files.get(f), remove=remove, Conductor=reset),
                "noknok_secret": types.SimpleNamespace(CODE_KEY="setup_code"),
                "noknok_rpc": types.SimpleNamespace(device_name=lambda: "noknok-" + brain.uid),
                "noknok_image": types.SimpleNamespace(VERSION=brain.image)}
        if self.sector is not ...:
            sec = mods["noknok_secret"]
            sec.kept_code = lambda: brain.sector
            sec.keep_code = lambda c: brain.break_write or setattr(brain, "sector", c)
            mods["noknok_keep"] = types.SimpleNamespace()
        out = io.StringIO()
        was = {k: sys.modules.get(k) for k in mods}
        sys.modules.update(mods)
        try:
            with contextlib.redirect_stdout(out):
                exec(program, {"open": lambda p: io.StringIO(brain.toml), "__name__": "x"})
        finally:
            for k, v in was.items():
                sys.modules.pop(k) if v is None else sys.modules.update({k: v})
        got = dict(x[1:].split(" ", 1) for x in out.getvalue().split("\n") if x.startswith("@"))
        if self.break_match and "match" in got:
            got["match"] = "0"
        return got


def go(brain, answers, image=GOOD, test=False, skip=False, copies="2", printed=None):
    """(result or Stop text, labels, everything the operator saw)."""
    labels, seen, answers = [], [], list(answers)

    def ask(q):
        seen.append(q)
        if "How many labels" in q:
            return copies
        a = answers.pop(0)
        if a is KeyboardInterrupt:
            raise a
        return a
    st = S.Station(brain, image, "9.9", lambda n, c, k: (labels.append((n, c)), printed is not None and printed.append(k)),
                   None, test, ask, seen.append, skip, copies is not None)
    try:
        r = st.board()
    except S.Stop as e:
        r = "STOP " + st.hide(e)
    except KeyboardInterrupt:
        r = "STOP ctrl-c"
    return r, labels, "\n".join(map(str, seen)) + str(r)


# ---- 1. images ----
def refused(data):
    try:
        S.check_image(data)
        return ""
    except S.Stop as e:
        return str(e)


check("a normal image is accepted", refused(GOOD) == "")
for n, d in WIPES.items():
    check("wipe image refused: %s" % n, "REFUSED" in refused(d))
check("other files refused", all(refused(x) for x in (b"", b"x" * 512, GOOD[:-1], uf2([0x10000000], 0xE48BFF59))))
with tempfile.TemporaryDirectory() as d:
    for test in (False, True):
        p = os.path.join(d, "noknok-brain-recovery.uf2")
        with open(p, "wb") as f:
            f.write(WIPES["two-slot"])
        try:
            S.get_image(p, test, d)
            why = ""
        except S.Stop as e:
            why = str(e)
        check("a wipe image with the normal name is refused (test=%s)" % test, "REFUSED" in why)
    with open(p, "wb") as f:
        f.write(GOOD)
    try:
        S.get_image(p, False, d)
        why = ""
    except S.Stop as e:
        why = str(e)
    check("an unreleased image is refused", "checksum" in why)
e = S.published()
check("the repo's list names the normal image only", S.NORMAL in e["files"] and not any("wipe" in f for f in e["files"]))
for f in sorted(glob.glob(os.path.join(sys.argv[1], "**", "*.uf2"), recursive=True)) if len(sys.argv) > 1 else ():
    with open(f, "rb") as h:
        check("real image %s" % os.path.basename(f), bool(refused(h.read())) == ("wipe" in f))

# ---- 2. a labelled brain ----
OWN = "ABCDE23456"
for how in ({}, {"button": True}, {"wifi": True}):
    b = Brain(OWN, **how)
    r, labels, seen = go(b, ["yes"])
    check("labelled brain keeps its code %s" % how, r == ("noknok-setup-a324", "kept") and not labels
          and b.store["setup_code"] == OWN and '"%s"' % OWN in b.toml and b.flashed == [GOOD] and OWN not in seen)
for image in WIPES.values():
    b = Brain(OWN, button=True)
    r, labels, seen = go(b, ["yes"], image)
    check("a wipe image never reaches the board", "REFUSED" in r and not b.flashed and b.store["setup_code"] == OWN)
for answers in (["no", ""], ["no", "y"], ["no", "yes"], ["no", "b123"]):
    b = Brain(OWN)
    r, labels, seen = go(b, answers)
    check("no new code without the name %s" % answers, r.startswith("STOP") and b.store["setup_code"] == OWN and not labels)
b = Brain(OWN, wifi=True)
r, labels, seen = go(b, ["what", "no", "A324", "yes"])
check("new code after no + name", r == ("noknok-setup-a324", "new label") and labels[0][1] == b.store["setup_code"] != OWN
      and "wifi" not in b.store and not b.files and OWN not in b.toml)
b = Brain(wifi=True)
r, labels, seen = go(b, ["a324", "yes"])
check("a used brain: WiFi, phones and product are gone in both places", labels and "wifi" not in b.store and not b.files)
b = Brain(wifi=True)
b.store = {}
r, labels, seen = go(b, [""])
check("used, but only the file says so: asks for the name", r.startswith("STOP Stopped") and b.files and not labels)
b = Brain(OWN, wifi=True)
b.stuck = True
try:
    r, labels, seen = go(b, ["no", "a324"])
except OSError:                                     # the real run() turns it into a Stop
    r = "STOP"
check("files not deleted: the old code stays, no label", r.startswith("STOP") and b.store["setup_code"] == OWN)
b = Brain(OWN)
b.copy = lambda drive, data: (Brain.copy(b, drive, data), b.store.clear())
r, labels, seen = go(b, [])
check("a code lost on the way is reported, no silent new one", "no longer valid" in r and not labels)

# ---- 3. new brains ----
codes = set()
for how in ({"blank": True}, {}, {"button": True}):
    b = Brain(**how)
    r, labels, seen = go(b, ["print", "yes"])
    c = b.store.get("setup_code", "")
    codes.add(c)
    check("new brain %s" % how, r == ("noknok-setup-a324", "new label") and labels == [("noknok-setup-a324", c)] * 2
          and len(c) == 10 and set(c) <= set(S.ALPHABET) and 'NOKNOK_SETUP_CODE = "%s"' % c in b.toml
          and "NOKNOK_USB_DRIVE = 0" in b.toml and c not in seen)
check("every brain gets another code", len(codes) == 3)
for code, answers in ((None, ["yes"]), (OWN, ["yes"]), (OWN, ["no", "a324", "yes"])):       # DEV-507
    b = Brain(code)
    b.sector = code and "OLDER23456"
    r, labels, seen = go(b, answers)
    check("own sector: follows the code %s" % answers, r[1] in ("kept", "new label") and b.sector == b.store["setup_code"]
          and (b.sector == OWN) == (r[1] == "kept"))
b = Brain()
b.sector = None
keep_bad = Brain.run
b.run = lambda p, answer=True: (keep_bad(b, p, answer), setattr(b, "sector", None))[0]       # the sector does not hold it
r, labels, seen = go(b, [])
check("own sector empty after the write: no label", "does not use the new code" in r and not labels)
b = Brain(wifi=True)
r, labels, seen = go(b, [""])
check("a used brain without a code: only after its name", r.startswith("STOP") and "wifi" in b.store and not labels)
b = Brain(S.TEST_CODE)
r, labels, seen = go(b, ["yes"])
check("the public test code never counts as a label", labels and b.store["setup_code"] != S.TEST_CODE)
b = Brain()
r, labels, seen = go(b, ["yes"], test=True)
check("--test uses only the public code", labels == [("noknok-setup-a324", S.TEST_CODE)])

for copies, want in (("1", [1, 1]), ("2", [2, 2]), (None, [1, 1])):    # None = --picture, no question
    printed = []
    r, labels, seen = go(Brain(), ["print", "yes"], copies=copies, printed=printed)
    check("labels asked for: %s" % copies, printed == want and ("How many" in str(seen)) == (copies is not None))

# ---- 4. things that go wrong: no label ----
for what, change in (("Store write lost", {"break_write": True}), ("brain says no", {"break_match": True}),
                     ("hotspot open", {"spot": ("noknok-setup-a324", False)}),
                     ("hotspot of another brain", {"spot": ("noknok-setup-b123", True)})):
    b = Brain()
    b.__dict__.update(change)
    r, labels, seen = go(b, ["yes"])
    check("no label: %s" % what, r.startswith("STOP") and not labels)
b = Brain()
b.extra = 1
r, labels, seen = go(b, [])
check("two Picos: nothing written", "More than one" in r and not b.flashed and not b.ran)
b = Brain()
b.state = "pending"
r, labels, seen = go(b, [])
check("software still on trial: nothing written", r.startswith("STOP") and "setup_code" not in b.store)
b = Brain()
r, labels, seen = go(b, ["no"])
check("a label that does not work: destroy, start again", "Destroy" in r)
b = Brain()
go(b, [KeyboardInterrupt])
first = b.store["setup_code"]
r, labels, seen = go(b, ["no", "a324", "yes"])
check("stopped before the check: next run makes a new code", labels and b.store["setup_code"] not in (first, None))

# ---- 5. secrecy ----
st = S.Station(None, None, None, None, None)
st._code = OWN
check("an error text with the code is masked", OWN not in st.hide("bad %s" % OWN))
with tempfile.TemporaryDirectory() as d:
    S.write_log(d, "noknok-setup-a324", "9.9", "new label")
    with open(os.path.join(d, "log.csv")) as f:
        check("log: date, name, version, result", f.read().split("\n")[1].split(",")[1:] == ["noknok-setup-a324", "9.9", "new label"])

    def start(args, env):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = S.main(args, env, d)
        return rc, out.getvalue()
    for env in ({"CLAUDECODE": "1"}, {"CLAUDE_CODE_SESSION_ID": "x"}):
        rc, out = start(["--picture", d], env)
        check("no real codes in an agent's session", rc == 1 and "person" in out)
    check("a Claude setting saved in Windows is not an agent's session",
          not S.in_agent_session({"CLAUDE_CODE_GIT_BASH_PATH": "x", "PATH": "x"})
          and S.in_agent_session({"CLAUDE_CODE_GIT_BASH_PATH": "x", "CLAUDE_CODE_ENTRYPOINT": "x"}))
    rc, out = start(["--skip-flash", "--picture", d], {})
    check("--skip-flash only with --test", rc == 1 and "--test" in out)
    rc, out = start(["--sample", "--picture", d], {"CLAUDECODE": "1"})
    check("--sample makes a TEST picture", rc == 0 and os.path.exists(os.path.join(d, "noknok-setup-test.png")))


# ---- 6. QR code, read back from the picture ----
def read_qr(m):
    n = len(m)
    places = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    second = [(n - 1, 8), (n - 2, 8), (n - 3, 8), (n - 4, 8), (n - 5, 8), (n - 6, 8), (n - 7, 8)] + [(8, n - 8 + i) for i in range(8)]
    a, b = (int("".join(str(m[r][c]) for r, c in p), 2) for p in (places, second))
    assert a == b and a in {0b101010000010010, 0b101000100100101, 0b101111001111100, 0b101101101001011, 0b100010111111001,
                            0b100000011001110, 0b100111110010111, 0b100101010100000}        # level M, table of the standard
    mask = (a ^ 0b101010000010010) >> 10 & 7
    assert m[n - 8][8] == 1

    def fixed(r, c):
        return (r < 9 and c < 9) or (r < 9 and c >= n - 8) or (r >= n - 8 and c < 9) or r == 6 or c == 6 \
            or (abs(r - 26) < 3 and abs(c - 26) < 3)
    rule = ["(r+c)%2", "r%2", "c%3", "(r+c)%3", "(r//2+c//3)%2", "(r*c)%2+(r*c)%3", "((r*c)%2+(r*c)%3)%2", "((r+c)%2+(r*c)%3)%2"][mask]
    bits, up = "", True
    for right in [x for x in range(n - 1, 6, -2)] + [5, 3, 1]:
        for i in range(n):
            r = n - 1 - i if up else i
            for c in (right, right - 1):
                if not fixed(r, c):
                    bits += str(m[r][c] ^ (eval(rule, {"r": r, "c": c}) == 0))
        up = not up
    cw = [int(bits[i:i + 8], 2) for i in range(0, 800, 8)]
    data = cw[0:64:2] + cw[1:64:2]

    def mul(x, y):
        p = 0
        while y:
            p ^= x if y & 1 else 0
            x = x << 1 ^ (0x11D if x & 0x80 else 0)
            y >>= 1
        return p
    for k in (0, 1):                                    # every syndrome must be 0
        block, x = cw[k:64:2] + cw[64 + k::2], 1
        for _ in range(18):
            s = 0
            for v in block:
                s = mul(s, x) ^ v
            assert s == 0
            x = mul(x, 2)
    s = "".join(format(x, "08b") for x in data)
    assert s[:4] == "0100"
    size = int(s[4:12], 2)
    return bytes(int(s[12 + 8 * i:20 + 8 * i], 2) for i in range(size)).decode()


from PIL import Image, ImageDraw                    # noqa: E402
tmp = tempfile.mkdtemp()
logo = os.path.join(tmp, "logo.png")                # a made-up one: the real logo is in no public repo
pic = Image.new("RGBA", (450, 150), (0, 0, 0, 0))
ImageDraw.Draw(pic).ellipse((22, 30, 427, 120), fill=(139, 0, 243, 255))
pic.save(logo)
ok = 0
for i in range(40):
    code = "".join(S.secrets.choice(S.ALPHABET) for _ in range(10))
    im = label.draw("noknok-setup-%04x" % (i * 1637), code, logo=logo if i % 2 else None)
    px, top = im.load(), (label.H - label.N * label.QR_DOT) // 2
    m = [[int(not px[24 + c * label.QR_DOT + 3, top + r * label.QR_DOT + 3]) for c in range(33)] for r in range(33)]
    ok += read_qr(m) == "WIFI:T:WPA;S:noknok-setup-%04x;P:%s;;" % (i * 1637, code)
check("QR codes read back from the label picture", ok == 40, "%d of 40" % ok)
from PIL import ImageDraw                            # noqa: E402
drawn, real = [], ImageDraw.ImageDraw.text
ImageDraw.ImageDraw.text = lambda self, xy, text, **k: (drawn.append(text), real(self, xy, text, **k))
label.draw("noknok-setup-a324", "ABCDEFGHJK")
ImageDraw.ImageDraw.text = real
check("the code is printed in one piece", "ABCDEFGHJK" in drawn, str(drawn))
check("text stays on the label", all(im.getpixel((x, y)) for y in range(label.H) for x in range(692, label.W)))

plain, black = (label.draw("noknok-setup-a324", "ABCDEFGHJK", logo=x) for x in (None, logo))
under = (0, label.LOGO_TOP + label.LOGO_H + 2, label.W, label.H)
check("the logo changes nothing but its own line", plain.crop(under).tobytes() == black.crop(under).tobytes()
      and plain.crop((0, 0, label.TEXT_X + 190, label.H)).tobytes() == black.crop((0, 0, label.TEXT_X + 190, label.H)).tobytes()
      and plain.tobytes() != black.tobytes() and not black.getpixel((label.TEXT_X + label.TEXT_W - 110, label.LOGO_TOP + 25)))
with contextlib.redirect_stdout(io.StringIO()):
    rcs = [S.main(a, {}, tmp) for a in (["--sample", "--picture", tmp, "--logo", logo], ["--sample", "--picture", tmp],
                                        ["--sample", "--picture", tmp, "--logo", os.path.join(tmp, "no.png")])]
check("the logo file is remembered; a missing one stops before any brain", rcs == [0, 0, 1])
for f in os.listdir(tmp):
    os.remove(os.path.join(tmp, f))
os.rmdir(tmp)

data = label.raster(im, 2)
at, rows, pages = 200, 0, 0
at += 2 + 4
size = {b"iz": 13, b"iM": 4, b"iA": 4, b"iK": 4, b"id": 5}
while at < len(data):
    if data[at] == 0x1B:
        at += size[data[at + 1:at + 3]]
    elif data[at:at + 1] == b"M":
        at += 2
    elif data[at:at + 1] == b"g":
        assert data[at + 2] == 90
        at, rows = at + 93, rows + 1
    else:
        assert data[at] == (0x1A if at == len(data) - 1 else 0x0C)
        at, pages = at + 1, pages + 1
check("printer data: 2 pages of 271 rows, one end mark", (rows, pages, at) == (542, 2, len(data)))

print("RESULT %s" % ("PASS" if not bad else "FAIL %d: %s" % (len(bad), "; ".join(bad))))
sys.exit(1 if bad else 0)
