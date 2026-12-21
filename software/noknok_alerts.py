# SPDX-FileCopyrightText: 2026 noknok
# SPDX-License-Identifier: MIT
"""Stable codes for everything a customer may have to know (DEV-212, ADR-008).

The brain reports facts and codes, the app turns them into words. The list of codes with their
meaning is in docs/provisioning-http-api.md. Three sources, none of them writes anything:
  put() / drop()     a condition that is true now, kept in RAM until the next start
  from_events()      the last word of the event history about a module update or product switch
  link_check()       WiFi strength and stability, called at every link check
"""
import time

RSSI_WEAK = -75          # dBm
RSSI_CHECKS = 3          # this many checks in a row, for "weak" and for "good again"
DROPS_MAX = 3            # more link drops than this within DROPS_S = unstable
DROPS_S = 3600

# reason of a failed setup join (hello.setup.last_join) -> code
JOIN = {"not_found": "E1", "network_not_found": "E1", "auth": "E2", "not_saved": "E5"}

_now = {}                # code -> [since (unix time or None), detail]
_rssi = None
_weak = _good = 0
_drops, _drops_seen = [], 0


def put(code, detail="", since=None):
    """Condition `code` is true now. Keeps the time of the first call."""
    old = _now.get(code)
    if old is None and since is None:
        t = time.time()
        since = int(t) if t > 1700000000 else None      # no clock yet: unknown
    _now[code] = [old[0] if old else since, str(detail)[:80]]


def drop(code):
    _now.pop(code, None)


def join_code(reason):
    return JOIN.get(reason, "E7")


def code_of(line):
    """The code in an event line ("[FW] E12 ..."), or None for a line without one."""
    p = line.find("] E")
    while p >= 0:
        n = 0
        while line[p + 3 + n:p + 4 + n].isdigit():
            n += 1
        if n and line[p + 3 + n:p + 4 + n] in ("", " "):
            return line[p + 2:p + 3 + n]
        p = line.find("] E", p + 1)
    return None


def from_events(lines):
    """[(code, detail)] still true according to the history: the newest line per module update
    (uid=) and the newest product switch line decide, so a later success removes the alert."""
    last = {}
    for l in lines:
        if "[FW]" in l and "uid=" in l:
            key = l.split("uid=", 1)[1].split(" ", 1)[0]
        elif "[CFG]" in l and "product switch" in l:
            key = "switch"
        else:
            continue
        last.pop(key, None)
        last[key] = l
    out = []
    for l in last.values():
        c = code_of(l)
        if c:
            out.append((c, l.split("] " + c + " ", 1)[-1].strip()))
    return out


def rows(lines=()):
    """[{code, since, detail}] for `status`, sorted by code number."""
    out = {c: {"code": c, "since": v[0], "detail": v[1]} for c, v in _now.items()}
    for c, d in from_events(lines):
        if c not in out:
            out[c] = {"code": c, "since": None, "detail": d[:80]}
    return [out[c] for c in sorted(out, key=lambda c: int(c[1:]))]


def codes(lines=()):
    return [r["code"] for r in rows(lines)]


def link_check(drops=0, rssi=None):
    """One WiFi check. rssi None = this brain cannot read it: E40 is never raised."""
    global _rssi, _weak, _good, _drops_seen
    now = time.monotonic()
    if drops > _drops_seen:
        _drops.extend([now] * (drops - _drops_seen))
        _drops_seen = drops
    while _drops and now - _drops[0] > DROPS_S:
        _drops.pop(0)
    if len(_drops) > DROPS_MAX:
        put("E41", "%d drops in the last hour" % len(_drops))
    else:
        drop("E41")
    _rssi = rssi
    if rssi is None:
        return
    if rssi < RSSI_WEAK:
        _weak, _good = _weak + 1, 0
        if _weak >= RSSI_CHECKS:
            put("E40", "%d dBm" % rssi)
    else:
        _weak, _good = 0, _good + 1
        if _good >= RSSI_CHECKS:
            drop("E40")


def rssi():
    """Signal strength of the last check in dBm, or None."""
    return _rssi


def where(e, folder):
    """"file.py:line" of an exception: the deepest line inside the product folder, else the
    deepest line of all. "" when CircuitPython gives no traceback."""
    try:
        import io
        import traceback
        f = io.StringIO()
        traceback.print_exception(e, file=f)
        text = f.getvalue()
    except Exception:
        return ""
    best = mine = ""
    for l in text.split("\n"):
        l = l.strip()
        if not l.startswith('File "') or '", line ' not in l:
            continue
        name, rest = l[6:].split('", line ', 1)
        best = "%s:%s" % (name.replace("\\", "/").rsplit("/", 1)[-1], rest.split(",")[0].strip())
        if name.replace("\\", "/").startswith(folder):
            mine = best
    return mine or best


def clean(line, secrets):
    """A log or event line for the shared report: no secrets, IP addresses, MACs or module IDs."""
    for s in secrets:
        if s:
            line = line.replace(str(s), "***")
    out, i, n = "", 0, len(line)
    while i < n:                             # no regular expressions: re is not on every brain
        j = i
        while j < n and line[j] in "0123456789abcdefABCDEF.:":
            j += 1
        part = line[i:j]
        q = part.strip(".:").split(":")[0].split(".")
        if len(q) == 4 and all(x.isdigit() and len(x) <= 3 for x in q):
            out += "<ip>"
        elif part.count(":") == 5 or (len(part) >= 12 and "." not in part and ":" not in part):
            out += "<id>"
        else:
            out += part
        if j < n:
            out += line[j]
        i = j + 1
    return out
