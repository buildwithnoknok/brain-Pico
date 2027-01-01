<!-- SPDX-FileCopyrightText: 2026 noknok (Christopher Houben) -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->

# noknok Device Protocol v1

The message protocol between a client (the noknok app, a script, `curl`) and a noknok
brain (Pico 2 W or ESP32-S3 running `software/code.py`, one codebase). It covers how a request is carried, which
operations exist, how settings work, and what is **not** built.

This page is written from the code (`software/noknok_rpc.py` 0.7.0, `software/code.py` 0.39, BLE: `software/noknok_ble.py` 2.0.0,
`software/noknok.py` 1.24). Where it and the code disagree, the code wins.

**Where the details live** (one home per fact, not copied here):

| Topic | Home |
|-------|------|
| Every op: arguments, reply fields, limits, write policy, link watch | [provisioning-http-api.md](provisioning-http-api.md) |
| `config_schema` v2 (the settings schema inside a product manifest) | Ecosystem repo: `software/product-manifest.md` and `product-manifest.schema.json` |
| Writing a product that uses settings (`c.settings`, `c.sleep`) | Ecosystem repo: `software/authoring-products.md` |
| Env flags (`NOKNOK_MDNS`, `NOKNOK_WATCHDOG`, `NOKNOK_FRAM`) | [README.md](../README.md) |
| ESP32-S3 brain: pins, USB host, BLE, antenna, id change with CircuitPython 11 | [esp32-s3-brain.md](esp32-s3-brain.md) |

## 1. Status

| Part | State |
|------|-------|
| `POST /rpc` carrier (setup hotspot and home WiFi), dispatcher | Shipped |
| `hello`, `status`, `mem`, `settings.get/set/reset`, `roles.assign`, `provision`, `wifi.scan`, `reboot` | Shipped |
| App controls: `factory_reset`, `modules.search`, `log.get`, product switch | Shipped (code.py 0.81, DEV-356; app page DEV-406). On for a paired brain (code.py 0.91, DEV-35); on an unpaired one only with `NOKNOK_APP_CONTROLS = 1`; `hello.controls` says which |
| `wifi.change`: new WiFi for a set-up brain over its own hotspot | Shipped in the brain (code.py 0.97, DEV-418). **App side not built yet** |
| `thirdparty.assign/set/forget/check`, third-party rows in `status` | Shipped (code.py 0.50, DEV-249) |
| `config_schema` v2 and `c.settings` (product and device scope) | Shipped |
| Authorisation of `/rpc` | **Built** (code.py 0.91, noknok_pair 1.0.0, app 1.24.0, DEV-35): pairing in setup mode, signed requests on a paired brain (see section 5) |
| `status`: per-module installed-vs-published firmware state | **Not built** (the op returns modules, events, strikes and link state only) |
| `clock.get` / `clock.set` (time set by hand) | Shipped (noknok_clock 1.2.0, DEV-370): registered by `noknok_clock` when a clock product runs; a time set by hand is always accepted and kept as an offset to internet time (saved in the Store). Time zones stay a product setting (`timezone`, noknok_clock zone ids), not a device setting |
| Device status alerts and codes, power facts, settings state (ADR-008) | **Planned, not built** (DEV-210/211/212): names and values in [provisioning-http-api.md](provisioning-http-api.md#planned-device-status-alerts-and-codes-adr-008---not-built-yet) |
| BLE setup carrier (NUS, `session.start`, encrypted frames, setup code) | Shipped on **ESP32-S3 brains only, setup mode only** (code.py 0.59, noknok_ble 2.0.0, DEV-274/277). Pico 2 W: no BLE, hotspot only. See section 3 |
| Setup route discovery (`hello.setup.routes`) | Shipped (code.py 0.71, DEV-324): `["hotspot"]` on the Pico, `["hotspot", "ble"]` on the S3; the customer picks the route in the app. See section 3.2 |
| `file.put`, `module.update`, `pair` ops | **Not built, not planned** |
| Unsolicited device-to-client messages (`event`) | **BLE only, setup only:** the Wi-Fi join result (`{"event": "join", ...}`). HTTP has no push; clients poll |

## 2. Messages

One JSON request and one JSON reply, independent of the carrier.

```
-> {"id": 7, "op": "settings.set", "args": {"scope": "product", "values": {"color": "#FF8040"}}}
<- {"id": 7, "ok": true, "scope": "product", "changed": {"color": "#FF8040"}, "rejected": {}, "values": {...}, "seq": 12}
<- {"id": 8, "ok": false, "error": "unknown op: foo"}
```

- `id`: chosen by the client, echoed in the reply (up to 64 characters, a longer one comes back as `null`). `op`: the operation name. `args`: an
  object (default `{}`).
- `argj` + `auth`: a signed request (DEV-35, section 5). `token` (old reserved name) is ignored.
- A reply is `{"id", "ok": true, ...fields}` or `{"id", "ok": false, "error": "<code>", "detail"?}`.
- Error codes the dispatcher itself produces: `unknown op: <name>`, `bad args` (args not an
  object), `bad message` (body is not a JSON object), `bad json` (body not parseable, `id` is
  `null`), `body too large` (over 4096 bytes, `id` is `null`), `unauthorized` + `reason` (a paired brain, unsigned or badly
  signed request, section 5), `internal` (a handler raised; `detail` holds the kind of exception, the text is in the brain's log),
  `reply too large` (+ `limit`) and `web page refused` (HTTP 403, `id` is `null`), both from code.py 0.138.
  Handlers add their own, for example `rejected`, `bad scope`.
- `hello` lists the ops a given brain serves (`ops[]`); use it rather than assuming.

## 3. Carrier

Two carriers feed the same `Dispatcher`: HTTP (every brain, always) and BLE (ESP32-S3 brains, setup mode only).

### 3.1 HTTP

- `POST /rpc`, body `application/json`, port 80. The reply is `application/json`.
- Served on the setup hotspot (`http://192.168.4.1`) and on the home WiFi for the product's
  whole lifetime.
- The brain is found on the home network by sending `hello` to the addresses of the client's
  /24, or by name: `noknok-XXXX.local` (mDNS, last two bytes of the MCU id) is advertised
  **by default** since code.py 0.36 and switched off with `NOKNOK_MDNS = 0` in `settings.toml`.
- The older form endpoints (`/connect`, `/roles/assign`) are adapters over the same handlers, kept for the
  captive-portal page. New clients use `/rpc`. (`/roles/detect` and `/roles/save` were removed in code.py 0.129.)
- Request bounds: body at most 4 KB; one request must complete within about 2 s
  (`REQUEST_DEADLINE`) or it is dropped, so a slow or half-closed client cannot hold the
  product loop.
- **Keep-alive (noknok_rpc 0.7.0, DEV-198):** a `/rpc` client that keeps its connection
  (HTTP/1.1 without `Connection: close`, or 1.0 with `Connection: keep-alive`) sends its next
  request on the same connection; the reply then says `connection: keep-alive` and
  `keep-alive: timeout=20`. Every new connection costs the brain's network stack (about 1 new
  connection per second cost 44-72 % ping loss), so a client that talks to a brain more than
  now and then should reuse one connection (the app's single `http.Client` does). Bounds: at
  most 2 kept connections, 20 s idle, 200 requests each; an idle one is closed when a new
  client needs the slot (the client just reconnects). A client should close an idle
  connection before 20 s itself. The setup pages (`GET /`, form endpoints) still close after
  every reply.
- **Who closes (noknok_rpc 0.7.2, DEV-293):** after a `Connection: close` reply the brain
  waits up to 1 s for the CLIENT to close first, then closes its end. Whoever closes first
  keeps the TCP TIME_WAIT record for 2 x 60 s, and on the brain lwIP takes that memory from
  the same RAM as Python. A client should therefore close right after reading
  `Content-Length` bytes (curl, Python urllib and Dart's `http` do). One that waits for the
  brain to close first gets its reply complete, only its close is 1 s late.
- Nothing in the dispatcher is HTTP-specific.

### 3.2 Bluetooth LE (ESP32-S3 brains, setup mode only)

Code: `software/noknok_ble.py` (carrier), `software/noknok_ble_session.py` (crypto). Wire
details (UUIDs, key derivation, IV layout, lockout, events): [provisioning-http-api.md, "BLE
setup carrier"](provisioning-http-api.md#ble-setup-carrier---esp32-s3-brains-only-dev-274-codepy-058-wire-v2-since-codepy-059-noknok_ble-200-dev-277).

- **SHA-256 (noknok_ble_session 1.1.0, DEV-301):** `hashlib` on CircuitPython 11.0.0 final or later
  (first word of `os.uname().version` without alpha/beta/rc), pure Python on anything older - the 11.0.0
  pre-releases leak one hash operation per `hashlib.new()` (adafruit/circuitpython#11966) and stop BLE after
  ~128 sessions. Same digests either way, so the wire format does not change.
- **When:** only while the brain is in setup mode, next to the hotspot; it stops with the reset
  that ends setup. `noknok_ble.available()` decides at run time (native `_bleio` present), so a
  Pico 2 W simply skips it. `NOKNOK_BLE = 0` in `settings.toml` turns it off.
- **Route discovery (DEV-324):** `hello.setup.routes` lists the routes the brain offers
  (`hotspot`, `ble`); the app shows a choice only when both are listed and never guesses by
  board. Both routes run at once and give the same join results. `NOKNOK_HOTSPOT = 0` is a test
  switch for BLE-only setup (ignored when BLE is not running).
- **Link and framing:** Nordic UART Service, advertised as the hotspot name
  (`noknok-setup-XXXX`). One JSON object per line (`
`) in both directions; the brain sends
  20-byte notification chunks, the app joins them at `
`. A request line is at most 2048 bytes.
- **Session first:** a new link is plaintext and accepts only `hello` (answered without its
  `args`) and the handshake `session.start` (X25519 public keys + nonces). Every other op
  answers `encryption required`.
- **Frames:** after the handshake every line is `{"c": counter, "e": ciphertext, "m": mac}`
  (AES-256-CTR, encrypt-then-MAC with HMAC-SHA256 truncated to 16 bytes, counters strictly
  increasing per direction). The decrypted payload is an ordinary request or reply from
  section 2.
- **Setup code (PoP):** the session key mixes in a setup code (`NOKNOK_SETUP_CODE` since code.py 0.94, else `NOKNOK_BLE_POP`, default
  `4242` until per-device label codes exist). A wrong code shows as a bad first frame: the
  link is dropped and `session.start` is locked for 2, 4, 8 ... 60 s.
- **Events:** the brain pushes encrypted lines without `id` for the Wi-Fi join result
  (`joining`, then `connected` or `failed`).
- **Limits:** a link silent for 120 s is dropped; a BLE stack that keeps failing for 30 s
  resets the brain.
- **Not safe yet against an active attacker in range during setup:** a short code (even per
  device) is found offline from the app's first frame. Customer use needs a PAKE or a
  high-entropy (QR) code first (DEV-330).

## 4. Operations

Names and one-line purpose. Arguments and reply fields: [provisioning-http-api.md](provisioning-http-api.md).

| op | Purpose |
|----|---------|
| `hello` | Device id, name, state (`unprovisioned` / `provisioned` / `parked` / `halted`), product, component versions, noknok release (or `unknown`), `signed_only` (true = unsigned products are refused, code.py 0.90+), `switch_resets` (true = a product switch deletes WiFi and settings, code.py 0.93+; missing = it does not), pin configuration, last setup-join result, op list. Open and cheap: call it first |
| `status` | State, crash strikes, Store backend, free memory, IP, modules (incl. third-party boards, `thirdparty: true`), power-manager status (PicoHub only), recent events, link counters |
| `mem` | Tiny reply (about 100 bytes: `mem_free`, `mem_alloc`, `uptime`, `strikes`) for bench watchers; use it instead of `status` under load (code.py 0.47, DEV-187) |
| `settings.get` / `settings.set` / `settings.reset` | Read, merge, reset to defaults; `scope` is `product` (default) or `device` |
| `roles.assign` | Wait up to 20 s for the customer to touch a module, save it under a role id |
| `wifi.scan` | List visible networks (on the hotspot: the list scanned before the hotspot started) |
| `wifi.change` | Only on the hotspot a set-up brain opens when it lost its WiFi: change the WiFi, keep everything else (code.py 0.97, DEV-418) |
| `provision` | On the hotspot: hand over home-WiFi credentials and the product. On home WiFi: switch product (downloads and compiles before replacing anything) |
| `reboot` | Flush settings and reset |
| `factory_reset` (app control) | Wipe everything including both settings scopes, open the setup hotspot |
| `updates.get` / `updates.set` (app control) | Order a product update for now or later, cancel it, switch automatic updates on or off (code.py 0.93, DEV-409) |
| `modules.search` (app control) | Forget the saved module list and restart into a full module search |
| `modules.update` | Only while `halted`: run one online module update, then check again |
| `log.get` (app control) | The console log from RAM, in pages, passwords masked |
| `thirdparty.assign` / `.set` / `.forget` | Name a third-party board the brain cannot identify, set the OLED panel height, undo either. Saved in the Store (never a file) and applied at every boot. Only while a product that uses third-party boards runs (else `no library`) |
| `thirdparty.check` | Pull-up load per bus, `pass`, and what to change (move a board to the other bus, cut a pull-up jumper) |

## 5. Authorisation: pairing (code.py 0.91, DEV-35, ADR-018 decision R)

A phone gets its own secret with the `pair` op, **only in setup mode** (setup hotspot, or setup Bluetooth with its
encrypted session, section 3.2). Once a brain has a paired phone, every op except `hello` and `pair` on the home
WiFi needs a request signed with that secret (HMAC-SHA256 over the brain's per-boot value, a counter and the op +
its args as the JSON string `argj`); the old form endpoints answer 401. A brain with no paired phone (set up before
0.90 or by an older app) stays open as before, and so does setup mode. Factory reset forgets every phone. The full
wire format, refusal reasons, golden vector and release order are in `provisioning-http-api.md`, *Pairing and signed
requests* (the one home of that contract). Code: `software/noknok_pair.py`, hooked into `Dispatcher.authorize`.

Related, by design: during setup the home-WiFi password is inside the `provision` message, which itself is not encrypted on the
hotspot. The hotspot is: with a setup code it is a WPA2 network. Only on a brain without a setup code is it open, and the
password then crosses it in the clear.

## 6. Settings

**The product manifest carries the schema; the device carries the values.** The app reads the
`config_schema` from the manifest, renders a page, and talks to the device only in values.
The brain never needs the schema.

- **Source of truth is the device.** A knob or the product itself can change a value too; the
  client polls `settings.get` and compares `seq`. `seq` bumps in RAM on every change, not
  when the record is written, so a device-side change is visible within one poll. Last write
  wins.
- **Validation:** the brain checks each value against the type of the product's declared
  default (plus `#RRGGBB` for colours and `HH:MM` for times) and rejects the rest in
  `rejected{key: reason}`. Ranges (`min`/`max`/`options`) are enforced by the client and
  clamped by `product.py`; the brain does not know them. `info` ids are read-only.
- **Limits:** at most 32 keys per scope, key 32 characters, string 256 characters, all
  values of one scope 1 KB as JSON; scalars only.
- **Scopes:** `product` (belongs to the installed product) and `device` (survives product
  changes, wiped only by factory reset). The device scope exists so generic settings can be
  added later without a protocol change; no device-scope key is defined yet.
- **Storage:** the runtime Store (`microcontroller.nvm`), never a file. A scope is written
  after 5 s without changes, at the latest 60 s after the first change, never twice within
  30 s, and forced before a reboot or switch. A power cut during the write loses the whole
  record on a Pico 2 W and the settings fall back to the product's defaults (the ESP32-S3 image keeps the old record since
  code.py 0.108). `hello.settings.origin` then says `lost` (code.py 0.115): see *Settings state* in
  [provisioning-http-api.md](provisioning-http-api.md#settings-state-hellosettings).
- **Lifetimes:**

| Event | Result |
|-------|--------|
| Same product id reinstalled | Values kept; new schema entries get defaults, removed ones drop |
| Different product installed | Replaced by the new product's `config_defaults`, written at install time |
| Same product, new major id (`-v2`) | A different product, so defaults |
| `settings.reset` | Defaults rewritten |
| Factory reset | Everything wiped, both scopes |

- **`config_schema` types** (`toggle`, `slider`, `color`, `select`, `text`, `time`, `info`):
  see the Ecosystem manifest spec. `time` is a plain `"HH:MM"` string; the brain has no
  battery-backed clock (see section 1).

## 7. Staying reachable while a product runs

CircuitPython runs one thing at a time, and after setup that is the product's `while True:`
loop. There is no asyncio and no thread. The channel is serviced inside the library:
every module read and write in `noknok.py` first calls `service()`, which is non-blocking and
throttled to one pass per 50 ms. Typical cost: about 1 ms idle, 10 to 100 ms to answer a
request. A product that sleeps for long should call `c.sleep(seconds)`; otherwise replies wait
for its next module access. A handler that talks to a module cannot re-enter the service pass;
work that must follow a reply (reboot, `on_change` callbacks) is queued and runs afterwards.
A brain with no WiFi has no channel until its automatic rejoin succeeds (retried with a pause that grows to at most 60 s,
also while the product runs).

Radio note for client authors: the Pico's WiFi power saving is switched off at server start.
In the chip's default mode a phone's headers and body arrive hundreds of ms apart and short
reads see an empty body (`bad json`). `curl` never reproduces it; test from a real phone.

## 8. Not covered here

- Provisioning flow narrative and what happens after the reset: [provisioning-http-api.md](provisioning-http-api.md).
- Module firmware updates: they happen in the brain's own pass after it joins WiFi, not
  through `/rpc`.

Bench tools: `tools/rpc_call.py <host> <op> ['{json args}']`; `software/bench_rpc_product.py`
is the smallest product that exercises the channel.
