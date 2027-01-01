# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# noknok_ntp.py - DEV-465: internet time without making the product wait.
#
# CircuitPython's own name lookup (getaddrinfo) blocks for about 7 s per name when the internet does not
# answer, and has no time limit to set. adafruit_ntp looks up four names, one after the other: 27 s.
# So this module sends the name question (DNS) and the time question (NTP) itself, over one UDP socket
# that never waits. step() sends or looks for an answer and returns at once; the caller calls it again.
#
# One try = name question + time question, WAIT_S for each answer; TRIES tries, each with another server.
# Tries are counted, not seconds: a product that calls rarely still gets its answers read.
#
# Loaded for a moment when needed, then dropped (ADR-016): keeps no state in the module.

import os
import struct
import time

__version__ = "1.0.1"

SERVERS = ("0.adafruit.pool.ntp.org", "1.adafruit.pool.ntp.org", "2.adafruit.pool.ntp.org", "3.adafruit.pool.ntp.org")
WAIT_S = 2
TRIES = len(SERVERS)
NTP_TO_UNIX = 2208988800        # 1900 -> 1970
VALID_AFTER = 1700000000        # an earlier date is not a real one (as noknok_clock)
VALID_BEFORE = 4102444800       # 2100, nor is a later one (DEV-471, noknok_clock.MAX_UTC)
NOTHING_YET = (11, 110, 116)    # EAGAIN, and the two numbers of "timed out"


def question(name, ident):
    """The DNS question for the IPv4 address of `name`."""
    q = ident + b"\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"      # recursion wanted, 1 question
    for part in name.split("."):
        q += bytes([len(part)]) + part.encode()
    return q + b"\x00\x00\x01\x00\x01"


def address(buf, n, asked):
    """The first IPv4 address in the DNS answer buf[:n] to the question `asked`. None = the name has none.
    Raises ValueError when it is not the answer to that question, IndexError when it is cut short."""
    at = len(asked)
    if n < at or buf[:2] != asked[:2] or not buf[2] & 0x80 or bytes(buf[12:at]).lower() != asked[12:].lower():
        raise ValueError("not our answer")
    if buf[3] & 0x0F:
        return None
    for _ in range(buf[6] << 8 | buf[7]):
        while buf[at] and buf[at] < 0xC0:                       # the owner name: labels, or a pointer
            at += buf[at] + 1
        at += 2 if buf[at] else 1
        kind, size = buf[at] << 8 | buf[at + 1], buf[at + 8] << 8 | buf[at + 9]
        at += 10
        if at + size > n:
            raise IndexError("cut short")
        if kind == 1 and size == 4:
            return "%d.%d.%d.%d" % tuple(buf[at:at + 4])
        at += size
    return None


def utc_of(buf, n, cookie, waited):
    """Unix time (float seconds) from the NTP answer buf[:n]; `waited` = seconds since the question.
    Raises ValueError when it is not a usable answer to it."""
    if n < 48 or buf[0] & 7 != 4 or buf[0] >> 6 == 3 or not 0 < buf[1] < 16 or buf[24:32] != cookie:
        raise ValueError("no usable time")
    secs, part = struct.unpack_from("!II", buf, 40)
    if secs < 0x80000000:                                       # the counter starts again in 2036
        secs += 0x100000000
    if not VALID_AFTER <= secs - NTP_TO_UNIX < VALID_BEFORE:
        raise ValueError("not a real date")
    # Half of a short way there and back. After a long wait the answer was here long ago and only the
    # product was busy: then nearly all of the wait came after the server's time stamp.
    return secs - NTP_TO_UNIX, part / 4294967296 + (waited / 2 if waited < 0.5 else waited - 0.1)


class Lookup:
    """One lookup. step() until it is not None: a Unix time (int, UTC), or False = no time.
    `why` says what was missing."""

    def __init__(self, pool, dns, servers=SERVERS):
        self.why = "no DNS server"
        self._dns = str(dns) if dns else None
        self._servers = servers
        self._pool = pool
        self._sock = None
        self._tries = 0
        self._to = None             # (address, port) of the open question; None = send the next one
        self._sent = 0
        self._ask = None

    def close(self):
        s, self._sock = self._sock, None
        if s is not None:
            try:
                s.close()
            except Exception:
                pass

    def _send(self, data, to, why):
        self._ask, self._to, self.why = data, to, why
        self._sent = time.monotonic_ns()
        self._sock.sendto(data, to)

    def step(self):
        try:
            r = self._step()
        except Exception as e:      # the WiFi went away, no socket free, ...
            self.why = repr(e)
            r = False
        if r is not None:
            self.close()
        return r

    def _step(self):
        if self._dns is None:
            return False
        if self._sock is None:
            self._sock = self._pool.socket(self._pool.AF_INET, self._pool.SOCK_DGRAM)
            self._sock.settimeout(0)
            self._buf = bytearray(512)
        if self._to is None:
            if self._tries >= TRIES:
                return False
            name = self._servers[self._tries % len(self._servers)]
            self._tries += 1
            self._send(question(name, os.urandom(2)), (self._dns, 53), "no answer from DNS " + self._dns)
            return None
        waited = (time.monotonic_ns() - self._sent) / 1000000000     # before reading: an answer always counts
        try:
            n, peer = self._sock.recvfrom_into(self._buf)
        except OSError as e:
            if e.errno not in NOTHING_YET:
                raise
            if waited >= WAIT_S:
                self._to = None
            return None
        if peer[0] != self._to[0] or peer[1] != self._to[1]:
            return None             # not from the server we asked
        try:
            if peer[1] == 53:
                ip = address(self._buf, n, self._ask)
                if ip is None:
                    self.why, self._to = "DNS knows no time server", None
                else:
                    self._send(b"\x23" + bytes(39) + os.urandom(8), (ip, 123), "no answer from time server " + ip)
                return None
            secs, more = utc_of(self._buf, n, self._ask[40:], waited)
            return secs + int(more)
        except (ValueError, IndexError):
            if waited >= WAIT_S:
                self._to = None
            return None             # a wrong or late packet: keep waiting for the right one
