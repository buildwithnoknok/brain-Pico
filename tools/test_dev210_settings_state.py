# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev210_settings_state.py - DEV-210 (ADR-008 D4), tier S (host Python, simulated nvm and clock).
#
# Real noknok.py Store + Settings. Proves what the app reads in hello.settings / status.settings:
#   installed - after an install, also when the product only declares its defaults
#   stored    - after a change by the knob, the app or a reset; same epoch, gen goes up with every write
#   lost      - the Store was wiped (power cut during a save): said at once, no write only for that, still said
#               after more restarts, until a restore or a reset. Keys touched since (device or app, also with the
#               default value) are remembered and saved with the values; a restore leaves them alone.
#   none      - not set up, no product, or a product without settings
# Run from the repo root:   python -I tools/test_dev210_settings_state.py
import os
import re
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)
sys.dont_write_bytecode = True
for name in ("busio", "board", "digitalio", "supervisor"):
    sys.modules.setdefault(name, types.ModuleType(name))


class Nvm(bytearray):
    writes, broken = 0, False
    def __setitem__(self, k, v):
        if Nvm.broken: raise RuntimeError("flash write failed")
        Nvm.writes += 1
        bytearray.__setitem__(self, k, v)


mc = types.ModuleType("microcontroller")
mc.nvm = Nvm(4096)
sys.modules["microcontroller"] = mc

import noknok as nk   # noqa: E402

CLK = types.SimpleNamespace(t=1000.0)
nk.time = types.SimpleNamespace(monotonic=lambda: CLK.t, sleep=lambda s: None)
nk._print = lambda *a, **k: None
TAG = ["lamp"]
nk.product_tag = lambda: TAG[0]
DEFS = {"on": True, "brightness": 120}
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-88s %s %s" % (name, "PASS" if cond else "FAIL", extra if not cond else ""))
    fails += not cond


def boot(product=True):
    """A restart: everything is read from nvm again; the product declares its defaults."""
    nk._store = None
    nk._settings_by_key.clear()
    s = nk.settings()
    return s.defaults(DEFS) if product else s


def wait(s, seconds=40):
    for _ in range(seconds):
        CLK.t += 1
        s._tick()


def wipe():
    mc.nvm = Nvm(b"\xff" * 4096)


print("install, change, reset")
nk.store()
check("install writes the record", nk.install_defaults("lamp", DEFS))
s = boot(); a = s.state(); wait(s)
check("fresh install: installed, epoch of 8 hex digits, gen 1",
      a["origin"] == "installed" and re.fullmatch("[0-9a-f]{8}", a["epoch"] or "") and a["gen"] == 1, a)
s.set("brightness", 200); wait(s); b = s.state()
check("knob change + 30 s: stored, gen + 1, same epoch",
      b["origin"] == "stored" and b["gen"] == 2 and b["epoch"] == a["epoch"] and b["seq"] > a["seq"], b)
check("the same after a restart", boot().state() == b, nk.settings().state())
s = nk.settings(); s.reset(); wait(s); c = s.state()
check("settings.reset: stored, gen + 1, same epoch", (c["origin"], c["gen"], c["epoch"]) == ("stored", 3, a["epoch"]), c)
s.set("on", False); wait(s)
nk.install_defaults("lamp", DEFS); d = boot().state()
check("same product installed again: values and epoch kept, stored", d["origin"] == "stored" and d["epoch"] == a["epoch"]
      and nk.settings().get("on") is False, d)
TAG[0] = "clock"
check("another product's record at a start: not lost", boot().state()["origin"] == "installed")
nk.install_defaults("clock", DEFS); e = boot().state()
check("product switch: installed, new epoch", e["origin"] == "installed" and e["epoch"] != a["epoch"], e)
nk.install_defaults("clock", {"on": True}); s = boot(); wait(s)
check("the product declares one more default than the install knew: still installed", s.state()["origin"] == "installed")

print("lost")
wipe(); Nvm.writes = 0
s = boot(product=False)
check("wiped Store, no settings declared (yet, or never): none, no write", s.state()["origin"] == "none" and Nvm.writes == 0, s.state())
s = boot()
check("lost as soon as the product declares its settings, without a write", s.state()["origin"] == "lost" and Nvm.writes == 0, s.state())
wait(s); f = s.state()
check("still lost after the product's own first write; new epoch", f["origin"] == "lost" and f["epoch"] not in (None, e["epoch"]), f)
check("  ...one write, not two", Nvm.writes == 1, Nvm.writes)
check("still lost after two more restarts", boot().state()["origin"] == boot().state()["origin"] == "lost")
s = nk.settings(); s.apply_remote({"nonsense": 1})
check("a request that puts nothing back leaves it", s.state()["origin"] == "lost")
s.apply_remote({"brightness": 200, "on": True}, restore=True); wait(s)
check("the app puts the values back: stored, also after a restart",
      s.state()["origin"] == "stored" and boot().state()["origin"] == "stored" and nk.settings().get("brightness") == 200)
wipe(); s = boot(); wait(s); Nvm.writes = 0
s.apply_remote(dict(DEFS), restore=True); wait(s)
check("values put back equal the defaults: stored, no write for it", s.state()["origin"] == "stored" and Nvm.writes == 0)
wipe(); s = boot(); wait(s); Nvm.writes = 0; s.set("brightness", 7); wait(s)
check("a knob change after the loss: still lost, one normal save", s.state()["origin"] == "lost" and Nvm.writes == 1, Nvm.writes)
s = boot()
check("  ...value and touched key are both there after a restart", (s.state()["origin"], s.get("brightness"), s.touched())
      == ("lost", 7, ["brightness"]), (s.state(), s.touched()))
s.apply_remote({"brightness": 200, "on": False}, restore=True); wait(s); s = boot()
check("  ...a restore puts back only the others and ends lost, also after a restart",
      (s.state()["origin"], s.all(), s.touched()) == ("stored", {"brightness": 7, "on": False}, []), (s.state(), s.all()))
wipe(); s = boot(); wait(s); Nvm.writes = 0
r = s.set("brightness", DEFS["brightness"]); wait(s); n = Nvm.writes; s.set("brightness", DEFS["brightness"]); wait(s)
check("the default chosen on purpose counts as touched; one save, not one per press", r is False and n == Nvm.writes == 1, (n, Nvm.writes))
check("  ...also after a restart", boot().touched() == ["brightness"], nk.settings().touched())
wipe(); s = boot(); wait(s); Nvm.writes = 0; s.set("brightness", 7); s.set("on", False); s.set("brightness", 8); wait(s)
check("several touches close together: still one save", Nvm.writes == 1 and boot().touched() == ["brightness", "on"], Nvm.writes)
wipe(); s = boot(); wait(s); s.set("brightness", 7); s = boot()
check("cut before the save: value and touched key are gone together", s.get("brightness") == 120 and s.touched() == [], s.touched())
wipe(); s = boot(); wait(s); s.set("nonsense" * 9, 1); s.set("brightness", "x"); s.apply_remote({"on": 3, "nope": 1})
check("refused values do not count as touched", s.touched() == [], s.touched())
s = boot(); wait(s); s.set("brightness", 7); wait(s); nk.install_defaults("clock", DEFS)
check("installed again after the loss: not lost, nothing touched", boot().state()["origin"] != "lost" and nk.settings().touched() == [])
s = nk.settings(); s.set("brightness", 50); s.set("brightness", 50)
check("not lost: nothing is remembered", s.touched() == [])
wipe(); s = boot(); wait(s); s.set("brightness", 7); wait(s); s.reset(); wait(s)
check("settings.reset after the loss: not lost, nothing touched", boot().state()["origin"] == "stored" and nk.settings().touched() == [])
wipe(); s = boot(); wait(s); s.set("brightness", 9); nk.store().set("events", ["x"])
check("cut between a change and its save: still lost, defaults", boot().state()["origin"] == "lost" and nk.settings().get("brightness") == 120)

print("records of older brains, failed writes")
wipe(); nk._store = None
nk.store().set("settings", {"product": "clock", "values": dict(DEFS), "defaults": dict(DEFS), "seq": 5})
s = boot()
check("record from before 1.59: stored, epoch null, gen 0", s.state() == {"origin": "stored", "epoch": None, "gen": 0, "seq": 5}, s.state())
s.set("brightness", 1); wait(s)
check("  ...an epoch from its next write on", s.state()["epoch"] and s.state()["gen"] == 1, s.state())
Nvm.broken = True; s.set("brightness", 2); wait(s, 10); Nvm.broken = False
wait(s, 200)
check("a failed write is really written later", boot().get("brightness") == 2, nk.settings().get("brightness"))

print("hello and status")
src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read()
body = src[src.index("def _settings_state():"):src.index("def _release():")]
ns = {"nk": nk, "load_wifi_credentials": lambda: CREDS[0], "product_script_exists": lambda: HAS[0]}
exec(body, ns)
CREDS, HAS = [{"ssid": "x"}], [True]
check("set up, with a product: the state of the settings", ns["_settings_state"]() == nk.settings().state())
NONE = {"origin": "none", "epoch": None, "gen": 0, "seq": 0}
wipe(); nk._store = None; nk._settings_by_key.clear()
CREDS[0] = None
check("factory reset (not set up): none, never lost", ns["_settings_state"]() == NONE and not nk._settings_by_key)
CREDS[0], HAS[0] = {"ssid": "x"}, False
check("product not there yet: none", ns["_settings_state"]() == NONE)
nk.install_defaults("clock", {})
check("product without settings: none", boot(product=False).state()["origin"] == "none")
wipe(); s = boot(product=False); wait(s)
check("product without settings after a loss: none, not lost for ever", s.state()["origin"] == "none")
print("settings.get / set / reset, restore (DEV-217)")
body = src[src.index("def _settings_for("):src.index("# Third-party board ops")]
ns.update(log=lambda m: None, rpc=types.SimpleNamespace(RpcError=ValueError))
exec(body, ns)
get, put, reset = ns["_h_settings_get"], ns["_h_settings_set"], ns["_h_settings_reset"]
HAS[0] = True
three = lambda r: {k: r.get(k) for k in ("origin", "epoch", "gen")}
now = lambda: {k: v for k, v in nk.settings().state().items() if k != "seq"}
wipe(); s = boot()
check("settings.get says lost", get({}, {})["origin"] == "lost" and three(get({}, {})) == now(), get({}, {}))
r = put({"restore": True, "values": {"nonsense": 1}}, {})
check("restore with no accepted key: rejected, stays lost", (r["ok"], r["error"], r["origin"]) == (False, "rejected", "lost"), r)
r = put({"restore": True, "values": {"brightness": 200, "on": True}}, {})
check("restore while lost: applied, reply says stored", r.get("ok") is not False and r["values"]["brightness"] == 200
      and r["origin"] == "stored" and three(r) == now(), r)
q = s.seq
r = put({"restore": True, "values": {"brightness": 5}}, {})
check("a second restore (another phone): not_lost, nothing changed",
      (r["ok"], r["error"], r["changed"]) == (False, "not_lost", {}) and s.get("brightness") == 200 and s.seq == q, r)
wipe(); s = boot(product=False)
r = put({"restore": True, "values": {"brightness": 200}}, {})
check("restore before the product declared its settings: rejected, the app tries again", r["error"] == "rejected", r)
check("  ...and lost once it has", s.defaults(DEFS).state()["origin"] == "lost")
wipe(); s = boot(); s.set("brightness", 7)
r = put({"restore": True, "values": {"brightness": 200, "on": False}}, {})
check("knob turned after the loss, not saved yet: its value stays, the rest comes back, not lost",
      "error" not in r and r["values"] == {"brightness": 7, "on": False} and r["kept"] == ["brightness"] and r["origin"] == "stored", r)
wipe(); s = boot()
r = put({"values": {"brightness": 7}}, {})
check("a normal settings.set after the loss: applied, still lost", r["changed"] == {"brightness": 7} and r["origin"] == "lost", r)
r = put({"values": {"on": True}}, {})
check("  ...the default sent by the app counts as touched too", r["origin"] == "lost" and s.touched() == ["brightness", "on"], s.touched())
r = put({"restore": True, "values": {"brightness": 200, "on": False}}, {})
check("a restore with nothing left to put back ends lost", r.get("ok") is not False and r["origin"] == "stored" and r["changed"] == {}
      and r["values"] == {"brightness": 7, "on": True} and r["kept"] == ["brightness", "on"], r)
r = put({"restore": True, "values": {"on": False}}, {})
check("  ...the next restore: not_lost", r["error"] == "not_lost" and s.get("on") is True, r)
wipe(); s = boot()
r = put({"restore": True, "values": {"on": True, "gone": 1}}, {})
check("a restore with a default and a refused value: not an error, lost ends", r.get("ok") is not False and r["origin"] == "stored"
      and list(r["rejected"]) == ["gone"], r)
wipe(); s = boot(); put({"values": {"on": True}}, {})
r = put({"restore": True, "values": {"gone": 1}}, {})
check("a restore with only refused values: rejected, still lost, touched kept", (r["error"], r["origin"], s.touched())
      == ("rejected", "lost", ["on"]), r)
wipe(); s = boot(); r = put({"restore": True, "values": dict(DEFS)}, {})
check("restore of values equal to the defaults ends lost", r["origin"] == "stored" and r["changed"] == {}, r)
r = put({"values": {"brightness": 9}}, {})
check("a normal settings.set works as before", r["changed"] == {"brightness": 9} and "error" not in r, r)
check("settings.reset carries the three fields", three(reset({}, {})) == now())
check("scope device: no such fields, restore refused", "origin" not in get({"scope": "device"}, {})
      and put({"scope": "device", "restore": True, "values": {"a": 1}}, {})["error"] == "not_lost")
for name, end in (("_h_hello", "STATUS_EVENTS ="), ("_h_status", "STATUS_BUDGET =")):
    part = src[src.index("def %s(" % name):]
    check("%s reports it" % name, "_settings_state()" in part[:part.index("\n" + end)])

print("\n%s (%d failures)" % ("ALL PASS" if not fails else "FAIL", fails))
sys.exit(1 if fails else 0)
