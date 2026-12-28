# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_dev387_deaf_link.py - DEV-387 / DEV-238: the WiFi says "connected", but nothing gets through.
# noknok_rpc's link watch must notice, leave, join again and be reachable, without false alarms, without
# endless rejoins on a router that never answers pings, and without holding the product up.
#
# Fake radio, fake clock, the real noknok_rpc. The radio does what the real one does (CircuitPython
# 11.0.x, Pico): connect() is a no-op while the radio says "connected" to that network; a 0.5 s
# connect() times out and the join ends in the background 3.6 s after its start.
#
#   python tools/test_dev387_deaf_link.py      -> "PASS (0 failures)", exit 1 otherwise
import os, random, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))
JOIN_TIME = 3.6
MIN = 60

class Clock:
    t = 0.0
    def monotonic(self):
        return self.t
    def monotonic_ns(self):
        return int(self.t * 1e9)
    def sleep(self, s):
        self.t += s
clock = Clock()

class Radio:
    """pings: does the router answer pings? net: is the network there? deaf: linked, but no traffic.
    cure: joins it takes to get out of `deaf` (None = joining does not help).
    leave_silent: leaving a dead link gives no "link down" (Pico, cyw43-driver pull request 180):
    the next join gets no address, the one after it does."""
    def __init__(self):
        self.net = self.pings = True
        self.deaf = self.leave_silent = False
        self.cure = 1
        self.loss = 0.0
        self.link, self.stuck, self.join_at = True, False, None
        self.gateway = "192.168.1.1"
        self.joins, self.stops, self.ping_t = [], [], []
        self.hold = 0.0
    connected = property(lambda self: self.link)
    ipv4_address = property(lambda self: "192.168.1.194" if self.link else None)
    ipv4_gateway = property(lambda self: self.gateway if self.link else None)
    def _block(self, s):
        clock.t += s
        self.hold += s
    def tick(self):
        if self.join_at is not None and clock.t >= self.join_at + JOIN_TIME:
            self.join_at = None
            if self.net and self.stuck:
                self.stuck = False                  # linked, but without an address
            elif self.net:
                self.link = True
                if self.deaf and self.cure is not None:
                    self.cure -= 1
                    self.deaf = self.cure > 0
    def connect(self, ssid, password, timeout=None):
        if self.link:
            return                                  # "already connected": the call does nothing
        self.joins.append(clock.t)
        self.join_at = clock.t
        self._block(timeout)
        raise ConnectionError("Unknown failure 1")
    def stop_station(self):
        self.stops.append(clock.t)
        self.stuck = self.leave_silent and self.deaf
        self._block(0.5 if self.stuck else 0.01)
        self.link, self.join_at = False, None
    def start_station(self):
        pass
    def ping(self, ip, timeout=None):
        self.ping_t.append(clock.t)
        if self.pings and not self.deaf and random.random() >= self.loss:
            self._block(0.004)
            return 0.004
        self._block(timeout)
        return None

fails, logs = [], []
def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

class Brain:
    """A brain that is online and runs its product."""
    def __init__(self, **radio):
        random.seed(387)
        clock.t = 0.0
        del logs[:]
        self.radio = r = Radio()
        for k, v in radio.items():
            setattr(r, k, v)
        wifi = types.ModuleType("wifi")
        wifi.radio = r
        wifi.PowerManagement = types.SimpleNamespace(NONE="none")
        sys.modules["wifi"] = wifi
        sys.modules.pop("noknok_rpc", None)
        import noknok_rpc as rpc
        self.rpc = rpc
        rpc.time = clock
        rpc._logfn = logs.append
        self.events, self.ups, self.carriers, self.worst = [], [], 0, 0.0
        rpc.on_event = self.events.append
        rpc._restart_http = self._carrier
        self._carrier()
        self.carriers = 0
        rpc.set_wifi_credentials("home", "pw", 80, on_up=lambda: self.ups.append(clock.t))
    def _carrier(self):
        self.carriers += 1
        self.rpc._carrier = types.SimpleNamespace(server=1, poll=lambda: None, stop=lambda: None)
    def request(self):
        self.rpc.link_alive()           # what the carrier does for every request it answers
    def reachable(self):
        return self.radio.link and not self.radio.deaf and self.rpc._carrier is not None
    def run(self, seconds, app_every=None, until=None):
        end, app = clock.t + seconds, clock.t
        while clock.t < end:
            self.radio.tick()
            if app_every and clock.t >= app and self.reachable():
                app = clock.t + app_every
                self.request()
            t0 = clock.t
            self.rpc.service(force=True)
            self.worst = max(self.worst, clock.t - t0)
            if until is not None and until():
                return True
            clock.t += 0.05
        return False
    dead = property(lambda self: self.rpc.link_stats()["dead"])
    def lose_wifi(self, seconds):
        self.radio.link = self.radio.net = False
        self.run(seconds)
        self.radio.net = True
def logged(text):
    return sum(text in str(l) for l in logs)

# 1. deaf link -> noticed, left, joined again, reachable
b = Brain()
b.run(5 * MIN)
b.radio.deaf = True
t0, n0 = clock.t, len(b.radio.ping_t)
back = b.run(10 * MIN, until=b.reachable)
check("deaf link: reachable again after %.0f s, without a restart (<= 120 s)" % (clock.t - t0),
      back and clock.t - t0 <= 120)
check("... after %d misses in a row" % b.rpc.DEAF_PINGS, len(b.radio.ping_t) - n0 >= b.rpc.DEAF_PINGS)
b.run(10 * MIN)
check("... logged once, one rejoin, counted (dead %d, drops %d)" % (b.dead, b.rpc.link_stats()["drops"]),
      logged("link DEAD") == 1 and logged("link DOWN") == 0 and b.dead == 1
      and b.rpc.link_stats()["drops"] == 1 and len(b.radio.stops) == 1 and len(b.radio.joins) == 1)
check("... the carrier was built again, once", b.carriers == 1)
check("... work after the join ran once", len(b.ups) == 1)
check("... one [WIFI] event", len(b.events) == 1 and b.events[0].startswith("[WIFI]"))
check("... the product was never held longer than %.2f s (<= 0.55 s)" % b.worst, b.worst <= 0.55)
b.radio.deaf, b.radio.cure = True, 1
b.run(5 * MIN)
check("... the same again later: recovered again, second event", b.reachable() and b.dead == 2 and len(b.events) == 2)

# 2. deaf from the join on: this router was never heard, still recovered (DEV-238)
b = Brain(deaf=True)
back = b.run(10 * MIN, until=b.reachable)
check("deaf since power-on: reachable after %.0f s (<= 120 s)" % clock.t, back and clock.t <= 120)
b.run(2 * MIN)
check("... the event is written once it is back", len(b.events) == 1)

# 3. joining does not help (router down behind a working access point, traffic blocked)
b = Brain()
b.run(MIN)
b.radio.deaf, b.radio.cure = True, None
b.run(60 * MIN)
gaps = [y - x for x, y in zip(b.radio.stops, b.radio.stops[1:])]
check("router dead for an hour: pauses grow %s, never under %d s" % ([round(g) for g in gaps], b.rpc.DEAF_WAIT_S),
      len(gaps) == 4 and all(y >= 1.8 * x for x, y in zip(gaps, gaps[1:]))
      and b.rpc.DEAF_WAIT_S <= gaps[0])
check("... one event, not one per rejoin", len(b.events) == 1)
check("... work after the join waits for the router (its NTP would stall)", not b.ups)
b.radio.deaf = False
t0 = clock.t
b.run(5 * MIN, until=lambda: b.ups)
check("... router back: reachable at once, the work after the join runs within a check (%.0f s)" % (clock.t - t0),
      b.reachable() and len(b.ups) == 1 and clock.t - t0 <= b.rpc.LINK_CHECK_S + 1)
check("... still one event", len(b.events) == 1)

# 4. a router that never answers pings
b = Brain(pings=False)
b.run(24 * 60 * MIN)
check("silent router, no app, 24 h: %d rejoins (<= %d), then none" % (len(b.radio.stops), b.rpc.DEAF_BLIND_MAX),
      len(b.radio.stops) == b.rpc.DEAF_BLIND_MAX and b.radio.stops[-1] < 10 * MIN)
check("... no event written (it would be one flash write at every start)", not b.events)
check("... online", b.reachable())
late = [y - x for x, y in zip(b.radio.ping_t[-50:], b.radio.ping_t[-49:])]
check("... pings back to one per %d s" % b.rpc.LINK_CHECK_S, min(late) >= b.rpc.LINK_CHECK_S)
b = Brain(pings=False)
b.run(6 * 60 * MIN, app_every=20)
check("silent router, app in use: never a rejoin", not b.radio.stops and b.reachable())
b.radio.deaf = True
t0 = clock.t
back = b.run(20 * MIN, until=b.reachable)
check("... and a really dead link is still noticed there (%.0f s, <= 9 min)" % (clock.t - t0),
      back and clock.t - t0 <= 9 * MIN)
b = Brain()
b.run(10 * MIN)
b.radio.pings = False
b.run(60 * MIN, app_every=20)
check("router stops answering pings, app in use: never a rejoin", not b.radio.stops)

DAY = 24 * 60 * MIN
b = Brain(pings=False)
b.run(30 * MIN)
b.lose_wifi(5 * MIN)
b.run(30 * MIN)
check("silent router restarts: online again, and the work after the join runs (%d)" % len(b.ups),
      b.reachable() and len(b.ups) == 1)
b = Brain()
b.run(10 * MIN)
b.radio.pings = False
b.run(DAY)
check("router answered once, then never again, link fine, no app, 24 h: %d rejoins (<= 9)" % len(b.radio.stops),
      len(b.radio.stops) <= 9)
n = len(b.radio.stops)
b.run(DAY)
check("... the next day: %d (<= 4)" % (len(b.radio.stops) - n), len(b.radio.stops) - n <= 4)
check("... one event in the two days", len(b.events) == 1)
b = Brain(pings=False)
b.run(DAY, app_every=60)
check("silent router, the product fetches data every minute, 24 h: %s (at most one, in the first minute)"
      % [round(t) for t in b.radio.stops], len(b.radio.stops) <= 1 and all(t < MIN for t in b.radio.stops))
b = Brain(pings=False)
b.run(DAY, app_every=3 * 60 * MIN)
check("silent router, traffic every 3 h: %d rejoins in 24 h (<= 6)" % len(b.radio.stops), len(b.radio.stops) <= 6)
b.radio.deaf, b.radio.cure = True, 1
t0 = clock.t
back = b.run(DAY, until=b.reachable)
check("... and a link that really dies later is rescued (%.1f h, <= 6.2 h)" % ((clock.t - t0) / 3600),
      back and clock.t - t0 <= 6.2 * 3600)
b = Brain(pings=False)
b.run(3 * MIN)                                      # both rejoins done, the work after them still waits
n = len(b.ups)
b.request()
b.run(1)
check("silent router: proof of traffic runs the work that waited, once", n == 0 and len(b.ups) == 1)
b.request()
b.run(MIN)
check("... and not again", len(b.ups) == 1)

# 5. healthy link, and weak ones
b = Brain()
b.run(24 * 60 * MIN)
check("healthy link, 24 h: no rejoin, nothing logged, no event",
      not b.radio.stops and not b.radio.joins and not logs and not b.events and b.dead == 0)
late = [y - x for x, y in zip(b.radio.ping_t, b.radio.ping_t[1:])]
check("... one ping per %d s, as before" % b.rpc.LINK_CHECK_S, min(late) >= b.rpc.LINK_CHECK_S)
b = Brain(loss=0.2)
b.run(24 * 60 * MIN)
check("20 %% of the pings lost, 24 h: no false alarm (%d)" % b.dead, b.dead == 0)
b = Brain(loss=0.45)
b.run(24 * 60 * MIN)
check("45 %% lost (the worst link seen, DEV-168), 24 h: %d false alarms (<= 12)" % b.dead, b.dead <= 12)
b = Brain(gateway=None)
b.run(60 * MIN)
check("no router address: nothing to judge by, no rejoin", not b.radio.stops)

b = Brain()
def no_ping(ip, timeout=None):
    raise MemoryError()
b.radio.ping = no_ping
b.run(60 * MIN)
check("ping cannot be sent (memory): no rejoin", not b.radio.stops)

# 6. a real link loss is still a drop, not a dead link
b = Brain()
b.run(5 * MIN)
b.radio.link, b.radio.net = False, False
b.run(2 * MIN)
b.radio.net = True
t0 = clock.t
back = b.run(5 * MIN, until=b.reachable)
b.run(5 * MIN)
check("real link loss: rejoined %.0f s after the network was back (<= 65 s)" % (clock.t - t0 - 5 * MIN),
      back and clock.t - t0 - 5 * MIN <= 65)
check("... a drop, not a dead link", b.rpc.link_stats()["drops"] == 1 and b.dead == 0
      and logged("link DOWN") == 1 and logged("link DEAD") == 0 and not b.events and len(b.ups) == 1)

# 7. the Pico keeps "link up" after leaving: no address at the first try, the second one works
b = Brain(leave_silent=True)
b.run(MIN)
b.radio.deaf = True
t0 = clock.t
back = b.run(10 * MIN, until=b.reachable)
check("first rejoin without an address: the next one works (%.0f s, <= 120 s)" % (clock.t - t0),
      back and clock.t - t0 <= 120 and len(b.radio.joins) == 2)
check("... product held at most %.2f s at a time (<= 0.75 s)" % b.worst, b.worst <= 0.75)

# 8. another network from the running brain (DEV-418): what was learned about the old router is gone
b = Brain(pings=False)
b.run(30 * MIN)
b.rpc._link["ssid"] = "other"
b.radio.deaf, b.radio.cure = True, 1
back = b.run(10 * MIN, until=b.reachable)
check("after a change of WiFi a dead link is noticed again", back)

print("PASS (0 failures)" if not fails else "FAIL (%d failures)" % len(fails))
sys.exit(1 if fails else 0)
