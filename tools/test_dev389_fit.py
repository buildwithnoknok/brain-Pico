# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev389_fit.py - DEV-389, tier S (host Python, no hardware): missing or replaced modules.
#   replace - Conductor.replace_missing(): one newcomer of the type takes the empty place and its
#             roles; several -> lowest ID, marked unconfirmed; the app's role step confirms it.
#   check   - noknok_fit.run(): missing -> go + reported; too old / stuck needed module -> halt;
#             optional or extra modules never halt; the cache is tried once per version.
#   halt    - only modules.update starts the update boot; nothing restarts by itself.
# Run from the repo root:   python -I tools/test_dev389_fit.py
import os
import sys
import types

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "software"))
for n in ("board", "busio", "digitalio", "supervisor"):
    sys.modules[n] = types.ModuleType(n)
mc = types.ModuleType("microcontroller")
mc.nvm = bytearray(4096)
sys.modules["microcontroller"] = mc
import noknok as nk        # noqa: E402
import noknok_fit as fit   # noqa: E402
import noknok_install      # noqa: E402
nk.write_json_atomic = lambda p, d: True
nk.read_json = lambda p: None
C = nk.Conductor
B, K, L, D = C.TYPE_BUZZER, C.TYPE_KNOB, C.TYPE_LEDBUTTON, C.TYPE_DISPLAY
ATTR = {B: "buzzer", K: "knob", L: "ledbutton", D: "display"}
fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-66s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    fails += not cond


class Mod:
    def __init__(self, uid, fw):
        self._uid_hex, self.firmware_version = uid, fw


def cond(present, usb=()):
    """present = {uid: (type, fw)}"""
    c = C.__new__(C)
    c.buzzer, c.knob, c.ledbutton, c.display, c.leds, c.leds16 = [], [], [], [], [], []
    c.picohub, c._registry, c._unknown, c.missing = None, {}, {}, []
    smap = dict(nk.store().get("state") or {})
    for u, (t, fw) in present.items():
        m = Mod(u, fw)
        c._registry[u] = m
        getattr(c, ATTR[t]).append(m)
        smap[u] = {"type": t, "address": 8}
    for u in usb:
        m = Mod(u, "2.3.0")
        c._registry[u] = m
        c.leds16.append(m)
    nk.store().set("state", smap)
    c._buses = lambda: [("A", None)]
    c._scan = lambda bus: BOARDS
    return c


BOARDS = []


def fresh(members, roles=None, usb=()):
    for k in ("active", "roles", "state", "unconfirmed", "fit_tried", "fit_update", "pslot"):
        nk.store().delete(k)
    m = {u: [t, "i2c"] for u, t in members.items()}
    m.update({u: ["noknokleds16", "usb"] for u in usb})
    nk.store().set("active", {"m": m, "i2c": 1, "usb": 1})
    nk.store().set("state", {u: {"type": t, "address": 8} for u, t in members.items()})
    if roles:
        nk.store().set("roles", roles)


act = lambda: sorted(nk.active_set()["m"])
roles = lambda: nk.store().get("roles")

print("replace: one empty place, one newcomer")
fresh({"b1": B, "k1": K}, {"alarm": "b1", "dial": "k1"})
r = cond({"b9": (B, "3.6.0"), "k1": (K, "2.4.0")}).replace_missing()
check("adopted, confirmed", len(r) == 1 and r[0]["confirmed"] and r[0]["new"] == "b9", r)
check("role moved, the other role kept", roles() == {"alarm": "b9", "dial": "k1"}, roles())
check("active set: old out, new in", act() == ["b9", "k1"], act())
check("nothing unconfirmed", not nk.unconfirmed_modules())
check("second run changes nothing", not cond({"b9": (B, "3.6.0"), "k1": (K, "2.4.0")}).replace_missing())
r = cond({"b1": (B, "3.6.0"), "k1": (K, "2.4.0")}).replace_missing()
check("old module back in place: takes its place again", roles()["alarm"] == "b1", roles())

print("replace: several newcomers")
fresh({"b1": B}, {"alarm": "b1"})
c = cond({"b7": (B, "3.6.0"), "b3": (B, "3.6.0")})
r = c.replace_missing()
check("lowest ID picked, unconfirmed", r[0]["new"] == "b3" and not r[0]["confirmed"], r)
check("listed for the app", nk.unconfirmed_modules() == {"b3": ["b1", B]}, nk.unconfirmed_modules())
c.append_role("alarm", "b7")
check("role assigned in the app: list empty again", not nk.unconfirmed_modules() and roles()["alarm"] == "b7")

print("replace: two places empty, one newcomer")
fresh({"k1": K, "k2": K}, {"volume": "k2"})
r = cond({"k5": (K, "2.4.0")}).replace_missing()
check("the place with a role first, unconfirmed", roles() == {"volume": "k5"} and not r[0]["confirmed"], r)
check("the other one stays missing", act() == ["k1", "k5"], act())

print("replace: no change")
fresh({"b1": B}, {"alarm": "b1"})
check("other type does not fit", not cond({"k9": (K, "2.4.0")}).replace_missing() and roles()["alarm"] == "b1")
check("module still there: an extra one is not adopted",
      not cond({"b1": (B, "3.6.0"), "b2": (B, "3.6.0")}).replace_missing() and act() == ["b1"])
nk.store().delete("active")
check("no active set yet: nothing happens", not cond({"b9": (B, "3.6.0")}).replace_missing())

print("replace: role left behind after 'search again'")
fresh({"b1": B}, {"alarm": "b1"})
nk.store().set("active", {"m": {"b9": [B, "i2c"]}, "i2c": 1, "usb": 1})
cond({"b9": (B, "3.6.0")}).replace_missing()
check("role moved to the module that is here", roles() == {"alarm": "b9"}, roles())

print("replace: power cut between the saves")
class Cut(Exception):
    pass
real = nk.store().set
for n in range(3):
    fresh({"b1": B}, {"alarm": "b1"})
    c, left = cond({"b3": (B, "3.6.0"), "b7": (B, "3.6.0")}), [n]
    def cut(k, v):
        if left[0] == 0:
            raise Cut()
        left[0] -= 1
        return real(k, v)
    nk.store().set = cut
    try:
        c.replace_missing()
    except Cut:
        pass
    nk.store().set = real
    cond({"b3": (B, "3.6.0"), "b7": (B, "3.6.0")}).replace_missing()
    check("cut after %d of 3 saves: next boot has the same result" % n,
          roles() == {"alarm": "b3"} and act() == ["b3"] and list(nk.unconfirmed_modules()) == ["b3"],
          (roles(), act(), nk.unconfirmed_modules()))

print("replace: USB module")
fresh({}, {"lamp": "u1"}, usb=("u1",))
cond({}, usb=("u2",)).replace_missing()
check("adopted, role moved", act() == ["u2"] and roles() == {"lamp": "u2"}, (act(), roles()))

# ── check / run ──────────────────────────────────────────────────────────────
MF = {"buzzer": {"min": "3.6.0"}, "knob": {"min": "2.1.0"}, "picohub": {"min": "9.0.0"}}
CREDS = {"module_firmware": MF}
events, cache, resets = [], {}, []
M = {"nk": nk, "log": lambda *a: None, "event": events.append, "_cache_meta": cache.get,
     "_cache_open": lambda t: (b"img", cache[t]), "_need_hard_reset_for_usb": resets.append,
     "_hard_reset_if_needed": lambda: None,
     "set_signal": lambda n, c=None: None}

print("run: missing")
fresh({"b1": B, "k1": K})
r = fit.run(M, cond({"k1": (K, "2.4.0")}), CREDS)
check("starts, buzzer reported", not r["halt"] and r["missing"] == {"buzzer": 1}, r)
fresh({"b1": B, "k1": K, "k2": K})
r = fit.run(M, cond({"b1": (B, "3.6.0"), "k1": (K, "2.4.0")}), CREDS)
check("one of two knobs gone: reported", not r["halt"] and r["missing"] == {"knob": 1}, r)
fresh({"b1": B, "k1": K})
r = fit.run(M, cond({"b1": (B, "3.6.0"), "k1": (K, "2.4.0")}), CREDS)
check("all there: nothing to report", not r["halt"] and not r["missing"], r)

print("run: too old")
old = {"b1": (B, "3.3.1"), "k1": (K, "2.4.0")}
r = fit.run(M, cond(old), CREDS)
check("halt, no cached firmware", r["halt"] and r["reason"] == "module_too_old", r)
check("  ...names module, version, need", r["too_old"] == [
    {"type": "buzzer", "uid": "b1", "fw": "3.3.1", "need": "3.6.0"}], r["too_old"])
nk.store().set("fit_update", 1)
check("still too old after the customer's update: update_failed",
      fit.run(M, cond(old), CREDS)["reason"] == "update_failed")
nk.store().delete("fit_update")
cache["buzzer"] = {"version": "3.6.0", "layout": 2, "size": 3, "crc32": 1}
calls = []


def flashing(c, works):
    def update_all(want, get_image, logfn=None, exclude_uids=None):
        calls.append((want["buzzer"]["version"], sorted(exclude_uids)))
        if works:
            c._registry["b1"].firmware_version = want["buzzer"]["version"]
        return [{"type": "buzzer", "uid": "b1", "installed": "3.3.1", "required": "3.6.0",
                 "updated": works, "error": None if works else "x"}]
    c.update_all = update_all
    return c


r = fit.run(M, flashing(cond(old), False), CREDS)
check("cached firmware: one try, others left alone", r["halt"] and calls == [("3.6.0", ["k1"])], calls)
r = fit.run(M, flashing(cond(old), False), CREDS)
check("  ...not tried again on the next boot", r["halt"] and len(calls) == 1, calls)
nk.store().delete("fit_tried")
r = fit.run(M, flashing(cond(old), True), CREDS)
check("cached firmware works: product starts", not r["halt"], r)
check("  ...tries forgotten", not nk.store().get("fit_tried"))
cache["buzzer"]["version"] = "3.5.0"
check("cached version below the need: not used", fit.run(M, flashing(cond(old), True), CREDS)["halt"]
      and len(calls) == 2, calls)
cache.clear()

print("run: replacement that is too old")
fresh({"b1": B, "k1": K}, {"alarm": "b1"})
r = fit.run(M, cond({"b9": (B, "3.3.1"), "k1": (K, "2.4.0")}), CREDS)
check("adopted, then halted", r["halt"] and r["too_old"][0]["uid"] == "b9" and not r["missing"], r)

print("run: optional, extra, carrier")
fresh({"b1": B, "k1": K})
nk.store().set("pslot", {"n": 0, "opt": ["buzzer"], "boards": {"30": "soldered_pir"}})
r = fit.run(M, cond(old), CREDS)
check("optional too old: starts, but reported", not r["halt"] and [x["uid"] for x in r["optional_old"]] == ["b1"], r)
check("board that does not answer: reported, starts", r["boards"] == [
    {"type": "soldered_pir", "address": "0x30"}], r["boards"])
BOARDS.append(0x30)
r = fit.run(M, cond({"k1": (K, "2.4.0")}), CREDS)
check("board answers; optional missing is still told", not r["boards"] and r["missing"] == {"buzzer": 1}
      and not r["halt"], r)
nk.store().delete("pslot")
r = fit.run(M, cond({"b1": (B, "3.6.0"), "b2": (B, "1.0.0"), "k1": (K, "2.4.0")}), CREDS)
check("an extra old module does not halt", not r["halt"], r)

print("run: stuck in its bootloader")
p = {"type": "buzzer", "uid": "b1", "action": "failed"}
r = fit.run(M, cond({"k1": (K, "2.4.0")}), CREDS, p)
check("needed: halt, not listed as missing", r["halt"] and r["reason"] == "module_stuck" and not r["missing"], r)
r = fit.run(M, cond({"k1": (K, "2.4.0")}), dict(CREDS, module_firmware=dict(CREDS["module_firmware"], buzzer="3.5.0")), p)
check("  ...also when its saved need is text, no crash (DEV-493)", r["reason"] == "module_stuck" and r["stuck"][0]["need"] is None, r)
for t in ("picohub", None, "display"):
    r = fit.run(M, cond({"b1": (B, "3.6.0"), "k1": (K, "2.4.0")}), CREDS, {"type": t, "uid": "x"})
    check("stuck %s: starts" % t, not r["halt"], r)

print("halt: waits for the customer")
ops, deferred, went = {}, [], []


class Stop(Exception):
    pass


ticks = [0]


def tick():
    ticks[0] += 1
    if ticks[0] == 50 and not went:
        raise Stop()


M.update(rpc=types.SimpleNamespace(defer=deferred.append, dispatcher=lambda: types.SimpleNamespace(
    register=ops.__setitem__)), set_signal=went.append, start_app_channel=lambda: None,
    _park_pump=lambda n: n, _park_offline=lambda e: False, signal_tick=tick,
    request_update_boot=lambda: went.append("boot"))
M["set_signal"] = lambda n, c=None: ops.__setitem__("signal", n)
fit.time.sleep = lambda s: None
try:
    fit.halt(M, None, r)
except Stop:
    pass
check("50 rounds: no restart, signal 'waiting'", not went and ops["signal"] == "waiting")
check("modules.update answers before it restarts", ops["modules.update"]({}, None) == {"restarting": True}
      and not went)
deferred[0]()
check("  ...then one update boot, marked as asked for", went == ["boot"] and nk.store().get("fit_update") == 1)

print("install: optional types kept, reset wipes")
o = noknok_install.manifest_optional({"modules_required": [{"type": "knob"}],
                                      "modules_optional": [{"type": "buzzer"}, {"type": "knob"}, 3]})
check("optional = only in modules_optional", o == ["buzzer"], o)
check("new keys in Conductor._RESET_KEYS", {"unconfirmed", "fit_tried", "fit_update"} <= set(C._RESET_KEYS))
print("\n%s" % ("ALL PASS" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
