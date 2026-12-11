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

MANUAL TIME FALLBACK (DEV-370): without internet at power-on the clock can be set by hand, from
the app (/rpc op `clock.set`, the phone's UTC) or from a product's own menu (set_local()). It is
a FALLBACK, never an override: it is refused while the time came from NTP, and the next good NTP
sync replaces it. `clk.source` says where the time came from: "ntp", "manual" or "none". A manual
time is lost at power-off (no battery-backed clock). Products show it differently (Smart Alarm:
amber digits). The ops `clock.get` / `clock.set` are registered here, by the first clock() call,
so only brains running a clock product offer them (the app shows its clock card only then).
"""

import sys
import time

__version__ = "1.1.0"   # 1.1.0: DEV-370 manual time fallback (source, set_manual, clock.get/set); 1.0.0: DEV-296 redo (DEV-337)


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
        # DEV-370: where the time came from. A valid RTC without a sync in this VM (soft reload
        # after a manual set, or a sync we did not see) counts as "manual" until NTP confirms it.
        if synced_at is not None:
            self.source = "ntp"
        else:
            self.source = "manual" if self.ok else "none"
        self.manual_at = None   # time.monotonic() of the last manual set

    @property
    def ok(self):
        return time.time() > self.VALID_AFTER

    def now(self):
        """UTC epoch seconds, or None while the clock is not set."""
        t = int(time.time())
        return t if t > self.VALID_AFTER else None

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
            utc = int(time.time())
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

    # ── manual time fallback (DEV-370) ──────────────────────────────────────

    MAX_UTC = 4102444800        # 2100-01-01: anything later is a typo / bad phone clock

    def set_manual(self, utc, now=None):
        """Set the clock by hand to UTC epoch `utc`. A FALLBACK: refused (returns False) while
        the time came from NTP. Raises ValueError for an impossible time."""
        utc = int(utc)
        if not self.VALID_AFTER < utc < self.MAX_UTC:
            raise ValueError("utc out of range")
        if self.source == "ntp":
            return False
        _set_rtc(utc)
        self.source = "manual"
        self.manual_at = time.monotonic() if now is None else now
        return True

    def set_local(self, hour, minute, zone=None):
        """Set the clock by hand from a local wall time (a product's knob menu). Keeps today's
        local date when the clock has one; without any date it uses a fixed one (only hours and
        minutes matter to a clock product, summer time may then switch on the wrong day).
        Same rules as set_manual()."""
        utc = self.now()
        base = utc if utc is not None else self.VALID_AFTER + 86400   # Nov 2023, any fixed day
        local = base + self.offset(base, zone)
        day = local - local % 86400                    # local midnight, in "local seconds"
        want = day + int(hour) % 24 * 3600 + int(minute) % 60 * 60
        guess = want - self.offset(want, zone)
        return self.set_manual(want - self.offset(guess, zone))

    def state(self):
        """What clock.get reports: {"utc": epoch or None, "source": ...}."""
        return {"utc": self.now(), "source": self.source}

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
        """Run the syncer once (bounded by `timeout`). Never raises."""
        fn = self._syncer
        if fn is None:
            return False
        if self._net_at is not None and time.monotonic() - self._net_at < self.QUIET_S:
            self._tried_at = None       # a fetch is starting: give the slot back, try later
            return False
        try:
            good = bool(fn(timeout))
        except Exception:
            good = False
        if good:
            self.synced_at = time.monotonic()
            self.syncs += 1
            self.source = "ntp"     # DEV-370: NTP always replaces a manual time
        else:
            self.fails += 1
        return good


def _set_rtc(utc):
    """Write the RTC (CircuitPython: time.localtime() IS UTC). Host / tests: replace this."""
    import rtc
    rtc.RTC().datetime = time.localtime(utc)


# ── Wiring into the running brain (noknok_main = the body of code.py) ─────────
# Looked up in sys.modules, never imported: on a host or a bench script there is no brain and
# the clock simply never re-syncs.

def _brain():
    return sys.modules.get("noknok_main")


def _ntp(timeout):
    """The syncer: one bounded NTP call through code.py's own sync_time_ntp, only when online."""
    nm = _brain()
    if nm is None or not nm.wifi.radio.connected:
        return False
    return bool(nm.sync_time_ntp(nm.socketpool.SocketPool(nm.wifi.radio), timeout=timeout, force=True))


def _job():
    """Deferred job: runs from rpc.service()'s deferred slot, alone and outside any module
    transaction (one blocking network call at a time)."""
    ck = _clock
    t0 = time.monotonic()
    good = ck.resync(timeout=2)
    nm = _brain()
    if nm is not None:
        nm.log("[ntp] re-sync %s in %.1f s (ok %d, failed %d)"
               % ("done" if good else "failed", time.monotonic() - t0, ck.syncs, ck.fails))


def _op_get(args, msg):
    """/rpc clock.get -> {"utc": epoch or null, "source": "ntp" | "manual" | "none"}."""
    return _clock.state()


def _op_set(args, msg):
    """/rpc clock.set {"utc": epoch} -> {"applied": bool, "utc", "source"}. Not applied while
    the time came from NTP (a fallback, never an override)."""
    rpc = sys.modules.get("noknok_rpc")
    try:
        applied = _clock.set_manual(args.get("utc"))
    except (TypeError, ValueError):
        if rpc is not None:
            raise rpc.RpcError("bad utc")
        raise
    nm = _brain()
    if nm is not None and applied:
        nm.log("[clock] set by hand (app) - fallback until the next NTP sync")
    out = _clock.state()
    out["applied"] = applied
    return out


def _tick():
    """Called from code.py's _service() (the drivers' servicing slot). Cheap when not due."""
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
