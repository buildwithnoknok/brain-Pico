# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev305_hub_visit.py - DEV-305, host Python, no hardware.
#
# A PicoHub in its bootloader has J2 off, and the brain's USB host only sees the modules
# there again after a hard reset (DEV-45). Every place in the OTA pass that puts the hub
# into its bootloader must therefore ask for that hard reset. Real noknok_main
# (_stage1_pass, _bootloader_gate, _need_hard_reset_for_usb); the Conductor is a fake.
#
# Run from the repo root:   python -I tools/test_dev305_hub_visit.py

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m


for name in ("busio", "board", "digitalio", "socketpool", "ssl", "adafruit_requests"):
    stub(name)
stub("microcontroller", nvm=bytearray(4096),
     cpu=types.SimpleNamespace(uid=bytes(range(8)), temperature=25.0))
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=_Any())
stub("adafruit_connection_manager", get_radio_socketpool=lambda r: object(),
     get_radio_ssl_context=lambda r: object())
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")

import noknok_main as nm   # noqa: E402  (real file)

nm.log = lambda *a, **k: None
nm.event = lambda *a, **k: None
usb_configured = True
nm._usb_configured = lambda: usb_configured


class Module:
    def __init__(self, uid, known_bl):
        self.address, self.i2c_bus, self._uid_hex = 0x09, "A", uid
        if known_bl is not None:
            self.bootloader = known_bl


class Conductor:
    def __init__(self, list_attr, mf_key, known_bl=None, fail=False):
        self._FW_GROUPS = ((list_attr, mf_key),)
        self.m = Module("aa", known_bl)
        setattr(self, list_attr, [self.m])
        self.fail = fail

    def by_uid(self, uid):
        return self.m

    def bootloader_version(self, entry):
        if self.fail:
            raise OSError("bootloader did not appear at 0x7E")
        self.m.bootloader = (1, 1, 0, 0, 3)

    def bootloader_layout(self, entry):
        self.bootloader_version(entry)
        return 3

    def flash_protection(self, entry):          # DEV-359: tested in test_stage1_bus.py
        return "off"

    def layout_of(self, bl):
        return bl[4]


# a published stage-1 for a layout nobody here has: the pass reads, never updates
S1 = {9: {"version": "9.0.0", "layout": 9}}
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print("%s  %s" % ("PASS" if ok else "FAIL", name))


def run_pass(c, s1=S1):
    nm._hard_reset_why = None
    nm._stage1_pass(c, s1)
    return nm._hard_reset_why is not None


check("PicoHub version read asks for a hard reset",
      run_pass(Conductor("picohubs", "picohub")), True)
check("... also when the read fails half-way",
      run_pass(Conductor("picohubs", "picohub", fail=True)), True)
check("PicoHub version already known: no visit, no reset",
      run_pass(Conductor("picohubs", "picohub", known_bl=(1, 1, 0, 0, 3))), False)
check("another module's read: no reset",
      run_pass(Conductor("knobs", "knob")), False)

# stage-1 update of the PicoHub (version known and older than the published one)
nm._cache_read = lambda slot: (b"x", {"version": "1.1.0"})
nm._cache_meta = lambda t: {"version": "0.3.1", "layout": 3}
nm._cache_paths = lambda t: ("a", "b")
stub("noknok_fetch", open_cached=lambda *a: b"app")
c = Conductor("picohubs", "picohub", known_bl=(1, 1, 0, 0, 3))
c.stage1_update = lambda *a: {"after": (1, 1, 1, 0, 3), "app_restored": True}
check("PicoHub stage-1 update asks for a hard reset",
      run_pass(c, {3: {"version": "1.1.0", "layout": 3}}), True)

# the layout gate reads the version itself when it is still unknown
nm._hard_reset_why = None
nm._bootloader_gate(Conductor("picohubs", "picohub"),
                    [{"bus": "i2c", "uid": "aa", "type": "picohub"}], 3)
check("layout gate's first read of the PicoHub asks for a hard reset",
      nm._hard_reset_why is not None, True)

usb_configured = False
check("brain without a USB host: no hard reset",
      run_pass(Conductor("picohubs", "picohub")), False)

print("ALL PASS" if not fails else "%d FAILED" % fails)
sys.exit(1 if fails else 0)
