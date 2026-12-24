<!--
SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
SPDX-License-Identifier: CC-BY-SA-4.0
-->

# ESP32-S3 brain test rig (DEV-326)

Drive an ESP32-S3 brain from a Linux bench host **without anyone's hands**: console and logs, real power
cuts, BLE setup with the setup code (PoP) read from a file, and Wi-Fi on an open test network. Site-specific
facts (host, plug, port, MAC, network) live in the bench notes, not here.

## Wiring

| What | How |
|---|---|
| Console | 3.3 V USB-UART adapter on the host: adapter RX to S3 **GPIO43** (TX), adapter TX to **GPIO44** (RX), GND to GND. **Do NOT connect the adapter's VCC**: the adapter stays powered by the host, so it keeps logging through a power cut, and the cut is real. 115200 baud. The DevKitC has one on board (its "UART" USB port): use a DATA-ONLY cable there (5 V contact taped, GND kept), or the host powers the board and a cut is not a cut. **But that on-board CH340 is powered by the board** (measured 6 Dec 2026): its port vanishes with every cut, and the first open after it comes back resets the S3 once (auto-reset circuit). It is fine for the REPL and logs between cuts, not for watching a cut: `s3_cut.py` stops with RESULT SETUP. To log through cuts on the DevKitC, add a host-powered adapter that only LISTENS: adapter RX to GPIO43, GND to GND, adapter TX and VCC not connected (the on-board CH340 already drives GPIO44). |
| USB host | S3 USB (the Zero's USB-C, the DevKitC's "USB/OTG" port) to the upstream port of a **self-powered** hub; LEDs 16x on the hub. The CircuitPython build must be a host build with the REPL on UART0. |
| Power | The S3 (5 V pin) and the hub's power supply hang on ONE switchable Shelly plug, so one cut powers down the whole rig at once. On agent-hq that plug is `S3Power` (DEV-326, 6 Dec 2026). |
| BLE | The host's Bluetooth adapter (bluez), within a few metres of the S3. |
| Wi-Fi | Open test network (no password), with the S3's Wi-Fi MAC on its allow-list. |

## Host setup (once)

1. Python venv with `bleak`, `cryptography`, `pyserial` (`python3 -m venv --system-site-packages ~/s3rig/venv`,
   then `pip install bleak cryptography pyserial`); `bluez` installed and the adapter powered (`bluetoothctl show`).
2. Copy `tools/pico.py`, `tools/bench/rig/shelly.py` and this folder with the same relative paths.
3. `~/.config/noknok/s3rig.json` (nothing secret in it):
   `{"port": "/dev/serial/by-id/<adapter>", "plug": "Test1", "ble_prefix": "noknok-setup", "ssid": "<open test SSID>", "pop_file": "~/.bench-ble-code", "board": "s3-devkitc", "mac": "<S3 wifi mac>"}`
   Optional `"log_port": "/dev/serial/by-path/<listen-only adapter>"`: capture, wait and `s3_cut.py` then listen there (logs run through a cut); the REPL stays on `"port"`. Two CH340s share one by-id name, so use by-path names when both are plugged in.
4. Setup code (D-017): ONE standard bench code for all rigs in `~/.bench-ble-code` (mode 600, like `~/.bench-wifi`):
   never in a repo, chat, log or ticket, never on a product or customer unit. On agent-hq it exists; on a new
   bench host copy that file (keep mode 600) - `s3_pop.py init` only creates one where none exists at all.
   `s3_ble_setup.py` writes it into the brain (`NOKNOK_BLE_POP`, the setting a label code uses, brain-Pico PR #4)
   before EVERY run and restarts code.py (`--no-install` skips it); `s3_pop.py install` does the same by hand.

### Windows BLE host (the bench host has no BLE yet)

`s3_ble_setup.py` also runs on a Windows PC with a Bluetooth LE adapter (bleak uses WinRT; proven 7 Dec 2026,
DEV-274, Intel adapter, brain on the agent-hq rig, RSSI about -67 dBm). The console stays on the bench host.

1. `python -m venv %USERPROFILE%\s3rig\venv`, then `...\venv\Scripts\python -m pip install bleak cryptography`.
2. Copy the bench code file from the bench host with `scp` (never print it) to `%USERPROFILE%\.bench-ble-code` and
   lock it to your user (Windows has no mode 600; the script skips the mode check on Windows):
   `icacls "$env:USERPROFILE\.bench-ble-code" /inheritance:r /grant:r "${env:USERNAME}:(R,W)"`.
3. `$env:S3RIG_POP_FILE = "$env:USERPROFILE\.bench-ble-code"` (wins over `pop_file` in `s3rig.json`).
4. Write the code into the brain on the bench host (`s3_pop.py install`, `PICO_PORT=<brain console>`), then on
   Windows always run with `--no-install`, e.g. `python s3_ble_setup.py check --no-install --prefix noknok-setup-bf0c`.

**One command from the Windows PC (`s3_pc_run.ps1`):** with the rig reserved under your name on the bench host
and ssh key login to it, `pwsh s3_pc_run.ps1 -BenchHost agents@<bench host> -Who <reservation>` runs everything
without hands: `setup` (bench host: factory-reset the setup data, write the bench code, wait for `setup routes`),
`ble` (this PC: `check`, `wrongpop`, `provision`; the join is checked on the bench host's log adapter), `cut`
(`s3_cut.py`, then `Connected` again from the Store) and `restore` (`s3_pop.py remove`: the brain goes back to the
app's default code, which tablet runs need). `-Steps ble -BleModes check` runs one part only. The script never reads
the code itself; it refuses (exit 2) when the rig is not reserved by `-Who` or when the code file's ACL lets other
users read it. One `STEP` line per part and a final `RESULT`; logs in `%USERPROFILE%\s3rig\runs\<stamp>\` and on the bench host `~/runs/s3/pcrun_<stamp>_*.log`. Only ONE board may advertise `noknok-setup` during a run.

## Console keeper (DEV-350): open the DevKit console without resetting the S3

On the DevKitC the on-board CH340 drives EN and IO0 with DTR/RTS. The Linux `ch341` driver raises DTR **and** RTS on
every open, and DTR=1/RTS=1 holds this S3 in reset until the program lowers them again. No host setting avoids that
pulse (pyserial `dtr=False` / `rts=False` before or after `open()`, in either order, `stty -hupcl`, an O_NONBLOCK raw
open: all measured 9 Dec 2026): 19 of 20 plain opens printed the ROM banner `rst:0x1`. It made `T-BRAIN-102` pass
only 3 of 7 rounds, because the REPL entry of `pico.py` then raced the S3's own boot.

The fix is to open the CH340 **once**. `s3_console_keeper.py` holds it (lowering RTS first, then DTR, which boots the
S3 once), copies bytes to and from a pty and links it as `~/s3rig/console`. Every client opens the pty, which has no
modem lines: `pico.py`, `s3_console.py`, `s3_pop.py`, the app-flow runner's `brain_reset`. When the S3 loses power the
CH340 vanishes; the keeper waits for it, reopens and releases the lines again (one extra reset while the S3 is still
booting after power-on, harmless). The pty stays, so clients need no change after a cut.

```
# s3rig.json: console_device = the CH340 by-path name (what `port` was), port = the keeper's link
{"console_device": "/dev/serial/by-path/pci-0000:00:14.0-usb-0:4:1.0-port0", "port": "/home/agents/s3rig/console", ...}
mkdir -p ~/.config/systemd/user && cp s3-console-keeper.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now s3-console-keeper
```

Rig profiles of the app-flow runner that name the console (`PICO_SERIAL`) use the same link (`pico.py` takes any
absolute `PICO_SERIAL` path as the port; `s3_pc_run.ps1` and `s3_pop.py` accept any existing absolute path, not only
`/dev/...`). The keeper also publishes `~/s3rig/console-log`, a listen-only copy of the output: `capture`, `wait`
and `s3_cut.py` listen there when no `log_port` adapter is plugged in, because two programs reading ONE pty steal
bytes from each other. A REPL session no longer resets the S3 as a side effect, so a tool that needs code.py running
again must say so (`pico.py reset` = soft reboot; `s3_pop.py` does it). Check:
`s3_console.py opentest 20` = 20 opens, `RESULT PASS 0 of 20 opens reset the S3`. Measured 9 Dec 2026: 20 of 20
`pico.py exec` calls through the keeper with `supervisor.ticks_ms()` rising every time (no reset), 20 of 20 `opentest`
opens clean, and the keeper came back by itself after an `S3Power` cut. Do not open the CH340's by-path name directly
while the keeper runs: that open pulses EN again. The listen-only `log_port` adapter (no DTR/RTS wired) is not affected.

## Use (reserve the rig first)

| Task | Command (`V=~/s3rig/venv/bin/python`) | Verdict |
|---|---|---|
| Preflight | `$V s3_check.py [--ble]` | `RESULT READY` |
| Brain's Wi-Fi MAC | `$V s3_console.py mac` | `RESULT mac aa:bb:...` |
| Log capture | `$V s3_console.py capture 120 --out ~/runs/s3/x.log` | time-stamped lines |
| Wait for a log line | `$V s3_console.py wait "Connected" --timeout 120` | exit 0 = seen |
| REPL (run / exec / put / reset) | `PICO_PORT=<port> python3 tools/pico.py ...` | as on a Pico |
| Power cut | `$V s3_cut.py --off 5 --capture 90` | PASS = ROM `rst:0x1 (POWERON` + code.py banner. With the DevKitC's on-board UART chip the port disappears with the power: the script re-opens it and takes `cpu.reset_reason == POWER_ON` as the proof instead |
| BLE session only | `$V s3_ble_setup.py check` | PASS = encrypted hello with the file's code |
| Wrong code refused | `$V s3_ble_setup.py wrongpop` | PASS = refused |
| BLE setup | `$V s3_ble_setup.py provision` then `s3_console.py wait "Connected"` | provision accepted + join seen |
| BLE session soak (DEV-301) | `$V ble_session_soak.py 320 soak.csv --prefix noknok-setup-xxxx` (bench code already installed: `s3_pop.py install`; runs on the Windows BLE host too) | PASS = >= 99 % sessions ok, no 3 failures in a row, last 10 ok; prints the `session.start` median |
| hashlib leak (DEV-301) | `PICO_PORT=<console> python3 tools/pico.py run tools/bench/s3rig/hashlib_leak_check.py` (runs on the brain) | `RESULT hashlib leak PASS` = 15000 hash objects, BLE advertises afterwards |

Every script prints one `RESULT` line and exits 0 PASS / 1 FAIL / 2 rig problem (missing adapter, file, plug).
The app's hotspot path on the S3 runs through the app-flow runner with a rig profile whose `serial` is the
console port path (`pico.py` accepts a `/dev/...` path as `PICO_SERIAL`).
| USB hot-plug, no hands (DEV-319) | `PICO_PORT=<console> python3 pico.py run s3_usb_hotplug_sim.py 300` (runs on the brain) | N cycles: gone <1 s, back <= 1 s after CMD_BOOT, stats; device-side detach, VBUS stays on |

## CircuitPython size per module (DEV-222, D-045)

`cp_trim_builds.sh` (agent-hq, next to `cp_mapsize.py` in `~/dev222/size`) builds the Zero image once per module
group or setting trim from unchanged upstream source (make flags; sdkconfig trims through a temporary board-folder
copy) and writes `results.txt` (image bytes per variant). `cp_mapsize.py firmware.elf.map` splits one image by
module/IDF library. 11.0.0 results (16 Dec 2026): stock 1968 KB, all unused groups off 1357 KB; the table is in
decision D-045 / Jira DEV-222. Couplings: web workflow needs displayio, espcamera needs displayio, usb_host needs the
USB keyboard workflow, NimBLE central/observer off does not link.

## Two slots + automatic fallback on the 4 MB S3-Zero (DEV-222 S5, ADR-009)

**The product build has replaced this spike:** `tools/cpbuild/build_s3.sh` (image), `s3_slots.py` (switch / no confirm /
hang / confirm, program from the image, read-only drive), `s3_update.py` (a real release over WiFi, also at night), `s3_night.py` (old files, empty drive, night update of the
product) and `s3_recovery.sh` (erased chip, keep, restore). They need only the console: `PICO_PORT=... python3 s3_slots.py IMAGES http://<this host>:8099`. The rest of this section is the history.

Throwaway spike tooling in `dev222_s5/` (not product code; the real patch is DEV-224). Results: Jira DEV-222.

- **Build** (`pi4_build_s5.sh`, any host with the CP 11.0.0 espressif tree): the D-045 launch set (same flags as the
  1410 KB build) + `CIRCUITPY_DUALBANK=1` (make line; mpconfigport.mk forces 0 for 4 MB) + our table
  `partitions-s5.csv` (nvs 20K, otadata 8K, ota_0 1856K, ota_1 1856K, user_fs 320K) +
  `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y` + `s5_patch.py`, which adds `dualbank.confirm()`
  (esp_ota_mark_app_valid_cancel_rollback), `dualbank.info()` (running/boot/last-invalid slot, version, OTA state)
  and `dualbank._cuttest(ms, mode)` (RTC-watchdog hardware reset `ms` after starting one switch / a toggle loop;
  mode bit 2 = SYSTEM reset + ROM force-download so otadata can be dumped as the cut left it). The script restores
  the upstream source afterwards. App image 1385440 bytes (1353 KB) incl. dualbank.
- **Host side** (`zs.py`, `s5run.py`, Windows, Zero on a CH340 UART adapter, COM port in `zs.py`, 115200 only):
  no auto-reset wiring needed: `zs.py dl` enters ROM download mode from CircuitPython
  (`microcontroller.on_next_reset(RunMode.BOOTLOADER)`), esptool then runs with `--before no-reset --after watchdog-reset`.
  `mkvariant.py` makes copies of one build that differ only in the app version (CP refuses an image with the running
  or the last-failed version), checksum + SHA-256 recomputed; `corrupt` flips one byte without fixing them.
  `chain1.sh` = update tests, `cutsweep.py 0|1` = cut sweeps, `finesweep.py FROM TO STEP` = cut sweep with otadata
  forensics (primes both otadata sectors before every cut).
- **Trap (cost a stuck board, recovered):** an RTC-watchdog SYSTEM reset leaves the RTC watchdog armed and the
  force-download bit set, so the ROM loops in download mode every ~80 ms and esptool cannot sync. `unstick.py` blasts
  SYNC + WRITE_REG (RWDT unlock/off) until one burst lands; then `esptool write-mem 0x6000812C 0` (RTC_CNTL_OPTION1)
  with `--after watchdog-reset`.
- Streaming a 1.35 MB image through the raw REPL takes ~400 s at 115200 (base64, 4 KB chunks); the product streams
  over WiFi instead.
