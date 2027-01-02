# brain-Pico

CircuitPython code for the **noknok product brain** — a Raspberry Pi Pico W (Pico 2 W / RP2350)
that provisions itself, downloads its product script, and controls the connected noknok modules
over I2C.

> Private repo. Open vs closed source for the provisioning layer is still **TBD** (see the
> architecture doc). For now everything lives here together.

## software/

| File | Role |
|------|------|
| `boot.py` | Runs first on power-up. Hides the CIRCUITPY drive and makes the filesystem read-only to the program (see [Filesystem policy](#filesystem-policy-dev-18)). Fails open. |
| `settings.toml` | **The maker config file.** I2C/USB pins, drive visibility. Every key has the ecosystem-standard default built into the code — see [settings.toml](#settingstoml--maker-configuration). |
| `code.py` | Provisioning brain + launcher. WiFi-AP setup on first boot, then connect + download + run the app-selected product script crash-safely on every boot. |
| `noknok.py` | Conductor library — module discovery/enumeration + drivers (Buzzer, Knob, LED Button, Display, ...). Includes the factory-reset watchdog, the runtime `Store` (nvm; optional I2C FRAM), `c.settings` and the setup-time file helpers (`writable()`, `write_atomic()`). **Ships to the Pico as `noknok.mpy`** — see [Precompiled libraries](#precompiled-libraries-mpy). |
| `noknok_board.py` | Board profile + USB host shim (DEV-320): detects the brain board at boot (Pico 2 W, ESP32-S3 DevKitC / Zero) and holds the facts that are not settings (USB host backend PIO or native, setup routes hotspot / BLE, console, reserved pins). See [One codebase, two brain boards](#one-codebase-two-brain-boards-dev-320). Imported by `noknok.py` and `boot.py`. |
| `noknok_rpc.py` | Device Protocol v1 (DEV-34): op dispatcher + the `POST /rpc` carrier the app talks to. Imported by `code.py` on every boot. |
| `noknok_usb.py` | USB modules: host port, discovery (driver chosen by the `0xF0` type byte — every noknok USB app shares PID `0x4E4E`), `NoknokLEDs` (8×), `NoknokLEDs16` (16× RGBW, `status()`/`temperature()`), USB OTA flasher. Imported only by products that use USB modules. |
| `../tools/build_mpy.ps1` | Precompiles the libraries to `.mpy` with Adafruit's `mpy-cross` (must match the Pico's CircuitPython version). |
| `bench_fs_policy.py` / `bench_store.py` / `bench_yank.py` | DEV-18 bench scripts (how to run them and the pass criteria: [TESTS.md](TESTS.md)): filesystem read-only outside a window; Store round-trip + stable addresses; board-guided power-yank test (beeps, then a tone = pull the cable). |
| `lib/` | Pinned CircuitPython libraries the brain needs (see `lib/README.md`). |
| `module_flasher.py` | I2C OTA flasher — streams a module application `.bin` to the CH32V003 bootloader (`ModuleFlasher`). Shared by the bench tool and (later) the provisioning flow. |
| `noknok_thirdparty.py` + `noknok_tp_*.py` | Third-party Qwiic / Stemma QT boards (DEV-248): core + one small driver per chip, imported only by products that use them. See [Third-party boards](#third-party-qwiic--stemma-qt-boards-dev-248). Ships as `.mpy`. |
| `noknok_clock.py` | **Wall clock for products** (DEV-296): time zones, EU / US summer time and the periodic NTP re-sync. Imported only by products (and `noknok_feeds`) that use it, never by `noknok.py` or code.py; ships as `.mpy` (2.5 KB). See [Wall clock](#wall-clock-noknok_clock-codepy-072-dev-296). |
| `noknok_guard.py` | Restarts a product that froze, with the chip's own watchdog (DEV-466), see [When a product freezes](#when-a-product-freezes-noknok_guardpy-codepy-0139) |
| `noknok_ntp.py` | Loaded only while the brain asks for internet time (DEV-465): one name question and one time question over a UDP socket that never waits, so the product goes on. Ships as `.mpy`. |
| `noknok_feeds.py` | **Public data for products** (exploration draft, 20-23 Nov 2026): reviewed providers for departures (transport.opendata.ch), weather (Open-Meteo) and the day-ahead power price (Energy-Charts), a size-capped HTTPS fetch with a heap guard, a feed manager (`feeds.add()` / `feeds.poll()`, backoff, last good data kept) and local-time helpers (wrappers around `noknok_clock`). Products must not do network I/O themselves (poc validator); they import this instead. Imported only by products that use it; ships as `.mpy` (6.6 KB). See [Data feeds](#data-feeds-noknok_feeds). |
| `noknok_fetch.py` | OTA-only helper (DEV-205): streams a module image into the firmware cache in 1 KB chunks (size + CRC32 checked before the rename) and lets the I2C and USB flashers read the cached image page by page (`CachedImage`; the parked-module rescue too since code.py 0.57, DEV-209). Since 1.1.0 also `same_as_file()`: a parked brain compares the published `product.py` with the one on disk, read-only (DEV-199). Imported only when an image is actually flashed (OTA pass, rescue of a parked module), so a normal boot loads nothing extra. |
| `noknok_install.py` | Setup/switch-time only (DEV-120): installs a product's manifest `files[]` into the free slot `/data/p0` or `/data/p1` (size and sha256 required in the manifest since 1.2.0 / DEV-365, compile / .mpy header checked), writes the record into the slot folder (`noknok_slot.json`, DEV-473: brings the product back when a power cut emptied the Store), then flips the Store key `pslot`; reviewed sources only (poc main, `NOKNOK_DEV_SOURCES`). A slot folder damaged by a power cut is renamed to `/data/bad0` and replaced (1.8.0 / DEV-512). Imported only when a product is installed. |
| `noknok_release.py` | Install-time only (DEV-395): reads a [release record](https://github.com/buildwithnoknok/Ecosystem/blob/main/software/release-record.md), lists the parts that differ from it, stores the release number last, and checks a product's `noknok` field. Installs nothing itself. Ships as `.mpy`. |
| `noknok_signed.py` | Install-time only (DEV-397): is this product manifest or release record signed by noknok? Holds noknok's three public keys (DEV-422). Used by every brain with the noknok image (DEV-59). Ships as `.mpy`. |
| `noknok_orders.py` | Loaded only when needed (DEV-409): when an update is installed. Orders with a time, the automatic-updates switch, the 6-month check. Ships as `.mpy`. |
| `noknok_rewifi.py` | Loaded only when needed (DEV-418): the hotspot of a set-up brain that lost its WiFi, for changing the WiFi only. See [New WiFi without a button](#new-wifi-without-a-button-dev-418). Ships as `.mpy`. |
| `noknok_update.py` | Loaded only for an install (DEV-396): counts the attempts, gets a release and installs it. Ships as `.mpy`. |
| `noknok_image_step.py` | ESP32-S3 image only (DEV-226): new brain software into the spare slot, checked, switched, tested by itself, confirmed, or back to the old one. |
| `noknok_sigverify.py` | Install-time only (DEV-397): the Ed25519 check itself, no keys inside. Ships as `.mpy`. |
| `bench_flash.py` | Bench bring-up tool — flashes application firmware onto a blank module (bootloader only) one at a time from the REPL. See [Bench-flashing modules](#bench-flashing-modules-bring-up). |
| `trio_demo.py` | Light & Sound Controller demo — uses all three I2C modules. |
| `noknok_setup_roles.py` | One-time role-assignment wizard. |
| `noknok_roles_test.py` | Roles smoke test. |
| `knob_test.py` | Knob module standalone test. |
| `keyboard_test.py` | LED button module standalone test. |
| `ledbutton_color_test.py` | Test one or many LED Buttons at once: a button press cycles that button's colour; number keys 1-9 set all to a colour (0 = off). Quick "is this module alive?" check + brightness comparison. |
| `display_test.py` | Interactive Display bench tool: type text to draw it; `p` = print(), `icon`, `image`, `region`/`set`, `demo`/`demo2`. See *noknok Display* under *Current versions*. |
| `bench_dev41.py` | Display hardware check (DEV-41): native sizes, print, icons, image, regions — 8 steps, prints timings + every module error byte seen (fw 0.7.1 clears it on read). Layouts follow the module's geometry (landscape boot default or portrait). Pins from `settings.toml`. |
| `../tools/display_sim.py` | Desktop simulator for the Display driver — a virtual module that decodes the I²C stream like the firmware and dumps the panel as ASCII art (76 checks; boots 160×80 landscape like the module, `make_display(80, 160)` for portrait). Needs `module-I2C-1.42-display` cloned next to this repo for the font. |
| `../tools/sim_bench_dev41.py` | Runs `bench_dev41.py` against `display_sim.py` on the PC (`160 80` landscape default, `80 160` portrait, `--dump` for ASCII art): layouts and error checks without a rig (DEV-69). |
| `../tools/test_display_fallback.py` | Host test (DEV-108): lost `GET_INFO` replies, the 160×80 fallback, back-off, fallback after `rotation()` (9 checks). |
| `bench_dev46.py` | LEDs 8× + 16× on one hub behind the Pico (DEV-46): driver dispatch, white channel, `status()`, 300-frame burst, firmware report + roles. |
| `bench_info_settings.py` | Read-only `info` settings on the Pico (live temperature, read-only rejects, no Store writes). |
| `bench_lamp16.py` | Runs a real product script (`/lamp16_product.py`) unmodified and plays the app between its loop turns — product + settings test **without WiFi**. |
| `../tools/usb_sim.py` / `../tools/usb_hw_leds16.py` | USB driver on the desktop: fake USB bus (39 checks) / the real driver against a module plugged straight into a Pi or PC via its CDC port (fast-host stress test). |

**Adding a brain feature? Read ADR-016 first** (Confluence SD 146276353, "Brain stays lean"). `noknok.py` and
`noknok_main.py` grow only for what EVERY product needs: every line there costs every product heap, and the WiFi chip
shares that heap (DEV-337: the brain went deaf after power-up). An optional feature is its own module
`software/noknok_<feature>.py` (shipped as `.mpy`), imported only by the products that use it, and it wires itself into
the running brain via `sys.modules`: `/rpc` ops with `noknok_rpc.dispatcher().register(...)`, periodic work with
`noknok_main.service_tasks.append(tick)`, blocking work with `noknok_rpc.defer(fn)`. Clients find such ops in
`hello.ops`. Template: `noknok_clock.py` (functions `clock()`, `_tick()`, `_op_get()`).

## Provisioning (PoC Step 1 — done)

First boot: Pico starts a WiFi AP `noknok-setup-xxxx` and serves a page that points to the noknok app. `xxxx` is the brain's short id, the same 4 hex digits as its network name
(`noknok-a324` -> `noknok-setup-a324`, code.py 0.45, DEV-260), so two brains in setup mode never share a
hotspot name. Brains before 0.45 broadcast plain `noknok-setup`; the app accepts both.
The user (or the noknok app) enters their home WiFi; the Pico saves it, hard-resets into WiFi
mode, downloads the product script from GitHub over HTTPS, saves it as `product.py`, and runs
it. Subsequent boots reconnect to WiFi and re-run the product directly.

**Setup troubleshooting** (from the first full phone setup, 2 Oct 2026 — hardening in DEV-47):
- *App: "Could not reach the device"* — Android keeps mobile data as the default network while
  the phone is on the no-internet `noknok-setup-xxxx` hotspot, so requests leave over LTE. App
  1.5.1+ routes itself over the hotspot (`bindProcessToNetwork`); older apps need mobile data off.
- *Serial: `No network with that ssid`* — the WiFi name is exact (case, dashes). After three
  failed joins the brain reopens `noknok-setup-xxxx` for a retry — no replug needed.
- *Serial: `CANNOT save /data/product.py`* — the program cannot write because the drive is
  visible: read `boot_out.txt` (see *Fail open*).
- **⚠ After the setup AP has been started, the station has no internet until a HARD reset.**
  Starting the AP takes the network stack's default route; off-subnet traffic then fails
  *instantly* with `EHOSTUNREACH` / DNS `-2` while the LAN (router, other devices) still
  works — it looks exactly like "the router blocks the Pico". `stop_ap()` and soft reloads do
  not clear it. Power-cycle or `microcontroller.reset()`. Open bug, DEV-47.
- Diagnosis rule: an error that comes back in **0.00 s** is the Pico's own stack, not the router.

### New WiFi without a button (DEV-418)

For customers: **"New WiFi? Unplug, plug in, wait 3 minutes, connect within 10 minutes."**

- A set-up brain that could not get on its WiFi for 3 minutes after it was plugged in opens `noknok-setup-xxxx` for
  10 minutes, once per plug-in. The password is the setup code (`NOKNOK_SETUP_CODE`). Without a setup code the hotspot
  stays closed: an open one would let any neighbour take over the brain.
- The product keeps running. The old WiFi keeps being tried; the hotspot closes when the brain is on WiFi.
- Only the WiFi can be changed. Product, settings and paired phones stay. A WiFi that does not work is not saved.
- It does not open when the WiFi goes away later. Then unplug and plug in.
- **Pico 2 W:** once the brain is back on WiFi it restarts once (DEV-427), because its internet stays dead after a
  hotspot until a hard restart (DEV-47). The product is back after about 4 seconds. The ESP32-S3 does not restart.

Protocol and exact rules: [docs/provisioning-http-api.md](docs/provisioning-http-api.md#new-wifi-without-a-button-codepy-097-noknok_rewifi-100-dev-418).
Bench only, in `settings.toml`: `NOKNOK_BENCH_WIFI_WAIT_S` (instead of 180) and `NOKNOK_BENCH_WIFI_OPEN_S` (instead of 600).

**Note:** BLE was the original plan and was skipped for the launch brain —
provisioning uses the WiFi AP instead. Full process, test steps, and gotchas are documented in
Confluence: *Software Development -> Pico W Provisioning — Process & Implementation*.

**Protocol:** [docs/device-protocol.md](docs/device-protocol.md) is the Device Protocol v1
overview (message format, carrier, settings model, what is not built, authorisation status).
**HTTP API reference:** the app ↔ brain endpoints (`/connect`, `/roles/assign`, `POST /rpc` ops)
are documented in
[docs/provisioning-http-api.md](docs/provisioning-http-api.md).

## Filesystem policy (DEV-18)

**The brain never writes its filesystem while a product runs.** That is the whole
policy, and it exists because of a bench-proven fact, not a precaution:

> On CircuitPython + RP2 internal flash, **no filesystem write can be made power-safe.**
> The flash driver changes one 512 B FAT sector by erasing and reprogramming the whole
> 4 KB block in place, with no spare copy. A power cut during that reprogram takes every
> directory entry in the block — and a fresh brain's ~15 files all sit in one block. On
> 15 Sep 2026 three cable pulls during writes produced three filesystem failures, the
> third a **total loss** (`code.py`, `noknok.py`, `lib/` gone) from a 200-byte JSON
> write. Atomic temp+rename does not help; the rename *is* the block rewrite.
> Unplugging is how a product is switched off, and loose cables and flaky adapters do
> the same at random moments — so the only safe write is the one that doesn't happen.

**Three layers, only one at risk.** The RP2350's BOOTSEL bootloader is ROM; CircuitPython
is written only by a UF2 flash; both are untouched by our code — the Pico can never be
bricked. Only the FAT filesystem is exposed, and a brain with a broken filesystem always
shows up on a PC as a drive again (fail-open, below), so recovery is always possible:
[`tools/restore/`](tools/restore/README.md) reformats and rebuilds a brain from this checkout
(`restore_brain.sh`, one command, backs up first), and
[`tools/image/`](tools/image/README.md) builds the one-file `noknok-brain-<version>.uf2` that does it in one drag-and-drop (DEV-38).
**Updating the brain:** a Pico 2 W with a published image gets new brain software by hand (the image above). A brain with a
two-slot image does it by itself as part of a noknok release (`updates.set`): it keeps the old software until the new one
has proved that it works. That is the [ESP32-S3 image](tools/image/README.md#esp32-s3-image-with-two-slots-dev-224-dev-225);
the [Pico 2 W one](tools/image/README.md#pico-2-w-image-with-two-slots-dev-223) is the published image since 0.131.
**Ready-made images (Pico 2 W):** every brain release is on the
[Releases page](https://github.com/buildwithnoknok/brain-Pico/releases). The newest is always at
[`noknok-brain-recovery.uf2`](https://github.com/buildwithnoknok/brain-Pico/releases/latest/download/noknok-brain-recovery.uf2)
(keeps the brain's saved settings) and
[`noknok-brain-wipe.uf2`](https://github.com/buildwithnoknok/brain-Pico/releases/latest/download/noknok-brain-wipe.uf2)
(factory state); how to check and use them: [tools/image/README.md](tools/image/README.md#use-a-published-image).

### The rules

1. **Read-only to the program by default.** `boot.py` hides the CIRCUITPY drive
   (`settings.toml` → `NOKNOK_USB_DRIVE = 0`) and remounts the filesystem read-only. Any
   stray `open(..., "w")` — in `code.py`, `noknok.py`, or a product — raises `OSError`.
   (With the drive hidden CircuitPython would otherwise leave it *writable*; the explicit
   remount is the guarantee.)
2. **Runtime data lives in the Store, never on the FAT.** `noknok.store()` is a small
   CRC-checked record. Keys: module state (UID → address/type/bootloader), roles, the event
   history (`[FW]/[CRASH]/…`, replaces `noknok_events.txt`), a WiFi-credentials copy, and
   product settings (DEV-34).
   **On shipping hardware the backend is `microcontroller.nvm`** — one 4 KB flash sector,
   one record at a fixed offset. It never touches the FAT, so a power cut can never damage
   the filesystem, but **a cut during a Store write loses the record**: the brain comes back
   with module state re-enumerated, the event history empty and **product settings back to
   their defaults** (the app can see it: `settings.origin` = `lost`, DEV-210). Every key is
   deliberately self-healing for that reason; the WiFi credentials and the paired phones
   (code.py 0.123, DEV-457) also live in `/data/wifi.json` and survive. The ESP32-S3 image keeps the old record at such a cut (code.py 0.108). Bench-measured write: ~79 ms.
   **Memory (DEV-302, noknok.py 1.33):** the Store takes ONE 4 KB record buffer at its first
   use (early in boot) and every write encodes into it piece by piece, so a write never needs
   a new record-sized block. (Before, each write built the ~4 KB record 4-6 times and failed
   with `MemoryError` once the heap was fragmented, e.g. after every module update of the
   daily OTA pass.)
   **nvm byte map** (one 4 KB sector; a write that sets any bit erases and rewrites all of it):
   `nvm[0]` crash strikes, `nvm[1:5]` last OTA check (unix time), `nvm[5]` post-OTA marker,
   `nvm[6]` safe-mode count, `nvm[7:23]` safe-mode reason, `nvm[23]` park reason + self-heal
   flags (DEV-212, written in the same write as the 3rd strike), `nvm[24]` USB-crash marker (DEV-303), `nvm[25]` TLS check
   running, `nvm[26]` WiFi repair marker, `nvm[27]` new-WiFi hotspot marker (DEV-418), `nvm[28]` broken-drive marker, `nvm[29]` failed setup rounds (DEV-437), `nvm[30:64]` free, `nvm[64:]` the Store.
   ESP32-S3 (8 KB nvm): `nvm[4096]` holds a fixed mark, everything behind it stays empty and must not be used (DEV-445).
   An **I2C FRAM at 0x50** (byte-atomic, wear-free, two slots written alternately — genuinely
   power-safe) is still implemented in `noknok.py` and would remove that last loss, but no
   noknok board fits one: the PicoHub FRAM story (DEV-40) was **cancelled**. The FRAM is
   **opt-in**: it is probed only when `settings.toml` has `NOKNOK_FRAM = 1` *and* a chip
   answers at 0x50, so a maker who wires one up gets it. Without that setting the Store never
   touches the I2C bus, and an EEPROM/FRAM you connect at 0x50 for another purpose is left
   alone (since `noknok.py` 1.14; before, unset meant "probe"). `0x50–0x57` stays reserved
   ecosystem-wide for the FRAM. Test: `tools/test_store_fram_optin.py` (host, tier S).
3. **Stable module addresses.** Enumeration gives a known module its previous address, so
   the state record only changes when hardware changes — it used to be rewritten on most
   power-ons because modules were numbered in arrival order.
4. **Filesystem writes only at setup and OTA**, into `/data/`: `wifi.json` (password and paired phones encrypted
   since code.py 0.94, `noknok_secret.py`: hidden, but not safe from someone with USB access), `product.py`
   (compiled before it replaces the running copy), the firmware cache, and a copy of the
   roles. Those are moments the customer is holding the phone and the app says *keep it
   plugged in*. `/data`'s directory entries live in their own block, so a cut there can
   lose `/data/*` but not `code.py`'s entry — a mitigation, not a cure: the allocation
   table (one 4 KB block for the whole volume, rewritten on every write) and the 4 KB data
   blocks (four 1 KB clusters each, possibly from different files) are still shared, so a
   setup-time cut can in the worst case still reach the system files. A true second
   partition or frozen system files would remove that; both need a custom CircuitPython
   build, which noknok does not maintain (the ESP32-S3 spike that would have evaluated it,
   DEV-37, was cancelled — CircuitPython on the Pico 2 W ships the launch, ADR-001).
   Recovery today: `wifi.json` is rebuilt from the Store
   copy, `product.py` and the cache are re-downloaded, and DEV-38 covers the rest.
   `noknok.writable()` / `noknok.write_atomic()` are the only way to write, and they are
   for these moments only.
5. **Fail open.** If `settings.toml` has no `NOKNOK_USB_DRIVE` key, or `code.py` / a
   library `code.py` always imports (`noknok_main`, `noknok`, `noknok_rpc` — as `.mpy` **or** `.py`) is
   missing, or `boot.py` raises, the drive stays visible. `boot.py` can never lock a brain
   out. **A visible drive means the program cannot write**: provisioning then fails to save the
   downloaded product. If saves fail, read `boot_out.txt` — `fail-open` names the reason.
   (2 Oct 2026: an old `boot.py` that only knew `noknok.py` failed open on an `.mpy` brain
   exactly like this.)
   `boot_out.txt` is only rewritten when `boot.py` runs: in CircuitPython safe mode it still shows the
   text of an **earlier** start. `supervisor.runtime.safe_mode_reason` tells the truth.
   Since code.py 0.88 (DEV-408) a brain that should hide its drive but finds saving refused restarts
   once per power-on, then reports alert `E5`.

**Maker / bench mode** (`NOKNOK_USB_DRIVE = 1`): the drive is visible and a PC may write
it; the program then cannot write the filesystem (the Store still works), and provisioning
reports the failure instead of pretending. Switch from the REPL with
`import noknok; noknok.set_usb_drive(True)` and power-cycle; switch back by editing
`settings.toml` on the PC. `tools/pico.py put` goes over the REPL and works in both modes.

**Bench proof (Pi4, 15 Sep 2026):** `bench_fs_policy.py` 10/10 (read-only default,
windows, atomic writes); `bench_store.py` 11/11 (Store round-trip, stable addresses, no
filesystem writes on re-enumeration); `bench_yank.py` — the board beeps, then holds a tone
while it writes, you pull the cable during the tone; *runtime* rounds (product idle, Store
churn) must never lose a file, *setup-time* rounds reproduce the finding. **Acceptance run
15 Sep 2026: 8 runtime pulls (4 idle, 4 Store churn) → 0 files lost; 1 setup-time pull →
`/data` lost, root intact** — the same pull that erased the entire brain before the change.

## settings.toml — maker configuration

CircuitPython reads `/settings.toml` natively; the noknok code reads it with `os.getenv()`.
It is *the* place the brain learns its wiring — never edit `noknok.py` or `code.py` for these.
The repo's [`software/settings.toml`](software/settings.toml) carries the values of the
reference carrier, the noknok PicoHub (MOD-0011).

**Pins have no default in code** (since `noknok.py` 1.15 / `code.py` 0.21, DEV-74). A pin group
that is missing is **off**, and the brain says so: a console line, a `[CFG]` entry in the event
history (written only when the problem changes), the brain's own LED blinking fast for a moment at boot, and the
`config` block of the `hello` op (pins in use, where they came from, problems). A group needs both
of its keys and real pin names; a typo turns that group off and is reported. A complete,
problem-free set is kept in the Store as a **last-known-good copy**: if `settings.toml` has no pin
key at all (lost or damaged), the brain uses that copy and asks you to restore the file. If the file
has some pin keys, it is authoritative (leave out bus B or USB to turn them off).
`noknok.pin_config()` returns all of this; bench scripts use `noknok.i2c_bus_pins()`.
Test: `tools/test_two_bus.py` (host, tier S).

| Key | Default | Used by |
|-----|---------|---------|
| `NOKNOK_I2C_SDA` / `NOKNOK_I2C_SCL` | none — I2C bus A (PicoHub: `"GP10"` / `"GP11"`, ports J3/J4) | `noknok.Conductor()` |
| `NOKNOK_I2C_B_SDA` / `NOKNOK_I2C_B_SCL` | none — optional I2C bus B (PicoHub: `"GP20"` / `"GP21"`, ports J5/J6). Must use the other I2C peripheral than bus A. | `noknok.Conductor()` |
| `NOKNOK_I2C_FREQ` | `100000` (both buses) | `noknok.Conductor()` |
| `NOKNOK_USB_DP` / `NOKNOK_USB_DM` | none — optional USB host port (PicoHub: `"GP0"` / `"GP1"`; D+ = lower GPIO of a consecutive pair. ESP32-S3: fixed `"IO20"` / `"IO19"`, the chip's own USB port, made a host by `boot.py`) | `noknok_usb` host port (through `noknok_board`) |
| `NOKNOK_USB_DRIVE` | `0` = hidden (shipped) · `1` = visible (maker/bench) | `boot.py` |
| `NOKNOK_SLOT_CHECK` | `1` = installed product files are checked at every start (default) · `0` = not, to edit them on a bench brain (DEV-437; only matters with the noknok program inside the image) | `code.py` |
| `NOKNOK_MDNS` | `1` = advertise `noknok-XXXX.local` (default) · `0` = off | `code.py` app channel |
| `NOKNOK_APP_CONTROLS` | `0` = off (default) · `1` = apps and tools on the home network may factory-reset the brain, switch its product, start a new module search and read the console log. Since code.py 0.91 (DEV-35) a brain with a paired phone has them on anyway (only signed requests of a paired phone reach them); this switch is for unpaired bench brains, where with `1` anyone on the same WiFi can. Needed for poc `tools/dev_install.py`. Details: `docs/provisioning-http-api.md`, *App controls* (code.py 0.81, DEV-356) | `code.py`, `noknok_controls.py` |
| `NOKNOK_ALLOW_UNSIGNED` | The noknok image installs only products and module firmware signed by noknok (DEV-59). `1` = switch that off, for benches and your own experiments. Your own products from `NOKNOK_DEV_SOURCES` never need a signature |
| `NOKNOK_REQUIRE_SIGNED` | `1` = ask for signatures also when the noknok software lies on the drive. `0` has no effect on the noknok image. See `tools/signing/README.md` |
| `NOKNOK_BENCH_RELEASES` | none · bench only (DEV-226): the address of a local folder with `<number>/release.json`, used instead of the public one, `http` allowed. Signatures are checked all the same. Never on a customer brain |
| `NOKNOK_SWITCH_RESETS` | `0` = a product switch keeps WiFi (default) · `1` = it is a factory reset (DEV-409). Keep `0` until the app tells the customer |
| `NOKNOK_TEST_KEY` | none · public test key, 64 hex digits. **Bench brains only:** the brain then also accepts everything signed with that key |
| `NOKNOK_BLE` | `1` = offer setup over Bluetooth LE next to the hotspot (default; only brains with native BLE, ESP32-S3) · `0` = off | setup mode (`docs/provisioning-http-api.md`, BLE section) |
| `NOKNOK_SETUP_CODE` | none = open setup hotspot · 8 to 63 letters or digits = password of the setup hotspot (WPA2) and code for setup over Bluetooth (DEV-398, code.py 0.94). The brain keeps copies: they survive a factory reset, on a Pico 2 W (two-slot image, code.py 0.143) also the `-wipe` file; `""` removes them. Own code + label: [tools/setup_label](tools/setup_label/README.md) | setup mode |
| `NOKNOK_BLE_POP` | setup code for Bluetooth only, used when there is no `NOKNOK_SETUP_CODE` (default `4242`) | setup mode, BLE |
| `NOKNOK_HOTSPOT` | `1` = setup hotspot (default) · `0` = TEST switch: setup over BLE only; ignored (hotspot starts) when BLE is off or did not start | setup mode (DEV-324) |
| `NOKNOK_FRAM` | `1` = probe the I2C FRAM at 0x50 and use it as the Store if a chip answers. Unset or anything else = nvm only, the bus is not touched (default since 1.14) | `noknok.store()` |
| `NOKNOK_WATCHDOG` | unset or `0` = a product that froze restarts by itself (default since code.py 0.139, see the section below) · `off` = never · `1` = bench: the same as unset, plus the test op `bench.wifi_drop` | `noknok_guard.py` |
| `CIRCUITPY_PYSTACK_SIZE` | CircuitPython's own key; its default is `2048`. The shipped file sets **`8192`** (DEV-186): the app is answered from inside the product's module calls, and at 2048 about 1-6 % of app requests to a deep product (Smart Lamp Maxi) failed with "pystack exhausted". 8192 costs ~4 KB of Python memory. Takes effect at the next start. | CircuitPython (VM start) |

### When a product freezes (`noknok_guard.py`, code.py 0.139)

The chip has a hardware watchdog: a timer that restarts it when the program stops "feeding" it. While a product runs, the
brain feeds it at every module read or write and during `c.sleep()`. **A product that gives no sign of life for 8 s is
restarted**, and runs again after about 15 s. The app sees it as a strike with the event `E30`; three strikes in a row park the
product with the reason `hang`, as after three crashes.

**A script that waits on purpose is left alone:**

- The guard starts after the product has run for one minute without a break longer than 4 s. A script with a plain
  `time.sleep(30)` in its loop is never guarded, and works as it always did.
- A script that waits longer than 8 s only now and then is restarted twice at most. Then the brain only watches, notices that the script goes
  on by itself after the wait, and does not guard this version of the product any more.
- Better: wait with `c.sleep(30)`. The app is answered meanwhile, and the product stays guarded. For work that takes long in one piece:

  ```python
  with noknok.long_step():
      long_calculation()
  ```

**Off during the brain's own long steps:** joining the WiFi, downloads, the module search, app jobs and every save, so a restart never
falls into a write. CircuitPython switches the watchdog off at every reload and at Ctrl-C, so the USB console works as usual.

**Not covered:** a freeze before the product starts, in its first minute, or inside one of those long steps, and a brain that is parked.

`NOKNOK_WATCHDOG = "off"` in `settings.toml` switches it off. The app-channel op `mem` shows its state: `guard: {state, max_s, hangs}`, where
`max_s` is the longest break of this run.
`NOKNOK_WATCHDOG = 1` also enables the test op `bench.wifi_drop` (WiFi off for a few seconds). On a brain with a paired phone only that
phone can send it (DEV-35); on a brain without one, anyone on the same network can while the setting is on.

`NOKNOK_MDNS` is on by default since
code.py 0.36: the one idle hang seen while advertising (17 Sep 2026) never came back in three
full bench nights with it on ([DEV-70](https://noknokdev.atlassian.net/browse/DEV-70)). The app
still finds a brain by scanning the subnet; `0` switches the name off.

A missing key falls back to the default in code, so a brain without the file behaves like a
factory unit — except drive visibility, which fails open to *visible*. More knobs (debug log,
OTA interval, mDNS name) move here under [DEV-39](https://noknokdev.atlassian.net/browse/DEV-39).

## One codebase, two brain boards (DEV-320)

The same brain files (`code.py`, `boot.py`, `noknok*.py`, products) run on the **Raspberry Pi
Pico 2 W** and on the **ESP32-S3** (DevKitC-1 N8R8, Waveshare ESP32-S3-Zero). Only two things
differ per board:

- **Settings** (what a maker may change): the pins, in that board's `settings.toml` (Pico:
  `software/settings.toml`, S3: `software/boards/<board>/settings.toml`, shipped in the S3 image).
- **Board facts** (what the chip or our image fixes): detected at every start by
  `noknok_board.py` from `board.board_id` and the chip name. There is no flag to set.

| Fact | Pico 2 W (`rp2350`) | ESP32-S3 (`esp32s3`) |
|------|---------------------|----------------------|
| USB host | `pio`: PIO-USB on any consecutive GPIO pair, made when the first USB module is looked for | `native`: the chip's own USB port, fixed D+ `IO20` / D- `IO19`; `boot.py` makes it a host at power-up when the two keys are set (then no CIRCUITPY drive, no USB console) |
| Setup routes | hotspot | hotspot + Bluetooth LE |
| Console | USB | UART0 `IO43` TX / `IO44` RX, 115200 (built into our S3 image, D-020) |
| Store | `nvm` | `nvm` |
| Reserved pins | none | `IO43`/`IO44` (console) never a bus; `IO19`/`IO20` only for USB. A setting that uses them is switched off and reported in `config.problems` |

Product scripts and the Conductor never import anything board-specific: USB modules go through
`noknok_usb`, which asks `noknok_board.usb_host_port()` (the **USB host shim**) for the port.
The app sees the board in `hello` (`board`: id, family, usb_host, setup, console, heap) and in
`status` (`board`: the id); the console log says `[boot] board <id> (<family>): ...` at every
start. An unknown chip with `usb_host` in its build behaves as before DEV-320 (`generic`: the
port is made in code.py). Test: `tools/test_board_profile.py` (host).

## Current versions & features (PoC v1)

**`code.py` v0.16** — provisioning + launcher + module firmware OTA. 15 Sep 2026: **no filesystem
writes while a product runs (DEV-18)** — read-only by default, runtime data in the Store (nvm),
setup-time writes into `/data`, `settings.toml` for pins and drive visibility; see the two sections above. Field-hardened 12 Sep 2026:
- **Bootloader updates over the air (DEV-31, one per chip family since DEV-128).** The registry names the current stage-1 per chip family
  (`bootloader.stage1.CH32V003` / `.CH32X035`, indexes in `module-I2C-bootloader/firmware/`); each is cached like any image (one slot per layout), and before the
  app pass every I²C module below the published stage-1 gets it — and its current app back —
  in one `stage1_update()` transaction from the cache. Same flash layout only (the module
  refuses a cross-layout stage-1 itself, error 8, so the brain refuses first); a legacy
  monolithic bootloader is logged once and left for SWD. Each module's stage-1 version is
  read **once** (a bootloader round-trip) and remembered with the module state in the Store
  (`"bl"`), so later checks and the layout gate are a free comparison.
  **Only to a module that says its flash is not read-protected (DEV-359, code.py 0.117):** a new stage-1 on a read-protected
  chip leaves the module dead until it gets a clamp, so the brain asks the app first (`0xB5` -> `[0xB5, state, state ^ 0xFF]`,
  `0x01` = not protected, `0x02` = protected). Protected (alert E11) or no clear answer (log only) = not sent, app updates go on. No released module
  firmware answers `0xB5` yet, so today no module gets a stage-1 update. The same rule holds for USB modules below.
  The `0xB0` goes out on the module's own I²C bus (A or B, `i2c_bus`) and is asked twice if 0x7E does not answer (DEV-316, code.py 0.56).
- **USB bootloader updates (DEV-298, code.py 0.54).** A CH32V203 USB module on bootloader
  2.0.0 (flash layout 4: frozen stage-0 + self-updating stage-1; registry
  `bootloader.stage1.CH32V203`) gets a newer stage-1 in the same daily pass, through
  **bootloader visits** around brain hard resets (a USB module answers `0xB1` only in its
  bootloader, and the Pico's USB host only sees it there after a reset, DEV-45). Its bootloader
  version is read whenever it is in its bootloader anyway (app update, rescue) and kept per USB
  serial in the Store (`usb` record, `"bl"`; `null` = bootloader 1.x, which never gets a
  stage-1); a module never read gets **one** dedicated read visit (one extra reset in its
  lifetime; again only when it shows up with an app version this brain did not install, e.g. after
  the one-time layout-4 full image - `bl_app`). A stage-1 update costs up to 3 extra resets: `0xB0` -> install the stage-1 from the
  cache (`ERASE` / `WRITE` / `0x06 VERIFY_STAGE1` / `BOOT`; stage-0 installs it and the module
  comes back in its bootloader without an app) -> check `0xB1`, push the app from the cache ->
  verify. Same layout only, exact cached version only, at most 2 attempts per published
  version and 2 read visits per module. A refused image (error 8) or a power cut leaves the old
  stage-1; the app is pushed back. LEDs app indexes need no `layout` (the app address is the
  same under both bootloaders). Events `[BL]` / `[USBFW] action=read|stage1|stage1_ok|stage1_failed`.
  Test: `tools/test_usb_stage1.py` (host, tier S).
- **Cache-first, once a day.** On a connected boot the OTA pass first refreshes an on-device
  image cache (one download per type per published version) — **before any Conductor exists**,
  the one condition under which downloads on this board are reliable — then creates the
  Conductor and flashes from the cache. It does so at most once per 24 h (last-check time in
  `microcontroller.nvm`; one in the future counts as no check, DEV-471); other boots make no requests and still rescue a parked module from
  the cache. The gate refuses per module, not per type. Any refused/failed update or rescue
  plays the buzzer error motif and flashes the LED Buttons red before the product starts.
- **Runs offline.** A failed WiFi join never deletes `wifi.json` any more; if `product.py`
  exists the product runs without updates and the brain keeps retrying the join in the
  background while it runs (code.py 0.31, DEV-79): it is online within 15 min of the router
  coming back, no power cycle (module updates wait for the next due boot). Only the
  factory-reset gesture removes them. (It used to wipe them after three attempts and fall into
  AP mode — a router hiccup meant a full re-setup, and no product until then.)
- **How the product runs (DEV-302, code.py 0.55):** `product.py` is *imported* from its folder
  (`/data`), as module `product`, not `exec()`'d from one string: the import compiles from the
  file in small chunks, so a big product (Smart Lamp Maxi, 37 KB) no longer needs a block the
  size of its source. A product script must therefore not rely on `__name__ == "__main__"`.
- **Room for HTTPS at boot (DEV-331 code.py 0.63, DEV-335 code.py 0.67, Pico only):** CircuitPython's TLS takes its
  buffers from the Python heap and needs one large free block. The brain holds a 64 KB block from
  before the Store's first load until right before the HTTPS work, so the Store's objects cannot cut
  the heap's big free block into pieces too small for TLS (without it the daily module update pass
  was skipped on every boot: `module registry unavailable (MemoryError())`). **Only in a "TLS run"**
  (DEV-335): a boot that finds HTTPS work to do (the daily module update check, a product switch, a
  missing product) sets `nvm[25]` and reloads; the next run takes the block, does the work and always
  reloads (or hard-resets) before the product. A parked brain (three crashes) also takes it. The
  product never runs in a VM that held the block: holding it there left the brain deaf on the
  network and the product short of memory (DEV-335 / DEV-334). ESP32-S3 brains take no block
  (their TLS memory is outside the Python heap).
- **Boot-only libraries out before the product (DEV-344, code.py 0.76):** right before the product
  starts, the brain drops the libraries only its boot uses (`BOOT_ONLY_MODULES`: `noknok_ntp`,
  `module_flasher`, `noknok_install`, `noknok_fetch`, `traceback`) from `sys.modules`, collects, and
  logs `[mem] product start: free A -> B (+D), in use U, dropped ...` plus `[mem] loaded: ...` lines
  (what stays resident). Gain on rig3 with Button Light: +6000 B (104080 -> 110080 free). Most of
  what stays is the brain itself (`noknok_main` ~51 KB, `noknok` ~68 KB as .mpy) and the app channel.
  A product that imports one of those libraries itself just loads it again.
- **Repair after a power cut (code.py 0.104, DEV-437), only with the noknok program inside the image.** The drive
  rewrites 4 KB at a time, so a power cut during any write can damage files next to it. At every start the installed product
  files are compared with the checksum saved at the install (damaged = downloaded again), `boot.py` replaces a damaged
  `settings.toml` by the default (yours is kept as `settings.old`), a drive that fails its own test in two starts is made new once (never while the installed product is in order),
  and a brain without its product tries the saved WiFi 3 times, 5 more times if it is in range, then every 5 minutes (after a failed download: 1 hour, later once a day). All of it needs WiFi for the download. A brain that runs the
  program from the drive has no such protection: a cut during an install can damage the program itself.
  From code.py 0.107 (DEV-443) a brain that has to download its product again first reads the whole drive. Damaged tables (a file
  that cannot be read, files on top of each other), seen in two starts, also make the drive new. WiFi, pairing, app settings and your own
  lines in `settings.toml` (up to 1 KB, without comments) stay; your other files on the drive are lost.
  Tests: `tools/test_dev437_power_cut.py`, `tools/test_dev443_drive_repair.py`, `tools/test_dev512_damaged_slot.py`.
- **Three-strikes crash recovery.** A `product.py` exception restarts it with backoff; the count
  lives in `microcontroller.nvm` and clears on a real power-on, and (code.py 0.74, DEV-282) after the
  product has run 10 min since its last restart, so rare faults hours apart (a USB module dropping
  out, a loose cable) never add up to a parked lamp; a fault that repeats within minutes still parks.
  Test: `tools/test_dev282_strike_decay.py`. After three, a clean boot parks
  in a safe idle that still answers the knob-hold factory reset and the app. After 10 minutes without an
  app request it restarts once (the self-heal, code.py 0.84, DEV-212), and if online looks for a changed product
  before anything else runs. Once per park. Bench: `NOKNOK_BENCH_PARK_SILENCE_S` in `settings.toml` shortens the wait.
  Since code.py 0.64 (DEV-199) that check streams the published script against the file on
  disk in 1 KB pieces: unchanged = nothing written to flash (ADR-003); changed = downloaded,
  compile-checked, saved, strikes reset, product runs.
  A product that dies of a USB error (`usb.core.USBError`, or "No USB ... module found") on a
  brain with a USB host is restarted by a **hard reset** instead of a soft reload (code.py 0.66,
  DEV-303): on the rev 1.0 PicoHub a soft reload leaves the PIO-USB host blind. The strikes
  survive that reset (marker `nvm[24]`), so a USB fault that persists still parks after three.
  `noknok_usb` 1.8 retries a failed USB write once (re-finding the module if it just went gone)
  and, as since DEV-319, never raises into the product. If a hub leaves a stale device entry (listed but unreadable), `noknok_usb` 1.9 power-cycles the USB
  port through the PicoHub after 3 s, at most every 30 s (rev 1.0 PicoHub + cheap USB-A hub, bench 4 Dec). Test: `tools/test_dev303_usb_retry.py`.
  **Parked = still reachable (DEV-189, code.py 0.40):** the parked brain joins the home WiFi and
  serves `/rpc` (`hello` says `state: parked`, `status.strikes` = 3; about 6 s after boot on the
  bench since code.py 0.41: the app channel comes first, then the modules are searched).
  The app's `reboot`, a finished product switch, a module update that worked, the reset button or unplugging clear the
  strikes and give three fresh tries. The brain's own restarts, soft or hard, keep the count (code.py 0.84, DEV-212). A
  pending product switch or module update runs before the brain parks again.
  `status` says why it is parked (`park.reason`), the `[CRASH]` event names file and line, and the op `report` gives the
  app shareable data without WiFi name, password, addresses or setup code. Alert codes: `noknok_alerts.py`, table in
  `docs/provisioning-http-api.md`. If the network side itself fails while
  parked, the brain logs `[CRASH] parked offline`, switches the radio off and keeps the knob-only
  safe idle (it no longer ends `code.py`); a reset or power cycle brings the network back.
  Bench-only flag to test that path: `NOKNOK_BENCH_PARK_NET_FAIL = 1` in `settings.toml`.
- **Safe-mode restart (`safemode.py`, DEV-154).** If CircuitPython itself crashes (hard fault,
  brownout, ...) it starts in *safe mode*, where `code.py` never runs and the lamp stays dark.
  `safemode.py` then restarts the brain, at most **2 times in a row**; a third safe mode in a row
  stays in safe mode on purpose (USB console + drive reachable, recover with the brain image,
  DEV-38) - no reboot loop. The count (`nvm[6]`, reason in `nvm[7:23]`) goes back to 0 on a real
  power-on or after 10 min of the product running; each restart is a `[SAFE]` event in the
  history (`status`). Bench proof: `tools/bench/bench_dev154_safemode.sh`.
  In our two-slot images (from 0.109) neither a second reset, a power dip nor the BOOT button in the first second of a start opens
  safe mode (DEV-415, CircuitPython's option `CIRCUITPY_SKIP_SAFE_MODE_WAIT`). With the stock CircuitPython image all three do; it does
  not run `safemode.py` then, and the brain stays dark until the next restart. A brain locked up by your own program:
  [tools/image/README.md](tools/image/README.md#your-own-program-locks-the-brain-up).
- **No flash writes while a product runs.** `log.txt` is written only on a bench brain with the
  marker `/debug_log` present (and then also gets a "RING FLUSH" of the last ~80 lines on a
  crash); otherwise logging is serial + a RAM ring. Module state and the event history
  (`[FW]/[CRASH]/…`) live in the Store, not in files — `noknok_state.json` and
  `noknok_events.txt` are gone (an old `noknok_state.json` is imported once, read-only). See
  *Filesystem policy* and DEV-18 for why this matters on an unjournaled FAT filesystem.
- **Image integrity + offline rescue cache.** Downloads are checked against `index.json`
  `size`/`crc32` before touching a module (an index without both is skipped, code.py 0.77), and every fetched image is kept on the Pico with a
  sidecar so a module parked after a power cut is rescued with no internet.

Earlier features:
- The app sends `ssid`, `password` and **`manifest_url`** (the `provision` op; app 1.16.0 or newer since
  code.py 0.87, DEV-365). The Pico installs whatever product that manifest describes, every file checked
  against its `size` and `sha256`, so the brain is **product-agnostic**: a new product is just a new
  manifest + files, no firmware change. There is no built-in fallback product.
- **URL-decodes** the form fields (the app sends `application/x-www-form-urlencoded`).
- **Retries the WiFi join 3×** on both the provisioning and direct-boot paths — the Pico W
  radio often fails the first join after AP mode with "Unknown failure 205", then succeeds.
- **Timestamped logging** (uptime, plus UTC wall-clock once internet time is there) to the serial
  console and a RAM ring; to `log.txt` only with the `/debug_log` marker (see above).
- **Role assignment over the AP** (PoC v1 Step 3): `POST /roles/assign` (form `role_id`,
  `module_type`, `exclude`) detects which module the customer touches **and** saves the
  `role → UID` in one request → `{"uid","saved":true}` or `{"timeout":true}`. (The older
  `/roles/detect` + `/roles/save` were removed in code.py 0.129.) A `Conductor` is created and
  enumerated lazily on first use and cached. Handlers are transport-agnostic (reusable for a
  future home-WiFi settings page).
- **Module firmware OTA.** A manifest declares only a **floor** per module type
  (`{"buzzer":{"min":"3.3.1"}}`), not a version or a `.bin` URL. On the connected boot, before
  `product.py` runs, `check_and_flash_modules()` resolves that floor into concrete firmware:
  it fetches the [module registry](https://github.com/buildwithnoknok/Ecosystem/blob/main/software/modules.json)
  to map each type to its repo, then that repo's `firmware/index.json` for the current
  `{version, url, layout}`. Firmware is backwards compatible, so the brain
  installs what is **current**, not what the product was written against — and because the
  version lives in the same commit as the binary, the two cannot drift apart. See
  [firmware-index.md](https://github.com/buildwithnoknok/Ecosystem/blob/main/software/firmware-index.md).
- **Cache-first.** When a check is due (once per 24 h), the pass refreshes the on-device cache
  (`/fw_<type>.bin` + `.json` sidecar) for every type whose cached version/crc differs from
  current — **before any Conductor exists** — then creates the Conductor, compares versions,
  gates per module, and flashes from the cache. Past the Conductor no step needs the radio, so
  a WiFi drop cannot leave one module half-written and the rest untouched. The cache stays: it
  is the offline rescue source. (A download made after a Conductor has existed in the process
  can hang without timing out — reproduced 12 Sep 2026 — which is why the order is fixed.)
  Images are streamed into the cache in 1 KB chunks and flashed from the cache file page by page
  (`noknok_fetch.py`, code.py 0.42, DEV-205): the old `resp.content` / whole-file read needed one
  free block of the image size and failed at ~16 KB on a booted brain (largest free block measured
  at 11 KB with 117 KB free). Since code.py 0.57 (DEV-209) the parked-module rescue and USB images
  (LEDs, LEDs 16x) use the same page-by-page path; only stage-1 images are still read whole (small).
- **`_bootloader_gate()` refuses an image the module cannot run.** Backwards compatibility is a
  promise about the *protocol*, not about *installability* — an app relinked to a new base
  address is wire-compatible and still hangs a module whose bootloader writes elsewhere, and
  the CRC cannot catch it (image bytes, not link address). The index declares a numeric flash
  `layout`; the bootloader **states its own** as byte 5 of its `0xB1` reply (stage-1 1.2.0+);
  `Conductor.bootloader_layout()` compares them and the match is **exact**. Fails closed: a
  legacy bootloader (no `0xB1`), a stage-1 too old to say (byte 5 = 0), or an index with no
  layout is refused, never guessed at. Nothing host-side infers a layout from a version.
  **The same gate lives in the library (DEV-65, noknok.py 1.12):** `Conductor.update_all()` flashes
  an I2C module only if the manifest entry's `layout` equals its bootloader's, and otherwise
  returns it with `updated=False` and a plain reason (`error`) without writing anything — so a
  bench script or maker code that calls `update_all()` directly is protected too.
  `firmware_report()` shows `layout_installed` / `layout_image` per module and sets `blocked`
  (and clears `needs_update`) on a definite mismatch; `read_layout=True` reads an unknown layout
  from the module, `strict_layout=True` also blocks what it cannot prove. `update_all(...,
  check_layout=False)` switches the gate off — bench experiments only. Tests:
  `tools/test_layout_gate.py` (host, tier S), `software/bench_dev65.py` (real modules, tier M).
- **Parked-module rescue (DEV-31).** A module stuck in its bootloader at `0x7E` never answers
  the enumeration sweep, so it would otherwise be invisible — the product would simply start a
  module short. `get_conductor()` runs `rescue_parked_module()` **between** `Conductor()` and
  `enumerate_all()`, applies the same layout check, and pushes a good app back onto it. Logged
  as `[RESCUE]`. Proven 12 Sep 2026: an app that never armed its watchdog was parked by stage-1
  1.2.0 and rescued over the bus by the ordinary boot path in 2 s — no SWD. **Every boot that
  starts a product runs it** (since code.py 0.20, DEV-97): the boots that skip the online update
  (offline, not due, no `module_firmware`, no HTTPS, registry unreachable) use the on-device
  cache. When it cannot help (no cached image, wrong layout, unknown module) the brain logs
  `MODULE STILL PARKED`, writes the `[RESCUE]` event and plays the buzzer/LED alert; the next
  boot retries. Test: `tools/test_rescue_paths.py` (host, tier S).
- **USB modules: update and rescue around a hard reset (DEV-133, code.py 0.27).** The Pico's
  PIO-USB host does not see a USB module re-enumerate within one session on a PicoHub without
  D± pull-downs (DEV-45: RP2350 erratum E9; MOD-0011 rev 1.0, fixed in rev 1.1), so the brain
  never waits for one: a USB update sends the module into its bootloader (`[FW] ... PENDING`) and
  hard-resets; the next boot's `Conductor.usb_fw_pass()` (run by `get_conductor()` right after
  `enumerate_all()`) flashes every module it finds at PID 4E42 from the cache, hard-resets again,
  and the boot after verifies the version (`[USBFW] ... flashed` / `verified`). The same pass
  rescues a USB module left in its bootloader for any reason (type remembered per USB serial in
  the Store, key `usb`); at most 2 flashes and 2 requests per module, then `gave_up` + alert.
  It also reads the bootloader version of every module it finds there and carries out
  scheduled bootloader visits (stage-1 updates, DEV-298, see above).
  After an X035 (PicoHub) update or rescue on a brain with USB host pins the brain hard-resets
  before the product too (DEV-134: J2 is off while the X035 is in its bootloader), and since code.py
  0.62 (DEV-305) also after any other X035 bootloader visit in the OTA pass (stage-1 version read, stage-1
  update, the layout gate's first read). Tests:
  `tools/test_usb_fw_pass.py` (host, tier S), `tools/bench/bench_dev133_*.py`,
  `bench_dev134_park_x035.py` (bench, tier M), `tools/test_dev305_hub_visit.py` (host),
  `tools/bench/bench_dev305_hub_visit.py` (bench).
- **No firmware check at setup.** The app shows no "update available" notice: module updates
  happen silently in this post-WiFi pass. The setup-time `POST /firmware/check` route was removed
  in code.py 0.19 (DEV-99) because, offline on the hotspot, it could only ever say "no update".
- Crash-safe throughout — a failed flash leaves the module safe in its bootloader (`0x7E`).
  Outcomes go to the serial console and the Store's event history (`[FW]`/`[RESCUE]`/`[CRASH]`
  audit trail, last 40 lines). The post-flash re-enumerate deliberately does **not** wipe the
  saved module state, so modules that weren't flashed keep their addresses.

**`noknok.py` v1.11** — Conductor library.

DEV-46 (Oct 2026):
- **v1.10 — LEDs 16x** (`c.leds16`, manifest type `usb_leds_16x`, module type `0x06`): the
  same calls as the 8× ring plus an optional `w=` (white die) on every colour call,
  `white(level)`, `status()` (chip temperature, VBUS, CC, LED budget/current, thermal and
  VBUS cut flags, dimming factors) and `temperature()`. USB modules are now told apart by the
  `0xF0` type byte — before, every USB module became an 8× `NoknokLEDs`. `c.leds` is unchanged.
- **v1.11 — read-only `info` settings:** `c.settings.info(id, fn)` shows a live value on the
  app's settings page (config_schema type `info`). Computed on every `settings.get`, never
  stored, never in `seq`; the app cannot set it. Example: the Multicolor Lamp 16x shows the
  ring's temperature and whether it is dimming itself.

DEV-31 additions (Sam), all bench-proven over I2C:
`bootloader_version(entry)` — the fleet discriminator; `None` means the legacy monolithic
bootloader, which cannot self-update and needs SWD. `stage1_update(entry, image, app_image)` —
replace a module's bootloader over the bus, then restore its app.
`rescue_parked_module(get_image)` — recover a module stuck at `0x7E`; **call it before
`enumerate()`**, since a parked module never answers the enumeration sweep. Bootloader error
codes to know: **7** = app unhealthy, module parked, rescue it; **8** = wrong file.

Core:
- Dynamic I2C addressing: modules boot at staging address `0x7F` and are assigned runtime
  addresses; the Store caches the UID→address map so reboots re-find modules without
  re-enumerating (and self-heals if hardware changed).
  An address where something answers that the Store does not know is never handed out
  (DEV-119: a Qwiic / Stemma QT board at a fixed address). **Re-flashed or wiped brain while the
  modules stayed powered (noknok.py 1.25, DEV-188):** a brain with no saved modules asks each
  such address once for `0xB1`; a noknok module (reply byte 0 = protocol `0x01`) is sent through
  the bootloader round trip (`0xB0` -> `0x7E` -> boot), one at a time, restarts at `0x7F` and is
  adopted as new (log: `adopted orphan noknok module from 0x..`; about 1-2 s per module). A
  foreign board gets that one `0xB1` probe only on such a brain; a brain with saved modules never
  writes to unknown addresses.
  **A different module at a saved address (noknok.py 1.26, DEV-204):** the Store record keeps each
  module's firmware version; a device at a saved address that reports another version is not
  restored as that module (`[MODULE]` console line) and is re-enumerated through the same round
  trip, so it comes back as what it really is - a PicoHub at an old Knob address is never read as
  a held Knob by the boot-hold check. If the PicoHub itself went through that round trip, the
  brain saves the corrected state and hard-resets once (the PicoHub's restart drops the USB port,
  and the Pico's USB host only finds a USB module again after a hard reset). The 5 s knob-hold factory reset (`check_factory_reset`) only
  acts after every knob / LED button was verified in this boot (seen at `0x7F`, or round-tripped
  and back with the same UID and type). Not yet covered: two modules of different type with the
  SAME firmware version swapped, then held at power-on (the boot-hold verification
  `Conductor.verified_pressables()` exists but code.py does not call it yet - DEV-207).
- **One address per module (noknok 1.47, DEV-388)** — after handing out an address the brain asks the module who it
  is (`0xB4`). If two modules took the same address at once, both are restarted and get their own; the search takes
  about 2 s longer that time.
- **Fast boot and the active set (code.py 0.79, DEV-388)** — the first full module search after setup
  (or after an update) remembers every module that answered (Store key `active`). Later boots stop
  searching 0.3 s after the last of them has answered and start the product before WiFi joins; the
  product's first `enumerate()` returns that result without a second search. One module missing: the
  search waits the 3 s limit and the boot logs which one. **A module you add later** is taken in only if
  it is already waiting when the brain searches; to make the brain wait for it on every boot, send the
  op `modules.search` ("search again", code.py 0.81, needs `NOKNOK_APP_CONTROLS = 1`) or factory-reset. `NOKNOK_FAST_BOOT = 0` in settings.toml turns the fast path off.
  A full path that ends offline clears `ota_due`, so the next boots are fast again (DEV-405).
- **Missing, replaced and too old modules (code.py 0.82, DEV-389)** - `noknok_fit.py` checks the hardware before every
  product start. A new module of the same type takes the place and the roles of a missing one; still missing = the
  product starts and the app is told. A needed module below the product's firmware floor is updated from the cache;
  if that does not work the brain stops there (`state: halted`) and waits for `modules.update` from the app.
- **Light signals (code.py 0.83, DEV-390)** - `noknok_signal.py` shows on the brain's own LED what it is doing: waiting,
  busy, attention, stopped, reset accepted. LED modules show the same in red while no product runs. Meaning of each
  pattern: Ecosystem repo, [Light Signals](https://github.com/buildwithnoknok/Ecosystem/blob/main/software/led-signals.md).
  Your `product.py` may use `board.LED` itself; the signals then stay silent on it.
- **Factory reset by boot-hold (code.py 0.18)** — the one reset gesture every product shares:
  hold any LED Button or Knob button **while plugging in the power** and keep holding. After
  ~5 s (modules found) every LED Button lights white and a buzzer clicks; hold **3 s more** and
  the LEDs flash 3× and go **dark** (dark = accepted, let go), the buzzer plays two rising
  notes, and the brain wipes credentials, product, roles and
  settings and reboots into the `noknok-setup-xxxx` AP. Release earlier → normal boot. It runs only
  on the power-on run, on the same module search as the product (fast boot, DEV-388; on the full
  path before the cold-boot reload), so no Conductor ever exists in the process that downloads (DEV-32). A product with nothing pressable resets over the network (`factory_reset`
  op, only with `NOKNOK_APP_CONTROLS = 1` since code.py 0.81). Product scripts no longer need to reserve a gesture for this.
- **`Conductor.check_factory_reset(knob_status)`** — the optional *runtime* gesture: call once
  per product loop, passing the `KnobStatus` you already read. Hold the Knob button ~5 s for
  the same wipe as above. The saved module state is deliberately **kept** (a soft reset doesn't power-cycle the
  modules, so they keep their addresses).
- **`Conductor.detect_interaction(module_type, timeout, exclude)`** — return the UID of the
  module the customer interacts with (knob turn/press, LED-button press). Guides them with
  light + sound: candidate LED buttons go amber, the picked one green, with ready/confirm
  buzzer beeps (best-effort). **`Conductor.append_role(role_id, uid)`** writes one entry to
  `noknok_roles.json`. **`load_roles()`** maps roles back to modules for the product to use.

**noknok Display — `c.display[0]` (v1.9, DEV-41).** The module is a small GPU with no frame
buffer and a 12 KB flash; everything beyond its own 8×8 font is rendered on the Pico and streamed
as a 1-bit-per-pixel blit, so nothing below needs firmware support (v0.2.0+; current: the display repo's `firmware/index.json`, 0.7.1 in Nov 2026). The module boots landscape 160×80.
- **`d.print(...)`** — the display as a terminal, same arguments as Python's `print()` (`sep`,
  `end=""` to continue a line) plus `size`/`color`. Wraps, scrolls in place when full (no
  blank-out), `d.clear()` restarts at the top. Defaults `d.print_size`/`print_color`/`print_x`.
  Uses the Pico's 8×16 font → 10 columns × 8 lines at 16 px; `d.print_native = True` sends the
  module's square 8×8 font instead (≈5× less I²C traffic, 5 columns).
- **`d.text(s, size=, color=, bg=, x=, y=, font=, wrap=, max_w=, max_h=, native=)`** — exact
  pixel height, any size. Multiples of 8 (8…64) go to the module's own font by default;
  anything else / a `.bdf` / `native=False` is rendered on the Pico. Returns the y below the
  last line. **Fixed in v1.9:** the native table assumed a second 8×16 font the firmware
  never had — 16 px text was drawn 8 px tall (32→16, 48→24, 64→32) and 24 px wrapped wrong.
- **`d.icon(name, x=, y=, scale=|size=, color=, bg=)`** — built-in names (`icon_names()`):
  `wifi battery battery_low check cross warning play pause gear arrow_up/down/left/right heart
  bell`, 16×16, drawn as ASCII art in `ICONS` so anyone can add one (`ICONS["mine"] = [...]`).
  Any size, unlimited icons, no firmware icon store. Firmware command `0x04` is unused.
- **`d.image(path_or_Bitmap, x=, y=, w=, h=, color=, bg=, invert=)`** — a 1-bit `.bmp` from
  any paint program (brighter palette colour = lit, auto-detected); resize keeps the aspect.
- **`d.region(name, x, y, w, h, size=, color=, bg=, align=)`** + **`d.set(name, text=|icon=|image=)`**
  — define a box once, update it by name; only that box is wiped and redrawn (opaque), so a
  live value never flickers. `align` = left/center/right. `d.set(name)` wipes.
- **`Bitmap`** — the 1bpp image type behind all of it: `Bitmap.from_rows([...])` (ASCII art),
  `Bitmap.from_bmp(path_or_file)` (≤ 64 KB of pixels, else a clear ValueError instead of a
  MemoryError mid-product), `.scaled()`, `.cropped()`, `.flipped()`, `.rotated()`, `.rows()`.
- **`d.rotation(0-3)`** / **`d.orient(madctl, xoff, yoff, w, h)`** (bench calibration) — the
  panel geometry is re-read, the screen cleared, print() reset and regions re-clipped (names
  that fell off the panel are returned). Don't poke `0x11`/`0x14` with `_send()` any more.
- **Robustness rules baked in:** every command — including each 64-byte blit chunk — waits
  for the module's busy flag first (the module snapshots its 72-byte RX buffer when a command
  *starts*, so back-to-back chunks could otherwise overwrite each other at 400 kHz); every
  rectangle is clipped before it is sent (the firmware rejects a blit past the edge with
  error 3); an unplugged module never raises — draws return False; if the module does not answer
  `GET_INFO` (3 tries) the driver assumes its boot geometry 160×80 landscape, or the one the last
  `rotation()`/`orient()` asked for, and logs `[display] ... no answer to GET_INFO` once (v1.19, DEV-108). **Keep print() and regions apart:** a scrolling terminal repaints full-width bands,
  so a region inside its path gets wiped.
- **Plan a layout in the browser:** the [noknok Display Planner](https://buildwithnoknok.github.io/display-planner/)
  draws the regions above to scale, converts any image into a 1-bit icon, and exports the
  `d.region()` / `d.set()` / `ICONS[...]` code to paste here. Its preview is a port of this
  driver's drawing rules, diffed against `tools/display_sim.py` on every change
  ([source](https://github.com/buildwithnoknok/Ecosystem/tree/main/software/display-planner)).
- Bench: `display_test.py` (`p <text>`, `icon`, `icons`, `image`, `region`, `set`, `demo2`);
  `bench_dev41.py` = the 8-step hardware check, geometry-aware since DEV-69 (Pi4RFID, 25 Nov 2026,
  rev 1.1 + fw 0.7.1, landscape 160×80: 8/8, no module error; 21 ms per region update, ≈90 ms per
  scrolling print() line, ≈17 ms per 16×16 icon. Sep 2026, fw 0.5.0 portrait: 15 / ≈75 / 16 ms).
  Desktop: `tools/display_sim.py` runs the driver against a virtual module that decodes the
  I²C stream exactly like the firmware (its `font8x8.h` included) and prints the panel as
  ASCII art — 76 checks (error codes and read-to-clear error byte as in fw 0.7.1), run it before touching the driver.

**noknok PicoHub power manager — `c.picohub` (v1.16, DEV-123).** The carrier's CH32X035 is an
ordinary I2C module (type `0x07`) that decides everything inside the board itself: charger contract,
input voltage by demand, protection. The brain reads and steers; the board refuses what a safety
rule forbids. `c.picohub` is `None` on a brain without one. Protocol: the module repo's
[`firmware/readme.md`](https://github.com/buildwithnoknok/module-I2C-picohub-MOD-0011/blob/main/firmware/readme.md)
("I2C interface").

```python
hub = c.picohub
if hub:
    s = hub.status()   # contract_v/_a, vin, iin, v5v, temp_c, rails{}, inputs{}, faults[], warnings[], ...
    hub.source_caps()                  # [(5.0, 3.0), (9.0, 3.0), ...] what the charger offers
    hub.set_min_input_voltage(20)      # a mezzanine needs 12, 15 or 20 V (None = no minimum; 12 needs fw 0.4.0+)
    hub.set_fixed_input_voltage(15)    # hold EXACTLY 9, 12, 15 or 20 V (None = off; fw 0.4.0+, older: UNKNOWN 0xFF)
    hub.set_rail("usb", "auto")        # "bus_b" / "usb" / "mezz": True, False or "auto"
    hub.cycle_rail("bus_a", 300)       # power-cycle a bus; its modules enumerate again
    hub.reset_pico(100)                # reboots this brain; modules keep their addresses
    hub.clear_faults()
```

- Steering calls return the board's result code: `hub.APPLIED` 0, `INTERLOCK` 1 (e.g. `"usb"` on
  with nothing plugged in), `NO_POWER` 2 (fault or charger too weak), `INVALID` 3;
  `hub.RESULT_TEXT[code]` says it in words. Wishes and the minimum survive a Pico reboot. A fixed level the charger does not offer answers `NO_POWER` and `status()` shows `warnings: fixed_not_offered`; `inputs.fixed_set` says a level is held (DEV-233).
- `status()` / `source_caps()` are CRC-checked, retried once, then raise `noknok.PicoHubError`
  (also when the board does not answer). Nothing is polled in the background: one I2C exchange per
  call. The `status` op of `/rpc` carries the same dict as `power`.
- Firmware update (v1.17 / code.py 0.24, DEV-124): the X035 runs the noknok I2C bootloader (flash
  layout 3), so the brain updates it like any module: manifest key `picohub` in `firmware_report()` /
  `update_all()`, rescued by `rescue_parked_module()` when an update was cut. Products never list the
  board they sit on, so `code.py` always adds `picohub` to the types its daily OTA pass resolves
  (`CARRIER_FIRMWARE`). Its stage-1 is rolled out too since code.py 0.44 (DEV-128): the registry lists
  one stage-1 per chip family and the pass matches it to the module by layout (X035 = layout 3). After an update the power manager enumerates again at `0x7F` and gets
  its usual address back.
- Modules without a driver now keep their address reserved in the saved state, like the PicoHub,
  so after a Pico reboot no newcomer can be given an address that is still in use.
- Test: `tools/test_picohub.py` (host, tier S, a fake power manager speaking the command map).

### Third-party Qwiic / Stemma QT boards (DEV-248)

Products can use some popular third-party boards next to noknok modules. **Plug them in with the
brain off**: at boot the Conductor scans each bus and gives noknok modules only addresses where
nothing answers (DEV-119). Hot-plug is not supported. Needs noknok.py 1.30+ (bus clear, DEV-245).

```python
from noknok import Conductor
import noknok_thirdparty as tp

c = Conductor()
c.enumerate()                  # noknok modules first
tp.attach(c)                   # then identify the boards: c.veml7700, c.tmp102, ... (lists, maybe empty)
tp.assign(c, "soldered_pir", "A", 0x30)   # name a board without an ID (see "Boards without an ID")

light = c.veml7700[0]          # keep the object: it sets the chip up again after a power loss
light.lux                      # None on an I2C hiccup, like noknok modules
for m in c.thirdparty:         # or all boards with a generic read() -> dict
    print(m.TYPE, m.read())
c.unknown_devices              # answered but not identified; .candidates = types the user can assign
tp.pullup_warnings(c)          # e.g. "cut the I2C pull-up jumper on the TMP102"
c.thirdparty_rows              # compact rows for the app's status reply (cached by attach)
tp.remember("A", 0x30, type="soldered_pir")   # what the app saves (Store); attach() applies it
```

| Type | Board | Address | Identified by | Reads |
|---|---|---|---|---|
| `veml7700` | Adafruit 4162 light | 0x10 | ID register | `lux`, `white` |
| `tmp102` | SparkFun SEN-16304 temperature | 0x48-0x4B | register fingerprint | `temperature` (°C) |
| `lsm6dsox` | Adafruit 4438 motion | 0x6A / 0x6B | WHO_AM_I | `acceleration` (m/s²), `gyro` (dps), `temperature` |
| `ads1115` | Adafruit 1085 / generic 4-channel ADC | 0x48-0x4B | register fingerprint | `a0`-`a3` (V) |
| `msa311` | Adafruit 5309 / generic accelerometer | 0x62 | PART_ID | `acceleration` (m/s²) |
| `ssd1306` | Adafruit 4440 0.91" OLED and compatibles | 0x3C / 0x3D | status byte (family) | `display`; `text()`, `show()` |
| `soldered_pir` | Soldered PIR with easyC | 0x30-0x37 | none: manifest, app or `tp.assign()` | `motion` |

**Boards without an ID** (`noknok_thirdparty` 0.4.0 + `noknok_install` 1.1.0, DEV-367): when the product's manifest gives
the board a fixed `address`, the install keeps it in the product record and `attach()` names the board itself, on either
bus (`confidence: "manifest"`). Order per address: the name the user saved in the app, the chip's own ID, the manifest. A
product installed before this change, or with a `script_url` only, has no addresses in its record: there the app or
`tp.assign()` names the board, as before. Installing the product again adds them.

RAM (`.mpy`, 18 Nov 2026): core 6.4 KB; each driver 1.0-2.3 KB, loaded only when its chip is
present; all 7 boards 20.9 KB. Two identical chips on one address cannot be told apart (move one
to the other bus or use its address jumper); a driver whose chip stops answering returns None.
Add a driver: a `noknok_tp_<type>.py` with a `ThirdPartyModule` subclass (`identify()` read-only,
`setup()`, `verify()`, `read()`) and one `REGISTRY` line in the core.

**From the app (code.py 0.50, DEV-249):** `status` lists the boards next to the noknok modules
(`thirdparty: true`), and the ops `thirdparty.assign` / `.set` / `.forget` / `.check` name a
board, set the OLED height, undo it, and run the pull-up check. The namings are saved in the
Store (key `thirdparty`, never a file), applied by `attach()` at every boot and wiped by a factory
reset (noknok.py 1.31). **Import rule:** only a product whose manifest lists a third-party board
imports `noknok_thirdparty`; `code.py` never does, and the ops answer `no library` for every
other product. Op reference: [docs/provisioning-http-api.md](docs/provisioning-http-api.md).

### Data feeds (`noknok_feeds`)

A product that shows public data (the next buses of a stop, the weather, the electricity price) imports
`noknok_feeds`; it never opens a socket itself (the poc validator rejects `socketpool`, `ssl`, `adafruit_requests`
in a product). The providers are a fixed, reviewed list, every request asks the API for only the fields it needs
(a Swiss stationboard is 25 KB unfiltered, 2.5 KB for 15 departures with the field filter), answers over
`MAX_BYTES` (6 KB) are refused, a request is refused below `MIN_FREE` (50 KB) free heap, a failed fetch keeps the last
good data and retries with a backoff, and `poll()` never raises. One blocking request at a time.

```python
import noknok_feeds as nf
feeds = nf.attach(c)
feeds.add("deps", nf.departures, every=30, station="Bern, Bahnhof", limit=15)
while True:
    if feeds.poll():                    # at most one due feed per call
        draw(feeds.get("deps"))         # last good data, None before the first success
    c.sleep(0.05)
```

Providers: `departures(station, limit)`, `weather(place, hours)` (+ `geocode(place)`), `power_price(zone)`. Each result has
`src`, the attribution line the product must show. **What a product can rely on (0.3.1, DEV-281):** a provider returns either
complete data or raises `FeedError` (`poll()` then keeps the last good data and sets `error()`): never `None` where a number belongs.
Weather: `temp` is always a number, `wind` / `rain` / codes default to 0 when the service sends null, an hour without a temperature
is left out and `h` has at least one hour. A malformed answer of any provider is `FeedError("bad data")`; a body that trickles is cut
after 3 x 6 s (`"slow"`); a socket whose answer was not read to the end is closed, not reused. Time helpers: `clock_ok()`, `utc_offset(epoch, std_hours, zone=None)`, `local_hm(epoch, std_hours, zone=None)`: thin wrappers around `noknok_clock` (below; the old code is the fallback on a brain without it).

### Wall clock (`noknok_clock`, code.py 0.72, DEV-296)

One clock for every product and library. The Pico has no battery-backed clock: the RTC runs on UTC once NTP set it at boot.
**It is its own module, never part of `noknok.py`:** in `noknok.py` (1.40) it grew every product's memory and the brain went deaf on
the network after power-up (DEV-337). Only products that import it pay for it (`noknok_clock.mpy`, 2.5 KB).

```python
try:
    import noknok_clock                 # brain-Pico code.py 0.72+
    clk = noknok_clock.clock()          # the one shared clock; also c.clock once imported (after Conductor())
except ImportError:                     # older brain: keep your own fallback (or UTC)
    clk = None
clk.ok                                  # True once NTP set the RTC since power-on
t = clk.local(zone="cet")               # struct_time in local time (tm_hour, tm_min, tm_wday...), None before NTP
h, m = clk.hm(epoch, "us_e")            # (hour, minute) of a UTC epoch in that zone
clk.offset(epoch, "cet")                # seconds to add to UTC (zone + summer time)
```

Zones (`Clock.ZONES`, same ids as the products' `timezone` setting): `utc`, `uk`, `cet`, `eet` (EU summer time), `us_e`,
`us_c`, `us_m`, `us_p` (US summer time), `jp`. **Periodic re-sync:** while a product that uses the clock runs, the brain re-syncs NTP
every 6 h after the boot sync (a failed or missing sync is retried every 15 min, the first try 15 min after the product started), in the
background (see below). It never starts within 30 s of a `noknok_feeds` fetch.
Log line: `[ntp] re-sync done in x.x s (ok n, failed m)`. 
**Without internet the product goes on (DEV-465, code.py 0.126).** After joining a WiFi the brain asks for the time in small steps that never
wait (`noknok_ntp`: four servers, 2 s for each answer). Without an answer it asks again every 5 min until it has the time. Before, the product
stood still for about 27 s: CircuitPython's name lookup blocks for about 7 s per name and `adafruit_ntp` looks up four. Only the boot, before the
product, waits for the time: 6 s at most.

**Rules learned on a real Pico 2 W (bench 20 + 23 Nov 2026; design record in the private architecture repo `flows/data-feeds.md`, decision ADR-013; probe scripts: `tools/bench/feeds_probes/`):** the first connect to an HTTPS server
takes 4-13 s and keeps the app channel dead meanwhile; every server costs 33-70 KB of heap: use ONE server per product, TWO at most; a reconnect
stalls the app ~4 s every minute or two (worst seen 24 s); keep `every` >= 20 s; never close and reopen connections. Host test: `python tools/test_feeds.py`
(real API answers recorded in `tools/fixtures/feeds/`, plus hostile answers and a fake `adafruit_requests` for the body read). The products are
also swept with random network failures in poc `tools/sim/test_fuzz_products.py`.

### Required CircuitPython libs (/lib)
- `adafruit_httpserver/`
- `adafruit_requests.mpy`
- `adafruit_connection_manager.mpy`

### Precompiled libraries (.mpy)

The Pico compiles every imported `.py` in RAM. `noknok.py` is ~190 KB of source; its parse
tree needs large *contiguous* heap blocks, and on 2 Oct 2026 it no longer fit: `code.py` died
at `import noknok` with a MemoryError while 325 KB were free (the network libraries loaded
first had fragmented the heap) and the brain never started its setup AP. A `.mpy` is already
compiled — `noknok.py` 184 KB → `noknok.mpy` 45 KB — so it loads with a fraction of the RAM.

- Build: `tools/build_mpy.ps1` → `C:\Users\chris\noknok\pico-deploy\mpy\` (`noknok`,
  `noknok_board`, `noknok_rpc`, `noknok_usb`, `module_flasher`, `noknok_fetch`, `noknok_main`, and the DEV-248
  `noknok_thirdparty` + `noknok_tp_*`). `code.py` and `boot.py` stay `.py`.
- **`code.py` is a stub** (DEV-283, code 0.52): it only does `import noknok_main` and calls
  `noknok_main.main()`. CircuitPython compiles `code.py` from source at every boot; near 170 KB
  that compile left the brain joined to WiFi but deaf (no ARP / ping / HTTP). The program lives
  in `software/noknok_main.py` and ships as `noknok_main.mpy`. Never add code to `code.py`;
  `CODE_VERSION` (what `hello` reports as `code`) is in `noknok_main.py`.
- **The Pico 2 W brain runs CircuitPython 11.0.0; the ESP32-S3 two-slot image is built on 11.0.1** (DEV-445). (Launch pin DEV-357; Pico images built with
  `tools/image/build_brain_uf2.py`, whose `CP_DEFAULT` is the pin). Brains still on 10.3.1 keep
  working: same flash layout, the Store survives the upgrade.
- **`mpy-cross` must match the Pico's CircuitPython version** (11.0.0 → mpy v6.3). Official
  builds: `adafruit-circuit-python.s3.amazonaws.com` → `bin/mpy-cross/`. Upgrading
  CircuitPython means rebuilding when the mpy version changes. 11.0.0 and 10.3.1 are both
  mpy v6.3 and their mpy-cross output for the brain libraries is byte-identical (DEV-357),
  so the same `.mpy` files load on both.
- **On the Pico, a `.py` wins over a `.mpy` of the same name** — never leave both.
- The repo holds only the sources; `.mpy` files are build output. The factory image (DEV-38)
  carries the `.mpy` set.
- Safety net: `code.py` imports `noknok` first, while the heap is still unfragmented.

### Flash / test
1. Build the `.mpy` set (above). Copy `boot.py` + `settings.toml` + `code.py` (the stub) + the
   `.mpy` files (incl. `noknok_main.mpy`) + the libs to the Pico. On a fresh CircuitPython (no `boot.py` yet) the
   CIRCUITPY drive is visible — drag and drop. Afterwards the drive is hidden: push files over
   the REPL (`tools/pico.py put`, Thonny) or set `NOKNOK_USB_DRIVE = 1` first. If the drive
   is visible *and* you need the program to write (the drive stayed visible by mistake), mount
   it on the bench Pi and copy there.
   Write `.py` files **without a BOM** — CircuitPython errors on a leading byte-order mark.
2. **Power-cycle** the Pico (the radio is not reset by a soft reboot; a power cycle also returns
   the I2C modules to their `0x7F` staging address).
3. Join `noknok-setup-xxxx`, use the noknok app: choose a product and enter the WiFi credentials.
4. Watch the live serial console, or — to have `log.txt` written on the Pico — first create an
   empty file named `debug_log` in its root (that marker is the only thing that turns on flash
   logging; the field default is off). Read it over the REPL — the drive is hidden on a
   shipped-configured brain. The event history (`[FW]/[CRASH]/…`) is kept in the Store (not a
   file), whatever the marker says.

**If the serial console goes silent** (no output, Ctrl-C does nothing) while the lamp and the
app keep working: that is a known CircuitPython 10.x USB fault (DEV-172), most often right after a
reset or when a terminal opens the port. Unplug the brain and plug it in again. Since code.py
0.38 / noknok.py 1.24 noknok's own output never waits for the console (DEV-178), so the product
keeps running when it happens; lines written meanwhile are lost (the last 80 stay in the RAM
log). Your own `print()` in a product script still waits: keep it out of the product loop, or
the product stops until the console is read again.

## Bench-flashing modules (bring-up)

`bench_flash.py` puts **application firmware** onto a CH32V003 module that has only the
bootloader on it (a fresh board flashed via SWD with `module-I2C-bootloader`, no app yet). It's
a one-time factory/bench step — customers receive modules already flashed.

**Why it's manual / one module at a time:** a blank module has *no type identity*. The bootloader
is the same code on every buzzer, knob and LED button, so a module waiting in flash mode at `0x7E`
can't tell the Pico what it is — the type only exists once an app is flashed (and reported during
enumeration). And every blank module answers at `0x7E`, so two on the bus at once = address
collision. Hence: connect one module, tell it the type, flash, swap in the next.

### Prerequisites — files on the CIRCUITPY root
| File | From |
|------|------|
| `noknok.mpy` | `tools/build_mpy.ps1` (or `noknok.py` from this folder on a Pico that runs nothing else) |
| `module_flasher.mpy` | `tools/build_mpy.ps1` (or `module_flasher.py`) |
| `bench_flash.py` | this folder |
| `buzzer_firmware.bin` | `module-I2C-buzzer/firmware/bin/` |
| `knob_firmware.bin` | `module-I2C-knob/firmware/bin/` |
| `keyboard_firmware.bin` | `module-I2C-ledbutton/firmware/bin/` (this is the LED button — note the legacy name) |

Copy the `.py` files **without a BOM** (use Thonny or plain file copy, not
`Set-Content -Encoding utf8`). The `.bin` files are the **offset-linked application images**
(`make build` output, linked at `0x1000`) — *not* full-flash images. They are open-source and
also published on each module repo's GitHub Releases.

### Steps
1. Connect **one** module to the Pico's I2C bus (PicoHub). It can be blank or already running an app.
2. In Thonny's REPL: `import bench_flash`
3. Pick the module type from the menu (`1` buzzer / `2` knob / `3` led_button).
4. It flashes over I2C (with a live `%` progress print), boots the app, then re-enumerates to
   **confirm** the module came up as the expected type and prints its UID.
5. Swap in the next module and press Enter; type `q` at the menu to stop.

The flash is CRC-verified by the bootloader and the validity marker is only written on a full,
correct flash — so a failed or interrupted flash never bricks the module; it simply stays in the
bootloader at `0x7E`, ready to retry. SWD (the 5-pin header) remains the unbrickable fallback.
Full bootloader design is in Confluence: *Software Development → I²C Module Bootloader — Design & Process*.

---

## License

- Code: MIT — see [LICENSE](LICENSE).

---

## Safety & Liability

noknok hardware is an electronic device and a DIY/maker kit. You assemble, modify, flash, power, and operate it at your own risk, and it is provided as is, without warranty. See the full notice: [License, Safety & Liability](https://buildwithnoknok.github.io/safety-and-license/).
