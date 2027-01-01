# noknok_rpc.py  v0.7.3 — Device Protocol v1: message dispatcher + carriers (DEV-34)
#
# v0.2 (Sue): DEV-79 — an offline brain rejoins WiFi without stalling the
#   product: most rejoin attempts only START the join (LINK_KICK_S, 0.5 s) and
#   service() then watches for the link once a second while the radio finishes
#   in the background; every LINK_FULL_EVERY-th attempt is a full LINK_JOIN_S
#   attempt as a safety net. set_wifi_credentials(on_up=) runs post-join work
#   (code.py: NTP, mDNS) once the link is back. An offline boot no longer
#   counts as a link drop.
# v0.3 (Sue): DEV-79 bench — on the Pico 2 W a 0.5 s kick finished the join in
#   the background 5/5 (link up ~3 s later; bench_dev79_kick.py, 23 Oct), so the
#   full 5 s safety-net attempts are off by default: LINK_FULL_EVERY = 0.
# v0.7 (Sue): DEV-198 — HTTP keep-alive for POST /rpc. Every request used to be
#   a new TCP connection that the brain closed; at about 1 request/s (a person
#   fiddling with the settings page) that alone cost the brain 44-72 % ping loss
#   (DEV-191 bench, DEV-198 verdict). Now a client that keeps its connection open
#   (HTTP/1.1, the app's one http.Client) sends its next request on the same
#   connection: no new handshake, no close, no TIME_WAIT on the brain. Bounded:
#   KEEPALIVE_MAX connections, KEEPALIVE_IDLE s idle, KEEPALIVE_REQS requests each;
#   an idle kept connection makes room when a new client waits. status.link
#   counts `requests` and `reused` so a test can see whether reuse happens.
# v0.7.1 (Sue): DEV-286 — a send() that times out (110/116: the client has not ACKed the
#   first segment yet) is retried like EAGAIN within SEND_BUDGET; the library retried EAGAIN
#   only, so the timeout ended the reply after its headers, uncounted. Every reply a send
#   error ends now counts in cut_replies; status.link adds send_errors / last_send_err.
# v0.7.5 (Sue): DEV-413 - a kept-alive connection whose next request had arrived but was not
#   read yet counted as idle, so a new client connecting in the same pass got it closed and the
#   request was lost unread (app "Reset device" did nothing, 2 of 2). Before evicting, the brain
#   now reads the idle candidates: one with data is busy, the oldest really quiet one makes room.
#   Test: tools/test_http_freeze.py (DEV-413 case).
# v0.8.0 (Sue): DEV-35 - authorize() may return a dict (reason, last, boot) that is merged into
#   the "unauthorized" reply; only True lets a request through. Pairing itself: noknok_pair.py.
# v0.7.3 (Sue): DEV-376 — dispatch() answers a non-string op (JSON list/object) with "unknown op"
#   instead of raising TypeError (the HTTP client got no reply), and a raising authorize() hook
#   answers "unauthorized". Test: tools/test_rpc_dispatch_types.py.
# v0.7.2 (Sue): DEV-293 — after a "Connection: close" reply the brain no longer closes
#   first: it waits up to LINGER_S (non-blocking, in poll()) for the client's close. Whoever
#   closes first keeps the TCP TIME_WAIT record for 2 x 60 s, and on CircuitPython every
#   lwIP record comes from the same RAM as the Python heap. A client opening a connection
#   per request left ~70 records per minute on the brain; under that load ping and /rpc
#   stalled for a minute (DEV-286 part 2, DEV-293). mem.link adds client_closed /
#   brain_closed (who closed first).
#
# One JSON message protocol, transport-agnostic (Confluence 113868802 §2):
#
#   → {"id": 7, "op": "settings.set", "args": {...}}
#   → {"id": 7, "op": "settings.set", "argj": "{...}", "auth": {...}}   (signed, DEV-35)
#   ← {"id": 7, "ok": true, ...result fields...}
#   ← {"id": 8, "ok": false, "error": "unknown op: foo"}
#
# The Dispatcher knows ops, not transports. A carrier turns bytes on some
# medium into dispatch() calls: the HttpCarrier (POST /rpc over the setup AP
# and over home WiFi). mDNS (noknok-XXXX.local) is on by default since code.py
# 0.36 (DEV-70; settings.toml NOKNOK_MDNS = 0 switches it off); the app still
# finds brains by scanning its /24 with `hello`. BLE is not planned (skipped by
# ADR-001); another carrier would feed the same dispatcher unchanged.
#
# Staying reachable while a product runs (spec §5): CircuitPython runs one
# thing at a time, and after setup that is the maker's `while True:` loop.
# service() is the cooperative moment, made invisible: noknok.py's module
# drivers call it at the top of every read/write (before they lock the bus),
# Conductor.sleep() calls it while sleeping, and code.py's idle loops call it
# directly. It is non-blocking and throttled (SERVICE_INTERVAL); the risk-#1
# soak of 17 Sep 2026 measured it at ~1 ms idle, 10–100 ms when a request is
# answered, ≤ 240 ms when a phone stalls mid-request (bounded by
# socket_timeout, never a hang). DEV-170 (27 Oct 2026): that bound did NOT hold
# for a client that closes after a partial request - the library's read loops
# spun on 0-byte reads forever and froze the product. DEV-169 (v0.6): a slow
# client still held the loop for its slowness. _SafeServer below now never waits
# for a client at all: one non-blocking read per open connection and pass, a
# request answered when its last byte is in (the reply goes out the library's
# own way, see _safe_server_class). service() keeps poll_max_ms /
# slow_polls (status.link) as the on-device proof. Re-entrancy: a handler that talks to a
# module re-enters service() → it returns at once (_busy). Work that must run
# OUTSIDE a module transaction (on_change callbacks, reboot) is queued with
# defer() and runs after the carrier's poll returns.
#
# Security: since DEV-35 a paired brain refuses unsigned requests on the home
# WiFi (noknok_pair.py plugs into Dispatcher.authorize: per-phone secret, HMAC +
# per-boot value + counter, ADR-018 R). Unpaired brains and setup mode stay open.

import gc
import json
import time

__version__ = "0.11.0"   # 0.11.0 = DEV-493: no reply over REPLY_LIMIT, short() for values sent back, requests of a web page refused; 0.10.2 = DEV-402: a broken request is never shown (it can hold the WiFi password), a very long id / op is not echoed; 0.10.1 = DEV-387 review: link_alive() - any answer from the network proves the link; limit on rejoins that change nothing; 0.10.0 = DEV-387 / DEV-238: a WiFi link that says "connected" but passes no traffic is left and joined again (_check_deaf); 0.9.1 = DEV-418: fresh_join() - a corrected WiFi password works on the ESP32-S3; 0.9.0 = DEV-418: link_hook (runs before the link check), kick(), _link last_err / kicked; 0.8.1 = DEV-399: first rejoin pause 5 s (LINK_FIRST_S) on a brain never online yet

SERVICE_INTERVAL = 0.05     # s between carrier polls from the implicit hook
SOCKET_TIMEOUT   = 1.0      # s a stalled client may hold poll(). 0.2 s dropped the
                            # bodies of phone requests (18 Sep): a phone's body
                            # packet can trail its headers by hundreds of ms.
MAX_BODY         = 4096     # bytes; a settings.set is ~100, a provision ~600
REQUEST_DEADLINE = 2.0      # s for the headers + the body of ONE request (DEV-170): a
                            # client that is slower, or closes half-way, is dropped.
                            # Since DEV-169 the wait costs the loop nothing (non-
                            # blocking), so it can be generous for a trailing body
MAX_PENDING      = 3        # connections being read at once; more wait in the
                            # listener's backlog
READ_POLL        = 0.001    # s every later read may wait. Not 0: a socket switched to
                            # timeout 0 broke big replies on the brain (bench 29 Oct)
FIRST_WAIT       = 0.05     # s the first read of a new connection may wait (one per pass)
SEND_TIMEOUT     = 1.0      # s one send() of the reply may wait (as noknok_rpc 0.5:
                            # normally ~0, the reply fits the send buffer)
SEND_BUDGET      = 0.5      # s for the whole reply; then it is cut off (status.link "cut")
MAX_REPLY        = 3000     # bytes: keep replies under this. Bench 30 Oct (Pi4RFID, code.py
                            # loaded): 3165 B went out in 0.15 s, a 3663 B reply stalled
                            # ~6 s with the network stack stopped (no ping) - see DEV-169
REPLY_LIMIT      = 4096     # bytes: a bigger reply is not sent, the client gets "reply too large" (DEV-493).
                            # Real replies: under 2 KB; a product at its settings limits about 2.3 KB
MAX_ID           = 64       # characters of a request's id / unknown op that a reply repeats (DEV-402)
KEEPALIVE_IDLE   = 20.0     # s a kept-alive /rpc connection may sit idle (DEV-198). Longer
                            # than the phone's HTTP client idle time (Dart: 15 s), so the
                            # PHONE closes first and the closed connection's TIME_WAIT
                            # sits in the phone's network stack, not in the brain's
KEEPALIVE_MAX    = 2        # kept-alive connections at once; with MAX_PENDING 3 one slot
                            # is always free for a new client (and an idle kept one is
                            # closed to make room when a new client is waiting)
KEEPALIVE_REQS   = 200      # requests on one connection, then it is closed and renewed
LINGER_S         = 1.0      # s a "Connection: close" reply waits for the CLIENT to close
                            # first (DEV-293). Whoever closes first keeps the TIME_WAIT
                            # record (2 x 60 s in lwIP); on the brain each one is lwIP heap
                            # taken from the same RAM as Python. Clients (curl, urllib, the
                            # app) close at once after Content-Length bytes; one that does
                            # not is closed by the brain after LINGER_S, as before
LINGER_MAX       = 4        # connections waiting for their client's close at once
SLOW_POLL_MS     = 50      # a poll longer than this counts in slow_polls
LINK_CHECK_S     = 30       # how often service() looks at the WiFi link
LINK_JOIN_S      = 5        # blocking budget for a FULL rejoin attempt
LINK_KICK_S      = 0.5      # budget of a kick: start the join, finish in the background
LINK_FULL_EVERY  = 0        # 0 = kicks only (bench-proven 23 Oct: kicks finish in the
                            # background); N = every Nth attempt is a full LINK_JOIN_S one
LINK_POLL_S      = 1.0      # while the link is down: how often to look (cheap)
GW_PING_S        = 0.2      # DEV-168: budget of the router ping after a join / per link check
LINK_FIRST_S     = 5        # DEV-399: first pause after a brain that was never online
                            # kicked its join (was LINK_CHECK_S: the Pico joined only ~30 s
                            # after power-on). 5, 10, 20, 40, then LINK_MAX_S
LINK_MAX_S       = 60       # longest pause between attempts. DEV-168: was 300 s, so a
                            # brain stayed offline up to 5 min after the WiFi was back;
                            # each attempt costs the product a LINK_KICK_S pause
# DEV-387 / DEV-238: "connected", but nothing gets through. Judged by the router pings
DEAF_PINGS       = 8        # this many missed in a row = dead (a weak link loses up to 45 %
                            # of its pings, DEV-168: 8 in a row by chance = 1 in 600)
DEAF_PING_S      = 5        # after a missed ping: the next one this soon, not LINK_CHECK_S.
                            # Never under 3 s: a ping on the ESP32 needs 2 s to clean up
DEAF_WAIT_S      = 60       # shortest pause between two rejoins of a dead link, doubled each time
DEAF_WAIT_MAX_S  = 900      # ... up to this
DEAF_ROW_MAX     = 5        # this many rejoins without a ping answer, then only one per DEAF_LATE_S:
DEAF_LATE_S      = 21600    # the router may have stopped answering pings while the link is fine
DEAF_BLIND_MAX   = 2        # the same limit for a router that never answered a ping. After it, one per
                            # DEAF_LATE_S only if something got through since the last rejoin


class BodyTooLarge(Exception):
    pass


_SafeServer = None

def _safe_server_class():
    """adafruit_httpserver's Server with a poll() that never waits for a client
    (DEV-170, DEV-169).

    The library's poll() accepts a connection and then reads it until the request
    is complete: headers until the blank line, the body until Content-Length. Two
    problems, both because /rpc is served from inside the product loop:
      DEV-170 - a client that closes half-way makes recv_into() return 0 bytes at
                once, forever: the loop spun and the whole product froze.
      DEV-169 - a slow client (weak WiFi, a phone's body packet trailing its
                headers) held the loop for exactly its slowness: the LED Button
                lagged and queued presses while the app was open.


    This poll() keeps up to MAX_PENDING open connections and reads each one once
    per call: the first read of a new connection may wait FIRST_WAIT (its data
    trails the connect by a few ms), every later read waits READ_POLL (~0). A
    request is handled in the pass in which its last byte arrives; a connection
    that closes, or is not complete after REQUEST_DEADLINE, is dropped. The reply
    goes out the library's own way (Response._send), bounded by SEND_TIMEOUT per
    send call. So one pass costs at most FIRST_WAIT + the handler + the reply
    (normally a few ms), never the client's slowness while it sends its request.
    At most one request is handled per pass.

    Bench, 29 Oct: two ways of sending the reply without blocking (a piece per
    pass; 1 KB pieces with a budget) stalled CircuitPython's send() for seconds
    in the product loop - its lwIP retry loop (ERR_MEM, up to ~10 s) ignores the
    socket timeout, and smaller/later writes ran into it, while the library's
    headers-then-body send answered a 4 KB status in ~0.1 s. Residual risk: on a
    very lossy link a big reply can still hold the loop in that retry loop;
    keeping replies small (status pages its events) is the remedy.
    Built lazily: adafruit_httpserver is only imported when a server starts."""
    global _SafeServer
    if _SafeServer is not None:
        return _SafeServer
    from adafruit_httpserver import (Server, Request, ServerStoppedError, NO_REQUEST,
                                     CONNECTION_TIMED_OUT, REQUEST_HANDLED_NO_RESPONSE,
                                     REQUEST_HANDLED_RESPONSE_SENT)

    def _need(got):
        """None while the headers are incomplete, else the request's total length
        (headers + Content-Length; for a body over MAX_BODY just the headers, so the
        route answers "body too large" instead of the body being read)."""
        end = got.find(b"\r\n\r\n")
        if end < 0:
            return None
        cl = 0
        for line in got[:end].split(b"\r\n")[1:]:
            k, _, v = line.partition(b":")
            if k.strip().lower() == b"content-length":
                try:
                    cl = int(v.strip())
                except ValueError:
                    cl = 0
        if cl > MAX_BODY:
            return end + 4                   # answer now: the route says "body too large"
        return end + 4 + max(cl, 0)

    try:
        from errno import ECONNRESET as _ECONNRESET   # the library compares with this
    except ImportError:
        _ECONNRESET = 104

    class _Bounded:
        """The client socket as the library's reply code sees it, with one total
        budget (SEND_BUDGET) for the whole reply. The library's send loop retries
        "try again" (EAGAIN) without limit - on the bench (29 Oct) that held the
        product loop 14-22 s while CircuitPython's network stack was short of
        memory. Once the budget is used up, send() reports a reset connection: the
        library then stops sending (silently) and closes the socket."""
        def __init__(self, conn):
            self.conn = conn
            self.end = time.monotonic() + SEND_BUDGET
            self.cut = False
            self.keep = False            # DEV-198: the library's close() after the reply
                                         # is skipped when the connection is kept alive
            self.linger = False          # DEV-293: ... and when the client is to close first

        def send(self, data):
            left = self.end - time.monotonic()
            if left <= 0:
                self.cut = True
                raise OSError(_ECONNRESET, "reply budget used up")   # the library gives up
            self.conn.settimeout(max(0.01, min(SEND_TIMEOUT, left)))
            try:
                return self.conn.send(data)
            except OSError as e:
                code = e.args[0] if e.args else None
                if code in (11, 110, 116):
                    # Not now (11) AND timed out (110/116: the send buffer is still
                    # full, the client has not ACKed the first segment yet) both mean
                    # "try again while the budget lasts". The library retries 11 only:
                    # a timeout used to escape it, the socket was closed after the
                    # first 1460-byte segment, and the cut never counted (DEV-286).
                    time.sleep(0.005)
                    raise OSError(11, "try again")
                self.cut = True                  # any other error ends the reply: count it
                _poll_stats["send_err"] += 1
                _poll_stats["last_err"] = code
                raise

        def recv_into(self, buf, n=0):
            return self.conn.recv_into(buf, n) if n else self.conn.recv_into(buf)

        def settimeout(self, t):
            self.conn.settimeout(t)

        def close(self):
            if (self.keep or self.linger) and not self.cut:
                return                   # kept alive: the server reads its next request;
                                         # linger: the server waits for the client's close
            self.conn.close()

    def _may_keep(request, served, kept):
        """DEV-198: may this connection stay open after the reply? Only POST /rpc
        (the app's channel; the legacy setup pages keep the library's close), only
        when the client did not ask to close (HTTP/1.1 keeps by default, 1.0 must
        ask), when the whole body was read, and within the KEEPALIVE_* bounds."""
        if request.method != "POST" or request.path != "/rpc":
            return False
        c = (request.headers.get("Connection") or "").lower()
        if "close" in c:
            return False
        if request.http_version != "HTTP/1.1" and "keep-alive" not in c:
            return False
        try:
            if int(request.headers.get("Content-Length") or 0) > MAX_BODY:
                return False             # the body was not read: the stream is unusable
        except ValueError:
            return False
        return served + 1 < KEEPALIVE_REQS and kept < KEEPALIVE_MAX

    class SafeServer(Server):
        # [[conn, addr, bytes, deadline, fresh, idle, served, linger], ...] being read.
        # idle = a kept-alive connection waiting for its next request (DEV-198);
        # served = requests already answered on this connection; linger = answered
        # with "Connection: close", waiting for the client to close first (DEV-293).
        _noknok_pending = None

        @staticmethod
        def _drop(lst, p):
            lst.remove(p)
            try:
                p[0].close()
            except Exception:
                pass

        def _quiet_idle(self, pend, idle, now):
            """DEV-413: the oldest kept connection with nothing on its way, or None.
            One that has new bytes keeps them and becomes busy; one its client has
            closed is dropped (that frees its slot)."""
            for p in idle:
                try:
                    n = p[0].recv_into(self._buffer, len(self._buffer))
                except OSError as e:
                    if (e.args[0] if e.args else None) in (11, 110, 116):
                        return p                     # nothing waiting: really idle
                    self._drop(pend, p)              # reset etc.
                    continue
                if not n:
                    self._drop(pend, p)              # the client closed it
                    continue
                p[2] += bytes(self._buffer[:n])      # a request is on its way: keep it
                p[5] = False
                p[3] = now + REQUEST_DEADLINE
            return None

        def poll(self):
            if self.stopped:
                raise ServerStoppedError
            if self._noknok_pending is None:
                self._noknok_pending = []
            pend = self._noknok_pending
            now = time.monotonic()
            # Lingering connections (DEV-293) do not take a MAX_PENDING slot: they only
            # wait for their client's close. Past LINGER_MAX the oldest is closed by us.
            ling = [p for p in pend if p[7]]
            while len(ling) > LINGER_MAX:
                self._drop(pend, ling.pop(0))
                _poll_stats["ling_closed"] += 1
            busy = len(pend) - len(ling)
            victim = None
            if busy >= MAX_PENDING:
                # DEV-413: a kept connection counts as idle until its next request has
                # been READ. Look first: one that has a request on its way is busy, not
                # a victim (before, a factory_reset sent on it was dropped unread when a
                # new client connected in the same pass, and the app saw only a close).
                victim = self._quiet_idle(pend, [p for p in pend if p[5] and not p[7]], now)
                busy = len(pend) - len(ling)
            if busy < MAX_PENDING or victim is not None:
                try:
                    conn, addr = self._sock.accept()
                except OSError as e:
                    if (e.args[0] if e.args else None) not in (11, 104, 110, 116):
                        raise
                else:
                    if busy >= MAX_PENDING:
                        # DEV-198: a new client waits and every slot is taken: the
                        # oldest really idle kept-alive connection makes room (its
                        # client simply opens a new one next time).
                        self._drop(pend, victim)
                        _poll_stats["evicted"] += 1
                    # The first read may wait FIRST_WAIT: the request's data trails the
                    # connect by a few ms, and the product loop may not come back here
                    # for a second (bench, 29 Oct: 1.15 s per request without this).
                    # Every later read is non-blocking.
                    conn.settimeout(FIRST_WAIT)
                    pend.append([conn, addr, b"", now + REQUEST_DEADLINE, True, False, 0, False])
            result = NO_REQUEST
            for p in list(pend):
                conn = p[0]
                try:
                    n = conn.recv_into(self._buffer, len(self._buffer))
                except OSError as e:
                    if (e.args[0] if e.args else None) not in (11, 110, 116):
                        self._drop(pend, p)          # reset etc.
                        continue
                    n = None                         # nothing new yet
                if p[4]:
                    p[4] = False
                    conn.settimeout(READ_POLL)       # from now on: (almost) non-blocking
                if p[7]:                             # lingering after a "close" reply:
                    if n is not None:                # the client closed (0) or sent more
                        self._drop(pend, p)          # (ignored): close our end now
                        _poll_stats["ling_ok" if n == 0 else "ling_closed"] += 1
                    elif now > p[3]:
                        self._drop(pend, p)          # the client did not close: we do
                        _poll_stats["ling_closed"] += 1
                    continue
                if n == 0:
                    self._drop(pend, p)              # the client closed: no request
                    if not p[5]:                     # (an idle kept one closing is normal)
                        result = CONNECTION_TIMED_OUT
                    continue
                if n:
                    if p[5]:                         # the next request on a kept connection:
                        p[5] = False                 # from now on the normal request deadline
                        p[3] = now + REQUEST_DEADLINE
                    p[2] += bytes(self._buffer[:n])
                need = _need(p[2])
                if need is not None and len(p[2]) >= need:
                    pend.remove(p)
                    return self._answer(conn, p[1], p[2][:need], p[6], p[2][need:])
                if now > p[3] or len(p[2]) > MAX_BODY + 2048:
                    self._drop(pend, p)              # too slow, headers too long, or idle
                    if not p[5]:                     # for KEEPALIVE_IDLE
                        result = CONNECTION_TIMED_OUT
            return result

        def _answer(self, conn, addr, raw, served=0, rest=b""):
            """Handler + reply, as the library's poll() does after its reads.
            served = requests answered before on this connection; rest = bytes
            that came after this request (the start of the next one). DEV-198:
            a /rpc connection the client keeps open goes back to the pending list
            as idle instead of being closed."""
            link = None
            try:
                # Free Python memory BEFORE the handler and the reply allocate theirs.
                # CircuitPython 10 grows the Python heap on demand, and on the bench
                # the network died the moment the heap ran short (30 Oct). With
                # code.py loaded, one oversized `status` reply (~3.7 KB) left the
                # network broken for good under 0.6 (no ping, every reply cut after
                # its header); with this collect it recovered after each call. The
                # size itself is capped in code.py (MAX_REPLY below, DEV-169).
                gc.collect()
                link = _Bounded(conn)
                request = Request(self, link, addr, raw)
                pend = self._noknok_pending
                kept = sum(1 for q in pend if q[6] > 0) if pend else 0
                link.keep = _may_keep(request, served, kept)
                link.linger = not link.keep          # DEV-293: let the client close first
                handler = self._find_handler(request.method, request.path)
                response = self._handle_request(request, handler)
                _poll_stats["req"] += 1
                link_alive()
                if served:
                    _poll_stats["reused"] += 1
                if response is None:
                    conn.close()
                    return REQUEST_HANDLED_NO_RESPONSE
                self._set_default_server_headers(response)
                if link.keep:
                    response._headers.setdefault("Connection", "keep-alive")
                    response._headers.setdefault("Keep-Alive",
                                                 "timeout=%d" % KEEPALIVE_IDLE)
                link.end = time.monotonic() + SEND_BUDGET   # the budget is for sending
                response._send()                     # the library's way; it closes conn
                                                     # (link.close: not when kept)
                if link.cut:
                    _poll_stats["cut"] += 1
                elif link.linger:
                    # The reply said "Connection: close". Wait (LINGER_S, non-blocking)
                    # for the client to close first, so the TIME_WAIT record is kept by
                    # the client, not by the brain's lwIP heap (DEV-293).
                    conn.settimeout(READ_POLL)       # never the send timeout: reads in
                    if pend is None:                 # poll() must not hold the loop
                        pend = self._noknok_pending = []
                    pend.append([conn, addr, b"", time.monotonic() + LINGER_S,
                                 False, True, served + 1, True])
                elif link.keep:
                    # Back to the pending list: idle until the client's next request
                    # (or KEEPALIVE_IDLE), at once busy if that request already began.
                    conn.settimeout(READ_POLL)
                    t = time.monotonic()
                    if pend is None:
                        pend = self._noknok_pending = []
                    pend.append([conn, addr, rest,
                                 t + (REQUEST_DEADLINE if rest else KEEPALIVE_IDLE),
                                 False, not rest, served + 1, False])
                return REQUEST_HANDLED_RESPONSE_SENT
            except Exception:
                if link is not None and link.cut:
                    _poll_stats["cut"] += 1      # DEV-286: a reply a send error ended is a cut too
                try:
                    conn.close()
                except Exception:
                    pass
                raise

    _SafeServer = SafeServer
    return SafeServer


class RpcError(Exception):
    """Raise from a handler to answer {"ok": false, "error": code}."""
    def __init__(self, code, detail=None):
        super().__init__(code)
        self.code, self.detail = code, detail


def _short_id(v):
    """The request id to send back; None if it is very long. The reply to any stranger's request
    must stay small: one over about 3.6 KB stalled the network stack (MAX_REPLY, DEV-402)."""
    if v is None or (isinstance(v, int) and -(1 << 53) < v < (1 << 53)):
        return v
    if isinstance(v, str):
        return v if len(v) <= MAX_ID else None
    try:
        return v if len(json.dumps(v)) <= MAX_ID else None
    except Exception:
        return None


def short(v, limit=MAX_ID):
    """A value of the request (or an error text) for the reply: whole if it is small, else its start (DEV-493)."""
    try:
        text = v if isinstance(v, str) else json.dumps(v)
    except Exception:
        text = type(v).__name__
    return v if len(text) <= limit else text[:limit] + "..."


def from_web_page(request, own=False):
    """True if the request has an `Origin` header (DEV-493); the app and scripts do not send one.
    own = the setup page of this brain itself is allowed (same address as the request went to)."""
    o = request.headers.get("Origin")
    return bool(o) and not (own and o.lower() == "http://" + (request.headers.get("Host") or "").lower())


class Dispatcher:
    """op name → handler(args: dict, msg: dict) -> dict | None."""

    def __init__(self):
        self._ops = {}
        self.authorize = None       # fn(msg) -> True | False | {reason...}; None = open.
                                    # DEV-35: noknok_pair.authorize (may rewrite msg["args"])

    def register(self, op, fn):
        self._ops[op] = fn
        return fn

    def op(self, name):
        """Decorator form: @dispatcher.op("hello")."""
        def deco(fn):
            self._ops[name] = fn
            return fn
        return deco

    def ops(self):
        return sorted(self._ops)

    def dispatch(self, msg):
        """Never raises. Always returns a reply dict echoing the request id."""
        if not isinstance(msg, dict):
            return {"id": None, "ok": False, "error": "bad message"}
        mid, op = _short_id(msg.get("id")), msg.get("op")
        # A list or object as op is unhashable: .get() raised TypeError and the client got no reply.
        fn = self._ops.get(op) if isinstance(op, str) else None
        if fn is None:
            return {"id": mid, "ok": False, "error": "unknown op: %s" % (op[:MAX_ID] if isinstance(op, str) else type(op).__name__,)}
        global _last_req
        _last_req = time.monotonic()
        if self.authorize is not None:
            try:
                allowed = self.authorize(msg)
            except Exception:
                allowed = False              # a failing check never lets a request through
            if allowed is not True:          # DEV-35: a dict says why (reason, last, boot)
                out = {"id": mid, "ok": False, "error": "unauthorized"}
                if isinstance(allowed, dict):
                    out.update(allowed)
                    out["ok"], out["error"], out["id"] = False, "unauthorized", mid
                return out
        args = msg.get("args") or {}
        if not isinstance(args, dict):
            return {"id": mid, "ok": False, "error": "bad args"}
        try:
            res = fn(args, msg)
        except RpcError as e:
            out = {"id": mid, "ok": False, "error": e.code}
            if e.detail is not None:
                out["detail"] = short(e.detail, 160)
            return out
        except Exception as e:
            # DEV-493: only the kind goes out; the text may hold anything a handler worked with
            _logfn("[rpc] %s failed: %r" % (op, e))
            return {"id": mid, "ok": False, "error": "internal", "detail": type(e).__name__}
        out = {"id": mid, "ok": True}
        if isinstance(res, dict):
            out.update(res)
        return out


_dispatcher = None
def dispatcher():
    """The brain's one Dispatcher (lazy). code.py registers the ops."""
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = Dispatcher()
    return _dispatcher


# ── HTTP carrier ─────────────────────────────────────────────────────────────

class HttpCarrier:
    """POST /rpc on an adafruit_httpserver Server. `server` is exposed so
    code.py can keep its legacy routes (/connect, /roles/*, captive-portal
    pages) on the same listener — they are adapters over the dispatcher."""

    def __init__(self, disp=None, logfn=print):
        self.dispatcher = disp or dispatcher()
        self.server = None
        self.log = logfn

    def start(self, pool, port=80, debug=False):
        from adafruit_httpserver import Request, Response, POST
        srv = _safe_server_class()(pool, debug=debug)       # DEV-170: bounded reads
        d = self.dispatcher

        @srv.route("/rpc", POST)
        def _rpc(request: Request):
            if from_web_page(request):
                self.log("[rpc] request of a web page refused")
                return Response(request, '{"id": null, "ok": false, "error": "web page refused"}',
                                content_type="application/json", status=(403, "Forbidden"))
            body = None                  # the except below reads it (was a NameError)
            try:
                body = self._full_body(request)
                if isinstance(body, (bytes, bytearray, memoryview)):
                    body = bytes(body).decode("utf-8")
                msg = json.loads(body)
            except BodyTooLarge as e:
                reply = {"id": None, "ok": False, "error": "body too large", "limit": MAX_BODY}
            except Exception as e:
                # DEV-402: never the text itself, not even a part: a setup request that arrives
                # cut off holds a WiFi password the log filter does not know yet.
                why = repr(e) if isinstance(e, OSError) else type(e).__name__
                self.log("[rpc] bad json (%s): len=%s ct=%r cl=%r" % (
                    why, len(body) if body else 0,
                    request.headers.get("Content-Type"),
                    request.headers.get("Content-Length")))
                _last_bad["len"] = len(body) if body else 0
                _last_bad["error"] = why
                reply = {"id": None, "ok": False, "error": "bad json"}
            else:
                reply = d.dispatch(msg)
            text = json.dumps(reply)
            if len(text) > REPLY_LIMIT:
                self.log("[rpc] reply of %d bytes not sent" % len(text))
                text = json.dumps({"id": reply.get("id"), "ok": False, "error": "reply too large", "limit": REPLY_LIMIT})
            return Response(request, text, content_type="application/json")

        srv.start("0.0.0.0", port=port)
        try:
            srv.socket_timeout = SOCKET_TIMEOUT
        except Exception:
            pass                                 # older library: default applies
        self.server = srv
        return srv

    BODY_GRACE = 1.0        # s to wait for the rest of a body that is still in flight

    def _full_body(self, request):
        """The request body, complete. adafruit_httpserver hands over whatever
        arrived with the headers; when a client sends headers and body as two
        TCP segments a few ms apart (Python urllib does, phones may) the body
        can be missing (bench, 17 Sep 2026: 5 ms gap → empty body). Read the
        remainder from the connection ourselves, bounded by BODY_GRACE."""
        body = bytes(request.body or b"")
        try:
            need = int(request.headers.get("Content-Length") or 0)
        except Exception:
            need = 0
        if need > MAX_BODY or len(body) > MAX_BODY:
            raise BodyTooLarge()
        if len(body) >= need:
            return body
        conn = getattr(request, "connection", None)
        if conn is None:
            return body
        buf = bytearray(256)
        t0 = time.monotonic()
        end = t0 + self.BODY_GRACE
        why = "time up"
        # DEV-110: "not there yet" (EAGAIN 11) and "timed out" (110/116) mean the
        # rest is still in flight - keep waiting until BODY_GRACE is used up. The
        # old loop gave up at the first such error, so a body a few ms late could
        # come out as "0 of 39 bytes". Only a closed connection or another error
        # ends it early.
        while len(body) < need:
            left = end - time.monotonic()
            if left <= 0:
                break
            try:
                conn.settimeout(max(0.05, left))
                n = conn.recv_into(buf)
            except OSError as e:
                code = e.args[0] if e.args else None
                if code in (11, 110, 116):
                    time.sleep(0.01)
                    continue
                why = "error %r" % (e,)
                break
            except Exception as e:
                why = "error %r" % (e,)
                break
            if not n:
                why = "connection closed"
                break
            body += bytes(buf[:n])
        if len(body) < need:
            self.log("[rpc] short body: %d of %d bytes after %.2f s (%s)"
                     % (len(body), need, time.monotonic() - t0, why))
        return body

    def poll(self):
        """One non-blocking service pass. A client stalling mid-request makes
        the library's recv() time out (errno 110/116); that request is dropped
        and this returns None — the product loop is never held longer than
        SOCKET_TIMEOUT."""
        if self.server is None:
            return None
        try:
            return self.server.poll()
        except OSError as e:
            if e.errno in (110, 116):
                return None
            raise

    def stop(self):
        if self.server is not None:
            try:
                self.server.stop()
            except Exception:
                pass
            self.server = None


# ── Servicing ────────────────────────────────────────────────────────────────

_last_bad = {}              # last unparseable request, for `status` (diagnostics)
_carrier  = None
_next     = 0.0
_busy     = False
_deferred = []
_logfn    = print
_err_next = 0.0             # rate limit for poll-error log lines
_last_req = 0.0             # monotonic time of the last known op (DEV-212: silence while parked)
_link     = {"ssid": None, "password": None, "next": 0.0, "was_up": True,
             "drops": 0, "rejoins": 0, "port": 80, "backoff": LINK_CHECK_S,
             "retry_at": 0.0, "on_up": None, "gw_miss": 0, "gw_ok": 0,
             "kicked": -60.0, "last_err": None,     # DEV-418: time and error of the last attempt
             # DEV-387: network these are about / its router answers pings / pings missed in a row /
             # link_alive() calls: all, at the first miss, at the last rejoin / traffic without ping answers /
             # rejoins of a dead link: since boot, in a row, time of the last, pause / on_up still to do, event written
             "net": None, "seen": False, "miss": 0, "alive": 0, "alive0": 0, "alive1": 0, "heard": False,
             "dead": 0, "dead_row": 0, "dead_at": 0.0, "dead_wait": 0, "owed": False, "told": False}
on_event = None             # DEV-238: fn(text), writes a line of the event history (code.py: event)
link_hook = None            # DEV-418: fn() -> bool, called before every link check; False = remove it

def set_wifi_credentials(ssid, password, port=80, on_up=None):
    """Let service() re-join the home network after a router reboot, or join it
    for the first time on a brain that booted offline (DEV-79), and bring the
    HTTP carrier back (Sam #6). Rate-limited, bounded, only from the servicing
    slot — never inside a module read. on_up() runs (deferred) each time the
    link comes back: post-join work such as NTP."""
    _link["ssid"], _link["password"], _link["port"] = ssid, password, port
    _link["on_up"] = on_up
    try:
        import wifi
        _link["was_up"] = bool(wifi.radio.connected)   # offline boot = not a "drop"
    except Exception:
        pass
    if not _link["was_up"] and not _link["rejoins"]:
        _link["backoff"] = LINK_FIRST_S                # DEV-399: never online yet: try again soon

def _radio_up():
    # DEV-399: on the ESP32-S3 a join that finishes in the background (patched CP) is
    # "connected" before DHCP is done, with ipv4_address 0.0.0.0 (the Pico gives None):
    # not up yet, else the router ping and the "joined" line come too early.
    import wifi
    ip = wifi.radio.ipv4_address
    return bool(wifi.radio.connected) and ip is not None and str(ip) != "0.0.0.0"

def _ping_gateway():
    """One ping to the router, at most GW_PING_S. DEV-168 (bench 31 Oct): after a
    30-min outage the brain rejoined but stayed unreachable for 13 more minutes -
    it only ever answers, and the network kept a stale path to it. Sending
    something ourselves refreshes that path. Also the cheapest health check:
    gw_ok / gw_miss count the router pings that came back / did not. (No RSSI:
    wifi.radio.ap_info is not implemented on the Pico 2 W, CP 10.3.1.) Never
    raises."""
    try:
        import wifi
        gw = wifi.radio.ipv4_gateway
        if gw is None:
            return None
        t = wifi.radio.ping(gw, timeout=GW_PING_S)
        _link["miss"] = 0 if t is not None else _link["miss"] + 1
    except Exception:
        t = None                    # no ping was sent (memory): says nothing about the link (DEV-387)
    _link["gw_ok" if t is not None else "gw_miss"] += 1
    return t

def link_alive():
    """Something came back over the home WiFi (a request, a fetch, the time): the link works, whatever
    the router pings say. Runs the work after a join that waited for a sign of life."""
    _link["alive"] += 1
    if _link["owed"] and _link["was_up"]:
        _link["owed"] = False
        defer(_link["on_up"])

def _tell(text):
    """One line for the event history, written after this service pass."""
    _link["told"] = True
    if on_event is not None:
        defer(lambda: on_event(text))

def _check_deaf(now, t):
    """DEV-387 / DEV-238, after each router ping (t = its answer) on a link that says "connected".

    DEAF_PINGS misses in a row: the link is dead. Leave the network and close the carrier; the rejoin
    of _watch_link() does the rest. Leaving comes first because connect() does nothing while the radio
    still says "connected". It costs the product at most 0.5 s, once per rejoin; the kick is a later pass.

    Not every router answers pings, and each needless rejoin is about 4 s offline. So any other traffic
    counts as proof (link_alive()), and rejoins that change nothing get rare (DEAF_ROW_MAX, DEAF_BLIND_MAX)."""
    k = _link
    if k["net"] != k["ssid"]:                       # first look, or another network since (DEV-418)
        k.update(net=k["ssid"], seen=False, heard=False, dead_row=0, told=False,
                 miss=0 if t is not None else min(k["miss"], 1))
    if t is not None:
        if k["dead_row"]:
            text = "[WIFI] the router answers again after %d rejoin(s) of a dead link" % k["dead_row"]
            _logfn(text) if k["told"] else _tell(text)
        k.update(seen=True, heard=False, dead_row=0, told=False)
        link_alive()
        return
    if not k["miss"]:
        return                                      # no router address: nothing to judge by
    if k["miss"] == 1:
        k["alive0"] = k["alive"]
    if k["miss"] < DEAF_PINGS:
        if not k["heard"]:
            k["next"] = now + DEAF_PING_S
        return
    if k["alive"] != k["alive0"]:                   # something got through: the router is just silent
        k.update(seen=False, heard=True, miss=0)    # and from here on the pings stay LINK_CHECK_S apart
        return
    if k["dead_row"]:
        late = k["dead_row"] >= (DEAF_ROW_MAX if k["seen"] else DEAF_BLIND_MAX)
        if late and not k["seen"] and k["alive"] == k["alive1"]:
            return
        if now < k["dead_at"] + (DEAF_LATE_S if late else k["dead_wait"]):
            return
    k["dead"] += 1
    k["drops"] += 1
    wait = min(DEAF_WAIT_MAX_S, DEAF_WAIT_S * 2 ** min(k["dead_row"], 8))
    k["dead_row"] += 1
    k.update(dead_at=now, dead_wait=wait, alive1=k["alive"])
    _logfn("[wifi] link DEAD - no router reply to %d pings - rejoin (%d in a row)" % (k["miss"], k["dead_row"]))
    if k["seen"] and not k["told"]:     # a router that may just be silent: that would be a write per start
        _tell("[WIFI] connected, but no answer from the router - joining again")
    k["miss"] = 0
    try:
        import wifi
        wifi.radio.stop_station()
    except Exception as e:
        _logfn("[wifi] leaving the network: %r" % (e,))
    stop_http()                                     # _link_up() builds a new one
    k.update(was_up=False, backoff=LINK_CHECK_S, retry_at=0.0, next=0.0)

def _link_up(how):
    """The link is (back) up: reset the backoff, rebuild the carrier, run on_up."""
    _link["backoff"] = LINK_CHECK_S
    _link["retry_at"] = 0.0
    back = not _link["was_up"]
    _link["was_up"] = True
    if back:
        import wifi
        # A join may bring the radio's power save back; with it the brain only
        # listens now and then (lost pings, empty bodies). start_http() switched
        # it off, but the carrier is often reused after a rejoin (DEV-168).
        no_power_save(_logfn)
        t = _ping_gateway()
        _logfn("[wifi] %s — %s (router %s)" % (
            how, wifi.radio.ipv4_address,
            "%d ms" % (t * 1000) if t is not None else "no answer"))
    if _carrier is None or _carrier.server is None:
        _restart_http()                     # first time online, or after a drop
    if back and _link["on_up"] is not None:
        if t is None and _link["dead_row"] and time.monotonic() < _link["dead_at"] + DEAF_WAIT_S:
            _link["owed"] = True            # our own rejoin, no answer: its NTP could hold the product up
        else:
            _link["owed"] = False
            defer(_link["on_up"])
    if back:
        _check_deaf(time.monotonic(), t)

def _watch_link(now):
    """Called from service(): note drops, rejoin with backoff (DEV-79).

    Up: look again in LINK_CHECK_S and ping the router (dead link: _check_deaf()).
    Down: look every LINK_POLL_S (a kicked join
    may complete in the background), and start a new attempt when its backoff
    (30 -> 60 s, then every 60 s) is over. A kick blocks the product for at
    most LINK_KICK_S; every LINK_FULL_EVERY-th attempt blocks up to LINK_JOIN_S
    so the brain still joins if a kick cannot finish on its own."""
    if not _link["ssid"] or now < _link["next"]:
        return
    try:
        up = _radio_up()
    except Exception:
        return
    if up:
        _link["next"] = now + LINK_CHECK_S
        back = not _link["was_up"]
        _link_up("link is back" if _link["rejoins"] == 0 else
                 "joined (attempt %d)" % _link["rejoins"])
        if not back:
            _check_deaf(now, _ping_gateway())   # also keeps the network's path to us fresh
        return
    if _link["was_up"]:
        _link["drops"] += 1
        _logfn("[wifi] link DOWN — rejoin with backoff (%d s .. %d s)"
               % (LINK_CHECK_S, LINK_MAX_S))
    _link["was_up"] = False
    _link["miss"] = 0
    _link["next"] = now + LINK_POLL_S
    if now < _link["retry_at"]:
        return                              # waiting: backoff, or a kicked join running
    backoff = _link.get("backoff", LINK_CHECK_S)
    _link["retry_at"] = now + backoff
    _link["backoff"] = min(LINK_MAX_S, backoff * 2)
    _link["rejoins"] += 1
    full = bool(LINK_FULL_EVERY) and _link["rejoins"] % LINK_FULL_EVERY == 0
    err = kick(_link["ssid"], _link["password"], LINK_JOIN_S if full else LINK_KICK_S)
    if err:
        # A kick usually "fails" with a timeout while the join goes on; the
        # next LINK_POLL_S look sees the link if it completes.
        _logfn("[wifi] rejoin attempt %d (%s): %s — next in %d s"
               % (_link["rejoins"], "full" if full else "kick", err, backoff))
        return
    try:
        if _radio_up():
            _link_up("rejoined (attempt %d)" % _link["rejoins"])
    except Exception:
        pass

_join_pw = None                          # (network, password) of the last join

def fresh_join(ssid, password):
    """Call before every radio.connect(). DEV-418, bench 24 Dec 2026: after a wrong password the
    ESP32-S3 keeps trying it in the background and ignores another password for the same network,
    for good. Restarting the station (1 ms, a hotspot stays up) makes it take the new one.
    Not on the Pico: it does not need it."""
    global _join_pw
    import sys, wifi
    old, _join_pw = _join_pw, (ssid, password or "")
    if old is None or old[0] != ssid or old == _join_pw or sys.platform.startswith("RP2"):
        return
    try:
        wifi.radio.stop_station()
        wifi.radio.start_station()
    except Exception as e:
        _logfn("[wifi] station restart: %r" % (e,))

def kick(ssid, password, timeout=LINK_KICK_S):
    """Start a join; the radio finishes it in the background. Returns the error text or None."""
    try:
        import gc, wifi
        gc.collect()
        fresh_join(ssid, password)
        wifi.radio.connect(ssid, password or "", timeout=timeout)
        err = None
    except Exception as e:
        err = "%s: %s" % (type(e).__name__, e)
    _link["last_err"], _link["kicked"] = err, time.monotonic()
    return err

def _run_link_hook():
    global link_hook
    try:
        more = link_hook()
    except Exception as e:
        _logfn("[rpc] link hook failed: %r" % (e,))
        more = False
    if not more:
        link_hook = None

def _restart_http():
    """The listener does not survive a lost link — rebuild it."""
    try:
        import wifi, socketpool
        start_http(socketpool.SocketPool(wifi.radio), _link["port"], _logfn)
        _logfn("[rpc] carrier restarted on %s" % wifi.radio.ipv4_address)
    except Exception as e:
        _logfn("[rpc] carrier restart failed: %r" % (e,))

_poll_stats = {"max_ms": 0, "slow": 0, "n": 0, "cut": 0,
               "req": 0, "reused": 0, "evicted": 0,      # DEV-198 keep-alive counters
               "send_err": 0, "last_err": None,          # DEV-286: replies a send error ended
               "ling_ok": 0, "ling_closed": 0}           # DEV-293: who closed first

def link_stats():
    """WiFi link counters + how long the app channel held the product loop:
    poll_max_ms = the longest single poll since the previous call (then reset),
    slow_polls = polls over SLOW_POLL_MS since boot, polls = polls since boot."""
    st = {"drops": _link["drops"], "rejoins": _link["rejoins"],
          "backoff": _link.get("backoff"), "poll_max_ms": _poll_stats["max_ms"],
          "slow_polls": _poll_stats["slow"], "polls": _poll_stats["n"],
          "cut_replies": _poll_stats["cut"], "requests": _poll_stats["req"],
          "reused": _poll_stats["reused"], "ka_evicted": _poll_stats["evicted"],
          "send_errors": _poll_stats["send_err"], "last_send_err": _poll_stats["last_err"],
          "client_closed": _poll_stats["ling_ok"], "brain_closed": _poll_stats["ling_closed"],
          "gw_miss": _link["gw_miss"],
          "gw_ok": _link["gw_ok"], "dead": _link["dead"]}
    _poll_stats["max_ms"] = 0
    return st

def no_power_save(logfn=print):
    """Keep the radio awake. In power-save mode the CYW43 only listens every
    beacon interval, so the second packet of a request (a phone sends headers
    and body separately) trails by hundreds of ms — bodies were arriving empty
    and every reply took ~0.4 s. A mains-powered product has no reason to save
    radio power."""
    try:
        import wifi
        wifi.radio.power_management = wifi.PowerManagement.NONE
        logfn("[wifi] power management off (low latency)")
    except Exception as e:
        logfn("[wifi] power management not settable (%r)" % (e,))

def start_http(pool, port=80, logfn=print):
    """Bind the HTTP carrier (setup AP or home WiFi). Returns the carrier."""
    global _carrier, _logfn
    _logfn = logfn
    no_power_save(logfn)
    stop_http()
    _carrier = HttpCarrier(dispatcher(), logfn)
    _carrier.start(pool, port)
    return _carrier

def stop_http():
    global _carrier
    if _carrier is not None:
        _carrier.stop()
        _carrier = None

def carrier():
    return _carrier

def last_request():
    """time.monotonic() of the last request with a known op, 0.0 before the first one."""
    return _last_req

def defer(fn):
    """Run fn after the current service pass, outside any module transaction
    and after the reply has been sent (reboot, factory reset, on_change)."""
    _deferred.append(fn)

def service(force=False):
    """Pump pending messages. Non-blocking, throttled, re-entrancy-safe; a
    no-op when no carrier is up (offline product) — so it is always safe to
    call, from a driver, a sleep, or a loop."""
    global _next, _busy, _err_next
    if _busy:
        return
    _feed()                                  # bench watchdog, if armed
    now = time.monotonic()
    if not force and now < _next:
        return
    _next = now + SERVICE_INTERVAL
    _busy = True
    try:
        if link_hook is not None:
            _run_link_hook()
        _watch_link(now)
        if _carrier is not None:
            t0 = time.monotonic_ns()      # ns: the float clock loses ms after days
            try:
                _carrier.poll()
            except Exception as e:
                if now >= _err_next:         # one line per 10 s, not one per poll
                    _err_next = now + 10
                    try:                     # an allocation failure shows up as
                        import gc            # "Unparseable raw_request" (29 Oct)
                        free = gc.mem_free()
                    except Exception:
                        free = -1
                    # DEV-181: type + a short message only. repr(e) of a parse error
                    # carries the whole raw request (~200 B), and the log line is kept
                    # in code.py's RAM ring.
                    cause = getattr(e, "__cause__", None)
                    _logfn("[rpc] poll error: %s: %s%s (mem_free %d)"
                           % (type(e).__name__, str(e)[:48],
                              " (cause %s)" % type(cause).__name__ if cause else "", free))
            ms = (time.monotonic_ns() - t0) // 1000000
            _poll_stats["n"] += 1
            if ms > _poll_stats["max_ms"]:
                _poll_stats["max_ms"] = ms
            if ms > SLOW_POLL_MS:
                _poll_stats["slow"] += 1
    finally:
        _busy = False
    while _deferred:
        fn = _deferred.pop(0)
        try:
            fn()
        except Exception as e:
            _logfn("[rpc] deferred call failed: %r" % (e,))


# ── Bench watchdog ───────────────────────────────────────────────────────────

_wdt = None

def arm_watchdog(seconds=8, logfn=print):
    """Hardware watchdog fed by service(). Once armed it cannot be disarmed on
    RP2 — a hang (or a product that never services for `seconds`) resets the
    board. Bench diagnostics only; see code.py start_app_channel()."""
    global _wdt
    try:
        import microcontroller
        from watchdog import WatchDogMode
        w = microcontroller.watchdog
        w.timeout = seconds
        w.mode = WatchDogMode.RESET
        w.feed()
        _wdt = w
        logfn("[wdt] armed: %d s RESET (bench)" % seconds)
    except Exception as e:
        logfn("[wdt] unavailable (%r)" % (e,))

def _feed():
    if _wdt is not None:
        try:
            _wdt.feed()
        except Exception:
            pass


# ── mDNS ─────────────────────────────────────────────────────────────────────

_mdns = None

def device_name():
    """`noknok-XXXX` — last two bytes of the MCU unique id (spec §2.1)."""
    import microcontroller
    uid = microcontroller.cpu.uid
    return "noknok-%02x%02x" % (uid[-2], uid[-1])

def start_mdns(port=80, logfn=print):
    """Advertise this brain as <device_name>.local so the app can find it on
    the home network without knowing its IP. Best-effort; never raises."""
    global _mdns
    try:
        import mdns
        import wifi
        srv = mdns.Server(wifi.radio)
        srv.hostname = device_name()
        srv.advertise_service(service_type="_http", protocol="_tcp", port=port)
        _mdns = srv                              # keep a reference: GC would stop it
        logfn("[mdns] advertising %s.local" % srv.hostname)
        return srv
    except Exception as e:
        logfn("[mdns] not started (%r)" % (e,))
        return None
