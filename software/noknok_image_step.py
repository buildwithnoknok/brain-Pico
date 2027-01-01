# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_image_step.py - DEV-226: new brain software, the last part of a release (ADR-009).
#
# The brain has two slots for its software. The new image goes into the spare one, straight from the
# internet and never onto the drive; the running software and the Store stay as they are.
#
#   wanted()                  a new image is to be fetched on this start
#   install(env, rec, rows)   the modules are at release `rec`, only the brain is left: note it (the
#                             download needs a start without a Conductor)
#   run(env)                  that start, online: download, check, switch, restart
#   check(env, creds)         every start: is this new software on trial? Then test it and confirm, or
#                             restart into the old one. Also notices that the old one came back
#   report()                  for `hello`
#
# New software that is not confirmed within 45 s of its start (crash, hang, power cut, failed test) is
# replaced by the old one: ESP32-S3 = ESP-IDF bootloader + CircuitPython patch espressif/0002, Pico 2 W =
# boot ROM + patch raspberrypi/0001 (DEV-223). An attempt that failed counts
# as one of the release order's 3 attempts (noknok_orders).
#
# RULE for every later version: until it is confirmed, new software writes nothing to the Store that the
# version before it cannot read. Here that is only KEY.
#
# `env` = globals() of noknok_main. Needs the `dualbank` module of our CircuitPython build; without it
# every call says "nothing to do". Loaded for a moment, then dropped (ADR-016).

import time
import noknok as nk

__version__ = "1.2.1"   # 1.2.1 = DEV-466: on_trial(); 1.2.0 = DEV-458: a broken download goes on in the same start; 1.1.0 = DEV-223: images for the Pico 2 W

KEY = "img"         # Store: {"st": "get" / "test" / "ok" / "back" / "refused", "to", "why", "mods"}
BLOCK = 4096
LIMIT = 420         # seconds for the whole download, all tries: 1.7 MB at 5 KB/s
TRIES = 3           # DEV-458: connections per start
LAST_TRY = 60       # no new try in the last seconds of LIMIT: joining and connecting can take that long
PREFIX = "noknok-"  # version inside an image, see tools/cpbuild/build_s3.sh


def _bank():
    try:
        import dualbank
        return dualbank if hasattr(dualbank, "confirm") else None
    except ImportError:
        return None


def image_version(head):
    """The version text ("noknok-0.99") in the first block of an image."""
    i = head.find(b"CPSLOTv1")              # Pico 2 W: magic, 4 bytes size, version
    if i >= 0:
        return _text(head[i + 12:i + 44])
    return _text(head[48:80])               # ESP32-S3: esp_app_desc_t starts at 32, its version at 48


def possible():
    return nk.own_image() and _bank() is not None


def _load():
    r = nk.store().get(KEY)
    return dict(r) if isinstance(r, dict) else {}


def _save(st, to, why=None, mods=None):
    r = {"st": st, "to": to}
    if why:
        r["why"] = str(why)[:100]
    if mods:
        r["mods"] = mods
    return nk.store().set(KEY, r)


def _same(have, want):
    """Is the version text inside an image ("noknok-0.99") version `want`?"""
    import noknok_release as nr
    return isinstance(have, str) and have.startswith(PREFIX) \
        and nr.vtuple(have[len(PREFIX):]) == nr.vtuple(want) is not None


def wanted():
    return _load().get("st") == "get"


def install(env, rec, rows):
    import noknok_release as nr
    if _bank() is None:
        return False, "this brain cannot replace its own software"
    e = rec["brain"][nr.platform()]
    if not _save("get", e["version"], None, [r["uid"] for r in rows if r.get("uid")]):
        return False, "cannot save"
    return None, "brain software %s comes next" % e["version"]


# -- download ---------------------------------------------------------------------------------

def _fill(it, rest, end):
    """BLOCK bytes from the chunks of `it` (less only at its end, or after time `end`): (bytes, left over)."""
    buf = bytearray(rest)
    for chunk in it:
        buf.extend(chunk)
        if len(buf) >= BLOCK or time.monotonic() > end:
            break
    return bytes(buf[:BLOCK]), bytes(buf[BLOCK:])


class Stop(Exception):
    """Another try in this start cannot help."""


def _size_of(resp, n):
    """The size of the whole file, as the server tells it for a request from byte `n`. None = not told."""
    try:
        if resp.status_code == 206:         # "bytes 4096-9999/10000"
            span, total = resp.headers["content-range"].split(" ")[-1].split("/")
            if int(span.split("-")[0]) != n:
                raise OSError("the server sent another part")
            return int(total)
        return int(resp.headers["content-length"])
    except (KeyError, ValueError):
        if resp.status_code == 206:
            raise OSError("the server sent an unknown part")
        return None


def _pull(bank, resp, e, got, end, log):
    """One connection: write what comes from byte got["n"] on into the spare slot, in whole blocks.
    Stop = refused or useless, any other error = the network."""
    code = resp.status_code
    if code not in (200, 206):
        if 400 <= code < 500 and code not in (408, 429):
            raise Stop("download: HTTP %d" % code)
        raise OSError("HTTP %d" % code)
    size = _size_of(resp, got["n"])
    if size is not None and size != e["size"]:
        if got["n"]:                        # it was right a moment ago: a login page, or another file
            raise OSError("%d bytes instead of the rest" % size)
        raise Stop("refused: %d bytes, not %d" % (size, e["size"]))
    skip = got["n"] if code == 200 else 0   # a server that cannot continue sends everything again
    it, rest = resp.iter_content(chunk_size=BLOCK), b""
    while True:
        block, rest = _fill(it, rest, end)
        if time.monotonic() > end:
            raise Stop("download: too slow, %d of %d KB in %d s" % (got["n"] // 1024, e["size"] // 1024, LIMIT))
        if skip:                            # got["n"] is a multiple of BLOCK
            if len(block) < BLOCK:
                raise OSError("ended early")
            skip -= BLOCK
            continue
        n = got["n"]
        if not block and n == e["size"]:
            return
        if n + len(block) > e["size"]:
            raise Stop("refused: larger than %d bytes" % e["size"])
        if len(block) < BLOCK and n + len(block) != e["size"]:
            raise OSError("ended early")    # not written: the next try goes on at a whole block
        if n == 0:
            have = image_version(block)
            if not _same(have, e["version"]):
                raise Stop("refused: the file is %s, not %s" % (have, e["version"]))
        try:
            bank.flash(block, offset=n)
        except Exception as x:
            raise Stop("writing: " + (str(x) or repr(x)))
        got["sum"].update(block)
        got["n"] = n = n + len(block)
        if n // 262144 != (n - len(block)) // 262144:
            log("[upd] %d of %d KB" % (n // 1024, e["size"] // 1024))


def _hang_up(resp):
    """Really close the connection. resp.close() keeps it for the next request, which would then read
    the rest of this file as its answer."""
    try:
        if resp is not None:
            resp.close()
    except Exception:
        pass
    try:
        import adafruit_connection_manager as cm
        cm.connection_manager_close_all()
    except Exception:
        pass


def _router_answers():
    try:
        import wifi
        for _ in range(3):
            if wifi.radio.ping(wifi.radio.ipv4_gateway, timeout=1) is not None:
                return True
    except Exception:
        pass
    return False


def _join_again(env, end):
    """Leave the WiFi and join again (connect() alone does nothing while the radio still says
    "connected"). A dropout may take a while: up to a minute."""
    creds = env["load_wifi_credentials"]() or {}
    end = min(end, time.monotonic() + 45)
    while time.monotonic() < end:
        try:
            import wifi
            wifi.radio.stop_station()
        except Exception:
            pass
        time.sleep(2)
        if env["connect_wifi"](creds.get("ssid"), creds.get("password")):
            return True
    return False


def _in_words(x, moved, wifi_ok):
    """A network error for the customer. The number stays in it for us; the name (ENOMEM) misled."""
    if not wifi_ok:
        text = "the WiFi connection was lost"
    elif str(x).startswith("HTTP "):
        text = "the server reports an error (%s)" % x
    elif moved:
        text = "the internet connection broke off"
    else:
        text = "the server did not answer"
    code = x.args[0] if isinstance(x, OSError) and x.args else None
    return text + (" (code %d)" % code if isinstance(code, int) else "")


def fetch(bank, env, e):
    """Bring image `e` (its entry in the release record) into the spare slot. Raises Stop with the reason.
    Nothing is switched here.

    DEV-458: a network error is not the end. The next try goes on where the last one stopped. It must not
    start again at byte 0: on the ESP32-S3 dualbank keeps one write open per start and would add the
    second copy behind the first. The checksum runs over all tries, so it covers exactly what is in
    the slot, also when the file on the server changed in between."""
    import gc
    import hashlib
    log = env["log"]
    got = {"n": 0, "sum": hashlib.new("sha256")}
    t0 = time.monotonic()
    end = t0 + LIMIT
    for attempt in range(1, TRIES + 1):
        resp, n = None, got["n"]
        gc.collect()
        try:
            resp = env["_session"]()[0].get(e["url"], timeout=20, headers={"Range": "bytes=%d-" % n} if n else None)
            _pull(bank, resp, e, got, end, log)
            break
        except (Stop, MemoryError, TypeError, AttributeError, NameError):
            raise                           # the last three: a bug of ours, not the network
        except Exception as x:              # OSError, and what the library makes of one
            if got["n"] == e["size"]:       # only the end of the connection went wrong
                break
            _hang_up(resp)                  # before the pings, they need memory too
            wifi_ok = _router_answers()
            why = "download: %s, %d of %d KB, %d tries" % (
                _in_words(x, got["n"] > n, wifi_ok), got["n"] // 1024, e["size"] // 1024, attempt)
            log("[upd] try %d of %d: %r - %s" % (attempt, TRIES, x, why))
        finally:
            _hang_up(resp)
        if attempt == TRIES or time.monotonic() > end - LAST_TRY:
            raise Stop(why)
        if not wifi_ok:
            _join_again(env, end - LAST_TRY)
        time.sleep(2)
        if time.monotonic() > end - LAST_TRY:
            raise Stop(why)
    if "".join("%02x" % x for x in got["sum"].digest()) != e["sha256"]:
        raise Stop("refused: wrong sha256")
    log("[upd] downloaded and checked: %d KB in %d s" % (got["n"] // 1024, time.monotonic() - t0))


def _text(b):
    s = ""
    for x in b:
        if not 32 <= x < 127:
            break
        s += chr(x)
    return s


def run(env):
    """Counts as one start of the release order's step 2 (at most 8). Always ends in a restart."""
    import noknok_orders as no
    import noknok_release as nr
    import noknok_update as nu
    log, bank, r = env["log"], _bank(), _load()
    to, why = r.get("to"), None
    n, now = no.step("release")
    env["_free_tls_room"]()                 # HTTPS gets the block (Pico); held, a handshake took 19 s (DEV-429)
    try:
        if n > nu.MAX_STEPS:
            raise OSError("download: interrupted %d times" % nu.MAX_STEPS)
        rec = nu._saved(no.load()["release"]["to"])         # signature checked again
        e = rec["brain"][nr.platform()]
        log("[upd] get: brain software %s" % e["version"])
        fetch(bank, env, e)
        if not _save("test", to, None, r.get("mods")):
            raise OSError("cannot save")
        log("[upd] switch")
        bank.switch()                       # reads the slot back and checks it once more
    except Exception as x:                  # a bug here must never end the program
        why = str(x) or repr(x)
    if why is None:
        env["event"]("[UPD] brain software %s installed, restarting to test it" % to)
    else:
        _save("refused", to, why)
        env["_order_over"]("release", False, "brain software %s: %s" % (to, why), now)
    env["_release_conductor"]()
    time.sleep(0.5)
    nk.hard_reset()


# -- the new software tests itself -------------------------------------------------------------

def check(env, creds):
    bank = _bank()
    if bank is None:
        return
    me, r = bank.info()[0], _load()
    if r.get("st") == "get":
        o = (nk.store().get("orders") or {}).get("release")
        if not (isinstance(o, dict) and o.get("got")):
            nk.store().delete(KEY)          # the order was cancelled
    if me[2] == "pending":
        _trial(env, bank, me, r, creds)
    elif r.get("st") == "test":
        if _same(me[1], r.get("to")):       # power cut between confirm and the Store
            _save("ok", r["to"])
        else:
            _came_back(env, me, r)


def on_trial():
    """True while new software is being tried out, or just fell back. The boot loader uses the watchdog for that, so
    the chip reports a watchdog restart although nothing hung (DEV-466)."""
    bank = _bank()
    return bank is not None and (bank.info()[0][2] == "pending" or _load().get("st") == "test")


def _trial(env, bank, me, r, creds):
    log = env["log"]
    log("[upd] trial: %s runs for the first time" % me[1])
    try:
        why = _selftest(env, r, creds)
    except Exception as x:
        why = "self-test error %r" % (x,)
    if why is None:
        bank.confirm()
        log("[upd] confirmed")
        _save("ok", me[1][len(PREFIX):] if me[1] else r.get("to"))
        env["_set_crash_count"](0)
        env["event"]("[UPD] brain software %s works and stays" % me[1])
        env["_release_conductor"]()
        env["supervisor"].reload()          # what follows needs a start without a Conductor
    log("[upd] self-test failed: %s - back to the old version" % why)
    r.update(st="test", why=why)
    nk.store().set(KEY, r)
    env["_release_conductor"]()
    time.sleep(0.5)
    nk.hard_reset()                         # not confirmed: the bootloader starts the old version


def _selftest(env, r, creds):
    """None = good, else what is wrong. Has to end well within 45 s after the start."""
    # DEV-436: "test" with a version is written by run() of the version before, right after it downloaded
    # this image over WiFi. So the WiFi data was there, also when that version is older than this check.
    ordered = r.get("st") == "test" and bool(r.get("to"))
    if not _save("test", r.get("to"), None, r.get("mods")) or not _load():
        return "the Store does not work"
    if not creds:                           # no order = not set up (bench, factory): nothing more to try
        return "the saved WiFi data cannot be read" if ordered else None
    left = list(r.get("mods") or ())
    if left:
        c = env["get_conductor"]()
        if c is None:
            return "the modules cannot be searched"
        left = [u for u in left if c.by_uid(u) is None]
        if left:                            # one second look: a module may still be starting
            time.sleep(2)
            c.enumerate_all()
            left = [u for u in left if c.by_uid(u) is None]
        if left:
            return "%d module(s) not found" % len(left)
    end = time.monotonic() + 20
    while time.monotonic() < end:           # the first join after a start often fails at once
        if env["connect_wifi"](creds["ssid"], creds["password"]):
            return None
        time.sleep(3)
    return "WiFi does not join"


def _came_back(env, me, r):
    """The old version runs again. The attempt is over, the release order decides what follows."""
    why = r.get("why") or "it did not finish its first start"
    _save("back", r.get("to"), why)
    env["_set_crash_count"](0)              # strikes of the new version
    text = "brain software %s fell back to %s: %s" % (r.get("to"), me[1], why)
    import noknok_orders as no
    o = no.load().get("release")
    if isinstance(o, dict) and o.get("got"):
        env["_order_over"]("release", False, text, o["got"] if o["got"] > 1 else 0)
    else:
        env["event"]("[UPD] " + text)


# -- for the app ------------------------------------------------------------------------------

def report():
    """hello.image: which software runs in which slot, and how the last new one ended. None on a
    brain with one slot."""
    bank = _bank()
    if bank is None:
        return None
    me, r = bank.info()[0], _load()
    last = {"get": "waiting", "test": "testing", "ok": "updated", "back": "fell back",
            "refused": "refused" if str(r.get("why")).startswith("refused") else "failed"}.get(r.get("st"))
    return {"slot": me[0], "version": me[1], "confirmed": me[2] != "pending",
            "last": last and {"result": last, "to": r.get("to"), "why": r.get("why")}}
