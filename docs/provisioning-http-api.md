# noknok Pico — Provisioning HTTP API

The reference for the HTTP API the Pico brain exposes during provisioning. It is
served by `software/code.py` and consumed by the noknok app. This is the app ↔ brain contract.

> **Open.** Provisioning is open (Architecture Open Decision #9 resolved): this doc
> lives with the provisioning code in the public `brain-Pico` repo (MIT). Only the
> noknok app and the backend stay closed.

## Transport

- **Base URL:** `http://192.168.4.1` (the Pico's `noknok-setup-xxxx` AP), port **80**.
- **Content type:** request bodies are `application/x-www-form-urlencoded`.
  Values are URL-decoded server-side (`+` → space, `%XX` → byte).
- **JSON-in-a-field:** where a field carries structured data (e.g. `module_firmware`)
  it is a JSON **string** inside the form field, not a JSON request body.
- **When:** the form endpoints below are called by the app **while the phone
  is on the `noknok-setup-xxxx` AP**, before `/connect` hands the Pico onto home WiFi.
  Since code.py 0.17 the brain also serves **`POST /rpc`** (JSON, see below) on the
  AP *and* on home WiFi for the product's whole lifetime; the form endpoints are
  adapters over the same handlers. Since app 1.5.4 the WiFi step uses `/rpc`
  (`wifi.scan`, `provision`, then `hello` while connecting, DEV-100); role assignment
  still uses the form endpoint `/roles/assign`; after setup the app uses `hello` and
  `settings.*`.
- **⚠ Client requirement — route over the hotspot.** `noknok-setup-xxxx` has no internet, so
  Android (and iOS) keep mobile data as the default network while the phone is joined to
  it; a plain HTTP request to `192.168.4.1` then leaves over LTE and never arrives. A client
  must bind its traffic to the WiFi network for the whole setup (Android:
  `ConnectivityManager.bindProcessToNetwork` on a WiFi `NetworkRequest` *without* the
  INTERNET capability — app 1.5.1+, `MainActivity.kt`; iOS: `NEHotspotConfiguration` /
  per-request interface binding, not built yet), re-bind before each request (the phone
  reconnects when the brain restarts its hotspot) and unbind once the join is settled.
- **Setup answers before the WiFi join; failures are reported afterwards (DEV-100,
  code.py 0.22).** `provision` / `/connect` first check that the network is visible
  (a scan; skipped with `force` or when scanning is impossible) and refuse at once with
  `accepted:false, reason:"network_not_found"` (hotspot kept). Otherwise they answer
  `accepted:true` with a `join_id` - **not saved, not joined yet**. The brain then stops
  the hotspot and tries the home WiFi (3 attempts; a wrong password stops at the first)
  and saves the credentials only after a successful join. On failure nothing is saved,
  the device plays its alert, and `noknok-setup-xxxx` comes back with `hello` →
  `setup.last_join {join_id, ok:false, reason}`: `auth` (wrong password), `not_found`,
  `timeout`, `other`, or `not_saved` (drive open to a PC). The Pico 2 W never reports a
  wrong password itself, the join only times out; so two time-outs on a network the boot
  scan saw at -75 dBm or better are reported as `auth` (`detail` says so, DEV-411). RAM only: a power cut
  forgets it (the app sees the uptime go backwards and says "restarted"). The brain cannot
  report success (it is gone from the hotspot), so the app treats "no failure within
  ~90 s" as success until DEV-70 can confirm on the home network.
- **The reply must arrive before the hotspot drops (DEV-141, code.py 0.30).** After
  accepting, the brain keeps the hotspot and the server up until the app acks the reply
  (`hello` with `args.ack` = the `join_id`) or 5 s pass (`REPLY_GRACE_S`; older
  apps take the 5 s). A fixed 1 s was too short: one lost radio frame is
  retransmitted only after ~3 s, and on a successful join the brain resets, so the reply
  was lost and the app showed an error after a setup that worked. `provision` also takes
  an optional app-chosen `join_id` (letters, digits, `-`, max 32 chars; anything else and
  the brain makes its own), and `hello.setup.received` names the last accepted one. So an
  app whose reply got lost anyway can still follow the join with its own `join_id`, and a
  `received` that is not its own means the brain never got the request.

## Endpoints

### `GET /`
Serves a page that says to open the noknok app (code.py 0.87+; before, a WiFi form that installed a
built-in fallback product). Captive-portal probe paths
(`/hotspot-detect.html`, `/generate_204`, `/ncsi.txt`, `/connecttest.txt`, …) also
return this page so the OS shows a "Sign in to network" prompt.

### Module firmware during setup: nothing to call
There is **no firmware endpoint at setup time.** Module updates happen **silently** in the
brain's OTA pass after it joins home WiFi (`check_and_flash_modules()` in `code.py`):
resolve each module's current version from the
[Module Firmware Index](https://github.com/buildwithnoknok/Ecosystem/blob/main/software/firmware-index.md),
gate, download, flash. Outcomes land in the event history (`status` op, `[FW]` / `[RESCUE]`).
The app sends the manifest's `module_firmware{}` only inside `/connect` / `provision`.
`POST /firmware/check` and the `firmware.check` op existed until code.py 0.18; they were
removed in 0.19 (DEV-99) because, offline on the hotspot and with floor-only manifests, they
could only ever answer "no update". An older app that still calls the route gets HTTP 404
and shows nothing, exactly as before.

### `POST /roles/assign`  (preferred)
Detect which module the customer interacts with **and** save the role in one round
trip. Blocks up to ~20 s waiting for an interaction.

| Field | Value |
|-------|-------|
| `role_id` | role to assign, e.g. `power_button`, `brightness_knob` |
| `module_type` | `knob`, `led_button`, `buzzer`, … |
| `exclude` | optional, comma-separated `uid_hex` of already-assigned modules |

**Response:** `{"uid":"<hex>","saved":true}` · `{"uid":"<hex>","saved":false}` (detected,
write failed) · `{"timeout":true}` (nobody interacted in time).

The older two-step form, `POST /roles/detect` and `POST /roles/save`, was removed in code.py 0.129. Use `/roles/assign`.

**Product sources (DEV-120, code.py 0.65+).** `script_url` and `manifest_url` must be raw files of
the reviewed poc repo (`https://raw.githubusercontent.com/buildwithnoknok/poc/main/`); a maker's own
source is added in the brain's `settings.toml` (`NOKNOK_DEV_SOURCES = "https://raw.githubusercontent.com/<you>/"`,
comma separated), and its manifest needs hashes like every other. Anything else: `provision` / `/connect` answer `accepted: false`,
`reason: "source_not_allowed"`, `url`, and nothing changes. Installed products live in `/data/p0` or
`/data/p1` (Store `pslot` = `{n, src, fp}`, and since code.py 0.137 a copy in the folder itself, `noknok_slot.json`: after a
power cut that emptied the Store the product still runs without internet, if all its files are unchanged).

**The release a product needs (DEV-395, code.py 0.89+).** A manifest may carry `noknok`, the oldest
[noknok release](https://github.com/buildwithnoknok/Ecosystem/blob/main/software/release-record.md) the product runs on.
- If the app sends it with `provision`, a brain that does not fit answers at once: `accepted: false`, `reason`, `needs`,
  `release` (what the brain is on), `detail` (one sentence). Nothing changes.
- The brain checks the manifest again at the install. Refused there: no file is downloaded, the old product keeps
  running, event `[CFG] install REFUSED - the product needs noknok 2.1 and this brain is on 2.0.0: update the brain first`.

| `reason` | Meaning |
|---|---|
| `release_too_old` | the brain is on an older release. Since code.py 0.95 no refusal: the install brings the release first |
| `release_major` | the product is made for another major number |
| `release_unknown` | the brain was never brought to a release. Since code.py 0.95 no refusal, as above |
| `release_bad` | the field is not a release number |

A manifest from a maker's own source (`NOKNOK_DEV_SOURCES`) is not checked.

**Signed products (DEV-397; always on in the noknok image since code.py 0.140, DEV-59).** Off with `NOKNOK_ALLOW_UNSIGNED = 1` in `settings.toml`;
`hello.signed_only` tells which. The brain downloads `<manifest_url>.sig` and checks it before it reads the manifest.
A refused product changes nothing: no product file is downloaded and the old product keeps running. Event:
`[CFG] install REFUSED - the product is refused: it is not signed (sig_missing)`.

| Code | Meaning |
|---|---|
| `sig_missing` | there is no signature |
| `sig_bad` | the manifest was changed after signing, or the signature file is damaged |
| `sig_kind` | the signature is for another kind of file |
| `sig_key` | signed with a key this brain does not trust |
| `version_old` | older than the installed version of the same product. The event names both versions instead of the code. A factory reset lifts this |

- **Approve one unsigned product:** `provision` with `approve_unsigned` = sha256 (hex) of the manifest file. Allowed
  in setup mode, and for a product switch from a paired phone (code.py 0.92+). An unpaired brain on the home WiFi
  answers `accepted: false`, `reason: "approval_not_allowed"` (`approval_bad` = not a sha256). It counts for exactly these
  bytes. The next setup or finished product switch without the field clears it; a failed switch changes nothing.
- **No signature needed:** manifests from a maker's own source (`NOKNOK_DEV_SOURCES`).
- **Module firmware** then comes only from the signed record of the installed release. Without a known release no module is updated.

**Update orders (DEV-409, code.py 0.93+).** App controls: ops `updates.get` and `updates.set`. Both answer the same fields.

| Field | In `updates.set` | In the reply |
|---|---|---|
| `product` | `{"to": "1.3.0", "at": <UTC epoch>}`. `at` missing or 0 = now: the brain restarts (`rebooting: true`). `null` = cancel | the order, with `n` = attempts so far, or `null` |
| `release` | the same, with all three parts of the number, e.g. `2.1.0`. Installed since code.py 0.95; `got` in the reply = all parts are here, the install follows | the same; `release_possible` |
| `auto` | `true` / `false`: automatic updates | the switch. `auto_possible` = this brain can do them at all |
| `utc_offset` | minutes from UTC, for the night window. Send it on every connect: the brain does not know about summer time | last value or `null` |
| `checked` | UTC epoch of the app's last successful update check | date the 6 months count from |
| `last` | - | `[what, "installed" / "failed" / "dropped", reason]` or `null` |
| `behind` | - | code.py 0.141+: `{"to": "2.1.0", "modules": [{type, uid, fw, want, why}]}` or `null`, see below |

- `"auto": true` inside an order marks one the customer did not choose. It waits for the night and is refused where automatic
  updates are off or not possible.
- One wrong value refuses the whole request (`error`: `bad product`, `bad utc_offset`, ...), and nothing is saved.
- An order never holds an address. The brain reads the manifest address it was set up with. An older version there than
  ordered counts as a failed attempt. Next attempt after one hour, three in total.
- **Modules that stayed behind (DEV-505, code.py 0.141+).** `behind` = the brain runs the software of release `to`, but these modules
  are still on older firmware. `hello.release` keeps the old number, and `last` says `dropped`, because older apps know no other word.
  `why`: `bootloader` = the module cannot take the new firmware over WiFi, `failed` = the install did not work, the daily module check tries
  again, `unknown` = the brain cannot tell what is installed, or the release has nothing for it. `fw` and `want` are `null` when
  only the module's bootloader is old. An automatic order for `to` or older is answered and not kept. `behind` is `null` again once every
  part matches, for example after the module was flashed or replaced.
- Switch off: no automatic update and no daily module update. Orders with a time chosen by the customer still run, and so
  do module updates that a setup or an ordered product update needs.

**Attempts (DEV-396, code.py 0.95+).** The brain tries a first install and a product switch up to 3 times, with a restart in
between; each attempt ends within 3 minutes. After that:

| Install | What happens | Where the app reads why |
|---|---|---|
| First install | setup hotspot again, WiFi kept. The next plug-in tries again | `hello.setup.last_install`: `{"ok": false, "reason": "<text>", "attempts": 3}`, `null` = no failed install since the start |
| Product switch | old product runs | event `[CFG] install given up after N attempt(s): <reason>` |
| Update order | old product runs | `updates.get`, field `last` |

A refused product (`release_major`, a bad manifest, a missing signature) is given up after one attempt. Watch for up to
10 minutes before showing a failure, longer when the product brings a release.

**Product switch as factory reset (DEV-409).** With `NOKNOK_SWITCH_RESETS = 1`, `provision` on the home WiFi answers
`accepted: true, mode: "reset"`. The brain deletes WiFi and settings and opens setup mode; the app then sets the new product
up. `hello.switch_resets` says which kind of brain it is.

**Only checked files are installed (DEV-365, code.py 0.87+, [ADR-015](https://noknokdev.atlassian.net/wiki/spaces/SD/pages/145883137) level I2).**
- `manifest_url` is required. Without it `provision` answers `accepted: false`, `reason: "manifest_required"` and
  nothing changes, in setup and for a product switch. **Oldest app that can install a product: 1.16.0** (older
  apps send only `script_url`).
- Every `files[]` entry needs `size` and `sha256`, also optional files and files from a maker's own source. If one is
  missing, no file is downloaded, the old product keeps running, and the event is
  `[CFG] install REFUSED - <file>: no sha256 in the manifest`.
- A brain set up earlier with a `script_url` only keeps running its `/data/product.py`. It is never downloaded
  again: if that file is lost the brain offers setup (event `[CFG] install REFUSED - no manifest_url ...`).

### `POST /connect`
Final step: hand the Pico its home-WiFi credentials (plus the chosen product's
script + firmware manifest). The Pico replies at once (see *Transport*: the reply
comes before anything is saved, DEV-100), stops the hotspot and joins the home WiFi.
Only if the join works does it save the credentials (Store copy + `/data/wifi.json`)
and the `config_defaults`, then hard-reset into WiFi mode and continue headless
(download `product.py`, OTA-update modules, run the product). If the join fails nothing
is saved and the hotspot comes back.

| Field | Value |
|-------|-------|
| `ssid` | home WiFi name (required) |
| `password` | home WiFi password |
| `script_url` | raw URL of the product's `product.py` (from the manifest's `files[]`); only names the product (`hello.product.script`), nothing is installed from it since code.py 0.87 |
| `manifest_url` | **required since code.py 0.87** (DEV-365; app 1.16.0+, code.py 0.65+): raw URL of the product manifest. The brain then reads `files[]` itself and installs every file into a slot, all or nothing, checked against `size` + `sha256`. |
| `module_firmware` | optional JSON string: the manifest's `module_firmware{}` block (floors, e.g. `{"buzzer":{"min":"3.3.1"}}`), persisted with the credentials (Store + `/data/wifi.json`) for the headless OTA check |

| `force` | optional, any value: skip the "is this network visible?" check (hidden network) |

**Response:** the "Connecting..." HTML page (the Pico acts on the credentials after the
page is delivered), or the setup page with "Your device cannot see the network ..."
when the network is not visible (DEV-100), or the page with `manifest_required` / the source message when the
product is refused. The app uses the `provision` op instead (JSON,
with `join_id`).

**What happens after the reset**, in order — this is where firmware is actually
handled, because it is the first point at which the Pico has internet:

0. **Boot-hold factory reset** (power-on run only, code.py 0.18): if an LED
   Button or Knob button is held from power-on, feedback after ~5 s (LED
   Buttons white, buzzer click); still held 3 s later → 3 flashes, LEDs dark, two
   rising notes, then the same wipe as the
   `factory_reset` op, then reboot into the setup AP. Otherwise the boot
   continues. Skipped on a factory-fresh device (nothing to reset).
1. Join home WiFi, install the product from its manifest if missing.
2. If a firmware check completed less than 24 h ago (time kept in
   `microcontroller.nvm`; one in the future counts as no check), skip to step 4 with the cache as the only image
   source — no GitHub requests this boot.
3. Otherwise resolve `module_firmware` floors: fetch
   `Ecosystem/software/modules.json`, then each module's `firmware/index.json`
   **and the stage-1 bootloaders'** (`bootloader.stage1.<CHIP>` in the registry, one per chip family);
   then refresh the on-device image cache (`/data/fw_<type>.bin` + `.json` sidecar,
   `/data/fw_stage1_<layout>.bin` for each bootloader) for everything whose cached version/crc
   differs from current — **before any Conductor exists** (downloads after one
   has existed can hang). Each download is verified against the index's
   `size`/`crc32`.
4. Rescue any module parked in its bootloader at `0x7E` (DEV-31), **before**
   enumerating — a parked module never answers the enumeration sweep. Image
   comes from the cache, layout-checked against the module's own bootloader.
5. **Stage-1 pass:** every I²C module below the published stage-1 version gets
   it, and its current app back, in one transaction from the cache — same
   layout only; legacy bootloaders skipped. A module's stage-1 version is read
   once and remembered in the Store's module state (`"bl"`). Only a module whose app
   answers `0xB5` with "not read-protected" gets it (DEV-359, code.py 0.117), I²C and USB;
   protected (alert E11, code.py 0.118) or no clear answer (log only) = not sent, app updates as usual.
   **USB modules (DEV-298):** a CH32V203 on bootloader 2.0.0 (layout 4) cannot be
   updated in-session; the pass only schedules a *bootloader visit* (Store record
   `usb`, then `0xB0` and a hard reset before the product): one version read per
   module lifetime when its `0xB1` was never read (skipped when an app update
   reads it anyway), or a stage-1 install when its own layout has a newer
   published stage-1 in the cache. After the reset `usb_fw_pass()` does the
   visit: read `0xB1`, install the stage-1 (`0x06 VERIFY_STAGE1`), next boot push
   the app from the cache, the boot after verify. Bootloader 1.x (no `0xB1`) is
   never offered a stage-1.
6. Compare installed app versions versus published; if nothing is outdated,
   stop here having written nothing further to flash.
7. Check the index's `layout` against each outdated module's actual bootloader
   layout (the remembered `"bl"`, or one read) — exact match, **per module** —
   and exclude the ones that cannot run the image; flash the rest from the
   cache. The radio is not involved from here on.
8. If anything was refused or failed (update, fetch, rescue, stage-1): buzzer
   error motif + LED Buttons red for a moment — the customer's only signal
   until the app can show device status.
9. Run `product.py` under three-strikes crash recovery (restart with backoff;
   after three, a safe idle that still answers the factory-reset gesture and
   re-fetches `product.py` once if online: streamed against the file on disk,
   saved only if it differs - code.py 0.64, DEV-199).

**If the WiFi join fails** (router down, out of range): nothing is deleted.
With `product.py` present the product runs offline — no OTA, no NTP, but a
module parked after a power cut is still rescued from the on-device image
cache — and the credentials are retried **while the product runs** (code.py 0.31 /
noknok_rpc 0.2, DEV-79; see *Link* below): once the router is back the brain joins
within 15 min without a power cycle, the `/rpc` channel comes up, the clock is synced
and mDNS starts (if `NOKNOK_MDNS = 1`). The module firmware check stays a boot-time
check (next due boot). Without `product.py` the setup AP is offered, credentials kept.

**A 192.168.4.x address on the home WiFi** (DEV-113, code.py 0.32): the setup hotspot's
DHCP server (built into CircuitPython) answers on every interface, so a device whose
hotspot DHCP server outlives its hotspot hands out `192.168.4.16..` with gateway/DNS
`192.168.4.1` on the home network: no internet, no DNS. Every join logs `[wifi] gateway ...
DNS ...` (the access point too where CircuitPython has `ap_info`; not on the Pico 2 W); such a lease is rejoined up to 3 times, then kept with a
`[WIFI]` event. The brain stops its hotspot together with that DHCP server (`_stop_ap()`). On the ESP32-S3 the
server ends with the hotspot by itself and is not stopped by hand, or the next hotspot would give no addresses (DEV-453, 0.114).
Who answers DHCP on a network: `tools/bench/dhcp_offers.py`.

Every step degrades to a no-op rather than failing the boot. Progress goes to
the serial console and the event history in the runtime Store (`events()` in
`code.py`; what DEV-36 will show the customer); `/data/log.txt` is written only
with the bench marker `/debug_log` present. There is no live channel back to
the phone by this point, since it is long off the setup AP.

## `POST /rpc` — Device Protocol v1 (DEV-34, since code.py 0.17)

One JSON message protocol, transport-agnostic (overview, status, settings model:
[device-protocol.md](device-protocol.md); this section is the op reference). The
form endpoints above are now thin **adapters** over the same handlers. App 1.5.2 still
uses the form endpoints for setup and calls only `hello` and `settings.*` over `/rpc`
(after setup); the other ops are served but not called by the app yet. Served **on the
setup AP and on home WiFi for the product's whole lifetime**. **mDNS is on by default since code.py 0.36 (DEV-70):**
the name **`noknok-XXXX.local`** (`XXXX` = last two bytes of the MCU id; `hello` returns
the name) is advertised unless `NOKNOK_MDNS = 0` in `settings.toml`; the app still finds a
brain by sending `hello` to every address of the phone's /24 (or a typed IP).
**Pairing (code.py 0.91, DEV-35):** a brain with at least one paired phone answers every op except `hello`
and `pair` only when the request is signed by a paired phone, see *Pairing and signed requests* below. A brain
without a paired phone (set up before 0.91, or by an app before 1.24.0) is open as before. Implementation: `software/noknok_rpc.py`
(dispatcher + HTTP carrier + servicing), ops registered in `code.py`.

- **Request:** `POST /rpc`, body `application/json`:
  `{"id": <client-chosen>, "op": "<name>", "args": {...}}`; signed (DEV-35):
  `{"id", "op", "argj": "<args as a JSON string>", "auth": {"p", "b", "c", "m"}}`.
- **Reply:** `{"id": <echoed>, "ok": true, ...fields}` or
  `{"id": <echoed>, "ok": false, "error": "<code>", "detail": "..."}`. Unknown op →
  `"error": "unknown op: x"`; malformed body → `"bad json"`, `id: null`. An `id` over 64 characters comes back as `null` (code.py 0.133+).
  From code.py 0.138: a reply over 4 KB is replaced by `"reply too large"` + `limit`; `internal` names only the kind of
  error (the text is in the brain's log); long values are cut when they are echoed (settings names 64 characters, at most
  32 rejected names, `detail` 160); `provision` answers `"bad <name>"` with `accepted: false` for a value of a wrong type or size
  (`ssid` up to 32 bytes, `password` 64, `script_url` 512, `product_id` 64, `module_firmware` an object of objects,
  `config_defaults` an object).
- **Headers (code.py 0.138+):** a request with an `Origin` header gets HTTP 403 (`/rpc`: `"web page refused"`, `id: null`); apps and
  scripts do not send one. The setup page on the hotspot works as before.
- **While a product runs** it is answered between module transactions (noknok.py's
  drivers pump the channel, throttled to 50 ms; ~1 ms idle, 10–100 ms per request,
  ≤ 240 ms when a phone stalls mid-request — soak, DEV-34 comment 10829). A product
  idling in `time.sleep()` should use `c.sleep()`; otherwise replies wait for its next
  module read. **An offline brain has no channel** until its WiFi rejoin succeeds
  (code.py 0.31, DEV-79); AP-on-demand = DEV-35.
- **Round trip ≈ 13 ms** on a quiet LAN (18 Sep 2026). ⚠ That depends on
  `wifi.radio.power_management = NONE`, which `noknok_rpc.start_http()` sets
  (`no_power_save()`). In the CYW43's default power-save mode the radio only listens every
  beacon interval: a phone's request arrives as headers-then-body hundreds of ms apart, so
  the round trip was ~0.4 s **and** bodies read with a short window came back empty — every
  phone request answered `bad json`. Keep power management off, and keep `SOCKET_TIMEOUT` /
  `BODY_GRACE` at 1 s; anyone shortening them again must re-test from a real phone, not
  from curl (curl sends one packet and never reproduces it). `status.last_bad_request`
  keeps the length and the kind of error of the last unparseable request for this diagnosis (since
  code.py 0.133 not its text: it can hold a WiFi password).

| op | args | reply fields | notes |
|----|------|--------------|-------|
| `hello` | `ack` (optional, code.py 0.30+: the `join_id` just accepted) | `device`, `name`, `state` (`unprovisioned` / `provisioned` / `parked` / `halted`), `product{id,script,script_url}`, `settings` (code.py 0.115+, see *Settings state*), `versions{code,noknok,noknok_usb,rpc,circuitpython}` (`circuitpython` code.py 0.134+: `"11.0.0"`; older: the whole Python version line), `release` (code.py 0.89+: the noknok release, or `"unknown"`), `image` (code.py 0.99+, DEV-226: `null` on a brain with one slot, else `{slot, version, confirmed, last}`; `last` = `null` or `{result, to, why}` of the last new brain software, `result` = `waiting` / `testing` / `updated` / `fell back` / `refused` / `failed`), `online`, `ap`, `config{pins{i2c_a,i2c_b,usb},source,problems[]}`, `setup{last_join,received,routes,protected,search,wifi_change}` (`protected`, `search` code.py 0.94+, see *Setup code and module search*; `wifi_change` code.py 0.97+, see *New WiFi without a button*), `carrier`, `controls` (code.py 0.81+), `signed_only` (code.py 0.90+, see "Signed products"), `switch_resets` (code.py 0.93+), `auth` (code.py 0.91+, DEV-35: `{v, boot, paired}`), `time` (code.py 0.96+, DEV-399: `{valid, source, utc}`, see `time.set`), `newcomers` (code.py 0.96+, DEV-399: `[{uid, type}]`, modules found that are not part of the product, each also reported once ever as an event `[MODULE] new module ... not part of your product`), `uptime`, `ops[]`, `capabilities[]`, `board` | open, cheap — call first. `board` (code.py 0.61+, DEV-320): the brain board detected at boot, `{id, family, usb_host, setup[], console, heap}`, e.g. `{"id": "raspberry_pi_pico2_w", "family": "rp2350", "usb_host": "pio", "setup": ["hotspot"], "console": "usb", "heap": 262144}`; ESP32-S3: `family` `esp32s3`, `usb_host` `native`, `setup` `["hotspot", "ble"]`, `console` `uart`; `usb_host` `null` = this build has no USB host; `null` instead of the object = a brain without `noknok_board`. Information only: products are matched by `capabilities`, never by board. `capabilities` (code.py 0.49+, DEV-268): `i2c` always, `i2c_b` with bus B pins, `usb_host` with USB host pins and a build that has `usb_host`; compare with the manifest's `requires`. `setup.last_join` (code.py 0.22+): `null`, or `{join_id, ssid, ok:false, reason, attempts, detail}` for the last failed setup join (see *Transport*). `setup.received` (code.py 0.30+): `join_id` of the last accepted `provision` this boot, or `null`. `setup.routes` (code.py 0.71+, DEV-324): the setup routes this brain offers, `["hotspot"]`, `["hotspot", "ble"]` or (test switch) `["ble"]`; in setup mode exactly the routes running now, otherwise the routes a setup mode would start. Never empty. The app offers the routes in this list and nothing else (no guessing by board); missing key = older brain: hotspot only. `config` (code.py 0.21+): the pins in use (`["GP10","GP11"]` or `null` = off), `source` (`settings` / `last-known-good` / `none`) and plain-text `problems[]`; non-empty problems = show "device setup incomplete". `controls` (DEV-356): `true` = the app controls below are switched on, see *App controls* Since code.py 0.84 (DEV-212): `alerts[]` = codes of the conditions true now, `[]` = nothing to report; `boot{reason}` = why this run started: `power_on` / `brownout` / `reset` / `watchdog` / `safemode` / `reload` (a restart inside the same power-on) / `unknown` |
| `pair` | `phone`, `name` | `phone`, `key`, `boot` / `pair_setup_only`, `pair_full`, `bad phone` | code.py 0.91, DEV-35: setup mode only, open. See *Pairing and signed requests* |
| `status` | `since` (int, optional), `full` (bool, optional, code.py 0.53+), `live` (bool, optional, code.py 0.86+, DEV-412: `modules` holds only the modules that answer now - one I2C scan per bus, a USB module marked gone is left out - and the reply adds `live: true`; without it `modules` is the list from the last start or search) | `state`, `strikes`, `settings` (code.py 0.115+, default reply only, see *Settings state*), `store` (`fram`/`nvm`), `drive_visible`, `mem_free`, `mem_alloc` (code.py 0.39+, DEV-181: bytes in use; free + in use = heap size), `board` (code.py 0.61+, DEV-320: board id, e.g. `raspberry_pi_pico2_w`, `espressif_esp32s3_devkitc_1_n8r8`), `ip`, `modules[{type,uid,fw,bus}]` (`bus` = `A` / `B` / `usb`, code.py 0.21+; third-party boards add `address`, `thirdparty:true`, `confidence`, see below, code.py 0.50+), `power` (code.py 0.23+: the PicoHub's `status()` dict, `{error}` if it did not answer, or `null` without a PicoHub), `events[]`, `events_since`, `events_total` | phase-1 subset; DEV-36 adds firmware state. code.py 0.39+ (DEV-169): at most 10 events per reply - without `since` the newest 10, with `since` `events[since:since+10]`; page with `events_since` + `events_total` (a full history made the reply ~3.7 KB, too big to send). **code.py 0.53+ (DEV-286): the default reply fits in one TCP segment (at most 1100 bytes of JSON):** third-party rows are NOT in `modules` (count in `thirdparty_total`), `link` and `last_bad_request` are left out (`link` is in `mem`), and events are dropped until it fits - with a PicoHub and many modules often all of them (`events_total` > 0 with an empty list = page with `since`). With `since` the reply is an event page: `state`, `strikes`, `store`, `drive_visible`, `mem_free`, `mem_alloc`, `ip`, `events[]`, `events_since`, `events_total` (no `modules` / `power`), up to 10 events. `full: true` = every row (third-party boards too) plus `link` and `last_bad_request`; **code.py 0.78+ (DEV-295): it fits one segment too** - events go first, then `link` / `last_bad_request` if still too big; rows and `power` always stay (0.53-0.77: up to 3000 bytes with events). Ask for it only when the rows are needed, never in a loop (a reply bigger than one segment while a second connection was open stalled the brain: 84-90 % ping loss, DEV-286, DEV-295) Since code.py 0.84 (DEV-212): `alerts[{code, since, detail}]` only when there is one (`since` = unix time, `null` when the clock was not set or the alert comes from the history), `park{reason, healed}` while parked, `link.rssi` in the full reply on boards that can read it |
| `setup.search` | — | `search` | code.py 0.94, DEV-398: setup mode only. Searches the modules again without a restart. Answers at once, the result is `hello.setup.search`. See *Setup code and module search* |
| `mem` | — | `mem_free`, `mem_alloc`, `uptime` (s), `strikes`, `guard{state, max_s, hangs}` (code.py 0.139+, `null` = no product runs; `state` = `warm_up` / `on` / `watching` / `off`), `link` (code.py 0.53+) | code.py 0.47, DEV-187: about 320 bytes, no events/modules/I2C. `status` (1.9-2.3 KB) can stall about 10 s and be cut under concurrent traffic (DEV-175); watchers poll `mem` |
| `roles.assign` | `role_id`, `module_type`, `exclude[]` | `uid`, `type`, `saved` / `timeout` | = `/roles/assign`; blocks ≤ 20 s |
| `wifi.scan` | — | `available`, `networks[{ssid,rssi,open}]` (strongest first, deduplicated, own hotspot left out, max 25) | code.py 0.22+, DEV-100. `available:false` = no list (scan failed): let the user type the name. code.py 0.25+ (DEV-130): on the hotspot this is the list scanned just BEFORE the hotspot started (`live:false`, `age_s`), never a live scan (a scan with the AP up can hang the brain); asking again returns the same list; since code.py 0.28 (DEV-136) the brain scans only once per boot, so a hotspot restart after a failed join keeps that list. On home WiFi `live:true` (fresh scan) |
| `wifi.change` | `ssid`, `password`, `force`, `join_id` (optional, as in `provision`) | `accepted`, `mode:"wifi"`, `join_id`, `uptime`; or `accepted:false`, `reason:"network_not_found"`, `networks[]` / `bad ssid`, `bad password`, `busy` | code.py 0.97+, DEV-418. Exists only while the hotspot of a set-up brain is open. See *New WiFi without a button* |
| `provision` | `approve_unsigned` (optional, code.py 0.91+, see "Signed products"), `ssid`, `password`, `script_url`, `manifest_url` (required since code.py 0.87, DEV-365), `module_firmware`, `product_id`, `config_defaults`, `force`, `join_id` (optional, code.py 0.30+), `requires` (optional list, code.py 0.49+, DEV-268), `noknok` (optional, code.py 0.89+: the manifest's field of that name) | any case: `accepted:false, reason:"brain_lacks", missing[], capabilities[]` when the brain lacks a `requires` entry (nothing joined, switched or saved); `reason:"manifest_required"` without `manifest_url` (code.py 0.87+). setup: `accepted`, `mode`, `join_id`, `uptime`; or `accepted:false`, `reason:"network_not_found"`, `networks[]`. Switch: `accepted`, `mode`, `rebooting` | on the AP = `/connect` (see *Transport* for the join feedback, DEV-100); on home WiFi = **product switch**: the network stays (a different `ssid` is refused — use setup mode), the request is parked, the brain reboots, downloads + compiles the new script **before** touching anything, and only on success replaces `product.py`, saves the new product and installs its `config_defaults`. A bad URL / dead uplink keeps product, settings and firmware as they were (`[CFG] product switch FAILED` event).. code.py 0.81+ (DEV-356): on home WiFi only with the app controls on, else `accepted:false, error:"controls off"` and nothing changes |
| `reboot` | — | `rebooting: true` | flushes settings, replies, resets 0.5 s later. In setup mode with WiFi data accepted: error `setup_running` (code.py 0.131) |
| `time.set` | `utc` (int epoch s, 2023..2100: the phone's time), optional `utc_offset` (minutes from UTC, -720..840: saved for the night window of automatic updates when it changed, also when internet time wins and on a brain without app controls) | `applied` (`false` when the brain already has internet time: it wins), `time{valid, source, utc}` | code.py 0.96+, DEV-399. Core op on every brain, also without app controls. Send it on every connect while `hello.time.valid` is `false`. `source`: `ntp` (internet time after a WiFi join), `app` (this op) or `null` (no date). RAM only: after a power cut the date is invalid until internet time or the next `time.set`. Products read `noknok.time_valid()`; update orders (DEV-409) look at the time only while it is valid. `ok:false, error:"bad time"` / `"bad utc_offset"` for a missing or impossible value (nothing is applied) |
| `report` | `part` (optional, code.py 0.132+) | `state`, `strikes`, `alerts`, `boot{reason, reset}` (`reset` since 0.132: the last restart of the chip, `reason` can be `reload`), `uptime`, `versions`, `board`, `product` (id), `crash{stage, type, message, at, count, uptime, mem_free, missing, boot}` or `null` (`missing` = types of the parts that did not answer at that start; since code.py 0.116 a type once per missing piece and third-party boards too, e.g. `["knob", "knob", "msa311"]`), `park` (reason, while parked), `modules[{type, fw, bl}]` (`bl` since 0.141: bootloader `old` = no new firmware over WiFi, for a USB module no new bootloader; `new`; `unknown` = never asked), `mem_free`, `events[]`, `log[]` | code.py 0.84, DEV-212: data the app can share when a product stopped. WiFi name, password, IP addresses, setup code and module IDs are removed. `log` is empty while the app controls are off. The newest lines that fit into one reply (about 1.1 KB) |
| `report` | `part: "hardware"` | `part`, `state`, `uptime`, `boot{reason, reset}`, `power` (same as in `status`, `null` without a PicoHub, `{error}` when it does not answer), `usb{powered, detected, devices[{vid, pid, serial}], bootloader[serial], more}`, `expected[type]`, `missing[{type, count}]`, `boards_missing`, `silent[{type, count}]` | code.py 0.132, DEV-484: why a module is missing. A second call, because it does not fit beside the first reply. **Older brains ignore `part` and send the normal report: look for `part` in the reply.** `powered` / `detected`: USB port J2 has power / something is plugged in (`null` without a PicoHub). `devices`: what the USB host lists, noknok or not; `null` = the USB port was not started; `serial: null` = listed but silent; `more: true` = the list was cut. `bootloader`: noknok USB modules waiting in their bootloader. `expected` (required modules without optional ones and the PicoHub) is `null` in setup: there only the app knows the product. `missing` is compared again at this call, so it is also right while parked (`status.modules_missing` is not there then); `silent` = found at the start, no answer now. **Charger too weak:** `power.warnings` has `usb_held_for_power`, `powered` false. **Not detected:** `detected` false. **Detected but silent:** `detected` and `powered` true, module not in `devices`, in `bootloader`, or `serial` null. |
| `factory_reset` | — | `resetting: true` | **app control** (code.py 0.81+: only with `NOKNOK_APP_CONTROLS = 1`). Same wipe as the boot-hold gesture (both settings scopes too), then the setup hotspot; the only reset path for a product with nothing pressable |
| `modules.search` | — | `searching: true`, `rebooting: true` / `cannot save` | **app control**, code.py 0.81, DEV-356. "Search again": forgets the saved module list (Store key `active`, DEV-388), replies, restarts 0.5 s later. The next start searches in full and learns the list from the modules that answer. WiFi, product, roles and settings stay. `cannot save` = nothing changed, no restart |
| `modules.update` | — | `restarting: true` | exists only while `state` is `halted` (code.py 0.82, DEV-389). One online module update, then the brain checks again: the product starts, or `halted` with reason `update_failed` |
| `log.get` | `since` (int, optional) | `boot`, `oldest`, `from`, `next`, `total`, `lines[]` / `bad since` | **app control**, code.py 0.81, DEV-356. The console log from RAM, see *App controls* |
| `settings.get` | `scope` (`product` default / `device`) | `product`, `values`, `defaults`, `seq`, `dirty`, `info?`, `error?`; scope `product`: `origin`, `epoch`, `gen` (code.py 0.119, see *Settings state*) | poll `seq` to pick up knob-driven changes — it bumps **in RAM on every change**, not when the record is written, so a knob turn or button press is visible within one poll (the app's 3 s). Tying it to the write made device-side changes show up only after 5–30 s. `info{id: value}` (noknok.py 1.11+, only when the product registered any) = read-only live values (config_schema type `info`, e.g. a module temperature), computed on every call; they never change `seq`, so compare `info` itself to refresh |
| `settings.set` | `scope`, `values{}`, `restore` (optional, code.py 0.119) | `changed{}`, `rejected{key: reason}`, `kept[]` (with `restore`), `values`, `seq`, `origin`, `epoch`, `gen` | values are validated against the declared defaults' types (+ `#RRGGBB` / `HH:MM` formats); an `info` id is rejected as `read-only`; `ok:false, error:"rejected"` when nothing was accepted. `restore: true` = put lost settings back, see *Settings state*: settings touched since the loss are left alone and named in `kept[]` (code.py 0.121); when `origin` is not `lost` nothing changes and `ok:false, error:"not_lost"` |
| `settings.reset` | `scope` | `values`, `seq`, `origin`, `epoch`, `gen` | back to the product's defaults |
| `clock.get` | — | `utc` (the time the clock SHOWS, epoch s, `null` = no time), `source` (`ntp` / `manual` / `none`), `offset` (s the shown time is ahead of internet time, whole minutes, +-12 h), `synced` (internet time since power-on) | noknok_clock 1.2.0+, DEV-370. Registered by `noknok_clock` when a product loads it, so the op is in `hello.ops` only on a brain running a clock product. `manual` = set by hand: an `offset`, or no internet time yet |
| `clock.set` | one of: `utc` (int epoch s, 2023..2100: show this time, the phone's), `hm` (`[hour, minute]`: show this local time in the product's zone), `internet: true` (drop the offset) | clock.get's fields + `applied` (always `true`) | noknok_clock 1.2.0+, DEV-370. A time set by hand is the customer's choice and is **never refused or replaced** (Christopher, 11 Dec 2026). With internet time it only changes `offset`; without it the RTC is set, and the first NTP sync turns the difference into `offset` (the shown time does not jump). `offset` is saved in the Store (nvm key `clock_offset`): after a power cut with WiFi the clock shows internet time + offset again. `ok:false, error:"bad time"` for missing or impossible arguments |
| `thirdparty.assign` | `bus` (`A`/`B`), `address` (int 0x08-0x77), `type` (a library type) | `row` (the board's status row, `confidence:"user"` for boards without an ID), `saved` | code.py 0.50, DEV-249. Names a board the brain cannot identify; any registered type is accepted, not only the row's `candidates`. Saved in the Store only after the board answered |
| `thirdparty.set` | `bus`, `address`, `height` (32 / 64) | `row`, `saved` | SSD1306 OLED panel height (the chip cannot report it). Other options / board types: `not supported` |
| `thirdparty.forget` | `bus`, `address` | `forgotten` (false = nothing was saved) | drops the naming and height for that board and re-detects at once (the board is `unknown` again, the OLED back to 32) |
| `thirdparty.check` | — | `pass`, `buses{A,B: {total_ohms, unknown, boards[[name, ohms, removable]]}}`, `warnings[]` | `pass` = no bus below 1000 ohm (3 mA sink at 3.3 V). Warnings are plain text: `bus A: pull-ups total 723 ohm (< 1000) ...`, `  -> move <board> (0x48) to bus B`, `  -> <board>: cut the I2C pull-up jumper ...`, `... at the limit ...`, `... N unknown board(s) - their pull-ups are not counted`. Run after a product install and after a boot whose board list changed |

**Third-party boards (code.py 0.50, DEV-249).** Board facts (names, units, pull-ups, help) live
in Ecosystem `software/thirdparty-boards.json`; the brain sends only types and addresses.
`status {"full": true}` (code.py 0.53+; before 0.53 every `status`) adds one row per third-party board after the noknok modules; the default `status` carries only `thirdparty_total`:
`{type, uid: "tp-<type>-<bus>-<addr hex>", fw: null, bus, address (int), thirdparty: true,
confidence}` (`id` > `fingerprint` > `family` > `user`; `manifest` = no ID, named by the product's manifest, DEV-367; `null` for `type:"unknown"`), plus
`height` (OLED) or `candidates[]` and maybe `hint` (unknown boards). The rows are cached by the
library at boot / after an op, so `status` never probes. With third-party rows `status` drops
events (oldest of the page without `since`, end of the page with `since`) to stay under 3000
bytes; module rows are never dropped. Boards are plugged in with the brain **off** (no
hot-plug). Namings and the OLED height are saved in the Store key `thirdparty` (nvm / FRAM,
never a file) and applied at every boot, so they survive a reboot and an OTA; a factory reset
wipes them. Errors of the `thirdparty.*` ops: `no conductor` (no product running), `no library`
(the product does not use third-party boards: `code.py` never imports the library itself, the
app should not offer the ops then), `bad bus`, `bad address`, `unknown type`, `noknok module`
(the address belongs to a noknok module), `no answer` (nothing answers there or its setup
failed), `not found`, `not supported`, `bad value`; `detail` names the value / `"A 0x30"`.

**App controls (code.py 0.81, DEV-356).** Four things a phone could do to a running product need a check of
who is asking. Since code.py 0.91 (DEV-35) they are **on for a paired brain** (only a paired phone's signed
requests reach them on the home WiFi). On a brain without a paired phone they work only with
`NOKNOK_APP_CONTROLS = 1` in the brain's `settings.toml` (bench; a PC must see the drive, see README):

| Control | Op | With controls off |
|---|---|---|
| Factory reset | `factory_reset` | `unknown op`, not in `hello.ops` |
| Switch product | `provision` on the home WiFi | `accepted:false, error:"controls off"`. First setup (hotspot, BLE) always works |
| Search the modules again | `modules.search` | `unknown op`, not in `hello.ops` |
| Console log | `log.get` | `unknown op`, not in `hello.ops` |

A client shows its control area only when `hello.controls` is `true` (missing on brains before 0.81: treat as
`false`). `reboot` and `settings.*` are not gated. With the setting on and no paired phone, anyone on the same WiFi
can use the controls.

### Setup code and module search (code.py 0.94, noknok_secret 1.0.0, DEV-398)

**Setup code.** A brain with `NOKNOK_SETUP_CODE` in `settings.toml` (8 to 63 letters or digits; label codes have 10)
opens its setup hotspot with WPA2 and that code as password, and uses the same code for setup over Bluetooth. The copy in
the Store keeps the hotspot closed if `settings.toml` is lost, and survives a factory reset. On a Pico 2 W with the two-slot image a
third copy in its own flash sector also survives the `-wipe` file and an emptied Store (code.py 0.143, DEV-507). Missing copies are written again at
every cold start; `NOKNOK_SETUP_CODE = ""` removes them all. No code = open hotspot, as before. `hello.setup.protected` is `true` / `false`; a missing key means an older brain with an open hotspot. The code is
never in a reply and is masked in the console log.

**Module search.** The brain searches its modules as soon as setup mode is up and keeps answering meanwhile.

| `hello.setup.search` | Meaning |
|---|---|
| key missing | brain before 0.94: modules can only be checked after the WiFi step |
| `null` | not started yet |
| `searching` | running, normally 3 to 10 s |
| `done` | `status.modules` is complete. An empty list = no module found |
| `failed` | the search could not run (for example no I2C bus): unknown, not "all missing" |

`setup.search` starts another search. `roles.assign` during a search answers `timeout` at once: wait for `done` first.
Third-party boards are not searched here, only when the product runs. If the search has to restart the PicoHub, the brain
may restart once and the hotspot comes back.

**Saved WiFi password.** Encrypted with a key from the chip ID: `wifi.json` and the Store hold `pw` and an empty
`password`. A file with a plain `password` is still accepted and is converted at the next start.

### New WiFi without a button (code.py 0.97, noknok_rewifi 1.0.0, DEV-418)

Customer text: **"New WiFi? Unplug, plug in, wait 3 minutes, connect within 10 minutes."**

| Rule | Value |
|---|---|
| Opens | 3 minutes after a plug-in, if the brain has not been on its WiFi since. Once per plug-in. A restart by the brain itself is not a plug-in. Not when the WiFi goes away later |
| Hotspot | `noknok-setup-xxxx`, WPA2, password = setup code, open for 10 minutes. No setup code = stays closed |
| Meanwhile | the product runs, the old WiFi keeps being tried |
| Closes | when the brain is on WiFi (old or new), or after 10 minutes |
| Answers | `hello`, `wifi.scan`, `wifi.change`, unsigned (the setup code protects the link). Every other op: `error:"unauthorized"`, `reason:"wifi_change_only"` |

How an app recognises it: `hello.state` is `provisioned` and `hello.setup.wifi_change` is `{"left_s": 412}`. It is `null`
when this hotspot is not open; a missing key means a brain before 0.97.

**`wifi.change`** answers first and joins afterwards, like `provision`: `accepted:true` with a `join_id`, then `hello`
with `ack` (the join starts at once instead of after 5 s). The brain tries the new WiFi up to 3 times.

- **It works:** saved, the hotspot closes, the brain is on the home WiFi. Look for it there. Product, settings and
  pairing stay. On the Pico the hotspot link gives no more replies once the join starts.
- **It does not work:** the old WiFi stays saved, the hotspot stays open and `hello.setup.last_join` is
  `{join_id, ok:false, reason}` (`auth`, `not_found`, `timeout`), as in the setup. Send `wifi.change` again.

The network list was read just before the hotspot opened (`live:false`), as in the setup.

**Restart on the Pico 2 W (DEV-427, decision D-052).** After a hotspot the Pico has no internet until a hard restart
(DEV-47). So it restarts itself once when it is back on WiFi: after `wifi.change`, when the old WiFi came back, and also
when the 10 minutes ran out first and the WiFi came back later. No hotspot = no restart. The ESP32-S3 never needs it.

### Pairing and signed requests (code.py 0.91, noknok_pair 1.0.0, DEV-35, ADR-018 decision R)

This is the internal contract of the noknok app (makers use the noknok app, not their own, Christopher 8 Oct 2026).
Threat cases TM-08/09/10/13 in the DEV-164 threat model. Protection level: guests and neighbours on the home
WiFi, not someone with USB access to the brain.

| State | Rule |
|---|---|
| No paired phone (also every brain set up before 0.91) | open, as before |
| Setup mode (hotspot up, or setup Bluetooth) | open: the setup code protects that link (DEV-398) |
| Hotspot of a set-up brain (code.py 0.97, DEV-418) | only `hello`, `wifi.scan`, `wifi.change`, no signature needed: the setup code protects that link |
| Paired, on the home WiFi | every op except `hello` and `pair` needs a valid signature; the old form endpoints (`/connect`, `/roles/*`) answer HTTP 401 `{"error":"unauthorized","reason":"not_signed"}` |

**`pair`** (setup mode only): args `phone` (8-32 chars `a-z 0-9 -`, chosen by the phone and kept), `name`
(optional, max 32). Reply `phone`, `key` (64 hex = 32 random bytes), `boot`. Outside setup mode:
`error:"pair_setup_only"`. Up to 4 phones; a new fifth one gets `pair_full`. The same `phone` again gets a new
key and its old key stops working (a lost reply is fixed by asking again). Written only here (Store key `pair` and its second copy).
**Factory reset forgets every phone** (`pair` is in `Conductor._RESET_KEYS`; the second copy goes with `wifi.json`).

**Second copy (code.py 0.123, DEV-457):** `/data/wifi.json` also holds the paired phones, encrypted with the key from the chip
ID (field `phones`). A power cut during a save can empty the Store of a Pico 2 W; the brain then takes the phones from the
file at the next start, before it answers any request. The app notices nothing: `hello.auth.paired` stays `true` and the
same key works. The Store wins when both exist. Written at the setup, when a phone is paired on a brain that already has WiFi data, and once
at the next start of a brain set up before 0.123. The keys are hidden there, not safe from someone with USB access.

**`hello.auth`**: `{"v": 1, "boot": "<16 hex>", "paired": true|false}`; `null` on a brain whose image lacks
`noknok_pair`. `boot` is random and new at every start of the brain.

**A signed request** carries its args as the JSON string `argj` (so the signature covers the exact bytes; a plain
`args` next to it is ignored) and `auth`:

```
{"id": 7, "op": "settings.set", "argj": "{\"values\":{\"color\":\"#FF8040\"}}",
 "auth": {"p": "<phone id>", "b": "<boot>", "c": <counter>, "m": "<64 hex>"}}
m = HMAC-SHA256(key, "nk-rpc-v1" LF boot LF decimal(counter) LF op LF argj)
```

Golden vector: key = bytes 0..31, boot `0123456789abcdef`, counter 7, op `settings.set`,
argj `{"values":{"color":"#FF8040"}}` -> `m = 5e86182c812bbdef5e7975f68ca4ec0705d73d7c4e47db3c79d0219033ce20b3`
(brain `noknok_pair.sign`, app `Pairing.sign`, test in both repos).

**Counter and replay, without writes (ADR-003):** within one boot the counter of each phone must go up; the brain
keeps the last one in RAM only. A restart makes a new `boot`, so nothing signed before it works after it, and the
phone starts again at 1. A normal request never writes to the brain's memory.

**Refusals:** `{"ok": false, "error": "unauthorized", "reason": ...}`, the request did nothing, so the client may
fix its state and send once more:

| `reason` | Meaning | Client |
|---|---|---|
| `not_signed` | no `auth`, or `auth` without `argj` | `hello`, then sign if this phone holds a key |
| `unknown_phone` | `p` is not paired | not paired: explain (set up again from this phone) |
| `boot` (+ `boot`) | the brain restarted | take the new `boot`, counter 1, send again |
| `counter` (+ `last`) | replay, or the counter is behind | continue from `last + 1`, send again |
| `bad_signature` | wrong key (e.g. the brain was reset and paired again), changed args or op | not paired: explain |
| `bad counter`, `bad argj` | malformed | bug |

The key never appears in a log line, `status`, `report` or `log.get` (it is in the log filter).

**Bench (no human, no debug hook, D-002):** `tools/rpc_call.py <host> pair` on the setup hotspot (or setup BLE)
stores the key in `~/.noknok-pair/<device>.json` (mode 600, `NOKNOK_PAIR_DIR` overrides); later
`tools/rpc_call.py <host> <op>` signs by itself (importable: `rpc_call.call(host, op, args)`). Bench brains set up
by scripts that never call `pair` stay open, so the other bench scripts keep working unchanged.

**Compatibility and release order:** an app before 1.24.0 cannot command a **paired** brain (it gets
`unauthorized` on everything but `hello`). Brains only become paired when an app 1.24.0+ sets them up, so: release
the app first, then the brain image. Old brains (no `pair` op) are set up by the new app exactly as before and stay open.
All of them restart the brain except `log.get`; expect it back with `hello` after about 5-60 s (never after
`factory_reset`: it then opens its setup hotspot). None of them is served while the brain updates its modules:
`/rpc` starts after the update pass.

*Reading the log.* Lines are numbered from the start of the boot; the brain keeps the last 80, each cut at 120
characters. Without `since` the newest lines that fit come back. For everything: `since: 0`, then `since: <next>`
until `next` equals `total` (about 10 pages, each under 1100 bytes = one TCP segment). `from` is the number of
`lines[0]`; `from` greater than the `since` you sent = lines in between were already dropped. A different `boot`
= the brain restarted, start again at 0. The log is what the brain's own software prints (start-up, WiFi, module
search, updates, crash traces), not a product's plain `print()`. It lives in RAM only: a restart clears it. The saved
WiFi password, a password just typed at setup and the setup code are replaced by `***`; network names, product
addresses and settings values can be in it, so tell the customer before sharing.

**Limits that protect the brain:** request body ≤ 4 KB (`body too large`); settings: ≤ 32 keys,
key ≤ 32 chars, string ≤ 256 chars, all values ≤ 1 KB JSON; scalars only (no arrays/objects).
**Write policy (nvm wear + power cuts):** a scope is written after 5 s without changes, at the
latest 60 s after the first change, never two writes closer than 30 s; forced before any
reboot / switch / crash reload. **Link:** the servicing slot watches the WiFi link every 30 s
(every 1 s while it is down) and re-joins with backoff (up to 60 s since noknok_rpc 0.6, DEV-168), also on a brain that
booted offline. Since noknok_rpc 0.2 (DEV-79) an attempt is a 0.5 s "kick" that lets the radio
finish the join in the background (bench-proven on the Pico 2 W: link up ~3 s later, 5/5;
noknok_rpc 0.3 runs kicks only, `LINK_FULL_EVERY = 0`; N = every Nth attempt a full ≤ 5 s one). Once the link is up the carrier restarts and
code.py's post-join work runs (NTP with a 2 s budget, mDNS if enabled).
`status.link` reports `drops` / `rejoins` / `backoff`; an offline boot is not a drop.
**Dead link (noknok_rpc 0.10.1, DEV-387 / DEV-238):** a radio can say "connected" while nothing gets through. The brain
pings the router once per check; after a miss every 5 s. After 8 misses in a row it leaves the network, joins again and
restarts the carrier (about 40 s to 70 s after the link died). If that does not help, it tries again after 1, 2, 4 and 8
minutes, then once every 6 hours. Not every router answers pings, so any other traffic counts as a working link: a request that reaches the
brain, an answer to a fetch of the product (`noknok_feeds`) or of the time server. A router that has never answered a ping gets 2
rejoins, then one per 6 hours, and only if other traffic got through since the last one. `link.dead` counts these rejoins (they are also in `drops`), and the event history gets one `[WIFI]` line.

**Connections (noknok_rpc 0.7.0, DEV-198):** `/rpc` honours HTTP keep-alive (rules and bounds:
[device-protocol.md § 3](device-protocol.md#3-carrier)). Reuse ONE connection: each new
connection costs the brain's network stack, and about one per second (a person fiddling with
the settings page, a new connection per `settings.set`) cost 44-72 % ping loss before 0.7.0.
`status.link` (code.py 0.53+: in `mem` and `status {"full": true}` (0.78+: only when it fits one segment), not in the default `status`) counts `requests` (answered since boot), `reused` (of those, on a kept
connection) and `ka_evicted` (idle kept connections closed for a new client), so a test can
see whether a client reuses its connection.
**A request on a kept connection is never closed unread (noknok_rpc 0.7.5, DEV-413):** before
0.7.5 a request that had arrived on a kept connection but was not read yet could be lost when
another client connected in the same moment. Requests the client never repeats (`factory_reset`,
`provision`, ...) should go out on a new connection anyway; the app does so from 1.21.1.
**Cut replies (noknok_rpc 0.7.1, DEV-286):** a reply that does not go out completely within
0.5 s counts in `cut_replies`. Since 0.7.1 a send that times out (the client has not
acknowledged the first part yet) is retried within that budget instead of ending the reply after
its headers, and a reply that a network error ends is counted too: `send_errors` (how many) and
`last_send_err` (the errno of the last one, e.g. 113 = no route).
**Who closes (noknok_rpc 0.7.2, DEV-293):** after a `Connection: close` reply the brain waits up
to 1 s for the client to close first (rule in [device-protocol.md § 3](device-protocol.md#3-carrier)).
`link.client_closed` counts connections the client closed first (good), `link.brain_closed`
those the brain had to close (client too slow or gone, or more than 4 waiting at once).

`product_id` (the manifest id) is new and optional on `/connect` and `provision`; it is
stored with the credentials so the app can fetch the right `config_schema` later.

Bench: `tools/rpc_call.py <host> <op> ['{json args}']` from the Pi; the smallest product
that exercises the channel is `software/bench_rpc_product.py` (put as `/data/product.py`).

## BLE setup carrier - ESP32-S3 brains only (DEV-274, code.py 0.58; wire v2 since code.py 0.59, noknok_ble 2.0.0, DEV-277)

The same `/rpc` ops over Bluetooth LE, so the phone never leaves its own WiFi during setup.
Only brains whose CircuitPython has native BLE (ESP32-S3) offer it; a Pico 2 W has no BLE and
serves the hotspot only. It runs **only in setup mode**, next to the hotspot (both at once), and
stops with the reset that ends setup. `settings.toml`: `NOKNOK_BLE = 0` turns it off;
`NOKNOK_SETUP_CODE` (code.py 0.94+) is the setup code; without it `NOKNOK_BLE_POP`, default `4242`.

**Route choice (DEV-324, code.py 0.71):** on an ESP32-S3 the customer chooses the route in the app;
the brain runs both at once (no mode switch) and says which it has in `hello.setup.routes` (a
plaintext `hello` over BLE carries it too). Both routes report the same join results
(`setup.last_join` reasons `auth` / `not_found` / ..., and over BLE the `join` events).
`NOKNOK_HOTSPOT = 0` is a TEST switch: setup mode then starts BLE only (`routes` `["ble"]`, no
hotspot, no HTTP); it is ignored, and the hotspot starts, when BLE is off or did not start, so a
brain always has a route. Neither route is reachable after setup: setup mode ends with a hard reset.

- **Link:** Nordic UART Service (service `6e400001-b5a3-f393-e0a9-e50e24dcca9e`, app writes RX
  `...0002...`, brain notifies TX `...0003...`). Advertised name = the hotspot name
  (`noknok-setup-XXXX`). One JSON object per line (`\n`), both directions; the brain sends 20-byte
  notification chunks, the app joins them at `\n`. Max request line 2048 bytes.
- **Plaintext:** only `hello` and the handshake `session.start`. Every other op answers
  `{"ok": false, "error": "encryption required"}`. A plaintext `hello` is answered without its
  `args` (the DEV-141 `ack` counts only inside the session).
- **Handshake:** app -> `{"id", "op": "session.start", "args": {"pub": <hex32 X25519>, "nonce": <hex16>}}`;
  brain -> `{"id", "ok": true, "pub", "nonce", "pop": true, "ms"}`.
  `K = SHA256("noknok-ble-v2" | shared | app_pub | brain_pub | app_nonce | brain_nonce | setup code)`,
  `k_enc = SHA256(K | "enc")`, `k_mac = SHA256(K | "mac")`.
- **After it:** every line is `{"c": <counter>, "e": <hex ciphertext>, "m": <hex HMAC-SHA256[:16]>}`.
  AES-256-CTR, IV = direction (1 byte: `01` app->brain, `02` brain->app) | counter (8 bytes
  big-endian) | 7 zero bytes. The 7 low bytes are AES-CTR's own block counter (+1 per 16 bytes), so
  no two frames share keystream. MAC over direction | counter | ciphertext (encrypt-then-MAC).
  Counters start at 1 per session, must strictly increase and stay below 2^64. The decrypted
  payload is a normal `/rpc` request / reply.
  *Wire v1 (code.py 0.58, label `noknok-ble-v1`) put the counter in the low 8 IV bytes: block k+1 of
  frame c reused the keystream of block k of frame c+1, readable by a passive listener. v1 clients
  fail at the first MAC against a v2 brain (different label).*
- **Wrong setup code, tampered or replayed frame:** plaintext `{"ok": false, "error": "bad frame",
  "retry_s": n}`, the brain drops the link and refuses `session.start` with
  `{"error": "locked", "retry_s"}` for 2, 4, 8 ... (max 60) s; a good frame clears the count.
- **Join result over BLE (events):** after `provision` (and the DEV-141 `hello args.ack`), the
  brain pushes encrypted lines **without `id`**:
  `{"event": "join", "state": "joining", "join_id", "ssid"}`, then either
  `{"event": "join", "state": "connected", "join_id", "ip", "device"}` (sent ~2 s before the reset
  into WiFi mode, so the app sees success over BLE, then a disconnect) or
  `{"event": "join", "state": "failed", "join_id", "reason", "attempts"}` (hotspot and BLE come
  back; `hello` -> `setup.last_join` as on the hotspot). During the join itself (up to ~30 s) BLE
  is not served; the link stays up.
- **Limits:** a link silent for 120 s is dropped (a stuck phone must not block setup). A BLE stack
  that keeps failing for 30 s resets the brain. Security review: DEV-277. **Residual risk:** the
  setup code only stops passive listening. An active attacker in BLE range during setup (a fake
  `noknok-setup-*` advert, or a man in the middle) learns the WiFi password: the default `4242` is
  public, and ANY short code (4-6 digits, even per device) is found offline from the app's first
  frame in well under a second. The lockout only slows an attacker posing as the app. Before
  customer use: a PAKE or a high-entropy code (QR on the label), DEV-330. The setup hotspot
  runs at the same time: with a setup code it is a WPA2 network whose password is that code; only a brain
  without a code opens it without a password.
- Bench client: `tools/bench/s3rig/s3_ble_setup.py` (independent implementation with Python
  `cryptography`); host test `tools/test_dev274_ble_carrier.py`.
### Boot note — reload on power-on (17 Sep 2026)
`main()` reloads itself once on every power-on / hard reset. CircuitPython 10.3.0 on the
Pico 2 W never associates after a cold boot when a multi-second compile (this file +
noknok.py) freezes the VM right after the radio's cold init; a soft reload joins in 3 s.
Bisected on the bench, nothing from Python un-wedges the radio. Costs ~3 s per power-on.
Real fix: no boot-time compile (precompiled `.mpy` / frozen modules, DEV-38).
*2 Oct 2026:* the libraries now ship as `.mpy` (README → *Precompiled libraries*) — that was
forced by a boot MemoryError, not by this bug. Whether the reload can go needs a cold-boot
test on CircuitPython 10.3.1 with the `.mpy` set; until then it stays.
*20 Dec 2026 (DEV-388):* the fast boot path no longer reloads: on CircuitPython 11.0.0 with the `.mpy`
set the Pico 2 W joined in the background after a hard reset without it. The full path (update check,
product switch, missing product) still reloads once on power-on.

### Known bug — no internet after the setup AP was up (DEV-47)
Once `code.py` has started the `noknok-setup-xxxx` AP in a power session, the station loses its
default route: every off-subnet connection fails at once (`EHOSTUNREACH`, DNS `-2`) while
the LAN works. `stop_ap()` and soft reloads do not restore it; a hard reset does. Consequence
today: after any failed download / save the brain falls back to the AP and every later retry
in that session fails as "no internet". Retries must go through `microcontroller.reset()`.
The brain does that by itself after the hotspot of a set-up brain (DEV-427, see *New WiFi without a button*).

### Settings — where they live (constraint from DEV-18)
**Settings values live in the runtime Store (FRAM / nvm), never in a file** — the product
reads them through `c.settings`. Convention: product-tagged,
`{"product":"<manifest-id>", ...values...}`; a product ignores values whose tag isn't its
own (stale after a switch). App-side, one blob per device. Design for the **nvm** backend —
**the only one** now that the FRAM board revision is cancelled (DEV-40): 79 ms blocking
write, finite endurance, and a single slot, so a power cut mid-write loses the whole record
(it self-heals to empty → settings fall back to the product's defaults, roles and state are
re-derived). Hence: write on change only, debounced on idle, never in a product's hot loop.
The `fram` branch stays in `noknok.store()` for a future board, but no shipping brain has it.

## Missing, replaced and too old modules (code.py 0.82, DEV-389)

`status` carries these fields **only when there is something to report** (not in event pages with `since`):

| Field | Content |
|---|---|
| `modules_missing[{type, count}]` | modules this product had and that did not answer at this start; the product runs |
| `modules_outdated[{type, uid, fw, need}]` | optional modules below their firmware floor; the product runs |
| `boards_missing[{type, address}]` | needed third-party boards with a fixed address that did not answer; the product runs |
| `modules_unconfirmed[{uid, replaces}]` | the brain guessed which module takes the place of `replaces`. Ask the customer; `roles.assign` clears the entry |
| `halt{reason, modules[{type, uid, fw, need}]}` | `state` is `halted`: the product was **not** started. `reason`: `module_too_old` / `module_stuck` (stuck in its bootloader, `fw` is null) / `update_failed` (still not fit after `modules.update`) |

A halted brain serves the app and the knob's reset gesture, nothing else. It never restarts by itself. Ways on:
`modules.update`, or power off, put in another module, power on.

## Alerts and codes (DEV-212, code.py 0.84)

The brain reports facts and stable codes. The app turns them into words. An alert is a condition that is true now; the
event history (`status.events[]`) keeps what happened before.

Event lines keep their tags and gain the code after the tag: `[CRASH] E32 product.py:41 KeyError: 'lamp'  strike 1/3`.
Older lines without a code stay as they are. A code never changes meaning; new ones take a free number.
Ranges: E1-E9 setup, E10-E19 modules, E20-E29 power, E30-E39 recovery, E40-E49 WiFi, E50+ configuration.
Customer wording lives in the app and on the public troubleshooting page, not here.

| Code | Name | Raised by | When | Status |
|------|------|-----------|------|---|
| E1 | wifi_not_found | brain | setup join `not_found` / provision `network_not_found` | alert |
| E2 | wifi_auth | brain | setup join `auth` | alert |
| E3 | no_internet | brain | joined, but DNS or the download host unreachable | alert + event |
| E4 | download_failed | brain | product, index or firmware download failed | alert + event |
| E5 | save_failed | brain | `not_saved`, filesystem read-only; since code.py 0.88 also: saving still refused after the brain restarted once for it (`detail` = the reason) | alert + event |
| E6 | product_parked | brain | three crash strikes (`park.reason` says why) | alert + event |
| E7 | wifi_join_failed | brain | setup join `timeout` / `other` | alert |
| E10 | module_missing | brain | a module or board of the saved set did not answer; the product runs | alert + event |
| E11 | module_needs_service | brain | update refused: the bootloader layout does not match, or a bootloader update for a read-protected module (DEV-359) | alert + event |
| E12 | module_update_failed | brain | flash or verify failed; or the product is halted after a failed update | alert + event |
| E13 | module_rescue_failed | brain | a parked module could not be rescued; the product is halted | alert + event |
| E14 | module_type_mismatch | brain | a different module type at a saved address (DEV-204 guard) | not built |
| E15 | module_too_old | brain | the product is halted: a needed module's firmware is too old | alert + event |
| E20 | power_weak | brain (measured) or app (manifest comparison) | brain: 5 V rail below 4.75 V under load | not built (DEV-211) |
| E21 | power_insufficient | brain (measured) or app (manifest comparison) | brain: PicoHub `usb_held_for_power` while a USB module is required, or `min_not_met` | not built (DEV-211) |
| E22 | power_fault | brain | PicoHub latched fault `input_overcurrent` / `rail_5v_low` / `pd_failed` | not built (DEV-211) |
| E23 | too_hot | brain | PicoHub `hot` notice / `heat_shed` fault | not built (DEV-211) |
| E30 | restarted_after_hang | brain | the product gave no sign of life for 8 s and the watchdog restarted the brain (code.py 0.139, DEV-466). Counts as a strike; `report.crash.type` is `Hang`, without `uptime` and `mem_free` | event only |
| E31 | safe_mode | brain | CircuitPython safe-mode restart | event only |
| E32 | crash | brain | a single strike (history only) | event only |
| E33 | settings_lost | app | `settings.origin` is `lost` and the app could not restore the values | app |
| E40 | wifi_weak | brain | `rssi` below -75 dBm on 3 checks in a row (every 30 s), gone after 3 good ones. Only on boards that can read the signal strength (ESP32-S3; not the Pico 2 W on CircuitPython 10.3.1) | alert |
| E41 | wifi_unstable | brain | more than 3 link drops in 1 h | alert |
| E50 | config_problem | brain | `hello.config.problems` not empty | alert |

**Park reasons** (`status.park.reason`, `nvm[23]`): `script` (the product crashed), `module_missing` (it crashed while a module
of the saved set was missing), `start` (the brain's own start-up failed), `hang` (it froze and was restarted by the watchdog, code.py 0.139), `power` (not built, DEV-211). `healed: true` = the one automatic
restart that looks for a changed product (after 10 minutes without an app request) is used up.

**Setup join** (`hello.setup.last_join.reason`): `not_found` = E1, `auth` = E2, everything else = E7. A download that failed is E3
when the internet cannot be reached, else E4. `provision` answering `not_saved` is E5.

## Settings state (`hello.settings`)

`hello` and the default `status` reply (not `full`, not event pages) carry where the product's settings come from
(code.py 0.115, noknok 1.59, DEV-210, ADR-008 D4). No module is asked for it.

| Field | Content |
|-------|---------|
| `origin` | `installed` = the defaults written at the install, nobody changed a value yet · `stored` = values somebody set (knob, app, reset) · `lost` = the brain is set up and has its product, but its settings record was gone at a start · `none` = not set up, product not there yet, a product without settings, or one that has not declared them yet (first seconds of a start, or stopped before): a client keeps what it knows and asks again |
| `epoch` | 8 hex characters, random, new with every new record (first install, other product, after a loss). `null` = no record written yet since the loss (the product's own first save, seconds after its start, brings a new one while `origin` still says `lost`), or a record from before noknok 1.59 (it gets one at its next write) |
| `gen` | goes up with every write of the record (a failed write can leave a gap) |
| `seq` | the counter of `settings.get`: goes up with every change, before it is saved |

**Why a missing record means lost:** every install writes one. A power cut during a save erases the whole nvm of a Pico 2 W:
settings, history and saved orders. The WiFi data and the paired phones (code.py 0.123) are also in `/data/wifi.json` and stay. On the ESP32-S3 image (code.py 0.108+) a cut keeps the
old record, so `lost` should not appear there.

**How long it says `lost`** (code.py 0.121, noknok 1.61)**:** until a restore (`settings.set` with `restore: true`) or a `settings.reset`; installing the product again
ends it too. A change on the device or a normal `settings.set` does not end it. The brain remembers those settings as *touched*, also when the
chosen value equals the default. The mark and the touched list are part of the settings record: they are saved with the values and survive a
restart together with them. A touched default is saved like a change (once per setting and loss). A restore that changes no value is not saved by
itself: after a restart the brain may say `lost` again, and the same restore ends it again.

**What a restore does:** it puts back every value sent except the touched ones (named in the reply's `kept`), then `lost` ends, also when nothing
was left to put back. Only when every value was refused (`rejected`) it stays `lost`: try again.

**What a client does:** `lost` = send the last values it knows with `settings.set` and `restore: true` (decide by `origin`, not by `epoch`). A brain that lost its settings lost
its paired phones too and takes unsigned requests until a phone is paired again. Same `epoch`, higher `gen` = take over the brain's values.
`none` = keep what it knows, send nothing, ask again.
Other or no `epoch` with `installed` or `stored` = take over the brain's values. A settings record that is lost before the first
change after an install also says `lost`; a client that knows no values does nothing.

## Planned: power facts (ADR-008) - NOT BUILT YET

> **Status: design decided 8 Nov 2026, not built.** Ticket: DEV-211 (power facts). When it
> lands, its rows move into the op table above and leave this section. This section is the authoritative list of names and values.

**Principle.** The brain reports **facts and stable codes**. The app turns them into words and compares
them with what the product needs (its manifest). The brain never sends customer sentences and never
judges a supply against estimated numbers.

### New fields

| Op | Field | Content |
|----|-------|---------|
| `hello` | `power{result, reasons[]}` | cached result of the measured check (no bus traffic in `hello`): `ok` / `weak` / `insufficient` / `unknown` |
| `status` | `power` | always an object (today: the PicoHub dict or `null`). The PicoHub fields keep their names at top level (`pd_state, contract_v, contract_a, vin, iin, v5v, temp_c, rails, inputs, faults[], warnings[], reset_cause`), plus `source` (`picohub` / `vsys` / `none`), `vsys` (bare Pico, only if the read proves reliable) and `check{result, reasons[], min_v5v, max_iin, phase}`. `null` becomes `{"source": "none"}` (the one small breaking change) |

### Power: what is measured and when

| Item | Value |
|------|-------|
| Boot check | after enumeration, before `product.py`: one PicoHub status read, including faults latched during the last run |
| Load check | one PicoHub read every 10 s during the first 5 min of the product run (from the service hook), keeping min `v5v` and max `iin` |
| Brain thresholds | `weak`: `v5v` below 4.75 V under load. `insufficient`: `usb_held_for_power` (product needs a USB module) or `min_not_met`. Nothing else: no comparison with estimated currents on the brain |
| Persistence | none: recomputed every boot. On the 3rd crash strike the park reason is written in the same nvm write as the strike count |
| App-side judgement | the app compares `status.power` with the manifest's `power` block (Ecosystem `software/product-manifest.md`) and may raise E20/E21 itself; estimated module numbers only choose the recommended supply and never raise a warning |
| Limit | a plain 5 V adapter does not announce its current. USB-C gives only a coarse class (0.5 / 1.5 / 3 A) and a USB-A-to-C cable always reads 0.5 A, so a good adapter can show `limited_power`; that alone is never a warning |

## Related on-device data

Since DEV-18 (15 Sep 2026) the brain **never writes its filesystem while a product runs**
— a power cut during any FAT write can destroy the filesystem on this platform. Runtime data
lives in the **Store** (`noknok.store()`: `microcontroller.nvm` on every shipping brain; an
optional maker-wired I2C FRAM at 0x50 is supported, opt-in with `NOKNOK_FRAM = 1`, see README *Store*);
setup/OTA-time files live in `/data/`.

| Where | Written by | Purpose |
|-------|-----------|---------|
| Store `wifi` + `/data/wifi.json` | `/connect` | home WiFi creds + `script_url` + `module_firmware` (file is primary at boot; rebuilt from the Store copy if lost) |
| Store `pair` + field `phones` in `/data/wifi.json` | `pair` | paired phones and their keys (the Store is primary; restored from the file if lost, code.py 0.123) |
| Store `roles` + `/data/noknok_roles.json` | `/roles/*` | `role_id → module UID` map |
| Store `state` | `enumerate()` | UID → address/type/bootloader (stable addresses; written only when hardware changes) |
| Store `settings` | DEV-34 `settings.*` | product runtime settings |
| Store `events` | `code.py` | last 40 `[FW]` `[RESCUE]` `[CRASH]` `[ROLE]` `[CFG]` lines (replaces `noknok_events.txt`) |
| `/data/product.py` | first connected boot / product switch / parked re-fetch when the published script differs | the product script (compiled before it replaces the running copy) |
| `/data/fw_<type>.bin` + `.json` | OTA pass | on-device image cache + sidecar (version, layout, size, crc32). Flash source and offline rescue source. |
| `/data/log.txt` | `code.py`, bench only | verbose boot log, written only with the `/debug_log` marker present |

Legacy root `wifi.json` / `product.py` / `noknok_state.json` on brains provisioned before
`/data` existed are still read, never written.

## See also
- Implementation: `software/code.py` (route handlers) and `software/noknok.py`
  (`enumerate_all`, `firmware_report`, `update_all`, `detect_interaction`, `append_role`).
- Confluence: *Software Development → Pico W Provisioning — Process & Implementation*
  (the process/flow narrative; this file is the endpoint reference).
