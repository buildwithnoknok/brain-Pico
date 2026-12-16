# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev385_usb_owner.py - DEV-385, tier S (host Python, no hardware).
# Models CircuitPython 11's usb.core: every Device object opens its endpoints
# lazily, TinyUSB keeps ONE endpoint entry per (address, endpoint), and the
# finaliser / deinit() of any Device object closes the entries IT opened - also
# under a newer Device object for the same module ("no endpoint 0x02").
# noknok_usb 1.10 must keep one owner per module and deinit old ones before a
# new one opens anything, so a GC of dropped objects never kills the live one.
#
# Run from the repo root:   python -I tools/test_dev385_usb_owner.py

import os, sys, types, gc

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))

fails = 0
def check(name, cond):
    global fails
    print("  %-66s %s" % (name, "PASS" if cond else "FAIL"))
    if not cond:
        fails += 1

def stub(name, **attrs):
    m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules[name] = m; return m

class USBError(Exception): pass

OPEN = set()        # TinyUSB's endpoint table: (addr, ep)
ADDR = 1

class Device:
    idVendor = 0x1209; idProduct = 0x4E4E; serial_number = "CDABD8F333"
    def __init__(self):
        self.addr = ADDR; self.mine = set(); self.dead = False
    def set_configuration(self): pass
    def _ep(self, ep):
        if self.dead: raise ValueError("deinited")
        if ep not in self.mine:
            self.mine.add(ep); OPEN.add((self.addr, ep))
        if (self.addr, ep) not in OPEN:
            raise USBError("no endpoint 0x%02x" % ep)
    def write(self, ep, data, timeout=0):
        self._ep(ep); self._last = bytes(data)
    def read(self, ep, buf, timeout=0):
        self._ep(ep)
        r = {0xF0: b"NN\x06", 0xB1: b"\x01\x02\x02\x02"}.get(self._last[0], b"")
        buf[:len(r)] = r; return len(r)
    def deinit(self):
        if not self.dead:
            for ep in self.mine: OPEN.discard((self.addr, ep))
            self.dead = True
    __del__ = deinit            # the CP 11 finaliser

usb = stub("usb"); core = stub("usb.core", USBError=USBError,
                               find=lambda find_all=True: [Device()])
usb.core = core
stub("usb_host"); stub("board")
import noknok_usb as nu
nu._USB_OK = True
nu.time.sleep = lambda s: None
nu._print = lambda *a, **k: None
nu._host_port = object()

print("1. a second discover() (product start) keeps the first one working")
m1 = nu.discover(settle_sec=0, max_sec=1)[0][2]
m2 = nu.discover(settle_sec=0, max_sec=1)[0][2]
gc.collect()
check("product's driver: send OK after GC", m2._send(b"\x01\x10\x20\x30") is True)
check("Conductor's old driver: send OK too (shares the Device)", m1._send(b"\x00") is True)
check("no failed transfer counted", m2.usb_stats()["errors"] == 0)

print("2. reconnect after a drop: GC of the dropped Device does not kill the new one")
OPEN.clear()                        # module reset: all its endpoints gone
for _ in range(2):
    m2._send(b"\x00")               # fails, retries, re-finds
gc.collect()
check("module is back", m2.present and m2.usb_stats()["reconnects"] >= 1)
check("send OK after GC", m2._send(b"\x00") is True)
check("still OK on the next GC", (gc.collect() or True) and m2._send(b"\x00") is True)

print("3. a probed Device that is not kept is deinit()ed at once")
d = Device(); nu._claim("x", d); nu._release("x", d)
check("released Device closed and forgotten", d.dead and nu._owner("x") is None)

print("\n%s (%d failure(s))" % ("ALL PASS" if not fails else "FAILED", fails))
sys.exit(1 if fails else 0)
