#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
"""rpc_call.py — send one Device Protocol v1 message to a brain and print the reply.

  rpc_call.py <host> <op> [json-args]
  rpc_call.py 192.168.1.30 hello
  rpc_call.py noknok-be38.local status '{"since": 30}'
  rpc_call.py 192.168.1.30 settings.set '{"scope":"product","values":{"color":"#FF8040"}}'
  rpc_call.py 192.168.4.1 pair            # DEV-35: on the setup hotspot (or setup BLE) only

DEV-35 (pairing, ADR-018 R): `pair` stores this machine's secret for that brain in
~/.noknok-pair/<device id>.json (mode 600; NOKNOK_PAIR_DIR overrides the folder). Every later
call to a PAIRED brain is signed with it: hello first (device id + boot value), then the op with
argj + auth {p, b, c, m}. The counter starts at 1 each run; a "counter" refusal carries the
brain's last value and the call is retried once from last + 1, a "boot" refusal once with the
new boot value. An unpaired brain (set up before DEV-35) is called unsigned as before.
The key is never printed. No setup code is typed: being on the setup hotspot is the proof
(the hotspot is protected by the bench setup code, DEV-398).

Importable: rpc_call.call(host, op, args) -> reply dict; rpc_call.pair(host) -> reply dict.
Stdlib only; runs on the Pi or any PC. Exit 0 when the reply says ok:true.
"""
import hashlib
import hmac
import json
import os
import socket
import sys
import urllib.request

LABEL = b"nk-rpc-v1"


def _post(host, msg, timeout=25):
    req = urllib.request.Request("http://%s/rpc" % host, data=json.dumps(msg).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _pair_dir():
    return os.environ.get("NOKNOK_PAIR_DIR") or os.path.join(os.path.expanduser("~"), ".noknok-pair")


def _key_file(device):
    return os.path.join(_pair_dir(), "%s.json" % device)


def load_key(device):
    try:
        with open(_key_file(device)) as f:
            rec = json.load(f)
        return rec["phone"], bytes.fromhex(rec["key"])
    except Exception:
        return None


def sign(key, boot, counter, op, argj):
    """Same bytes as noknok_pair.message() on the brain."""
    data = b"\n".join((LABEL, boot.encode(), str(counter).encode(), op.encode(), argj.encode()))
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def phone_id():
    """bench-<host name>, cleaned to the brain's rule (8-32 chars a-z 0-9 -)."""
    name = "".join(ch if ch.isalnum() else "-" for ch in socket.gethostname().lower())
    return ("bench-" + name)[:32].ljust(8, "0")


def pair(host):
    """Pair this machine with the brain at host (setup mode only) and save the key (mode 600)."""
    h = _post(host, {"id": 1, "op": "hello", "args": {}})
    pid = phone_id()
    r = _post(host, {"id": 2, "op": "pair", "args": {"phone": pid, "name": socket.gethostname()[:32]}})
    if r.get("ok"):
        os.makedirs(_pair_dir(), exist_ok=True)
        path = _key_file(h["device"])
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"phone": r["phone"], "key": r["key"], "device": h["device"]}, f)
        r = dict(r, key="(saved to %s)" % path)          # never print the key
    return r


def call(host, op, args=None):
    """One op; signed when the brain is paired and a key for it is on this machine."""
    args = args or {}
    if op in ("hello", "pair"):
        return pair(host) if op == "pair" else _post(host, {"id": 1, "op": op, "args": args})
    h = _post(host, {"id": 1, "op": "hello", "args": {}})
    auth = h.get("auth") or {}
    pk = load_key(h.get("device")) if auth.get("paired") else None
    if pk is None:                                        # unpaired brain, or no key here
        return _post(host, {"id": 2, "op": op, "args": args})
    phone, key = pk
    boot, counter, argj = auth.get("boot"), 1, json.dumps(args)
    for _ in range(3):
        msg = {"id": 2, "op": op, "argj": argj,
               "auth": {"p": phone, "b": boot, "c": counter, "m": sign(key, boot, counter, op, argj)}}
        r = _post(host, msg)
        why = r.get("reason") if r.get("error") == "unauthorized" else None
        if why == "counter":
            counter = int(r.get("last") or 0) + 1
        elif why == "boot":
            boot, counter = r.get("boot"), 1
        else:
            return r
    return r


if __name__ == "__main__":
    host, op = sys.argv[1], sys.argv[2]
    args = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
    try:
        reply = call(host, op, args)
    except Exception as e:
        print("ERROR:", repr(e))
        sys.exit(2)
    print(json.dumps(reply, indent=2, sort_keys=True))
    sys.exit(0 if reply.get("ok") else 1)
