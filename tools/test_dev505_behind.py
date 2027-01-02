# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev505_behind.py - DEV-505, tier S (host Python): a module that cannot be updated no longer keeps the
# brain on its old software. Whole starts of the real noknok_main._main() with the two-slot flash of
# test_dev226_image_step.py (and the web and modules of test_dev396_update.py).
#   old      - old bootloader (rig3, 1 Jan 2027: Knob and LED Button): brain installs, once, number not stored
#   failing  - a flash that keeps failing: brain installs in the first attempt, 3 attempts, then noted
#   silent   - a module that stops answering, and one that was silent before
#   fine     - all modules fine: as before
#   refused  - another major / older than the product's `min`: refused before anything is changed
#   loop     - automatic orders for the same release are not kept, a new release is
#   later    - the module is flashed, swapped or only silent
#   fresh    - a brain flashed by cable (DEV-59 piece 4)
#   handover - DEV-59: the old software saved the record without its signature, the new one asks for it
#   cuts     - power cut at every write
# Run from the repo root:   python -I tools/test_dev505_behind.py
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "test_dev226_image_step.py"), encoding="utf-8").read()
head = src.split("\nprint(\"ok\")", 1)[0]
assert head != src, "harness marker moved"
exec(compile(head, os.path.join(HERE, "test_dev226_image_step.py"), "exec"))
im.RELEASE = "2.0.0"
IMG = "https://example.org/brain.bin"
OLD_BL = "legacy bootloader, needs SWD recovery - not flashing"
L2 = (1, 1, 2, 0, 2)


def vers():
    return {m["type"]: m["ver"] for m in MODS.values()}


def brain():
    return bank.info()[0][1:]


def on_new():
    return brain() == ("noknok-" + NEW, "confirmed")


def go(**mods):
    """Order 2.1.0 with the modules changed: knob={"blocked": ...}. Returns how it ended."""
    start()
    for t, change in mods.items():
        next(m for m in MODS.values() if m["type"] == t).update(change)
    return run()


def behind():
    return no.report()["behind"]


def names():
    return sorted(m["type"] for m in (behind() or {"modules": []})["modules"])


def daily():
    """The brain's own module check, as check_and_flash_modules() does it. Returns the release after it."""
    boot.ns["_image_record"] = None
    specs, boots = boot.ns["_resolve_module_firmware"](Web(), {"knob": {"min": "2.0.0"}, "buzzer": {}, "led_button": {}})
    if specs:
        boot.ns["_store_image_release"]()
    return now("release")


print("old bootloader")
end, n = go(knob={"blocked": OLD_BL})
check("the brain software is installed and confirmed, the product runs", end == "product" and on_new(), (end, brain(), now("orders"), boot.events))
check("  ...the other module is updated, the blocked one is untouched", vers() == {"knob": "2.4.0", "buzzer": "3.7.0"}, vers())
check("  ...the release number is not claimed", now("release") == "2.0.0", now("release"))
check("  ...the module is named, with both versions and why", behind() == {"to": "2.1.0", "modules": [
    {"type": "knob", "uid": "k1", "fw": "2.4.0", "want": "2.5.0", "why": "bootloader"}]}, behind())
check("  ...the order is over after one attempt", "release" not in now("orders") and now("orders")["last"][1] == "dropped"
      and "except knob 2.4.0" in now("orders")["last"][2], now("orders"))
check("  ...the image was downloaded once", ASKED.count(IMG) == 1, ASKED)
k = [run() for _ in range(3)]
check("  ...three more starts: no download, no restart", k == [("product", 1)] * 3 and ASKED.count(IMG) == 1, k)
start()
MODS["l1"] = {"type": "led_button", "bus": "i2c", "ver": "2.2.0", "blocked": OLD_BL}
MODS["k1"]["blocked"] = OLD_BL
nk.store().set("state", {u: {"type": {v: c for c, v in nk.Conductor._TYPE_TO_MF_KEY.items()}[m["type"]], "address": 8} for u, m in MODS.items()})
end, n = run()
check("the case of rig3, two blocked modules: installed, both named", end == "product" and on_new() and names() == ["knob", "led_button"], (end, brain(), behind(), now("orders")))

print("a flash that keeps failing")


def failing(t):
    """`t` refuses every flash, as a module with a bad supply does: needs_update stays."""
    start()
    nk_real = Conductor.firmware_report

    def rep(self, *a, **k):
        out = nk_real(self, *a, **k)
        for r in out:
            if MODS[r["uid"]].get("fails"):
                r["blocked"], r["needs_update"] = None, True
        return out
    Conductor.firmware_report = rep
    next(m for m in MODS.values() if m["type"] == t).update(fails=1, blocked="no flash in this test")
    return nk_real


real = failing("knob")
end, n = run()
check("first attempt: the brain software is installed all the same", end == "product" and on_new(), (end, brain(), now("orders")))
check("  ...the module gets another attempt in an hour", now("orders")["release"]["n"] == 1 and not now("orders")["release"].get("due"), now("orders"))
check("  ...not noted yet", behind() is None, behind())
tries = 1
while later_again() and tries < 9:
    run()
    tries += 1
check("after 3 attempts it is noted, the order is over", tries == 3 and names() == ["knob"] and behind()["modules"][0]["why"] == "failed", (tries, behind(), now("orders")))
check("  ...one brain install in all", ASKED.count(IMG) == 1 and now("release") == "2.0.0", ASKED)
order()
run()
check("ordered again by hand: one attempt, no brain install", "release" not in now("orders") and ASKED.count(IMG) == 1, now("orders"))
MODS["k1"].pop("fails"), MODS["k1"].pop("blocked")
order()
run()
check("the flash works at last: the number is stored, the note is gone", now("release") == "2.1.0" and behind() is None, (now("release"), behind()))
Conductor.firmware_report = real

print("a silent module")
start()


class Flashed(list):
    def append(self, x):
        list.append(self, x)
        if x[0] == "knob":
            MODS["k1"]["gone"] = True


FLASH = Flashed()
end, n = run()
check("it stops answering when it is flashed: the brain software is installed", end == "product" and on_new(), (end, brain(), now("orders")))
FLASH = []
end, n = go(knob={"gone": True})
check("silent from the start: does not hold anything up", end == "product" and on_new() and vers()["buzzer"] == "3.7.0", (end, brain(), now("orders")))
check("  ...judged as not there, as before (release-record.md)", now("release") == "2.1.0" and behind() is None, (now("release"), behind()))
start()
_ex = code
code = compile(open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read().replace(
    "_stuck_modules = []  ", "_stuck_modules = [{'uid': 'k9', 'type': 'knob'}]  "), "noknok_main.py", "exec")
end, n = run()
check("waits in its bootloader: brain installed, no number", end == "product" and on_new() and now("release") == "2.0.0", (end, brain(), now("orders")))
while later_again():
    run()
check("  ...noted after the 3 attempts", names() == ["knob"] and behind()["modules"][0]["why"] == "failed", (behind(), now("orders")))
code = _ex

print("all modules fine")
end, n = go()
check("release stored, nothing noted", end == "product" and on_new() and now("release") == "2.1.0" and behind() is None, (end, now("release"), behind()))

print("refused")


def untouched():
    return not FLASH and brain() == ("noknok-" + OLD, "confirmed") and ASKED.count(IMG) == 0 and now("release") == "2.0.0" and behind() is None


start()
MODS["k1"].update(ver="1.9.0", blocked=OLD_BL)
end, n = run()
check("older than the product's `min`: nothing is changed", end == "product" and untouched() and vers()["buzzer"] == "3.6.0", (end, vers(), brain(), boot.events))
check("  ...reason with module and versions", "knob stays on old firmware 1.9.0" in now("orders")["last"][2] and "needs 2.0.0" in now("orders")["last"][2], now("orders"))
start()
MODS["k1"].update(ver="1.9.0", blocked=OLD_BL)
slot = dict(now("pslot"), opt=["knob"])
nk.store().set("pslot", slot)
end, n = run()
check("  ...an optional module is not held against it", on_new() and names() == ["knob"], (brain(), now("orders")))
start()
MODS["k1"]["blocked"] = OLD_BL
nk.store().delete("release")
im.RELEASE = "1.4.0"
end, n = run()
check("no release, image of another major: nothing is changed", not FLASH and not on_new() and "another major than 1.4.0" in now("orders")["last"][2], (FLASH, now("orders")))
im.RELEASE = None
start()
MODS["k1"]["blocked"] = OLD_BL
nk.store().delete("release")
run()
check("no release and an image without a number: nothing is changed", not FLASH and not on_new() and "than unknown" in now("orders")["last"][2], now("orders"))
im.RELEASE = "2.0.0"
start()
nk.store().delete("release")
run()
check("  ...without a blocked module: as before", on_new() and now("release") == "2.1.0", (brain(), now("orders")))

print("no loop")
go(knob={"blocked": OLD_BL})
nk.store().set("orders", {"tz": 60, "ok": 1800000000})
bad, due = no.change({"release": {"to": "2.1.0", "auto": True}, "checked": 1800000100})
check("automatic order for the same release: answered, not kept", bad is None and not due and "release" not in now("orders")
      and now("orders")["ok"] == 1800000100, now("orders"))
bad, due = no.change({"release": {"to": "2.2.0", "auto": True}})
check("automatic order for a newer release: kept", bad is None and now("orders")["release"]["to"] == "2.2.0", now("orders"))
bad, due = no.change({"release": {"to": "2.1.0", "at": 0}})
check("the customer orders it by hand: taken", bad is None and due, now("orders"))

print("later")
go(knob={"blocked": OLD_BL})
nk.store().set("active", {"i2c": 1, "m": {"k1": [3, "i2c"], "b1": [2, "i2c"]}})
SAVED = bytes(mc.nvm)


def again(**mods):
    bytearray.__setitem__(mc.nvm, slice(None), SAVED)
    nk._store = None
    bytearray.__setitem__(mc.nvm, slice(1, 5), (1800000000).to_bytes(4, "little"))
    MODS.clear()
    MODS.update(k1={"type": "knob", "bus": "i2c", "ver": "2.4.0", "blocked": OLD_BL}, b1={"type": "buzzer", "bus": "i2c", "ver": "3.7.0"})
    boot.ns["_last_ota_check"] = lambda: 1
    hit = []
    boot.ns["_ota_check_again"] = lambda: hit.append(1)
    for u, m in mods.items():
        MODS.pop(u, None) if m is None else MODS.setdefault(u, {"type": "knob", "bus": "i2c"}).update(m)
    return hit


hit = again()
boot.ns["_behind_look"](Conductor())
check("nothing changed: no extra module check", not hit)
check("  ...the daily check asks for the firmware of 2.1.0 and keeps the note", daily() == "2.0.0" and names() == ["knob"]
      and nr.RECORD_URL % "2.1.0" in ASKED, (now("release"), behind()))
hit = again(k1={"ver": "2.5.0"})
boot.ns["_behind_look"](Conductor())
check("flashed with a cable: the module check is due at once", hit == [1])
check("  ...the number is stored, the note is gone", daily() == "2.1.0" and behind() is None, (now("release"), behind()))
hit = again(k1=None)
boot.ns["_behind_look"](Conductor())
check("only silent: no extra check", not hit)
check("  ...and no number", daily() == "2.0.0" and names() == ["knob"], (now("release"), behind()))
hit = again(k1=None, k2={"ver": "2.5.0"})
nk.store().set("active", {"i2c": 1, "m": {"k2": [3, "i2c"], "b1": [2, "i2c"]}})    # the replacement rule (DEV-389)
boot.ns["_behind_look"](Conductor())
check("swapped for a current one: check due, then the number", hit == [1] and daily() == "2.1.0" and behind() is None, (hit, now("release"), behind()))
hit = again(k1=None, k2={"ver": "2.4.0", "blocked": OLD_BL})
nk.store().set("active", {"i2c": 1, "m": {"k2": [3, "i2c"], "b1": [2, "i2c"]}})
check("swapped for one that is as old: that one is noted", daily() == "2.0.0" and behind()["modules"][0]["uid"] == "k2", behind())
real_now, nu.brain_now = nu.brain_now, lambda env: {"platform": "esp32s3", "version": OLD, "circuitpython": "99.0.0"}
again(k1={"ver": "2.5.0"})
check("older brain software put on by cable: the note goes, no number", daily() == "2.0.0" and behind() is None, (now("release"), behind()))
nu.brain_now = real_now
again()
ASKED.clear()
im.RELEASE = "2.2.0"
daily()
check("newer brain software put on by cable: its release counts", nr.RECORD_URL % "2.2.0" in ASKED and nr.RECORD_URL % "2.1.0" not in ASKED, ASKED)
im.RELEASE = "2.0.0"

print("a brain flashed by cable")
for name, mods, want in (("every part matches", {"k1": {"ver": "2.5.0"}}, ("2.1.0", [])), ("one module is blocked", {}, (None, ["knob"]))):
    again(**mods)
    nk.store().delete("release"), nk.store().delete("behind")
    im.RELEASE, ENV["NOKNOK_REQUIRE_SIGNED"] = "2.1.0", 1
    fetch_real = nr.fetch
    nr.fetch = lambda s, number, keep=None: dict(nr.load(WEB[nr.RECORD_URL % number], b"x"), signed=True)
    check_real, nr.check_signature = nr.check_signature, lambda d, s: True
    got = daily()
    nr.fetch, nr.check_signature = fetch_real, check_real
    del ENV["NOKNOK_REQUIRE_SIGNED"]
    im.RELEASE = "2.0.0"
    check("%s: release %s" % (name, want[0] or "stays unknown, the module is named"), (got, names()) == want, (got, behind()))
check("a factory reset keeps the note, like the number", "behind" not in nk.Conductor._RESET_KEYS)

print("the software before this one did not ask for signatures")
import noknok_signed as ns                                                          # noqa: E402


def ns_check(data, sig, kind):
    if sig is None:
        raise ns.SignError("sig_missing", "it is not signed")
    if sig != b"good":
        raise ns.SignError("sig_bad", "the signature is wrong")
    return True


REC = nr.RECORD_URL % "2.1.0"
asks_real, sig_real, keys_real = nk.signed_only, ns.check, ns.update_keys
ns.check, ns.update_keys = ns_check, lambda *a, **k: None
nk.signed_only = lambda: brain()[0] == "noknok-" + NEW          # the old software does not, the new one does
for name, sig, auto in (("ordered by the customer", b"good", 0), ("automatic", b"good", 1), ("a wrong signature", b"bad", 0), ("no signature", None, 0)):
    start()
    WEB.pop(REC + ".sig", None)
    if sig:
        WEB[REC + ".sig"] = sig
    if auto:
        o = nk.store().get("orders")
        o["release"]["auto"], o["auto"] = 1, True
        nk.store().set("orders", o)
    ASKED.clear()
    end, n = run()
    last = now("orders")["last"]
    if sig == b"good":
        check("%s: installed in one go" % name, end == "product" and on_new() and now("release") == "2.1.0" and last[1] == "installed",
              (end, n, brain(), now("release"), now("orders")))
        check("  ...the record twice, the image once", ASKED.count(REC) == 2 and ASKED.count(IMG) == 1, ASKED)
    else:
        check("%s: refused, number not stored, no endless restarts" % name, end == "product" and n < 15 and now("release") == "2.0.0"
              and last[1] == "failed" and now("orders")["release"]["n"] == 1, (end, n, now("release"), now("orders")))
nk.signed_only, ns.check, ns.update_keys = asks_real, sig_real, keys_real
WEB.pop(REC + ".sig", None)

print("bootloader state in the report")
c = nk.Conductor.__new__(nk.Conductor)
c._usb_records = lambda: {"u1": {"bl": [1, 2, 0, 0, 4], "bl_app": "2.3.0"}, "u2": {"bl": None, "bl_app": "2.3.0"}}
c._bl_seen = {"k3": None, "k4": L2}
mod = lambda uid, **k: types.SimpleNamespace(_uid_hex=uid, address=16, firmware_version="2.3.0", **k)
usb = lambda s, v="2.3.0": types.SimpleNamespace(serial=s, _uid_hex=s, firmware_version=v)
for name, m, want in (("current", mod("k1", bootloader=L2), "new"), ("without a version", mod("k1", bootloader=None), "old"),
                      ("before the layout byte", mod("k1", bootloader=(1, 1, 1, 0, 0)), "old"), ("never asked", mod("k1"), "unknown"),
                      ("remembered, old", mod("k3"), "old"), ("remembered, current", mod("k4"), "new"),
                      ("USB 2.0.0", usb("u1"), "new"), ("USB 1.x", usb("u2"), "old"), ("USB never asked", usb("u9"), "unknown"),
                      ("USB flashed elsewhere since", usb("u1", "2.4.0"), "unknown")):
    check("%s: %s" % (name, want), c.bootloader_state(m) == want, c.bootloader_state(m))

print("power cuts")


def prep():
    start()
    MODS["k1"]["blocked"] = OLD_BL


def good(end):
    """Every cut ends with a running product, never with the number, and the note only on the new software."""
    for _ in range(3):
        if later_again():
            end = run()[0]
    return end == "product" and now("release") == "2.0.0" and (on_new() and names() == ["knob"]
                                                                if "release" not in now("orders") else True)


bad, total = [], 0
for s in range(8):
    w = 0
    while True:
        w += 3 if w > 6 else 1          # the many blocks of the image are in test_dev226
        prep()
        for i in range(s):
            boot()
        CUT["at"] = w
        end = boot()
        CUT["at"] = None
        if end != "cut":
            break
        total += 1
        nk._store = None
        bank.written = None
        end, n = run()
        if not good(end):
            bad.append((s, w, end, n, now("orders"), behind(), brain(), now("release")))
check("%d cuts, every one ends in a defined state" % total, total >= 15 and not bad, bad[:2])
shutil.rmtree(root, ignore_errors=True)
print("\n%s (%d failures)" % ("FAIL" if fails else "ALL PASS", fails))
sys.exit(1 if fails else 0)
