#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2027 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# station.py - DEV-348: gives a Pico 2 W brain its own setup code and makes the label for it.
# A person runs it on a PC, in a normal PowerShell or terminal window. How to: README.md here.
#
#   python station.py --printer ADDRESS    Brother QL-720NW on the network, DK-11209 labels (remembered)
#   python station.py --picture FOLDER     no printer: the label as a picture (a maker's own brain)
#   python station.py --sample             only a TEST label (with --printer: printed), no brain needed
#
# Rules this file keeps (host test: tools/test_dev348_station.py):
#   - A code is only in this program's memory, in the brain and on the label. Never on the screen, in
#     a file (except --picture), in the log or in an error text.
#   - It NEVER writes a -wipe image. Every image is read first: one that touches the Store, where the
#     brain keeps its code, is refused whatever its name is. So no board can lose a code by being
#     plugged in, also not one this program knows nothing about yet.
#   - A code that is already there is replaced only after the operator typed the brain's own name.
#   - Labels are printed only after the brain said that it uses this code.
#   - It does not run inside an AI agent's session, except with --test (a fixed, public code).

import argparse
import contextlib
import csv
import hashlib
import io
import json
import os
import re
import secrets
import struct
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import label                                      # noqa: E402

ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"      # no look-alikes; the app knows the same letters
TEST_CODE = "TESTTEST22"                          # public on purpose
HOME = os.path.join(os.path.expanduser("~"), "noknok", "setup-labels")
RELEASES = "https://github.com/buildwithnoknok/brain-Pico/releases/download/%s/%s"
PUBLISHED = os.path.join(HERE, "..", "image", "published.json")
NORMAL = "noknok-brain-recovery.uf2"              # the normal image: keeps the Store
USB_ID = (0x239A, 0x8162)                         # CircuitPython on a Pico 2 W
RP2350 = 0xE48BFF57                               # UF2 family "absolute", what our images use
STORE_AREAS = ((0x103A1000, 0x103A3000),          # two-slot image: the code's own sector (DEV-507) and the Store
               (0x10180000, 0x10181000))          # the Store of the older one-copy image


class Stop(Exception):
    """Ends the work on this board with a text for the operator."""


# ---- the image ------------------------------------------------------------------------------------
def check_image(data):
    """Refuse everything that is not a normal brain image. Reads the content, not the name."""
    if len(data) < 512 or len(data) % 512:
        raise Stop("This is not a complete image file.")
    for at in range(0, len(data), 512):
        m0, m1, flags, addr, size, _, _, family = struct.unpack_from("<8I", data, at)
        if (m0, m1) != (0x0A324655, 0x9E5D5157) or family != RP2350 or not flags & 0x2000:
            raise Stop("This is not an image for the Pico 2 W.")
        for lo, hi in STORE_AREAS:
            if addr < hi and addr + size > lo:
                raise Stop("REFUSED: this is a -wipe image. It can erase the setup code of a brain that "
                           "already has a label. Use the normal image.")


def published():
    """(tag, entry) of the newest normal Pico 2 W image in the repo's list."""
    with open(PUBLISHED, encoding="utf-8") as f:
        for e in json.load(f)["downloads"]:
            if e["platform"] == "pico2w" and NORMAL in e["files"]:
                return e
    raise Stop("No released brain image in tools/image/published.json.")


def get_image(path=None, test=False, home=HOME):
    """(bytes, version). Released images only, by checksum; --test also takes an unreleased one."""
    e = published()
    if path:
        with open(path, "rb") as f:
            data = f.read()
    else:
        keep = os.path.join(home, "brain-%s.uf2" % e["version"])
        data = b""
        if os.path.exists(keep):
            with open(keep, "rb") as f:
                data = f.read()
        if hashlib.sha256(data).hexdigest() != e["sha256"]:
            print("Downloading the brain image %s ..." % e["version"])
            with urllib.request.urlopen(RELEASES % (e["tag"], NORMAL), timeout=60) as r:
                data = r.read(8 << 20)
            os.makedirs(home, exist_ok=True)
            if hashlib.sha256(data).hexdigest() == e["sha256"]:
                with open(keep, "wb") as f:
                    f.write(data)
    check_image(data)
    if hashlib.sha256(data).hexdigest() == e["sha256"]:
        return data, e["version"]
    if test and path:
        return data, None
    raise Stop("The image is not the released one (wrong checksum). Nothing was written.")


# ---- programs that run on the brain. They answer in lines "@key value", never with a code ----------
# A used brain has its WiFi and its paired phones twice: in the Store and in this file (DEV-457).
WIFI_FILES = ("/data/wifi.json", "/wifi.json")

ABOUT = '''
import microcontroller
name = image = state = "?"
code, used = "?", 0
try:
    import dualbank
    state = dualbank.info()[0][2]
except Exception:
    pass
try:
    import noknok as nk, noknok_secret as sec, noknok_rpc as rpc
    name = "noknok-setup-" + rpc.device_name()[len("noknok-"):]
    try:
        import noknok_image
        image = noknok_image.VERSION
    except ImportError:
        pass
    st = nk.store()
    e, k = nk.env("NOKNOK_SETUP_CODE"), st.get(sec.CODE_KEY)
    c = str(k if e is None else e).strip() if (e or k) else ""
    code = "none" if not c else "test" if c == %(test)r else "own"
    used = int(bool(st.get("wifi") or st.get("pair") or any(nk.read_json(f) for f in %(wifi)r)))
except Exception as x:
    print("@problem", type(x).__name__)
print("@name", name)
print("@image", image)
print("@state", state)
print("@code", code)
print("@used", used)
'''

# CODE None = the code the brain already has. It is written to every place: an image replaces
# settings.toml, the Store alone can be lost in a power cut, and only the own sector survives a -wipe file.
WRITE = '''
import microcontroller, noknok as nk, noknok_secret as sec
KEY = "NOKNOK_SETUP_CODE"
code = %(code)r
if code is None:
    code = nk.store().get(sec.CODE_KEY) or nk.env(KEY)
if %(clear)r:
    nk.remove(*nk.Conductor._RESET_FILES)      # what a factory reset deletes; files first, a cut keeps the code
    if any(nk.read_json(f) for f in %(wifi)r):
        raise OSError("files not deleted")
    microcontroller.nvm[0:4096] = bytes([255]) * 4096
    nk._store = None
with open("/settings.toml") as f:
    old = f.read()
keep = [x for x in old.rstrip("\\n").split("\\n") if x.split("=")[0].strip() != KEY]
new = "\\n".join(keep + ['%%s = "%%s"' %% (KEY, code)]) + "\\n"
if new != old:
    nk.write_atomic("/settings.toml", new)
if nk.store().get(sec.CODE_KEY) != code:
    nk.store().set(sec.CODE_KEY, code)
if code and hasattr(sec, "keep_code"):         # DEV-507: the sector that survives a -wipe file
    sec.keep_code(code)
print("@wrote", int(bool(code)))
'''

MATCH = '''
import noknok as nk, noknok_secret as sec
code = %(code)r
e, k = nk.env("NOKNOK_SETUP_CODE"), nk.store().get(sec.CODE_KEY)
s = k                                          # the own sector; older software and other boards have none
try:
    import noknok_keep
    s = sec.kept_code()
except ImportError:
    pass
print("@match", int(bool(k) and e == k == s and (code is None or k == code)))
'''

TO_LOADER = "import microcontroller as m\nm.on_next_reset(m.RunMode.UF2)\nm.reset()\n"
RESTART = "import microcontroller as m\nm.reset()\n"


# ---- the hardware ---------------------------------------------------------------------------------
class Usb:
    """The Pico on this computer: its console and, in loader mode, its drive."""

    def __init__(self, port=None):
        self.fixed = port                 # --test only: one board by its port
        self.serial = None                # the board being worked on, once its console was seen

    def consoles(self):
        if self.fixed:
            return [(self.fixed, None)] if os.path.exists(self.fixed) else []
        from serial.tools import list_ports
        seen = {}
        for p in list_ports.comports():
            if (p.vid, p.pid) == USB_ID and self.serial in (None, p.serial_number):
                seen.setdefault(p.serial_number, p.device)
        return [(dev, sn) for sn, dev in seen.items()]

    def drives(self):
        roots = ["%s:\\" % c for c in "DEFGHIJKLMNOPQRSTUVWXYZ"] if os.name == "nt" else \
            [os.path.join(d, n) for d in ("/Volumes", "/media/%s" % os.environ.get("USER", ""))
             if os.path.isdir(d) for n in os.listdir(d)]
        found = []
        for r in roots:
            try:
                with open(os.path.join(r, "INFO_UF2.TXT")) as f:
                    if "RP2350" in f.read():
                        found.append(r)
            except OSError:
                pass
        return found

    def copy(self, drive, data):
        """The drive goes away as soon as the last byte is there, so an error at the end is normal.
        Whether it worked is asked from the brain afterwards."""
        try:
            with open(os.path.join(drive, "noknok.uf2"), "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            pass

    def _open(self):
        import pico
        hits = self.consoles()
        if len(hits) != 1:
            raise OSError("no single console")
        return pico.Pico(hits[0][0])

    def run(self, program, answer=True):
        """Run a program on the brain. Returns its "@key value" lines. What the board prints is never
        shown: it stays in this function."""
        last = "no answer"
        for _ in range(5):
            p = None
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    p = self._open()
                    p.enter_raw()
                    if not answer:
                        p.ser.write(program.encode() + b"\x04")
                        p.ser.flush()
                        time.sleep(0.3)
                        return {}
                    out, err = p.exec_raw(program, echo=False, timeout=60)
                if err:
                    raise Stop("The brain reported an error (%s)." % err.decode("utf-8", "replace")
                               .strip().split("\n")[-1].split(":")[0][:40])
                return dict(x[1:].split(" ", 1) for x in out.decode("utf-8", "replace").split("\r\n")
                            if x.startswith("@") and " " in x)
            except (OSError, TimeoutError) as e:          # serial errors are OSErrors: it was restarting
                last = type(e).__name__
                time.sleep(2)
            finally:
                with contextlib.suppress(Exception):
                    p.ser.close()
        raise Stop("The brain does not answer on USB (%s)." % last)

    def gone(self, limit=10):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if not self.consoles():
                return True
            time.sleep(0.1)
        return False

    def hotspot(self, limit):
        """Listen, without stopping the brain, until it says that its hotspot is open.
        (name, needs a code) or None."""
        end = time.monotonic() + limit
        text = b""
        while time.monotonic() < end:
            s = None
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    s = self._open().ser
                while time.monotonic() < end:
                    text = (text + s.read(200))[-4000:]
                    m = re.search(rb"Hotspot started: '([^']+)' \((setup code needed|open)\)", text)
                    if m:
                        return m.group(1).decode(), m.group(2) != b"open"
            except (OSError, TimeoutError):
                time.sleep(0.5)
            finally:
                with contextlib.suppress(Exception):
                    s.close()
        return None


# ---- the station ----------------------------------------------------------------------------------
class Station:
    def __init__(self, usb, image, version, make_label, log, test=False, ask=input, say=print,
                 skip_flash=False, ask_copies=True):
        self.ask_copies = ask_copies
        self.usb, self.image, self.version = usb, image, version
        self.make_label, self.log = make_label, log
        self.test, self.ask, self.say, self.skip_flash = test, ask, say, skip_flash
        self._code = None                      # the only place on the PC where a code lives

    def hide(self, text):
        return str(text).replace(self._code, "***") if self._code else str(text)

    def choose(self, question, answers):
        while True:
            a = self.ask(question + " ").strip().lower()
            if a in answers:
                return a
            self.say("Please type one of: %s" % ", ".join(answers))

    def wait_board(self):
        self.say("\nPlug in ONE Pico 2 W (do not press its button).")
        while True:
            c, d = self.usb.consoles(), self.usb.drives()
            if len(c) + len(d) > 1:
                raise Stop("More than one Pico is plugged in. Leave only one in. Nothing was written.")
            if c:
                self.usb.serial = c[0][1]
                return None
            if d:
                return d[0]
            time.sleep(0.5)

    def flash(self, drive):
        """Put the normal image on the board. Safe for every board: it never touches the Store."""
        check_image(self.image)                # again, right before the write
        before = None
        if drive is None:
            before = self.usb.run(ABOUT % {"test": TEST_CODE, "wifi": WIFI_FILES})
            self.usb.run(TO_LOADER, answer=False)
            end = time.monotonic() + 30
            while not drive:
                if time.monotonic() > end:
                    raise Stop("The Pico did not open its drive. Unplug it, hold BOOTSEL, plug it in and start again.")
                time.sleep(0.5)
                hits = self.usb.drives()
                if len(hits) > 1:
                    raise Stop("More than one Pico is plugged in. Leave only one in.")
                drive = hits[0] if hits else None
        self.say("Writing the brain software %s ..." % (self.version or "(test image)"))
        self.usb.copy(drive, self.image)
        self.say("First start of the brain, this takes up to 90 seconds. Do not unplug it.")
        # A fresh image must prove itself in its first minute. Interrupting it earlier would undo it.
        self.usb.hotspot(80)
        time.sleep(5)
        return before

    def about(self):
        a = self.usb.run(ABOUT % {"test": TEST_CODE, "wifi": WIFI_FILES})
        if "problem" in a or not re.match(r"^noknok-setup-[0-9a-f]{4}$", a.get("name", "")):
            raise Stop("This board does not run the noknok brain software.")
        if a["state"] not in ("confirmed", "?"):
            raise Stop("The new software has not finished its first start. Unplug the Pico, wait 10 seconds, start again.")
        if not self.skip_flash and self.version and a["image"] != self.version:
            raise Stop("The brain runs software %s, not %s. Nothing else was changed." % (a["image"], self.version))
        return a

    def confirm_new(self, name, why):
        short = name[-4:]
        self.say(why)
        self.say("This erases its WiFi, its paired phones, its product and its old code. Old labels stop working.")
        if self.ask("To go on, type the brain's name (%s). Anything else stops: " % short).strip().lower() != short:
            raise Stop("Stopped. The brain keeps what it had.")

    def board(self):
        """One Pico from start to label. Returns the line for the log."""
        drive = self.wait_board()
        before = None if self.skip_flash else self.flash(drive)
        a = self.about()
        name = a["name"]
        self.say("This is %s." % name)
        if before and before.get("code") == "own" and a["code"] != "own":
            raise Stop("%s had a setup code before and has none now. Its label is no longer valid. Note this, "
                       "then start again to make a new code." % name)
        clear = False
        if a["code"] == "own":
            self.say("It already has a setup code.")
            if self.choose("Does this device have its own label, and can you read it? (yes/no)", ("yes", "no")) == "yes":
                return self.keep(name)
            self.confirm_new(name, "%s gets a NEW code." % name)
            clear = True
        elif a["used"] == "1":
            self.confirm_new(name, "%s was used before, but it has no label code." % name)
            clear = True
        return self.new(name, clear)

    def restart(self):
        self.usb.run(RESTART, answer=False)
        self.usb.gone()

    def keep(self, name):
        self.usb.run(WRITE % {"code": None, "clear": False, "wifi": WIFI_FILES})
        self.restart()
        if self.usb.run(MATCH % {"code": None}).get("match") != "1":
            raise Stop("%s could not confirm its code. Start again." % name)
        self.restart()
        self.say("OK: %s keeps its code. Its label stays valid, nothing is printed." % name)
        return name, "kept"

    def new(self, name, clear):
        self._code = TEST_CODE if self.test else "".join(secrets.choice(ALPHABET) for _ in range(10))
        try:
            return self._new(name, clear)
        except KeyboardInterrupt:
            self.say("\nStopped. %s may have a code without a label: start again and answer no." % name)
            raise
        finally:
            self._code = None

    def _new(self, name, clear):
        n = 1                                  # a picture is one file, whatever it is printed on later
        if self.ask_copies:
            n = int(self.choose("How many labels for %s? (1 / 2 = one more for the packaging)" % name, ("1", "2")))
        self.say("Writing its own setup code ...")
        if self.usb.run(WRITE % {"code": self._code, "clear": clear, "wifi": WIFI_FILES}).get("wrote") != "1":
            raise Stop("The code was not written. Start again.")
        self.restart()
        if self.usb.run(MATCH % {"code": self._code}).get("match") != "1":
            raise Stop("The brain does not use the new code. No label was made. Start again.")
        self.restart()
        self.say("Waiting for the brain's setup hotspot ...")
        spot = self.usb.hotspot(90)
        if spot != (name, True):
            raise Stop("The setup hotspot is %s. No label was made. Start again." %
                       ("not there" if not spot else "open, without the code" if spot[0] == name else "another one"))
        while True:
            self.make_label(name, self._code, n)
            self.say("\n%s for %s." % ("One label" if n == 1 else "Two labels, one for the product and one for the packaging,", name))
            self.say("Scan %s with the phone camera and join the network it offers." % ("it" if n == 1 else "EACH label"))
            self.say("(Joined this Pico before? Let the phone forget %s first.)" % name)
            a = self.choose("Did the phone join%s? (yes / no / print = print again)" % ("" if n == 1 else " with both labels"),
                            ("yes", "no", "print"))
            if a == "print":
                self.say("Destroy what was printed before.")
                continue
            if a == "no":
                raise Stop("Destroy every label of this Pico. Start again with this Pico and answer no to the label question.")
            self.say("OK: %s has its own code and %s." % (name, "a checked label" if n == 1 else "two checked labels"))
            return name, "new label"


def in_agent_session(env):
    # CLAUDE_CODE_GIT_BASH_PATH is a setting people save in Windows itself: it is in every window.
    env = [k for k in env if k != "CLAUDE_CODE_GIT_BASH_PATH"]
    return any(k == "CLAUDECODE" or k.startswith("CLAUDE_CODE_") for k in env)


def write_log(home, name, version, result):
    """Which brain was done when. Never a code, and no checksum of one: a short code can be guessed from it."""
    os.makedirs(home, exist_ok=True)
    path = os.path.join(home, "log.csv")
    first = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if first:
            w.writerow(("date", "brain", "software", "result"))
        w.writerow((time.strftime("%Y-%m-%d %H:%M"), name, version or "test", result))


def remembered(home, name, value):
    """A setting that was given once: saved in the station's folder, used again next time."""
    path = os.path.join(home, name)
    if value:
        os.makedirs(home, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(value + "\n")
        return value
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    return None


def label_maker(args, home):
    """How labels come out: a function (name, code, copies), checked before any brain is touched."""
    logo = remembered(home, "logo.txt", args.logo and os.path.abspath(args.logo))
    if logo:
        try:
            label.black_logo(logo)
        except (OSError, ValueError) as e:
            raise Stop("The logo %s cannot be used (%s). Name another one with --logo FILE." % (logo, type(e).__name__))
    if args.picture:
        if not os.path.isdir(args.picture):
            raise Stop("The folder %s does not exist." % args.picture)

        def picture(name, code, copies=1):
            path = os.path.join(args.picture, name + ".png")
            label.draw(name, code, args.test, logo).save(path)
            print("The label is in %s. It holds the code: print it, then delete the file." % path)
        return picture
    host = remembered(home, "printer.txt", args.printer)
    if not host:
        raise Stop("Name the printer once with --printer ADDRESS, or use --picture FOLDER.")
    if not label.reachable(host):
        raise Stop("The label printer %s does not answer. Is it on?" % host)

    def paper(name, code, copies=1):
        try:
            label.send(host, label.raster(label.draw(name, code, args.test, logo), copies))
        except OSError as e:
            print("The printer did not take the label (%s). Choose print to try again." % type(e).__name__)
    return paper


def main(argv=None, env=os.environ, home=HOME):
    ap = argparse.ArgumentParser(description="Setup code and labels for a Pico 2 W brain")
    ap.add_argument("--printer", help="address of the Brother QL-720NW (DK-11209 labels)")
    ap.add_argument("--picture", metavar="FOLDER", help="save the label as a picture instead")
    ap.add_argument("--logo", metavar="FILE", help="a logo in place of the word noknok (remembered)")
    ap.add_argument("--sample", action="store_true", help="only a TEST label, no brain")
    ap.add_argument("--image", metavar="FILE", help="use this downloaded brain image")
    ap.add_argument("--test", action="store_true", help="fixed public code, for tests")
    ap.add_argument("--port", help="with --test: the board's console")
    ap.add_argument("--skip-flash", action="store_true", help="with --test: leave the software as it is")
    args = ap.parse_args(argv)
    st = None
    try:
        if args.sample:
            args.test = True
            label_maker(args, home)("noknok-setup-test", TEST_CODE)
            print("TEST label made.")
            return 0
        if (args.port or args.skip_flash) and not args.test:
            raise Stop("--port and --skip-flash work only with --test.")
        if in_agent_session(env) and not args.test:
            raise Stop("This is an AI agent's session. Real codes are made by a person, in an own window.")
        if not args.test and not sys.stdin.isatty():
            raise Stop("Start this in a normal window: it asks questions.")
        make = label_maker(args, home)
        image, version = (None, None) if args.skip_flash else get_image(args.image, args.test, home)
        bad = 0
        while True:
            st = Station(Usb(args.port), image, version, make, None, args.test, skip_flash=args.skip_flash,
                         ask_copies=not args.picture)
            try:
                name, result = st.board()
                write_log(home, name, version, result + (" (TEST code)" if args.test else ""))
            except Stop as e:
                bad += 1
                print("\nSTOP: %s" % st.hide(e))
            if args.test or input("\nUnplug the Pico. Enter = next one, q = end: ").strip().lower() == "q":
                return 1 if bad else 0
    except Stop as e:
        print("STOP: %s" % e)
        return 1
    except KeyboardInterrupt:
        return 1
    except Exception as e:                     # no traceback: it could quote what was being sent
        print("STOP: unexpected error %s. Nothing more was done." % type(e).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
