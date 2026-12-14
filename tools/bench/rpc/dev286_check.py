#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# dev286_check.py - DEV-286 acceptance on a running brain (QA-Testing T-BRAIN-063 / T-BRAIN-064).
# Stdlib only; run on a bench Pi next to the brain:   python3 dev286_check.py <brain-ip> [layout|cut|all]
#
#   layout (T-BRAIN-063): the default `status` reply fits ONE TCP segment (whole HTTP response
#          <= 1460 bytes), has no `link` / `last_bad_request` and no third-party
#          rows (count in `thirdparty_total` when the product uses the library); `status
#          {"since": 0}` is an event page (no `modules` / `power`); `status {"full": true}`
#          has `modules` and fits one segment too (code.py 0.78+, DEV-295: `link` only if it fits); `mem.link` carries `cut_replies`, `send_errors`, `last_send_err`.
#          Each shape 3 times.
#   cut    (T-BRAIN-064): 40 `status` requests whose client resets the connection (SO_LINGER 0)
#          right after sending, before reading anything. The brain must COUNT the replies it
#          could not deliver: `mem.link.send_errors` + `cut_replies` grow (before rpc 0.7.1 they
#          stayed 0), and the brain still answers `mem` afterwards (no stall, no reset: uptime
#          keeps growing, strikes unchanged).
# Exit code 0 = every check PASS. Prints one line per check; no secrets involved.

import json
import socket
import struct
import sys
import time

IP = sys.argv[1] if len(sys.argv) > 1 else ""
WHAT = sys.argv[2] if len(sys.argv) > 2 else "all"
CRLF = b"\r\n"
SEGMENT = 1460          # one TCP segment; the brain budgets its status JSON at 1100 B (STATUS_BUDGET)
fails = 0


def check(name, ok, extra=""):
    global fails
    print("  %-64s %s %s" % (name, "PASS" if ok else "FAIL", extra))
    if not ok:
        fails += 1


def raw(op, args=None, rid=1, timeout=10):
    """One POST /rpc on a fresh connection. Returns (whole HTTP response bytes, JSON dict)."""
    body = json.dumps({"id": rid, "op": op, "args": args or {}}).encode()
    req = CRLF.join([b"POST /rpc HTTP/1.1", b"Host: " + IP.encode(),
                     b"Content-Type: application/json", b"Content-Length: %d" % len(body),
                     b"Connection: close"]) + CRLF + CRLF + body
    s = socket.create_connection((IP, 80), timeout=timeout)
    try:
        s.sendall(req)
        buf = b""
        while CRLF + CRLF not in buf:
            c = s.recv(4096)
            if not c:
                break
            buf += c
        hdr, _, rest = buf.partition(CRLF + CRLF)
        n = 0
        for line in hdr.split(CRLF):
            k, _, v = line.partition(b":")
            if k.strip().lower() == b"content-length":
                n = int(v)
        while len(rest) < n:
            c = s.recv(4096)
            if not c:
                break
            rest += c
    finally:
        s.close()
    js = json.loads(rest[:n])
    return hdr + CRLF + CRLF + rest[:n], js


def res(js):
    """The op's fields, whether the brain wraps them in `result` or not."""
    return js.get("result", js) if isinstance(js, dict) else {}


def layout():
    print("T-BRAIN-063: status reply layout (DEV-286)")
    hello = res(raw("hello")[1])
    print("  versions:", hello.get("versions"), "product:", (hello.get("product") or {}).get("id"))
    for i in range(3):
        whole, js = raw("status", rid=10 + i)
        r = res(js)
        body = len(json.dumps(r, separators=(",", ":")))
        tp = [m for m in r.get("modules") or [] if m.get("thirdparty")]
        check("default status #%d: whole response <= %d B (one segment)" % (i + 1, SEGMENT),
              len(whole) <= SEGMENT, "(%d B, JSON ~%d B)" % (len(whole), body))
        check("default status #%d: no link / last_bad_request, no third-party rows" % (i + 1),
              "link" not in r and "last_bad_request" not in r and not tp)
        if i == 0:
            print("  thirdparty_total:", r.get("thirdparty_total"), " modules:", len(r.get("modules") or []),
                  " events:", len(r.get("events") or []), "/", r.get("events_total"))
    for i in range(3):
        r = res(raw("status", {"since": 0}, rid=20 + i)[1])
        check("status since=0 #%d: event page, no modules / power" % (i + 1),
              "modules" not in r and "power" not in r and "events" in r)
    for i in range(3):
        whole, js = raw("status", {"full": True}, rid=30 + i)
        r = res(js)
        check("status full #%d: modules present, one segment (DEV-295)" % (i + 1),
              "modules" in r and len(whole) <= 1460, "(%d B, link %s)" % (len(whole), "link" in r))
    link = res(raw("mem", rid=40)[1]).get("link") or {}
    check("mem.link has cut_replies, send_errors, last_send_err",
          all(k in link for k in ("cut_replies", "send_errors", "last_send_err")),
          {k: link.get(k) for k in ("cut_replies", "send_errors", "last_send_err")})


def cut():
    print("T-BRAIN-064: replies the client never reads are counted (DEV-286)")
    m0 = res(raw("mem", rid=50)[1])
    l0 = m0.get("link") or {}
    body = json.dumps({"id": 60, "op": "status", "args": {"full": True}}).encode()
    req = CRLF.join([b"POST /rpc HTTP/1.1", b"Host: " + IP.encode(),
                     b"Content-Type: application/json", b"Content-Length: %d" % len(body)]) + CRLF + CRLF + body
    for _ in range(40):
        s = socket.create_connection((IP, 80), timeout=5)
        s.sendall(req)
        time.sleep(0.05)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        s.close()                      # RST: the brain's reply cannot be delivered
        time.sleep(0.3)
    time.sleep(3)
    m1 = res(raw("mem", rid=51)[1])
    l1 = m1.get("link") or {}
    d_err = (l1.get("send_errors") or 0) - (l0.get("send_errors") or 0)
    d_cut = (l1.get("cut_replies") or 0) - (l0.get("cut_replies") or 0)
    print("  before:", {k: l0.get(k) for k in ("cut_replies", "send_errors", "last_send_err")},
          " after:", {k: l1.get(k) for k in ("cut_replies", "send_errors", "last_send_err")})
    check("lost replies counted (send_errors / cut_replies grew)", d_err > 0 or d_cut > 0,
          "(+%d send_errors, +%d cut_replies of 40)" % (d_err, d_cut))
    check("brain still answers, no reset (uptime grew, strikes unchanged)",
          (m1.get("uptime") or 0) > (m0.get("uptime") or 0) and m1.get("strikes") == m0.get("strikes"),
          "(uptime %s -> %s, strikes %s -> %s)" % (m0.get("uptime"), m1.get("uptime"),
                                                   m0.get("strikes"), m1.get("strikes")))


if not IP:
    print(__doc__ or "usage: dev286_check.py <brain-ip> [layout|cut|all]")
    sys.exit(2)
if WHAT in ("layout", "all"):
    layout()
if WHAT in ("cut", "all"):
    cut()
print("RESULT %s (%d failure(s))" % ("PASS" if not fails else "FAIL", fails))
sys.exit(1 if fails else 0)
