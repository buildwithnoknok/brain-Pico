#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# s3_ble_setup.py - DEV-326: BLE setup of an ESP32-S3 brain from the bench host, the way the app does it.
# No typed code, no debug hook: the setup code (PoP) is read from a host-local file that is never printed,
# never committed. Protocol = brain-Pico PR #4 (noknok_ble_session.py): Nordic UART service, one JSON object
# per line; plaintext session.start (X25519 + nonces), then every line is an encrypted frame
# {"c","e","m"} (AES-256-CTR, HMAC-SHA256[:16]). The crypto is the Explorer's ble_secure_client.py
# (exploration/esp32s3-brain/ble/), proven against the real brain on 24 Nov 2026.
#
#   s3_ble_setup.py check                 scan -> connect -> session.start with the PoP -> encrypted hello
#   s3_ble_setup.py provision [--ssid S]  ... then provision {ssid, password ""} (open test network, default
#                                         from s3rig.json, usually agent24-open). The join itself is checked on
#                                         the console (s3_console.py wait "Connected").
#   s3_ble_setup.py wrongpop              a session with a WRONG code must fail (encrypted hello refused)
#   s3_ble_setup.py plaintext             no session: hello answered, provision/factory_reset/... refused
#   s3_ble_setup.py lockout               wrong code -> link dropped, next session.start refused ("locked")
#   s3_ble_setup.py tamper | replay       DEV-277: in a good session, a changed or a repeated frame -> "bad frame",
#                                         link dropped (then the 2 s lockout: wait before the next mode)
#   Wire format v2 since brain code.py 0.59 / noknok_ble 2.0.0 (DEV-277); a 0.58 brain refuses this client.
#   provision now also sends the DEV-141 ack and waits for the brain's pushed join events (code.py 0.58+):
#   PASS = a "connected" event before the brain resets.
#   --no-code (brain without a setup code), --manifest URL (provision: install this product too)
#   common: --prefix noknok-setup-xxxx (pick one brain), --scan 10, --json out.json
#   Before every run the standard bench code (~/.bench-ble-code, D-017) is written into the brain over the
#   console (s3_pop.install, brain restarts); --no-install skips that (brain already has it, or no console).
# Exit 0 = PASS, 1 = FAIL, 2 = setup problem (no PoP file, no adapter, no brain advertising).
# Needs: bleak + cryptography (venv on agent-hq: ~/s3rig/venv, see README.md).
import argparse, asyncio, hashlib, hmac, json, os, stat, sys, time

from s3rig_conf import conf, DEFAULT_POP_FILE

NUS_RX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"   # app -> brain (write)
NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"   # brain -> app (notify)
LABEL = b"noknok-ble-v2"


def read_pop(path):
    """The setup code, from a mode-600 file. Returned as bytes; NEVER print it."""
    path = os.path.expanduser(path)
    if not os.path.exists(path):
        raise SystemExit2("no PoP file %s - create it with s3_pop.py init (README)" % path)
    # POSIX mode bits mean nothing on Windows (st_mode is always 0o666/0o444 there): the file ACL is the
    # protection there, set once with icacls (README "Windows BLE host"). The mode check runs on POSIX only.
    if os.name != "nt" and os.stat(path).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise SystemExit2("PoP file %s is readable by others - chmod 600 it" % path)
    pop = open(path, "rb").read().strip()
    if not pop:
        raise SystemExit2("PoP file %s is empty" % path)
    return pop


class SystemExit2(Exception):
    pass


def iv(direction, counter):
    return bytes([direction]) + counter.to_bytes(8, "big") + bytes(7)   # wire v2 (DEV-277)


class AppSession:
    """App side of noknok_ble_session.Session (independent implementation, Python `cryptography`)."""

    def __init__(self, pop):
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        self.pop = pop
        self.priv = X25519PrivateKey.generate()
        self.pub = self.priv.public_key().public_bytes_raw()
        self.nonce = os.urandom(16)
        self.tx = self.rx = 0

    def finish(self, brain_pub_hex, brain_nonce_hex):
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
        bpub = bytes.fromhex(brain_pub_hex)
        shared = self.priv.exchange(X25519PublicKey.from_public_bytes(bpub))
        k = hashlib.sha256(LABEL + shared + self.pub + bpub + self.nonce +
                           bytes.fromhex(brain_nonce_hex) + self.pop).digest()
        self.k_enc = hashlib.sha256(k + b"enc").digest()
        self.k_mac = hashlib.sha256(k + b"mac").digest()

    def _ctr(self, direction, counter, data):
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        return Cipher(algorithms.AES(self.k_enc), modes.CTR(iv(direction, counter))).encryptor().update(data)

    def seal(self, obj):
        self.tx += 1
        ct = self._ctr(1, self.tx, json.dumps(obj).encode())
        mac = hmac.new(self.k_mac, bytes([1]) + self.tx.to_bytes(8, "big") + ct, "sha256").digest()[:16]
        return {"c": self.tx, "e": ct.hex(), "m": mac.hex()}

    def open(self, frame):
        c, ct = int(frame["c"]), bytes.fromhex(frame["e"])
        mac = hmac.new(self.k_mac, bytes([2]) + c.to_bytes(8, "big") + ct, "sha256").digest()[:16]
        if not hmac.compare_digest(mac, bytes.fromhex(frame["m"])):
            raise ValueError("brain reply: bad mac (wrong setup code?)")
        if c <= self.rx:
            raise ValueError("brain reply: replay")
        self.rx = c
        return json.loads(self._ctr(2, c, ct))


class Link:
    def __init__(self, client):
        self.c, self.buf, self.lines = client, b"", asyncio.Queue()

    def _on_notify(self, _h, data):
        self.buf += bytes(data)
        while b"\n" in self.buf:
            line, _, self.buf = self.buf.partition(b"\n")
            self.lines.put_nowait(line)

    async def start(self):
        await self.c.start_notify(NUS_TX, self._on_notify)

    async def raw(self, obj, timeout=40):
        data = json.dumps(obj).encode() + b"\n"
        size = max(20, min(self.c.mtu_size - 3, 180))
        for i in range(0, len(data), size):
            await self.c.write_gatt_char(NUS_RX, data[i:i + size], response=False)
        return json.loads(await asyncio.wait_for(self.lines.get(), timeout))

    async def secure(self, s, mid, op, args=None, timeout=40):
        r = await self.raw(s.seal({"id": mid, "op": op, "args": args or {}}), timeout)
        return s.open(r) if "e" in r else r     # a plaintext reply = the brain refused the frame


async def find(prefix, scan_s):
    from bleak import BleakScanner
    found = await BleakScanner.discover(timeout=scan_s, return_adv=True)
    hits = [(d, a) for d, a in found.values() if (a.local_name or d.name or "").startswith(prefix)]
    if not hits:
        return None, None
    d, a = max(hits, key=lambda x: x[1].rssi)
    return d, {"name": a.local_name or d.name, "address": d.address, "rssi": a.rssi, "count": len(hits)}


async def run(mode, prefix, scan_s, pop, ssid, res, product=None):
    from bleak import BleakClient
    t0 = time.monotonic()
    dev, info = await find(prefix, scan_s)
    if dev is None:
        res["error"] = "no brain advertising %s* (BLE setup mode on? adapter powered?)" % prefix
        return 2
    res["brain"] = info
    async with BleakClient(dev, timeout=20) as c:
        res["connect_s"] = round(time.monotonic() - t0, 2)
        link = Link(c)
        await link.start()
        s = AppSession(pop if mode != "wrongpop" else pop + b"-wrong")
        r = await link.raw({"id": 1, "op": "session.start", "args": {"pub": s.pub.hex(), "nonce": s.nonce.hex()}})
        if not r.get("ok"):
            res["error"] = "session.start refused: %s" % json.dumps(r)
            return 1
        res["brain_pop"] = r.get("pop")
        if pop and r.get("pop") is not True:
            res["error"] = "brain has NO setup code configured (pop=false): set NOKNOK_BLE_POP (s3_pop.py install)"
            return 1
        s.finish(r["pub"], r["nonce"])
        try:
            h = await link.secure(s, 2, "hello")
            ok_hello = bool(h.get("ok"))
        except ValueError as e:
            h, ok_hello = {"error": str(e)}, False
        except asyncio.TimeoutError:
            h, ok_hello = {"error": "no reply"}, False
        res["hello"] = {k: h.get(k) for k in ("ok", "carrier", "state", "device", "error") if k in h}
        if mode == "wrongpop":
            res["verdict_detail"] = "wrong code refused" if not ok_hello else "wrong code ACCEPTED"
            return 0 if not ok_hello else 1
        if not ok_hello:
            res["error"] = "encrypted hello failed with the code from the file"
            return 1
        if mode == "check":
            return 0
        if mode in ("tamper", "replay"):
            # DEV-277: inside a good session, a frame with one changed ciphertext digit, or the same
            # frame sent twice, must be refused in plaintext ("bad frame" + retry_s) and drop the link.
            f = s.seal({"id": 3, "op": "hello", "args": {}})
            if mode == "replay":
                first = await link.raw(f)
                res["first_ok"] = "e" in first and bool(s.open(first).get("ok"))
            else:
                f["e"] = ("0" if f["e"][0] != "0" else "1") + f["e"][1:]
            r = await link.raw(f)
            res["refused"] = {k: r.get(k) for k in ("error", "retry_s") if k in r}
            good = r.get("error") == "bad frame" and (mode == "tamper" or res["first_ok"])
            return 0 if good else 1
        jid = "dev326-%d" % int(time.time())
        p = await link.secure(s, 3, "provision", dict({"ssid": ssid, "password": "", "join_id": jid}, **(product or {})), 60)
        res["provision"] = {k: p.get(k) for k in ("ok", "accepted", "mode", "join_id", "reason", "error") if k in p}
        if not (p.get("accepted") or p.get("ok")):
            return 1
        # DEV-141 ack (like the app), then the brain pushes the join result over BLE (DEV-274, code.py 0.58+):
        # encrypted event lines {"event": "join", "state": "joining" | "connected" | "failed", ...}.
        # Note: during the join itself (up to ~30 s) the brain does not serve BLE; the link stays up.
        try:
            await link.secure(s, 4, "hello", {"ack": p.get("join_id") or jid}, 10)
        except Exception as e:                 # older brain / lost reply: the join still runs
            res["ack_error"] = str(e)
        res["events"] = []
        end = time.monotonic() + 90
        while time.monotonic() < end:
            try:
                line = await asyncio.wait_for(link.lines.get(), end - time.monotonic())
            except asyncio.TimeoutError:
                break
            ev = s.open(json.loads(line))
            res["events"].append({k: ev.get(k) for k in ("event", "state", "ok", "reason", "join_id", "ip") if k in ev})
            if ev.get("state") in ("connected", "failed"):
                break
        last = res["events"][-1] if res["events"] else {}
        return 0 if last.get("state") == "connected" else 1
    return 1


async def run_plain(mode, prefix, scan_s, pop, res):
    """plaintext: no session -> hello answered, secret/state-changing ops refused.
    lockout: a wrong code -> link dropped with retry_s, the next session.start is refused ("locked")."""
    from bleak import BleakClient
    dev, info = await find(prefix, scan_s)
    if dev is None:
        res["error"] = "no brain advertising %s* (BLE setup mode on? adapter powered?)" % prefix
        return 2
    res["brain"] = info
    if mode == "plaintext":
        async with BleakClient(dev, timeout=20) as c:
            link = Link(c)
            await link.start()
            h = await link.raw({"id": 1, "op": "hello"})
            res["hello"] = bool(h.get("ok"))
            res["refused"] = {}
            for i, (op, args) in enumerate((("provision", {"ssid": "x", "password": "y"}),
                                            ("factory_reset", {}), ("reboot", {}), ("wifi.scan", {}),
                                            ("settings.set", {}), ("roles.assign", {})), 2):
                r = await link.raw({"id": i, "op": op, "args": args})
                res["refused"][op] = r.get("error") == "encryption required"
            return 0 if res["hello"] and all(res["refused"].values()) else 1
    # lockout. The brain locks session.start for 2^n s after the n-th wrong frame in a row (noknok_ble.py,
    # LOCK_MAX_S 60). A reconnect takes a few seconds (scan + connect; ~3-13 s on Windows/WinRT), so a 2 s lock is
    # usually over before the second session.start arrives. So: send wrong frames until the brain's lock is
    # longer than the last measured reconnect time, then the next session.start must be refused with "locked".
    # (Fixed 7 Dec 2026, DEV-274: the old version slept 2 s + a full 10 s scan and could never see "locked".)
    res["rounds"] = []
    reconnect_s = 0.0
    from bleak import BleakClient
    for _ in range(6):                                  # 2,4,8,16,32,60 s: enough for any reconnect time
        dev = await find_fast(prefix, scan_s)
        if dev is None:
            res["error"] = "brain did not advertise again after the dropped link"
            return 1
        async with BleakClient(dev, timeout=20) as c:
            link = Link(c)
            await link.start()
            s = AppSession(pop + b"-wrong")
            r = await link.raw({"id": 1, "op": "session.start", "args": {"pub": s.pub.hex(), "nonce": s.nonce.hex()}})
            if r.get("error") == "locked":              # still locked from an earlier wrong frame: wait it out
                await asyncio.sleep(int(r.get("retry_s", 2)))
                continue
            s.finish(r["pub"], r["nonce"])
            bad = await link.raw(s.seal({"id": 2, "op": "hello", "args": {}}))
        t_drop = time.monotonic()
        res["first"] = {k: bad.get(k) for k in ("error", "retry_s") if k in bad}
        lock = int(bad.get("retry_s") or 0)
        res["rounds"].append(lock)
        if bad.get("error") != "bad frame":
            return 1
        dev = await find_fast(prefix, scan_s)
        if dev is None:
            res["error"] = "brain did not advertise again after the dropped link"
            return 1
        async with BleakClient(dev, timeout=20) as c:
            link = Link(c)
            await link.start()
            s = AppSession(pop)
            r = await link.raw({"id": 3, "op": "session.start", "args": {"pub": s.pub.hex(), "nonce": s.nonce.hex()}})
            took = round(time.monotonic() - t_drop, 1)
        res["second"] = {k: r.get(k) for k in ("ok", "error", "retry_s") if k in r}
        res["second"]["after_s"] = took
        if r.get("error") == "locked":
            return 0
        if took < lock:                                 # inside the lock window and NOT refused: a real FAIL
            return 1
        reconnect_s = took      # too slow to see it. The brain's counter resets only on a GOOD encrypted frame,
                                # not on session.start, so the next wrong frame doubles the lock.
    res["error"] = "lock never outlasted the reconnect time (%.1f s)" % reconnect_s
    return 1


async def find_fast(prefix, scan_s):
    """Return the strongest-first device whose name starts with prefix, as soon as ONE advertisement is seen."""
    from bleak import BleakScanner
    return await BleakScanner.find_device_by_filter(
        lambda d, a: (a.local_name or d.name or "").startswith(prefix), timeout=scan_s)


def main():
    c = conf()
    ap = argparse.ArgumentParser(description="DEV-326 BLE setup client for the S3 rig (setup code from a file)")
    ap.add_argument("mode", choices=["check", "provision", "wrongpop", "plaintext", "lockout", "tamper", "replay"])
    ap.add_argument("--prefix", default=c.get("ble_prefix", "noknok-setup"))
    ap.add_argument("--scan", type=float, default=10)
    ap.add_argument("--ssid", default=c.get("ssid", "agent24-open"))
    # S3RIG_POP_FILE (env) wins over s3rig.json: lets a second host (e.g. a Windows PC with BLE) keep its own path.
    ap.add_argument("--pop-file", default=os.environ.get("S3RIG_POP_FILE") or c.get("pop_file", DEFAULT_POP_FILE))
    ap.add_argument("--json", help="write the result as JSON to this file")
    ap.add_argument("--no-install", action="store_true", help="do not write the bench code into the brain first")
    ap.add_argument("--no-code", action="store_true", help="a brain without a setup code (fresh recovery image)")
    ap.add_argument("--manifest", help="provision: also install this product (address of its manifest)")
    a = ap.parse_args()
    res = {"mode": a.mode, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "ssid": a.ssid if a.mode == "provision" else None}
    try:
        pop = b"" if a.no_code else read_pop(a.pop_file)
        if not (a.no_install or a.no_code):
            import s3_pop
            s3_pop.POP_FILE = os.path.expanduser(a.pop_file)
            if s3_pop.install() != 0:
                raise SystemExit2("could not write the bench code into the brain (console port in s3rig.json?)")
            res["installed"] = True
            time.sleep(8)                       # code.py restarts and starts advertising
        if a.mode in ("plaintext", "lockout"):
            rc = asyncio.run(run_plain(a.mode, a.prefix, a.scan, pop, res))
        else:
            rc = asyncio.run(run(a.mode, a.prefix, a.scan, pop, a.ssid, res, {"manifest_url": a.manifest} if a.manifest else None))
    except SystemExit2 as e:
        res["error"], rc = str(e), 2
    except Exception as e:  # noqa: BLE001 - one verdict line, never a traceback with secrets in locals
        res["error"] = "%s: %s" % (type(e).__name__, e)
        rc = 2 if "BluetoothNotAvailable" in type(e).__name__ else 1   # no adapter = rig problem, not a brain FAIL
    res["verdict"] = {0: "PASS", 1: "FAIL", 2: "SETUP"}[rc]
    line = json.dumps(res)
    print("RESULT " + line)
    if a.json:
        with open(a.json, "w") as f:
            f.write(line + "\n")
    sys.exit(rc)


if __name__ == "__main__":
    main()
