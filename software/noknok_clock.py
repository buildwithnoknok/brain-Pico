# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""
noknok_clock - one wall clock for products and libraries (DEV-296). Ships as noknok_clock.mpy.

The Pico has no battery-backed clock: the RTC runs on UTC once the brain set it over NTP at
boot. This module adds the time zone + summer time and keeps the RTC fresh with a periodic NTP
re-sync while the product runs (a brain that runs for weeks drifted before).

WHY A SEPARATE MODULE (DEV-337): the first version lived in noknok.py, which every product VM
loads at boot. Those +175 lines made the Pi4RFID brain go deaf on the network after power-up
(the DEV-335 pattern: a bigger product heap starves WiFi). Here only products (and noknok_feeds)
that use the clock pay for it; noknok.py and the Conductor never import this file.

    import noknok_clock
    clk = noknok_clock.clock()       # the one shared Clock (also c.clock once imported)
    clk.ok                           # True once NTP set the RTC since power-on
    t = clk.local(zone="cet")        # struct_time in local time, or None while not set
    h, m = clk.hm(zone="us_e")       # (hour, minute), or None
    clk.offset(epoch, "uk")          # seconds to add to UTC (zone + summer time)

Re-sync rules (unchanged from the first version): every RESYNC_S (6 h); a missing or failed
sync is retried every RETRY_S (15 min); never within QUIET_S (30 s) of other network use
(noknok_feeds calls note_net()); queued through rpc.defer so it runs alone, outside any module
transaction, bounded to 2 s. New: the clock is seeded from the boot sync of the same VM, so a
product start never triggers an NTP call, and the first try without a boot sync waits RETRY_S.

TIME SET BY HAND (DEV-370, Christopher 11 Dec 2026): the customer can always set the clock, from
the app (/rpc op `clock.set`) or from a product's own menu (set_local()). A time set by hand is
the customer's choice and is RESPECTED (some set their clock 2 minutes ahead on purpose), so it
is kept as an OFFSET to internet time, never replaced by it:
  - the RTC keeps the best UTC we know (NTP); now() / local() / hm() return RTC + user_offset;
  - setting by hand while the time came from NTP only changes user_offset (whole minutes);
  - setting by hand without NTP (no WiFi) writes the RTC; when NTP arrives later, the difference
    becomes user_offset, so the shown time does not jump;
  - user_offset is saved in the Store (nvm, key "clock_offset"): after a power cut WITH WiFi the
    clock comes back as internet time + offset. Without WiFi there is no time until set again;
  - set_internet() (app "Use internet time"), or turning the knob back to internet time, clears it.
Offsets are wrapped to +-12 h (only the time of day matters to a clock; a knob set without WiFi
has no real date). `clk.source`: "ntp" (internet time, offset 0), "manual" (set by hand: an
offset, or no NTP yet) or "none". Products show "manual" differently (Smart Alarm: amber digits).
Code that needs the TRUE UTC (feeds, HTTP) keeps using time.time(), never now().
The ops `clock.get` / `clock.set` are registered here, by the first clock() call, so only brains
running a clock product offer them (the app shows its clock card only then).
"""

import sys
import time

__version__ = "1.3.0"   # 1.3.0: DEV-465 the re-sync runs in the background (code.py ntp_start); 1.2.0: DEV-370 a hand-set time is kept as an offset to internet time (saved in the Store); 1.1.0: DEV-370 manual time fallback (unreleased); 1.0.0: DEV-296 redo (DEV-337)


def _days(y, m, d):
    """Days since 1970-01-01 of a calendar date (proleptic Gregorian)."""
    if m <= 2:
        y -= 1
    era = y // 400
    yoe = y - era * 400
    doy = (153 * (m - 3 if m > 2 else m + 9) + 2) // 5 + d - 1
    return era * 146097 + yoe * 365 + yoe // 4 - yoe // 100 + doy - 719468


def _year(epoch):
    """Calendar year of a UTC epoch (no time.localtime: host-safe)."""
    y = 1970 + int(epoch) // 31556952
    while _days(y, 1, 1) * 86400 > epoch:
        y -= 1
    while _days(y + 1, 1, 1) * 86400 <= epoch:
        y += 1
    return y


_gmtime = getattr(time, "gmtime", time.localtime)   # CircuitPython: localtime IS UTC


class Clock:
    """Local wall time. All read methods are safe before NTP: they return None."""
    # id -> (standard offset in hours, summer-time rule). "eu" = last Sunday of March to last
    # Sunday of October, 01:00 UTC. "us" = second Sunday of March 02:00 local to first Sunday
    # of November 02:00 local. The products' `timezone` setting uses these ids.
    ZONES = {
        "utc":  (0,  None),
        "uk":   (0,  "eu"),     # UK, Ireland, Portugal
        "cet":  (1,  "eu"),     # Central Europe (CH, DE, FR, IT, ...)
        "eet":  (2,  "eu"),     # Eastern Europe (FI, GR, RO, ...)
        "us_e": (-5, "us"),
        "us_c": (-6, "us"),
        "us_m": (-7, "us"),
        "us_p": (-8, "us"),
        "jp":   (9,  None),     # Japan / Korea, no summer time
    }
    VALID_AFTER = 1700000000    # before this the RTC was never set (it starts near 2000)
    RESYNC_S = 6 * 3600         # re-sync a good clock this often (the RTC drifts)
    RETRY_S = 15 * 60           # retry a failed / missing sync this often
    QUIET_S = 30                # no NTP within this many s of other network use

    def __init__(self, synced_at=None, now=None):
        self.zone = "cet"
        self.synced_at = synced_at   # time.monotonic() of the last good sync (boot sync seeds it)
        self.syncs = 0
        self.fails = 0
        # No boot sync: the first try waits RETRY_S, so a product start never costs an NTP call.
        self._tried_at = None if synced_at is not None else (time.monotonic() if now is None else now)
        self._net_at = None
        self._syncer = None     # fn(timeout) -> bool
        self._dst = {}
        # DEV-370: the customer's offset to internet time (seconds, whole minutes), from the Store.
        self.user_offset = _load_offset()
        self.manual_at = None   # time.monotonic() of the last set by hand
        # (monotonic, RTC) of a valid RTC that NTP has not confirmed (set by hand): the first
        # NTP, ours or code.py's own after a WiFi join, turns the gap into the offset.
        self._anchor = None
        if self.ok and synced_at is None:
            self._anchor = (time.monotonic() if now is None else now, int(time.time()))

    @property
    def synced(self):
        """True once NTP set the RTC in this VM (or the boot sync seeded it)."""
        return self.synced_at is not None

    @property
    def source(self):
        """Where the shown time comes from: "ntp", "manual" (set by hand) or "none". A valid RTC
        without a sync we know of (soft reload after a set by hand) counts as "manual"."""
        if not self.ok:
            return "none"
        return "ntp" if self.synced and not self.user_offset else "manual"

    @property
    def ok(self):
        return time.time() > self.VALID_AFTER

    def now(self):
        """The SHOWN time as UTC epoch seconds (internet time + the customer's offset), or None
        while the clock is not set. True UTC for network work: time.time()."""
        t = int(time.time())
        return t + self.user_offset if t > self.VALID_AFTER else None

    def _window(self, rule, std, year):
        key = (rule, std, year)
        w = self._dst.get(key)
        if w is None:
            def sun(m, d):              # the Sunday on or before day d
                return d - (_days(year, m, d) + 4) % 7
            if rule == "eu":
                w = (_days(year, 3, sun(3, 31)) * 86400 + 3600,
                     _days(year, 10, sun(10, 31)) * 86400 + 3600)
            else:                       # "us": 02:00 local standard / summer time
                w = (_days(year, 3, sun(3, 14)) * 86400 + (2 - std) * 3600,
                     _days(year, 11, sun(11, 7)) * 86400 + (1 - std) * 3600)
            self._dst[key] = w
        return w

    def offset(self, utc=None, zone=None):
        """Seconds to add to UTC for local time. `zone`: an id of ZONES (default self.zone;
        unknown ids fall back to "cet") or a (std_hours, rule) tuple."""
        if utc is None:
            utc = int(time.time()) + self.user_offset
        z = self.zone if zone is None else zone
        std, rule = z if isinstance(z, tuple) else self.ZONES.get(z, self.ZONES["cet"])
        off = int(std * 3600)
        if rule:
            start, end = self._window(rule, std, _year(utc))
            if start <= utc < end:
                off += 3600
        return off

    def local(self, utc=None, zone=None):
        """Local time as struct_time (tm_hour, tm_min, tm_wday, ...), None if not set."""
        if utc is None:
            utc = self.now()
            if utc is None:
                return None
        return _gmtime(int(utc) + self.offset(utc, zone))

    def hm(self, utc=None, zone=None):
        """(hour, minute) in local time, or None while the clock is not set."""
        t = self.local(utc, zone)
        return None if t is None else (t.tm_hour, t.tm_min)

    # ── time set by hand (DEV-370) ─────────────────────────────────────────────

    MAX_UTC = 4102444800        # 2100-01-01: anything later is a typo / bad phone clock
    HALF_DAY = 43200

    @classmethod
    def _wrap(cls, d):
        """Seconds -> whole minutes in [-12 h, +12 h): only the time of day matters."""
        d = (int(d) + 30) // 60 * 60                      # nearest whole minute
        return (d + cls.HALF_DAY) % 86400 - cls.HALF_DAY

    def _save_offset(self, off):
        if off != self.user_offset:
            self.user_offset = off
            _store_offset(off)

    def set_manual(self, utc, now=None):
        """Set the clock by hand so that it SHOWS UTC epoch `utc`. Always accepted (the
        customer's choice): with internet time it becomes the offset (whole minutes), without it
        the RTC is set. Returns True. Raises ValueError for an impossible time."""
        utc = int(utc)
        if not self.VALID_AFTER < utc < self.MAX_UTC:
            raise ValueError("utc out of range")
        if self.synced and self.ok:
            self._save_offset(self._wrap(utc - int(time.time())))
        else:
            _set_rtc(utc - self.user_offset)
            self._anchor = (time.monotonic() if now is None else now, utc - self.user_offset)
        self.manual_at = time.monotonic() if now is None else now
        return True

    def set_local(self, hour, minute, zone=None):
        """Set the clock by hand from a local wall time (a product's knob menu). Keeps the shown
        local date when the clock has one; without any date it uses a fixed one (only hours and
        minutes matter to a clock product, summer time may then switch on the wrong day)."""
        utc = self.now()
        if utc is not None and self.synced:
            t = self.local(utc, zone)                     # move the shown minute, keep the seconds
            delta = (int(hour) % 24 * 60 + int(minute) % 60 - t.tm_hour * 60 - t.tm_min) * 60
            return self.set_manual(utc + self._wrap(delta))
        base = utc if utc is not None else self.VALID_AFTER + 86400   # Nov 2023, any fixed day
        local = base + self.offset(base, zone)
        day = local - local % 86400                    # local midnight, in "local seconds"
        want = day + int(hour) % 24 * 3600 + int(minute) % 60 * 60
        guess = want - self.offset(want, zone)
        return self.set_manual(want - self.offset(guess, zone))

    def adopt_ntp(self, synced_at=None):
        """NTP just set the RTC for the first time in this VM. A time set by hand before it
        stays SHOWN: the gap between where the hand-set RTC would be now and NTP becomes the
        customer's offset (rounded to minutes, so sync jitter is gone)."""
        mono = time.monotonic()
        a = self._anchor
        if a is not None and not self.synced:
            est = a[1] + int(mono - a[0])
            self._save_offset(self._wrap(est + self.user_offset - int(time.time())))
        self._anchor = None
        self.synced_at = mono if synced_at is None else synced_at

    def set_internet(self):
        """Drop the customer's offset: show internet time again (app "Use internet time")."""
        self._save_offset(0)

    def state(self):
        """What clock.get reports."""
        return {"utc": self.now(), "source": self.source, "offset": self.user_offset,
                "synced": self.synced}

    # ── re-sync bookkeeping ──────────────────────────────────────────────────

    def set_syncer(self, fn):
        self._syncer = fn

    def note_net(self):
        """A library just used (or is about to use) the network: hold NTP off."""
        self._net_at = time.monotonic()

    def due(self, now=None):
        """True when a re-sync should run now. Claims the slot (no double queueing)."""
        if self._syncer is None:
            return False
        now = time.monotonic() if now is None else now
        if self._net_at is not None and now - self._net_at < self.QUIET_S:
            return False
        if self._tried_at is not None and now - self._tried_at < self.RETRY_S:
            return False
        if self.ok and self.synced_at is not None and now - self.synced_at < self.RESYNC_S:
            return False
        self._tried_at = now
        return True

    def resync(self, timeout=2):
        """Run the syncer once. True / False, or None = it runs in the background and calls
        finish() at its end (DEV-465). Never raises."""
        fn = self._syncer
        if fn is None:
            return False
        if self._net_at is not None and time.monotonic() - self._net_at < self.QUIET_S:
            self._tried_at = None       # a fetch is starting: give the slot back, try later
            return False
        try:
            good = fn(timeout)
        except Exception:
            good = False
        return None if good is None else self.finish(good)

    def finish(self, good):
        """A sync has ended: count it, and take over the new time."""
        good = bool(good)
        if good:
            self.adopt_ntp()            # DEV-370: keeps a time set by hand as the offset
            self.syncs += 1
        else:
            self.fails += 1
        return good


def _set_rtc(utc):
    """Write the RTC (CircuitPython: time.localtime() IS UTC). Host / tests: replace this."""
    import rtc
    rtc.RTC().datetime = time.localtime(utc)


OFFSET_KEY = "clock_offset"     # Store key (nvm): the customer's offset, seconds


def _store():
    nk = sys.modules.get("noknok")
    return nk.store() if nk is not None and hasattr(nk, "store") else None


def _load_offset():
    try:
        st = _store()
        v = int(st.get(OFFSET_KEY, 0)) if st is not None else 0
    except Exception:
        return 0
    return v if -Clock.HALF_DAY <= v < Clock.HALF_DAY else 0


def _store_offset(off):
    """One nvm write (~80 ms) per change: only on a set by hand or the first NTP after it."""
    try:
        st = _store()
        if st is not None:
            if off:
                st.set(OFFSET_KEY, off)
            else:
                st.delete(OFFSET_KEY)
    except Exception:
        pass


# ── Wiring into the running brain (noknok_main = the body of code.py) ─────────
# Looked up in sys.modules, never imported: on a host or a bench script there is no brain and
# the clock simply never re-syncs.

def _brain():
    return sys.modules.get("noknok_main")


def _ntp(timeout):
    """The syncer: code.py's own background lookup, only when online. The product never waits."""
    nm = _brain()
    if nm is None or not nm.wifi.radio.connected:
        return False
    t0 = time.monotonic()
    nm.ntp_start(lambda good: _report(_clock.finish(good), t0), force=True)
    return None


def _report(good, t0):
    nm = _brain()
    if nm is not None:
        nm.log("[ntp] re-sync %s in %.1f s (ok %d, failed %d)"
               % ("done" if good else "failed", time.monotonic() - t0, _clock.syncs, _clock.fails))


def _job():
    """Deferred job: runs from rpc.service()'s deferred slot, alone and outside any module transaction."""
    t0 = time.monotonic()
    good = _clock.resync(timeout=2)
    if good is not None:
        _report(good, t0)


def _op_get(args, msg):
    """/rpc clock.get -> {"utc": shown time or null, "source": "ntp" | "manual" | "none",
    "offset": seconds to internet time, "synced": bool}."""
    return _clock.state()


def _op_set(args, msg):
    """/rpc clock.set, one of:
         {"utc": epoch}            show this time (the phone's clock)
         {"hm": [hour, minute]}    show this local time (zone: {"zone": id}, default the clock's)
         {"internet": true}        drop the offset, show internet time
       -> clock.get's reply + "applied": true."""
    rpc = sys.modules.get("noknok_rpc")
    try:
        if args.get("internet"):
            _clock.set_internet()
            what = "internet time"
        elif args.get("hm") is not None:
            h, m = args["hm"]
            _clock.set_local(int(h), int(m), args.get("zone"))
            what = "by hand (app)"
        else:
            _clock.set_manual(args.get("utc"))
            what = "by hand (app, phone time)"
    except (TypeError, ValueError, KeyError):
        if rpc is not None:
            raise rpc.RpcError("bad time")
        raise
    nm = _brain()
    if nm is not None:
        nm.log("[clock] set %s - offset %+d min" % (what, _clock.user_offset // 60))
    out = _clock.state()
    out["applied"] = True
    return out


def _tick():
    """Called from code.py's _service() (the drivers' servicing slot). Cheap when not due."""
    if not _clock.synced:               # code.py synced by itself (WiFi joined late, DEV-79)
        nm = _brain()
        at = getattr(nm, "_rtc_synced_at", None) if nm is not None else None
        if at is not None:
            _clock.adopt_ntp(at)
    if _clock.due():
        rpc = sys.modules.get("noknok_rpc")
        if rpc is not None:
            rpc.defer(_job)


_clock = None


def clock():
    """The one shared Clock. The first call wires the re-sync into the running brain and makes
    it reachable as c.clock on the product's Conductor."""
    global _clock
    if _clock is None:
        nm = _brain()
        seeded = getattr(nm, "_rtc_synced_at", None) if nm is not None else None
        _clock = Clock(synced_at=seeded)
        tasks = getattr(nm, "service_tasks", None) if nm is not None else None
        if tasks is not None:
            _clock.set_syncer(_ntp)
            tasks.append(_tick)
        rpc = sys.modules.get("noknok_rpc")
        if rpc is not None and hasattr(rpc, "dispatcher"):
            try:
                d = rpc.dispatcher()
                d.register("clock.get", _op_get)
                d.register("clock.set", _op_set)
            except Exception:
                pass
        nk = sys.modules.get("noknok")
        c = nk.conductor() if nk is not None and hasattr(nk, "conductor") else None
        if c is not None:
            try:
                c.clock = _clock
            except Exception:
                pass
    return _clock
