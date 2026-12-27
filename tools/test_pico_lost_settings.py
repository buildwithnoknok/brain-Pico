# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_pico_lost_settings.py - T-BRAIN-199: tools/bench/pico_lost_settings.py on a PC, tier S.
# The brain is the REAL code of this repo (noknok_main, noknok, noknok_pair, noknok_secret, noknok_rpc) on a made-up flash
# with its own clock; the code the script sends to the brain runs for real too. Made up: power, console, product, BOOTSEL.
# Shows: a good brain passes every step, every kind of bad one is found in the right step, the board always goes back,
# both supplies are on at the end and END is written.
# Run:   python -I tools/test_pico_lost_settings.py
import contextlib
import copy
import io
import json
import os
import pickle
import shutil
import sys
import tempfile
import time as real_time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path[:0] = [os.path.join(HERE, "bench"), HERE, SW]
TMP = tempfile.mkdtemp()
sys.pycache_prefix = os.path.join(TMP, "pyc")       # the brain modules are loaded again at every start
import gc                                           # noqa: E402
gc.mem_free = lambda: 100000
gc.mem_alloc = lambda: 50000
import pico_lost_settings as p                      # noqa: E402

SRC = compile(open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read(), "noknok_main.py", "exec")
real_getenv = os.getenv
os.getenv = lambda k, d=None: d if k.startswith(("NOKNOK_", "CIRCUITPY_")) else real_getenv(k, d)
MANIFEST = {"id": "button-light-v1", "module_firmware": {"led_button": {"min": "2.1.0"}},
            "files": [{"dest": "product.py", "url": "https://x/scripts/button_light.py"}],
            "config_schema": [{"id": "on", "type": "toggle", "default": True}, {"id": "color", "type": "color", "default": "#00FF40"},
                              {"id": "brightness", "type": "slider", "min": 0, "max": 255, "step": 5, "default": 40}, {"id": "x", "type": "info"}]}
DEFS = {e["id"]: e["default"] for e in MANIFEST["config_schema"] if "default" in e}
PASSWORD, F = "test-password-1", "/data/wifi.json"
T0 = 1.8e9                                          # a real date: the script writes it into the brain
fails = 0


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m


class World:
    """The board: flash (nvm, files), power, what runs, and the time."""
    def __init__(self, **fault):
        self.f, self.now, self.plug, self.usb = fault, T0, True, True
        self.nvm, self.files, self.image = bytearray(b"\xff" * 4096), {}, ["slot_a", "noknok-0.129", "confirmed"]
        self.born = self.ready = None               # ready = when the product runs
        self.saving = self.product = False
        self.buf, self.cuts, self.posts, self.boots = b"", 0, 0, 0

    FLASH = ("nvm", "files", "image")

    # -- the brain's program
    def modules(self):
        """A fresh Python on the brain."""
        for m in [m for m in sys.modules if m.startswith("noknok")]:
            del sys.modules[m]
        for name in ("busio", "board", "digitalio", "socketpool", "ssl", "adafruit_requests", "adafruit_connection_manager", "mdns"):
            stub(name)
        w = self
        stub("microcontroller", nvm=self.nvm, reset=lambda: None, cpu=types.SimpleNamespace(uid=bytes([1, 2, 3, 4])))
        stub("supervisor", reload=lambda: None, runtime=_Any())
        stub("wifi", radio=types.SimpleNamespace(ap_active=False, connected=True, ipv4_address="192.168.1.50"))
        stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")
        m = types.ModuleType("noknok_main")
        with contextlib.redirect_stdout(io.StringIO()):
            exec(SRC, m.__dict__)
        sys.modules["noknok_main"] = m
        nk = self.nk = m.nk
        self.m = m

        def put(path, obj):
            w.files[path] = json.loads(json.dumps(obj))
            return True
        nk.read_json = lambda q, default=None: json.loads(json.dumps(w.files[q])) if q in w.files else default
        nk.write_json_atomic, nk.hard_reset = put, lambda *a: None
        nk.remove = lambda *q: [w.files.pop(x, None) for x in q]
        nk.time = m.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: w.now - (w.born or w.now) + 1, localtime=lambda: None)
        m.product_script_exists = lambda: bool(nk.store().get("pslot"))
        if self.f.get("patch"):
            self.f["patch"](m, nk, self)

    def boot(self):
        self.boots += 1
        self.modules()
        self.born, self.saving, self.product = self.now, False, False
        with contextlib.redirect_stdout(io.StringIO()):
            self.m.load_wifi_credentials()
            self.m.register_ops()
        creds = self.m.load_wifi_credentials() or {}
        slot = self.nk.store().get("pslot") or {}
        self.ready = self.now + (4 if slot.get("src") == creds.get("manifest_url") else 24)

    def stop(self):
        """Ctrl-C and the raw REPL: a fresh Python, no product, nothing answers."""
        self.modules()
        self.born, self.product, self.ready, self.saving = None, False, None, False

    def tick(self, s):
        end = self.now + s
        while self.now < end:
            self.now = min(end, self.now + 1)
            if self.born is None or not self.ready or self.now < self.ready:
                continue
            with contextlib.redirect_stdout(io.StringIO()):
                if not self.product:
                    self.product = True
                    creds = self.m.load_wifi_credentials()
                    self.nk.store().set("pslot", {"n": 0, "src": creds.get("manifest_url")})
                    self.settings = creds.get("product_id") == "button-light-v1"
                    if self.settings:
                        self.nk.settings().defaults(DEFS)
                    self.buf += p.b.PRODUCT
                self.nk._settings_tick()

    def post(self, msg):
        self.tick(0.2)
        if self.born is None or self.now < self.born + 3 or not self.usb:
            raise OSError("no answer")
        if self.f.get("away") and self.f["away"][0] < self.now < self.f["away"][1]:
            raise OSError("no network")
        self.posts += 1
        with contextlib.redirect_stdout(io.StringIO()):
            r = self.m.rpc.dispatcher().dispatch(json.loads(json.dumps(msg)))
        if msg["op"] == "hello":
            r.update(uptime=self.now - self.born, state="provisioned" if self.product else "starting",
                     image={"slot": self.image[0], "version": self.image[1], "confirmed": self.image[2] == "confirmed"})
        return json.loads(json.dumps(r))

    # -- the power
    def dark(self):
        if self.plug or self.usb:
            return
        self.cuts += 1
        self.born = None
        if self.saving and self.cuts % 2 == 0 and not self.f.get("never"):
            self.nvm[:] = b"\xff" * 4096
        if self.f.get("at_cut"):
            self.f["at_cut"](self)


class Clock:
    strftime = staticmethod(lambda f, *a: real_time.strftime(f))
    time = staticmethod(lambda: W.now)
    sleep = staticmethod(lambda s: W.tick(s))


class Power:
    def __init__(self, a):
        self.a, self.armed = a, False

    def arm(self):
        if W.f.get("plug_stuck") and W.f["plug_stuck"].pop(0):
            raise p.b.Setup("the plug did not go off")
        W.plug, self.armed = False, True
        W.tick(2)

    def cut(self, con):
        W.usb, t = False, W.now
        W.dark()
        at = con.mark()
        W.tick(p.u.OFF_S)
        self.on()
        return t, bool(W.f.get("third")), at

    def on(self):
        was = W.usb and W.plug
        dead = not W.usb
        W.plug = W.usb = True
        self.armed = False
        if dead and not was:
            W.boot()

    def plug(self, _path):
        if W.f.get("away") and W.f["away"][0] < W.now < W.f["away"][1]:
            raise OSError
        return {}


class Con:
    def __init__(self, _w=None):
        self.ser, W.buf = self, b""
        assert not W.f.get("open"), "two programs read the console"
        W.f["open"] = True

    buf = property(lambda s: W.buf)

    def mark(self):
        return len(W.buf)

    def close(self):
        W.f["open"] = False

    def restart(self):
        W.boot()
        return 0

    def wait(self, what, limit, since=0):
        end = W.now + limit
        while what not in W.buf[since:]:
            if W.now >= end:
                return None
            W.tick(0.5)
        return W.buf.find(what, since) + len(what)

    def write(self, d):
        if d == b"\x03":
            if W.product and not W.f.get("no_product"):
                W.buf += b'File "/data/p0/product.py"'
        elif b"qa_cut" in d:
            W.stop()
            W.saving = True
            W.buf += b"<S>"


class Rig(p.Rig):
    def run(self, code, timeout=60):
        assert not W.f.get("open"), "two programs read the console"
        W.tick(2)
        W.stop()
        out, err = io.StringIO(), ""
        with contextlib.redirect_stdout(out):
            try:
                exec(code, {"__name__": "repl"})
            except Exception as x:
                err = repr(x)
        return out.getvalue(), err

    def look(self):
        out = self.run("import noknok as nk, json\nst = nk.store()\nprint(json.dumps({k: repr(st.get(k)) for k in "
                       "('wifi', 'roles', 'settings', 'pslot', 'name', 'pair') if st.get(k) is not None}))")[0]
        return {"me": list(W.image), "other": ["slot_b", None, "new"], "keep": json.loads(out), "drive": "d", "ro": True}

    def console(self, _name):
        return Con()


class Board(p.Board):
    def in_boot(self):
        return 0

    def bootsel(self):
        if W.f.get("no_bootsel") and W.f["no_bootsel"].pop(0):
            raise p.b.Setup("not exactly one Pico in BOOTSEL")
        W.stop()

    def leave(self):
        W.boot()

    def tool(self, what, path):
        if what == "save":
            with open(path, "wb") as f:
                pickle.dump({k: getattr(W, k) for k in W.FLASH}, f)
            open(path + ".sha256", "w").close()
        else:
            with open(path, "rb") as f:
                W.__dict__.update(pickle.load(f))
            W.boot()


def check(name, cond, extra=""):
    global fails
    print("  %-92s %s" % (name, "PASS" if cond else "FAIL"))
    if not cond:
        fails += 1
        print(extra)


def brain(paired=True):
    """A set-up board with another product, as after a night test before this one."""
    global W
    W = World()
    W.boot()
    with contextlib.redirect_stdout(io.StringIO()):
        if paired:
            sys.modules["wifi"].radio.ap_active = True
            W.owner = W.m.rpc.dispatcher().dispatch({"id": 1, "op": "pair", "args": {"phone": "owner-phone", "name": "Owner"}})["key"]
        W.m.save_wifi_credentials("Home", PASSWORD, "https://x/multi.py", None, "multi-file-test-v1", "https://x/multi.json")
        W.nk.store().set("pslot", {"n": 1, "src": "https://x/multi.json"})
    W.boot()
    return W


def run(*more, paired=True, **fault):
    """(exit code, output, world, state before, bench file)"""
    w = brain(paired)
    w.f = fault
    before = copy.deepcopy({k: getattr(w, k) for k in w.FLASH})
    logs = tempfile.mkdtemp(dir=TMP)
    bench = os.path.join(logs, "bench")
    p.time = p.u.time = Clock
    p.u.Power, p.Rig, p.Board = Power, Rig, Board
    p.Night.hello = lambda self: (lambda h: dict(h, _start=W.now - h["uptime"]))(W.post({"id": 1, "op": "hello"}))

    def size(_self, _c):
        if W.f.get("short") and W.f["short"].pop(0):
            raise p.http.client.IncompleteRead(b"x")
        return len(json.dumps(W.post({"id": 1, "op": "hello"})))
    p.Night.hello_bytes = size
    p.rpc_call._post = lambda _host, msg, timeout=25: W.post(msg)
    p.rpc_call.load_key = lambda _d: None
    p.urllib.request.urlopen = lambda *a, **k: io.BytesIO(json.dumps(MANIFEST).encode())
    p.b.stop_program = lambda con: None
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = p.main(["--brain-ip", "1", "--plug", "2", "--plug-id", "3", "--logs", logs, "--bench-file", bench, "--who", "Sam", *more])
    w.private = os.listdir(os.path.join(logs, "private")) if os.path.isdir(os.path.join(logs, "private")) else []
    return code, out.getvalue(), w, before, open(bench).read()


def same(w, before):
    """Settled again: the same flash, but for what a normal start writes."""
    def view(d):
        return d["image"], d["files"]
    st = w.nk.store()
    return view({k: getattr(w, k) for k in w.FLASH}) == view(before) and w.plug and w.usb and not w.private and st.get("qa_mark") is None \
        and "bench-night" not in repr(st.get("pair")) and st.get("settings") is None


def steps(out):
    """{step: verdict} from the lines "17:00:00 STEP 10  NOT TESTED   text: ..."."""
    return {line[14:18].strip(): line[18:31].strip() for line in out.splitlines() if line[8:14] == " STEP "}


ALL = ["1", "2", "3", "4", "5", "6", "7", "10"]
print("a good brain")
code, out, w, before, bench = run("--bench-phone")
check("paired, temporary phone: PASS in all 8 steps", code == 0 and steps(out) == dict.fromkeys(ALL, "PASS"), out)
check("  4 losses, cuts that emptied nothing are not losses", "4 emptied the Store" in out and "Store survived" in out, out)
check("  board as before: product, WiFi data, phones; flash file deleted, power on", same(w, before) and "board as before" in out, out)
check("  MINE at the start, END with the result at the end", bench.count("\n") == 2 and "MINE" in bench and "END." in bench.splitlines()[1]
      and "RESULT PASS" in bench, bench)
check("  no key and no password in the output", w.owner not in out and PASSWORD not in out and "phone bench-night added" in out, out)
check("  the owner's phone key is never asked for", "owner" not in out.lower(), out)
code, out, w, before, bench = run()
check("paired, no key: PARTIAL, steps 5 and 10 NOT TESTED, the others PASS", code == 3 and steps(out) == dict(dict.fromkeys(ALL, "PASS"), **{
    "5": "NOT TESTED", "10": "NOT TESTED"}) and same(w, before), out)
code, out, w, before, bench = run(paired=False)
check("not paired: PARTIAL, only step 10 NOT TESTED", code == 3 and steps(out) == dict(dict.fromkeys(ALL, "PASS"), **{"10": "NOT TESTED"})
      and same(w, before), out)

if "-v" in sys.argv:
    print(run("--bench-phone")[1], "%.0f minutes on the made-up clock" % ((W.now - T0) / 60))
print("bad brains")


def epoch_again(m, nk, w):
    nk._new_epoch = lambda: "aaaaaaaa"


def says_stored(m, nk, w):
    real = nk.Settings.state
    nk.Settings.state = lambda s: dict(real(s), origin="stored" if s._origin == "lost" else s._origin)


def forgets_lost(m, nk, w):
    real = nk.Settings.flush

    def flush(s, force=False):
        was, s._origin = s._origin, "stored" if s._origin == "lost" else s._origin
        try:
            return real(s, force)
        finally:
            s._origin = was
    nk.Settings.flush = flush


def overwrites(m, nk, w):
    real = nk.Settings.apply_remote

    def apply(s, values, restore=False):
        s._touched = set() if restore else s._touched
        return real(s, values, restore)
    nk.Settings.apply_remote = apply


def forgets_touched(m, nk, w):
    nk.Settings._touch = lambda s, k: False


def drops_b(m, nk, w):
    real = nk.Settings.apply_remote
    nk.Settings.apply_remote = lambda s, v, restore=False: real(s, {k: x for k, x in v.items() if not restore or k != "brightness"}, restore)


def open_door(m, nk, w):
    pair = sys.modules.get("noknok_pair")
    if pair:
        pair.authorize = pair._take_args


def no_line(m, nk, w):
    real = m.event
    m.event = lambda t: None if "[PAIR]" in t else real(t)


for name, patch, want in (("the old epoch again after a loss", epoch_again, {"2"}), ("a loss reported as stored", says_stored, {"2", "3", "4", "5", "7", "10"}),
                          ("lost is forgotten at the restart", forgets_lost, {"2", "3", "4", "5", "7"}), ("a restore overwrites the new choice", overwrites, {"5"}),
                          ("a restore leaves out a setting", drops_b, {"5"}), ("the brain forgets what was chosen", forgets_touched, {"4", "5", "7"}),
                          ("unsigned requests are answered", open_door, {"10"}), ("no event line about the phones", no_line, {"10"})):
    code, out, w, before, bench = run("--bench-phone", patch=patch)
    got = {k for k, v in steps(out).items() if v == "FAIL"}
    check("%s: FAIL in step %s" % (name, ", ".join(sorted(want, key=int))), code == 1 and got == want and same(w, before) and "RESULT FAIL" in bench,
          (got, out))
code, out, w, before, bench = run("--bench-phone", short=[False] * 3 + [True] + [False] * 3)
check("one hello reply cut off: FAIL in step 6 only", code == 1 and {k for k, v in steps(out).items() if v != "PASS"} == {"6"} and same(w, before), out)


def no_copy(m, nk, w):
    m._pair_back = lambda: None


def image_back(w):
    if w.cuts == 3:
        w.image = ["slot_b", "noknok-0.124", "confirmed"]


def wifi_gone(w):
    if w.cuts == 2:
        w.files[F]["ssid"] = "Other"


for name, word, fault in (("the pairing is gone after a loss", "the pairing is lost", {"patch": no_copy}), ("another image runs after a cut", "noknok-0.124", {"at_cut": image_back}),
                          ("the WiFi data changed", "WiFi data is lost", {"at_cut": wifi_gone}), ("the product does not run", "product does not run", {"no_product": 1})):
    code, out, w, before, bench = run("--bench-phone", **fault)
    n = 1 if "no_product" in fault else 2 if "at_cut" not in fault or fault["at_cut"] is wifi_gone else 3
    check("%s: stops at once with FAIL" % name, code == 1 and word in out and w.cuts == n and same(w, before) and "END." in bench, (w.cuts, out))

print("the bench")
code, out, w, before, bench = run("--bench-phone", third=1)
check("the brain lives on without both supplies: SETUP, not one cut counted", code == 2 and "NO REAL CUT" in out and "RESULT SETUP: 0 real" in out and same(w, before), out)
code, out, w, before, bench = run("--bench-phone", "--tries", "4", never=1)
check("no cut empties the Store: SETUP after --tries", code == 2 and "none of 4 cuts" in out and w.cuts == 4 and same(w, before), out)
code, out, w, before, bench = run("--bench-phone", "--hours", "0.2")
check("time over: SETUP, board as before", code == 2 and "TIME:" in out and same(w, before), out)
code, out, w, before, bench = run("--bench-phone", plug_stuck=[False, False, True, False])
check("the plug does not follow once: that round again, PASS", code == 0 and "not counted" in out and same(w, before), out)
code, out, w, before, bench = run("--bench-phone", away=(T0 + 500, T0 + 900))
check("the network is away for 7 minutes: PASS", code == 0 and same(w, before), out)
code, out, w, before, bench = run("--bench-phone", no_bootsel=[True, False])
check("BOOTSEL fails before the start: SETUP, nothing was changed", code == 2 and w.cuts == 0 and "END." in bench and w.files == before["files"], out)
code, out, w, before, bench = run("--bench-phone", no_bootsel=[False, True, True, False])
check("the way back needs three tries: PASS", code == 0 and "try 2" in out and same(w, before), out)
code, out, w, before, bench = run("--bench-phone", no_bootsel=[False, True, True, True])
check("no way back: SETUP, says so in END too, the flash file is kept", code == 2 and "NOT PUT BACK" in out and "NOT AS BEFORE" in bench and len(w.private) == 2
      and w.plug and w.usb, out)
code, out, w, before, bench = run("--bench-phone", "--then", "exit 5")
check("--then runs before END", "then: exit 5" in out and code == 0, out)

shutil.rmtree(TMP, ignore_errors=True)
print("RESULT %s (%d failed)" % ("FAIL" if fails else "PASS", fails))
sys.exit(1 if fails else 0)
