# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_rpc_dispatch_types.py - tier S (host Python, no hardware).
#
# Dispatcher.dispatch() promises "never raises, always returns a reply". A request whose "op" is
# not a string (JSON list or object, e.g. {"id": 1, "op": []}) made the op lookup raise TypeError
# (unhashable type): over HTTP /rpc the client got its connection closed with no answer and a
# "[rpc] poll error" log line; over the encrypted BLE session the exception left the session
# handler. Proves: every JSON type in "op", "id" and "args" gets a reply dict with ok False, and an
# authorize() hook that raises answers "unauthorized" instead of raising.
#
# Run from the repo root:   python -I tools/test_rpc_dispatch_types.py

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "software"))
for name in ("microcontroller", "wifi", "socketpool", "mdns"):
    sys.modules.setdefault(name, types.ModuleType(name))
import noknok_rpc   # noqa: E402

fails = 0


def check(name, cond, extra=""):
    global fails
    print("  %-62s %s %s" % (name, "PASS" if cond else "FAIL", extra if not cond else ""))
    if not cond:
        fails += 1


def reply(d, msg):
    try:
        return d.dispatch(msg)
    except Exception as e:                       # the bug: dispatch must never raise
        return e


d = noknok_rpc.Dispatcher()
d.register("hello", lambda args, msg: {"name": "x"})

print("op of every JSON type")
for op in ([], ["hello"], {}, {"a": 1}, 1, 1.5, True, None, "", "nope"):
    r = reply(d, {"id": 7, "op": op})
    check("op=%r answered, not raised" % (op,), isinstance(r, dict) and r.get("ok") is False
          and r.get("id") == 7, repr(r))

print("id and args of odd types")
for mid in ([], {"x": 1}, 1.5, None, "s"):
    r = reply(d, {"id": mid, "op": "hello"})
    check("id=%r echoed, hello ok" % (mid,), isinstance(r, dict) and r.get("ok") is True and r.get("id") == mid,
          repr(r))
for args in ("x", 3, [1, 2]):                  # [] and {} mean "no args" (args or {})
    r = reply(d, {"id": 1, "op": "hello", "args": args})
    check("args=%r answered 'bad args'" % (args,), isinstance(r, dict) and r.get("error") == "bad args", repr(r))

print("authorize hook that raises")
d.authorize = lambda msg: 1 / 0
r = reply(d, {"id": 2, "op": "hello"})
check("raising authorize -> unauthorized", isinstance(r, dict) and r.get("error") == "unauthorized", repr(r))

print("\nFAILED: %d" % fails if fails else "\nALL OK")
sys.exit(1 if fails else 0)
