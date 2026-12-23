# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_board_profile.py - DEV-320, host Python, no hardware.
#
# The brain-agnostic board profile (software/noknok_board.py) and its users:
#   - board detection from board.board_id + os.uname().machine (Pico 2 W, Pico, S3 DevKitC,
#     S3-Zero, unknown chip)
#   - profile facts per family: USB host backend, setup routes, console, reserved pins
#   - pin_problem(): S3 console pins IO43/IO44 never a bus (aliases too), the S3 USB group
#     must be exactly IO20/IO19, no I2C bus on the S3 USB pins; the Pico has no reserved pins
#   - USB host shim: usb_host_port() (PIO: made once; native: boot.py's port handed back, a
#     refusal explains itself; no usb_host: RuntimeError) and usb_host_at_boot() (native +
#     keys only, never raises)
#   - noknok.pin_config() turns a reserved pin into a problem and switches the group off
#   - noknok_main: hello carries `board`, status carries the board id, the BLE carrier is
#     not even imported on a profile without "ble"
#
# Run from the repo root:   python -I tools/test_board_profile.py

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(HERE, "..", "software")
sys.path.insert(0, SW)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-70s %s %s" % (name, "PASS" if cond else "FAIL", "" if cond else extra))
    if not cond:
        fails += 1


def stub(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


class Pin:
    def __init__(self, n): self.n = n
    def __repr__(self): return "board." + self.n


def make_board(board_id, names, aliases=None):
    b = stub("board", board_id=board_id)
    for n in names:
        setattr(b, n, Pin(n))
    for a, n in (aliases or {}).items():
        setattr(b, a, getattr(b, n))
    return b


PORTS = []


class FakePort:
    refuse = False
    def __init__(self, dp, dm):
        if FakePort.refuse:
            raise RuntimeError("USB in use")
        PORTS.append((dp, dm))


def usb_host_build(present):
    if present:
        stub("usb_host", Port=FakePort)
    else:
        sys.modules["usb_host"] = None       # import usb_host -> ImportError


import gc                                   # noqa: E402 - CircuitPython's gc has these two
gc.mem_free = lambda: 150000
gc.mem_alloc = lambda: 50000
stub("microcontroller", nvm=bytearray(8192), cpu=types.SimpleNamespace(uid=b"\x01\x02"))
import noknok_board as nb                    # noqa: E402

PICO2W = ("raspberry_pi_pico2_w", "Raspberry Pi Pico 2 W with rp2350a")
PICO = ("raspberry_pi_pico", "Raspberry Pi Pico with rp2040")
DEVKITC = ("espressif_esp32s3_devkitc_1_n8r8", "ESP32-S3-DevKitC-1-N8R8 with ESP32S3")
ZERO = ("waveshare_esp32_s3_zero", "Waveshare ESP32-S3-Zero with ESP32S3")
OTHER = ("adafruit_feather_m4", "Adafruit Feather M4 Express with samd51j19")
GP = ["GP%d" % i for i in range(29)]
IO = ["IO%d" % i for i in range(49)]


def on(board_tuple, pins, usb=True, aliases=None):
    """Pretend to run on this board: board module, os.uname, usb_host build; fresh profile."""
    make_board(board_tuple[0], pins, aliases)
    nb.os = types.SimpleNamespace(uname=lambda: types.SimpleNamespace(machine=board_tuple[1]),
                                  getenv=lambda k, d=None: d)
    usb_host_build(usb)
    nb._port = None
    if "noknok" in sys.modules:               # noknok keeps its own `board` reference
        sys.modules["noknok"].board = sys.modules["board"]
    PORTS.clear()
    FakePort.refuse = False
    return nb.profile(refresh=True)


print("DEV-320: board detection + profile")
p = on(PICO2W, GP)
check("Pico 2 W -> board id, family rp2350", p["board"] == "raspberry_pi_pico2_w" and p["family"] == "rp2350", p)
check("Pico 2 W -> USB host pio, setup hotspot only, console usb",
      p["usb_host"] == "pio" and p["setup"] == ("hotspot",) and p["console"] == "usb", p)
check("Pico 2 W -> no reserved console pins, no fixed USB pins",
      p["console_pins"] is None and p["usb_pins"] is None, p)
check("Pico 2 W -> store nvm, nvm size read", p["store"] == "nvm" and p["nvm_bytes"] == 8192, p)
p = on(PICO, GP)
check("Pico (RP2040) -> family rp2040, pio", p["family"] == "rp2040" and p["usb_host"] == "pio", p)
p = on(DEVKITC, IO)
check("S3 DevKitC -> family esp32s3, native host, setup hotspot+ble, console uart",
      p["family"] == "esp32s3" and p["usb_host"] == "native"
      and p["setup"] == ("hotspot", "ble") and p["console"] == "uart", p)
check("S3 DevKitC -> console pins IO43/IO44, USB pins IO20/IO19",
      p["console_pins"] == ("IO43", "IO44") and p["usb_pins"] == ("IO20", "IO19"), p)
p = on(ZERO, IO)
check("S3-Zero -> same family facts as the DevKitC, own board id",
      p["board"] == "waveshare_esp32_s3_zero" and p["family"] == "esp32s3" and p["usb_host"] == "native", p)
p = on(DEVKITC, IO, usb=False)
check("S3 on a build without usb_host -> usb_host None", p["usb_host"] is None, p)
p = on(OTHER, ["D1", "D2"])
check("unknown chip with usb_host -> generic backend, hotspot, usb console",
      p["family"] == "samd51j19" and p["usb_host"] == "generic" and p["console"] == "usb", p)
p = on(OTHER, ["D1", "D2"], usb=False)
check("unknown chip without usb_host -> None", p["usb_host"] is None, p)
s = (on(PICO2W, GP), nb.summary())[1]
check("summary(): id, family, usb_host, setup list, console, heap",
      s["id"] == "raspberry_pi_pico2_w" and s["family"] == "rp2350" and s["usb_host"] == "pio"
      and s["setup"] == ["hotspot"] and s["console"] == "usb" and s.get("heap") == 200000, s)
on(DEVKITC, IO)
check("describe() names board, family, host, setup, console pins",
      nb.describe() == "espressif_esp32s3_devkitc_1_n8r8 (esp32s3): USB host native, "
                       "setup hotspot+ble, console uart IO43/IO44", nb.describe())

print("\nDEV-320: reserved pins (pin_problem)")
on(PICO2W, GP)
check("Pico: I2C on GP0/GP1 is fine (PIO pins are a free choice)", nb.pin_problem("i2c_a", ("GP0", "GP1"), "I2C bus A") is None)
check("Pico: USB on GP0/GP1 is fine", nb.pin_problem("usb", ("GP0", "GP1"), "USB host port") is None)
on(DEVKITC, IO, aliases={"TX": "IO43", "RX": "IO44"})
check("S3: I2C bus A on IO8/IO9 is fine", nb.pin_problem("i2c_a", ("IO8", "IO9"), "I2C bus A") is None)
w = nb.pin_problem("i2c_b", ("IO43", "IO7"), "I2C bus B")
check("S3: I2C bus B on IO43 -> refused, names the console pin", w is not None and "IO43" in w and "console" in w, w)
w = nb.pin_problem("i2c_a", ("TX", "IO7"), "I2C bus A")
check("S3: alias board.TX (= IO43) -> refused too", w is not None and "console" in w, w)
w = nb.pin_problem("i2c_a", ("IO19", "IO7"), "I2C bus A")
check("S3: I2C on IO19 (USB D-) -> refused", w is not None and "USB port" in w, w)
check("S3: USB group IO20/IO19 -> fine", nb.pin_problem("usb", ("IO20", "IO19"), "USB host port") is None)
w = nb.pin_problem("usb", ("IO19", "IO20"), "USB host port")
check("S3: USB group swapped IO19/IO20 -> refused, says D+ IO20 / D- IO19", w is not None and "D+ IO20" in w, w)
w = nb.pin_problem("usb", ("IO4", "IO5"), "USB host port")
check("S3: USB group on IO4/IO5 -> refused (native pins are fixed)", w is not None, w)
on(DEVKITC, IO, usb=False)
check("S3 build without usb_host: USB pins are not checked (no host anyway)",
      nb.pin_problem("usb", ("IO4", "IO5"), "USB host port") is None)

print("\nDEV-320: USB host shim")
on(PICO2W, GP)
import board                                 # noqa: E402 - the stub on() just made
port = nb.usb_host_port(board.GP0, board.GP1)
check("pio: usb_host_port() makes the Port", len(PORTS) == 1 and PORTS[0][0].n == "GP0", PORTS)
check("pio: second call returns the same Port, no second Port",
      nb.usb_host_port(board.GP0, board.GP1) is port and len(PORTS) == 1, PORTS)
check("pio: usb_host_at_boot() does nothing (Pico makes its port in code.py)",
      nb.usb_host_at_boot(env=lambda k: {"NOKNOK_USB_DP": "GP0", "NOKNOK_USB_DM": "GP1"}.get(k),
                          out=lambda *a: None) is False and len(PORTS) == 1)
on(DEVKITC, IO)
import board                                 # noqa: E402,F811
nb.usb_host_port(board.IO20, board.IO19)
check("native: usb_host_port() gets the port (boot.py's, handed back)", len(PORTS) == 1)
on(DEVKITC, IO)
import board                                 # noqa: E402,F811
FakePort.refuse = True
try:
    nb.usb_host_port(board.IO20, board.IO19)
    check("native, refused: RuntimeError that says to set the keys and restart", False)
except RuntimeError as e:
    check("native, refused: RuntimeError that says to set the keys and restart",
          "boot.py" in str(e) and "NOKNOK_USB_DP" in str(e), str(e))
on(DEVKITC, IO, usb=False)
try:
    nb.usb_host_port(None, None)
    check("no usb_host in the build -> RuntimeError", False)
except RuntimeError as e:
    check("no usb_host in the build -> RuntimeError", "no USB host" in str(e), str(e))

lines = []
keys = {"NOKNOK_USB_DP": "IO20", "NOKNOK_USB_DM": "IO19"}
on(DEVKITC, IO)
r = nb.usb_host_at_boot(env=keys.get, out=lambda *a: lines.append(" ".join(str(x) for x in a)))
check("native + keys: usb_host_at_boot() makes the host, True, one constant line",
      r is True and len(PORTS) == 1 and lines == ["noknok boot: USB port is a host (NOKNOK_USB_DP/DM set), "
                                                   "no USB drive or USB console"], (r, PORTS, lines))
on(DEVKITC, IO)
check("native, no keys -> False, no Port", nb.usb_host_at_boot(env={}.get, out=lambda *a: None) is False and not PORTS)
on(DEVKITC, IO)
lines.clear()
r = nb.usb_host_at_boot(env={"NOKNOK_USB_DP": "IO4", "NOKNOK_USB_DM": "IO5"}.get,
                        out=lambda *a: lines.append(" ".join(str(x) for x in a)))
check("native, wrong pins -> False, no Port, stays a device (says why)",
      r is False and not PORTS and "stays a device" in lines[0], (r, lines))
on(DEVKITC, IO)
FakePort.refuse = True
lines.clear()
r = nb.usb_host_at_boot(env=keys.get, out=lambda *a: lines.append(" ".join(str(x) for x in a)))
check("native, Port() raises -> False, never raises, stays a device", r is False and "stays a device" in lines[0], lines)
on(ZERO, IO, usb=False)
check("S3 build without usb_host -> False", nb.usb_host_at_boot(env=keys.get, out=lambda *a: None) is False)

print("\nDEV-320: noknok.pin_config() uses the profile")
on(DEVKITC, IO, aliases={"TX": "IO43"})
for n in ("busio", "digitalio"):
    stub(n)
import noknok as nk                          # noqa: E402
check("noknok imported the board module", nk._board is nb)
ENV = {}
nk.env = lambda k, d=None: ENV.get(k, d)


class _St:
    def get(self, k, d=None): return None
    def set(self, k, v): return True


nk.store = lambda: _St()
ENV.update({"NOKNOK_I2C_SDA": "IO8", "NOKNOK_I2C_SCL": "IO9",
            "NOKNOK_I2C_B_SDA": "IO43", "NOKNOK_I2C_B_SCL": "IO7",
            "NOKNOK_USB_DP": "IO20", "NOKNOK_USB_DM": "IO19"})
cfg = nk.pin_config(refresh=True)
check("S3: bus A IO8/IO9 on, USB IO20/IO19 on",
      cfg["i2c_a"] == ("IO8", "IO9") and cfg["usb"] == ("IO20", "IO19"), cfg)
check("S3: bus B on the console pin -> off, problem names IO43",
      cfg["i2c_b"] is None and any("IO43" in p and "console" in p for p in cfg["problems"]), cfg)
ENV.update({"NOKNOK_I2C_B_SDA": "IO5", "NOKNOK_I2C_B_SCL": "IO6"})
cfg = nk.pin_config(refresh=True)
check("S3: bus B on IO5/IO6 -> on, no problems", cfg["i2c_b"] == ("IO5", "IO6") and not cfg["problems"], cfg)
on(PICO2W, GP)
ENV.clear()
ENV.update({"NOKNOK_I2C_SDA": "GP10", "NOKNOK_I2C_SCL": "GP11", "NOKNOK_I2C_B_SDA": "GP20",
            "NOKNOK_I2C_B_SCL": "GP21", "NOKNOK_USB_DP": "GP0", "NOKNOK_USB_DM": "GP1"})
cfg = nk.pin_config(refresh=True)
check("Pico 2 W (PicoHub pins): unchanged, all three groups on, no problems",
      cfg["i2c_a"] == ("GP10", "GP11") and cfg["i2c_b"] == ("GP20", "GP21")
      and cfg["usb"] == ("GP0", "GP1") and not cfg["problems"], cfg)

print("\nDEV-320: noknok_main (hello, status, BLE gate)")


class _Any:
    def __init__(self, *a, **k): pass
    def __call__(self, *a, **k): return _Any()
    def __getattr__(self, n): return _Any()


class Radio:
    ap_active = False
    connected = False
    ipv4_address = None


for n in ("socketpool", "ssl", "adafruit_requests"):
    stub(n)
stub("supervisor", reload=lambda: None, runtime=_Any())
stub("wifi", radio=Radio())
stub("adafruit_connection_manager")
stub("adafruit_httpserver", Server=_Any, Request=_Any, Response=_Any, POST="POST")
src = open(os.path.join(SW, "noknok_main.py"), encoding="utf-8").read().rstrip()
ns = {"__name__": "code_under_test"}
exec(compile(src, "noknok_main.py", "exec"), ns)
ns["log"] = lambda msg: None
ns["load_wifi_credentials"] = lambda: None
ns["nk"].pin_config = lambda: {"i2c_a": ("GP10", "GP11"), "i2c_b": None, "usb": ("GP0", "GP1"),
                               "source": "settings", "problems": []}
on(PICO2W, GP)
h = ns["_h_hello"]({}, {})
check("hello.board = summary (id raspberry_pi_pico2_w, pio, hotspot)",
      isinstance(h.get("board"), dict) and h["board"]["id"] == "raspberry_pi_pico2_w"
      and h["board"]["usb_host"] == "pio" and h["board"]["setup"] == ["hotspot"], h.get("board"))
check("hello.capabilities unchanged on the Pico (i2c, usb_host)", h["capabilities"] == ["i2c", "usb_host", "files"], h["capabilities"])
ns["nk"].conductor = lambda: None
ns["nk"].store = lambda: types.SimpleNamespace(backend="nvm", get=lambda k: None)
ns["nk"].usb_drive_visible = lambda: False
ns["events"] = lambda: []
ns["_crash_count"] = lambda: 0
st = ns["_h_status"]({}, {})
check("status.board = the board id", st.get("board") == "raspberry_pi_pico2_w", st.get("board"))
sys.modules.pop("noknok_ble", None)
sys.modules["noknok_ble"] = None             # importing it would raise: proves it is not imported
ns["nk"].env = lambda k, d=None: d
ns["_ble"] = None
ns["_start_ble_setup"]()
check("Pico profile (no ble): BLE carrier not started, noknok_ble not imported", ns["_ble"] is None)
on(DEVKITC, IO)
h = ns["_h_hello"]({}, {})
check("hello.board on the S3: native host, setup hotspot+ble, console uart",
      h["board"]["usb_host"] == "native" and h["board"]["setup"] == ["hotspot", "ble"]
      and h["board"]["console"] == "uart", h["board"])
check("boot log line names the board", ns["_board_line"]().startswith("espressif_esp32s3_devkitc_1_n8r8 (esp32s3)"))

print("\nDEV-324: setup routes (hello.setup.routes, NOKNOK_HOTSPOT test switch)")
SET = {}
ns["nk"].env = lambda k, d=None: SET.get(k, d)


def routes():
    return ns["_h_hello"]({}, {})["setup"]["routes"]


ns["_hotspot_up"] = None
ns["_ble"] = None
check("S3, not in setup mode: routes hotspot+ble", routes() == ["hotspot", "ble"], routes())
SET["NOKNOK_BLE"] = "0"
check("S3, NOKNOK_BLE=0: routes hotspot", routes() == ["hotspot"], routes())
SET.clear(); SET["NOKNOK_HOTSPOT"] = "0"
check("S3, NOKNOK_HOTSPOT=0: routes ble", routes() == ["ble"], routes())
SET["NOKNOK_BLE"] = "0"
check("S3, both switches 0: never empty, hotspot", routes() == ["hotspot"], routes())
SET.clear()
on(PICO2W, GP)
check("Pico 2 W: routes hotspot", routes() == ["hotspot"], routes())
SET["NOKNOK_HOTSPOT"] = "0"
check("Pico 2 W, NOKNOK_HOTSPOT=0: still hotspot (no BLE there)", routes() == ["hotspot"], routes())
SET.clear()
on(DEVKITC, IO)
ns["_hotspot_up"], ns["_ble"] = True, object()
check("S3 setup mode, both running: hotspot+ble", routes() == ["hotspot", "ble"], routes())
ns["_hotspot_up"] = False
check("S3 setup mode, BLE only: ble", routes() == ["ble"], routes())
ns["_hotspot_up"], ns["_ble"] = True, None
check("S3 setup mode, BLE failed: hotspot", routes() == ["hotspot"], routes())

# provision in BLE-only setup mode must take the SETUP path (hotspot down, not a product switch)
ns["_hotspot_up"], ns["_ble"] = False, object()
ns["wifi"].radio.ap_active = False
ns["_scan_cache"] = None
ns["pending"]["ready"] = False
r = ns["_do_provision"]("HomeNet", "pw", None, None, None,
                       manifest_url="https://raw.githubusercontent.com/buildwithnoknok/poc/main/manifests/p.json")
check("BLE-only setup mode: provision accepted as setup (mode setup)",
      r.get("accepted") is True and r.get("mode") == "setup" and ns["pending"]["ready"], r)
ns["pending"]["ready"] = False


# run_ap_provisioning: which carriers start (one loop pass, stopped at the first service call)
class _Stop(Exception):
    pass


calls = []
ns["wifi"].radio.start_ap = lambda **k: calls.append("start_ap")
ns["wifi"].radio.ipv4_address_ap = "192.168.4.1"
ns["socketpool"].SocketPool = lambda r: None
ns["rpc"].start_http = lambda pool, port, logfn: types.SimpleNamespace(server=None)
ns["register_routes"] = lambda s: calls.append("http")
ns["register_ops"] = lambda: None
ns["_scan_before_ap"] = lambda: None
ns["_free_tls_room"] = lambda: None
ble_ok = [True]


def _fake_ble():
    if ns["_ble"] is None and ns["_ble_wanted"]() and ble_ok[0]:
        ns["_ble"] = object()
        calls.append("ble")


def _stop_serve():
    raise _Stop()


ns["_start_ble_setup"] = _fake_ble
ns["_serve_setup"] = _stop_serve


def run_setup():
    del calls[:]
    ns["_ble"] = None
    ns["_hotspot_up"] = None
    try:
        ns["run_ap_provisioning"]()
    except _Stop:
        pass
    return list(calls), ns["_setup_routes"]()


c, rt = run_setup()
check("setup mode default on S3: hotspot AND ble start together", "start_ap" in c and "ble" in c
      and rt == ["hotspot", "ble"], (c, rt))
SET["NOKNOK_HOTSPOT"] = "0"
c, rt = run_setup()
check("NOKNOK_HOTSPOT=0: no hotspot, no HTTP, BLE only", "start_ap" not in c and "http" not in c
      and rt == ["ble"], (c, rt))
ble_ok[0] = False
c, rt = run_setup()
check("NOKNOK_HOTSPOT=0 but BLE fails: hotspot starts anyway", "start_ap" in c and rt == ["hotspot"], (c, rt))
ble_ok[0] = True
SET.clear()
on(PICO2W, GP)
c, rt = run_setup()
check("Pico setup mode: hotspot only, no BLE", "start_ap" in c and "ble" not in c and rt == ["hotspot"], (c, rt))

print("\n%s: %d failure(s)" % ("PASS" if not fails else "FAIL", fails))
sys.exit(1 if fails else 0)
