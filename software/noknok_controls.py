# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""
noknok_controls - app control ops: search the modules again, read the console log (DEV-356).

OFF by default. `/rpc` has no authentication yet (DEV-35), so anyone on the home network could
use these. noknok_main imports this file and calls register() only when settings.toml says
NOKNOK_APP_CONTROLS = 1; otherwise the ops do not exist (`hello.controls` is false) and the file
costs no memory (ADR-016). The same switch gates two ops that live in noknok_main: `factory_reset`
and the product switch (`provision` on the home WiFi).

  modules.search  forget the saved module list (Store key "active", DEV-388) and restart: the next
                  start does the full search and learns the list again. WiFi, product, roles and
                  settings stay.
  log.get         the brain's console lines from RAM, in pages of one TCP segment. Never written to
                  a file (ADR-003). Passwords are masked before a line leaves the brain.
"""

import json
import time

__version__ = "1.0.0"

PAGE_BUDGET = 1000      # bytes of one log.get reply: one TCP segment (DEV-286), envelope included
MASK = "***"

# Set by register(): noknok_main's noknok module, rpc module, log(), event() and log access.
_nk = _rpc = None
_log = _event = print
_ring = None            # fn() -> (lines, number of the line after the last one)
_secrets = None         # fn() -> strings that must never leave the brain
_boot = None            # random id of this boot: a new one = the log started again
_cut = 0                # ring lines are cut at this many characters


def register(d, nk, rpc, log, event, ring, secrets, boot, cut):
    """Add the ops to the Dispatcher `d` (only with NOKNOK_APP_CONTROLS = 1)."""
    global _nk, _rpc, _log, _event, _ring, _secrets, _boot, _cut
    _nk, _rpc, _log, _event = nk, rpc, log, event
    _ring, _secrets, _boot, _cut = ring, secrets, boot, cut
    d.register("modules.search", _h_search)
    d.register("log.get", _h_log)


def _h_search(args, msg):
    """Reply first, restart after the reply has gone out (like `reboot`)."""
    if not _nk.clear_active_set():
        raise _rpc.RpcError("cannot save")       # nothing changed, no restart
    _event("[MODULE] new module search requested by the app")

    def _restart():
        _nk.flush_settings()
        time.sleep(0.5)                          # let the reply leave the radio first
        _nk.hard_reset()
    _rpc.defer(_restart)
    return {"searching": True, "rebooting": True}


def _needles(secrets):
    """Every form a secret can have in a log line: as typed, and as repr() / JSON print it."""
    out = []
    for s in secrets:
        if not s:
            continue
        s = str(s)
        for form in (s, repr(s)[1:-1], json.dumps(s)[1:-1]):
            if form not in out:
                out.append(form)
    out.sort(key=len, reverse=True)              # the longest first: no half-masked rest
    return out


def mask(line, needles, cut):
    """`line` without any of the needles. A line cut at `cut` characters can end in the first
    part of one: that part (3 characters or more) is masked too."""
    was_cut = cut and len(line) >= cut
    if was_cut:
        for n in needles:
            for k in range(min(len(n) - 1, len(line)), 2, -1):
                if line.endswith(n[:k]):
                    line = line[:-k] + MASK
                    break
    for n in needles:
        line = line.replace(n, MASK)
    return line


def _size(v):
    return len(json.dumps(v).encode("utf-8"))


def _h_log(args, msg):
    """args.since = number of the first line wanted (the last reply's `next`); 0 = the oldest kept.
    Without it: the newest lines that fit. Read on until `next` == `total`."""
    since = args.get("since")
    if since is not None and (isinstance(since, bool) or not isinstance(since, int) or since < 0):
        raise _rpc.RpcError("bad since")
    lines, total = _ring()
    oldest = total - len(lines)
    needles = _needles(_secrets())
    out = {"boot": _boot, "oldest": oldest, "from": total, "next": total, "total": total,
           "lines": []}
    room = PAGE_BUDGET - _size(out) - 40         # 40: id, ok, and numbers that grow
    page = out["lines"]
    if since is None:                            # newest first until full, then in order
        i = len(lines)
        while i > 0:
            t = mask(lines[i - 1], needles, _cut)
            room -= _size(t) + 2
            if room < 0 and page:
                break
            page.insert(0, t)
            i -= 1
        out["from"] = oldest + i
    else:
        i = min(max(since, oldest), total) - oldest
        out["from"] = oldest + i
        while i < len(lines):
            t = mask(lines[i], needles, _cut)
            room -= _size(t) + 2
            if room < 0 and page:
                break
            page.append(t)
            i += 1
        out["next"] = oldest + i
    return out
