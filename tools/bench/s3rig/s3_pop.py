#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# s3_pop.py - DEV-326: the bench brain's BLE setup code (PoP), handled without anyone typing or seeing it.
# On a shipped brain the code comes from the label (factory). On the bench ALL rigs use ONE standard bench code
# (D-017, 3 Dec 2026) kept in ~/.bench-ble-code (mode 600, like ~/.bench-wifi): never in a repo, chat, log or
# ticket, and NEVER put on a product or customer unit. The rig writes it into the brain's settings.toml
# (NOKNOK_BLE_POP, the same setting PR #4 reads) before every BLE run, so no session ever "loses" the code.
# Same mechanism as the product, no debug hook (D-006).
#
#   s3_pop.py init        only on a NEW bench host with no code yet: create ~/.bench-ble-code (8 random digits).
#                         The standard code already exists on agent-hq; copy that file (scp, keep mode 600)
#                         to another bench host instead of running init there. Never overwrites.
#   s3_pop.py install     write NOKNOK_BLE_POP into the brain's /settings.toml over the UART console
#                         (atomic, other lines kept), then soft-reset; prints only OK / the error
#   s3_pop.py remove      take NOKNOK_BLE_POP out of the brain's /settings.toml again (the brain falls back to the
#                         app's default code, which the tablet app 1.16.1 always sends), then soft-reset
#   s3_pop.py status      file present? mode? length - never the value
# The value is never printed, logged or put on a command line (it travels inside the REPL code only).
import os, secrets, stat, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))       # tools/pico.py
from s3rig_conf import conf, DEFAULT_POP_FILE  # noqa: E402

C = conf()
POP_FILE = os.path.expanduser(C.get("pop_file", DEFAULT_POP_FILE))

# Runs ON the brain. {pop!r} is filled in on the host; output is only OK or an error line.
_INSTALL = r'''
import os, storage
_k = "NOKNOK_BLE_POP"
try:
    _old = open("/settings.toml").read().split("\n")
except OSError:
    _old = []
_new = [l for l in _old if not l.strip().startswith(_k)]
while _new and not _new[-1].strip():
    _new.pop()
_new.append('%s = "%s"' % (_k, {pop!r}))
storage.remount("/", False)
try:
    with open("/settings.toml.tmp", "w") as f:
        f.write("\n".join(_new) + "\n")
    os.rename("/settings.toml.tmp", "/settings.toml")
    os.sync()
finally:
    storage.remount("/", True)
print("OK" if os.getenv(_k) == {pop!r} else "MISMATCH")
'''


# Runs ON the brain: drop the NOKNOK_BLE_POP line, keep every other line. Output is only OK or an error line.
_REMOVE = r'''
import os, storage
_k = "NOKNOK_BLE_POP"
try:
    _old = open("/settings.toml").read().split("\n")
except OSError:
    _old = []
_new = [l for l in _old if not l.strip().startswith(_k)]
if len(_new) != len(_old):
    storage.remount("/", False)
    try:
        with open("/settings.toml.tmp", "w") as f:
            f.write("\n".join(_new))
        os.rename("/settings.toml.tmp", "/settings.toml")
        os.sync()
    finally:
        storage.remount("/", True)
print("OK" if not any(l.strip().startswith(_k) for l in open("/settings.toml").read().split("\n")) else "STILL_SET")
'''


def _need_port():
    """The S3 console must be NAMED: with no PICO_PORT, pico.py takes the first Raspberry Pi Pico on the host,
    i.e. another rig's brain (7 Dec 2026: a run wiped the rig3 Pico's setup data that way)."""
    if C.get("port"):
        os.environ.setdefault("PICO_PORT", C["port"])
    p = os.environ.get("PICO_PORT", "")
    # DEV-350: an absolute path that exists = a /dev/ port or the console keeper's pty link (~/s3rig/console).
    if not (p.startswith("/") and os.path.exists(p)):
        print("RESULT SETUP no console port: set \"port\" in ~/.config/noknok/s3rig.json or PICO_PORT=<absolute path>"
              " (%s)" % (p or "empty"))
        sys.exit(2)


def init():
    if os.path.exists(POP_FILE):
        print("exists: %s (unchanged)" % POP_FILE)
        return 0
    os.makedirs(os.path.dirname(POP_FILE), mode=0o700, exist_ok=True)
    code = "".join(secrets.choice("0123456789") for _ in range(8))
    fd = os.open(POP_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(code + "\n")
    print("created: %s (mode 600, 8 digits)" % POP_FILE)
    return 0


def status():
    if not os.path.exists(POP_FILE):
        print("missing: %s" % POP_FILE)
        return 1
    st = os.stat(POP_FILE)
    n = len(open(POP_FILE).read().strip())
    print("present: %s mode %o, %d chars" % (POP_FILE, stat.S_IMODE(st.st_mode), n))
    return 0 if not st.st_mode & (stat.S_IRWXG | stat.S_IRWXO) else 1


def install(reset=True):
    _need_port()
    import pico
    pop = open(POP_FILE).read().strip()
    p = pico.Pico()
    p.enter_raw()
    # echo=False: the REPL output is captured, not streamed; only the verdict word is shown.
    # (CircuitPython tracebacks from raw REPL show only "<stdin>, line N", never the source line.)
    try:
        out, err = p.exec_raw(_INSTALL.replace("{pop!r}", repr(pop)), echo=False, timeout=30)
    finally:
        p.exit_raw()
    text = out.decode("utf-8", "replace").strip()
    ok = text.endswith("OK") and not err
    print("install: %s" % ("OK" if ok else "FAILED (%s)" % (text.splitlines()[-1] if text else "no output")))
    if ok and reset:
        p.reset()                     # code.py reads the setting at start
    return 0 if ok else 1


def remove(reset=True):
    _need_port()
    import pico
    p = pico.Pico()
    p.enter_raw()
    try:
        out, err = p.exec_raw(_REMOVE, echo=False, timeout=30)
    finally:
        p.exit_raw()
    text = out.decode("utf-8", "replace").strip()
    ok = text.endswith("OK") and not err
    print("remove: %s" % ("OK" if ok else "FAILED (%s)" % (text.splitlines()[-1] if text else "no output")))
    if ok and reset:
        p.reset()                     # code.py reads the setting at start
    return 0 if ok else 1


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    sys.exit({"init": init, "status": status, "install": install, "remove": remove}.get(cmd, lambda: print(__doc__) or 2)())
