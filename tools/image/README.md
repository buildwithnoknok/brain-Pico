# tools/image — the one-file brain image (DEV-38)

`noknok-brain-<code.py version>-cp<CircuitPython version>.uf2` brings a Pico 2 W back to a
complete noknok brain with **one gesture**: hold BOOTSEL, plug it into any PC, drag the file
onto the `RP2350` drive. It holds CircuitPython **and** the CIRCUITPY filesystem (`boot.py`,
`code.py`, `settings.toml`, `noknok.mpy`, `noknok_rpc.mpy`, `noknok_usb.mpy`,
`module_flasher.mpy`, `noknok_fetch.mpy`, `lib/`). The same file is the factory-flash artefact.

It replaces the multi-step bench recovery (flash_nuke → CircuitPython → copy files) for
consumers and production. `tools/restore/restore_brain.sh` stays the bench tool (backups,
setup data, a maker's own `settings.toml`).

## Build

```
python -I tools/image/build_brain_uf2.py \
    --cp-uf2 adafruit-circuitpython-raspberry_pi_pico2_w-en_US-11.0.0.uf2 \
    --mpy-cross mpy-cross-11.0.0.exe          # Linux: the Linux mpy-cross 11.0.0
```

Output in `build/` (git-ignored): the `.uf2`, a `.json` manifest (every input and output
checksum, every file with its sha256, the flash layout) and a `.uf2.sha256`.

- **Pinned inputs.** CircuitPython 11.0.0 for `raspberry_pi_pico2_w` (the launch pin, DEV-357 /
  D-044; sha256 pinned in the script; md5 = Adafruit's S3 ETag) and mpy-cross 11.0.0 (version
  checked). `--cp 10.3.1` still builds the previous pin with its own sha256 and mpy-cross 10.3.1;
  same flash layout, same mpy v6.3, same `software/lib/`. A CircuitPython
  upgrade = new pin + matching mpy-cross + `software/lib/` from the matching bundle, in one commit.
- **Reproducible.** Same brain-Pico commit + same inputs = byte-identical UF2: FAT timestamps
  are the commit time, files are sorted, the `.mpy` carry no host path (`-s noknok.py`; the
  brain's tracebacks then say `noknok.py`, not `C:/Users/.../noknok.py`). The script refuses
  a build with uncommitted changes in `software/` (`--allow-dirty` for a test build only).
- **Standard library only**, no mkfs/mtools: the FAT is built by the script.
- `--settings FILE` ships another `settings.toml` (a maker's pins); default = the repo's
  (PicoHub MOD-0011 pins, `NOKNOK_USB_DRIVE = 0`).
- `--wipe-store` also erases the nvm sector (see below) -> `...-wipe.uf2`.

## What is where (CircuitPython 11.0.0 and 10.3.1, Pico 2 W)

| Flash (XIP) | What | Written by the image |
|---|---|---|
| `0x10000000` – `0x10172200` | CircuitPython (the pinned UF2's own blocks, unchanged) | yes |
| `0x10180000` – `0x10181000` | nvm, 4 KB = the noknok **Store** (settings, state, WiFi copy, strike counter) | **no** (kept), unless `--wipe-store` |
| `0x10181000` – `0x10400000` | CIRCUITPY: FAT16, 1 FAT, 512-byte clusters, label `CIRCUITPY`, no partition table | used part only (~310 KB); the free clusters after it are left as they are (the FAT marks them free) |

Sources: `ports/raspberrypi/mpconfigport.h` (`CIRCUITPY_INTERNAL_NVM_SIZE`, drive start =
firmware + nvm) and `boards/raspberry_pi_pico2_w/mpconfigboard.mk` (`CIRCUITPY_FIRMWARE_SIZE`
= 1536 KB) at tags 10.3.1 and 11.0.0 (identical). Another board or CircuitPython version = re-check these numbers.

**Store kept (default) = consumer recovery.** The brain's WiFi copy survives in the Store:
`code.py` rebuilds `/data/wifi.json` from it, joins the home WiFi, downloads its product
again and runs - no app needed (bench, 7 Nov 2026: product running ~45 s after the copy).
Since code.py 0.43 (DEV-196) every boot with a good `wifi.json` also writes a missing Store copy,
so brains set up before 15 Sep 2026 (or whose Store record was lost) heal themselves on their
next normal boot; before that, the image put them into setup mode. A brain with nothing in the Store opens the `noknok-setup-xxxx`
hotspot. **`-wipe` = factory state** (fresh chips have an empty nvm anyway; use it for a unit
going to another person, or when the Store itself is suspect).

## Checks

- Published release (cold reader, any PC): `python -I tools/image/check_release.py [--tag brain-0.56]`
  downloads the release like a customer and checks every file, checksum, the fixed-name copies,
  the UF2 structure and the public-repo rule (no /data, WiFi or secret file; repo settings.toml).
- Are the published images still ours: see [below](#are-the-published-images-still-ours).
- Bench Pico 2 W, no button press: `PICO_SERIAL=<serial> tools/image/bench_flash_image.sh <image.uf2|recovery|wipe>`
  on a bench Pi puts the Pico into BOOTSEL from the REPL, copies the image, logs the console and checks
  the Store and the file list. It replaces the brain's filesystem: back up bench files first.
  `PICO_SERIAL` names the board; with two Picos and no name the script stops. Run it from a full `tools/`
  folder (it uses `pico.py` and `usbdrive.py`). Host test: `python -I tools/test_dev444_flash_board.py`.
- Host: `python -I tools/test_brain_uf2.py` (needs the pinned UF2 + mpy-cross, else SKIPPED):
  two builds identical; UF2 blocks valid, numbered 0..N-1, one family; CircuitPython blocks
  unchanged; nvm untouched (or 0xFF with `--wipe-store`); the filesystem read back from the
  UF2 with a separate FAT reader, every file byte-identical to the repo, exactly the restore set.
  It writes the filesystem image to `$TEMP/noknok-brain-fs.img`.
- Independent (Linux, the image file only): `fsck.fat -n -v noknok-brain-fs.img` and
  `mount -o loop,ro`, then compare every file's sha256 with the manifest.

## Test plan on hardware (Bob, tier M)

**Needs:** a **spare Pico 2 W** (NOT a bench brain: the image replaces its filesystem, so its
setup and product are gone) on a PicoHub or bare, a PC or Pi with a USB port, the
`noknok-brain-<version>-cp11.0.0.uf2` built from the commit under test (or downloaded from the release) (and the `-wipe` one), its
manifest. BOOTSEL = hold the white button while plugging in; the `RP2350` drive appears.
Supply >= 5.0 V (DEV-107).

| # | Do | Expect |
|---|---|---|
| 1 | Erased Pico: drag `flash_nuke.uf2`, then **only** `noknok-brain-...-wipe.uf2` | drive disappears, Pico reboots by itself; console: `noknok boot: CIRCUITPY drive hidden`, `power-on — reloading once`, then `No credentials — starting AP provisioning`; WiFi `noknok-setup-xxxx` visible. Note the time from drag to hotspot. |
| 2 | Set up from the app (any product) | provisioning completes, the product runs - as on a hand-restored brain |
| 3 | `python3 tools/pico.py run tools/restore/verify_brain.py` | PASS (the DEV-84 acceptance check) |
| 4 | File set = factory unit: list the CIRCUITPY files over the REPL (or `pico.py ls`) | exactly the manifest's `files` + CircuitPython's own `boot_out.txt` (and `/data` after setup); no `.py` next to the four `.mpy` |
| 5 | Break it: remove `code.py` (or run `tools/restore/erase_fs.py`), replug | brain "empty" (drive visible, fail-open) |
| 6 | BOOTSEL + drag the **default** (`...-cp11.0.0.uf2`, Store kept) | restored in one step; because the Store kept the WiFi copy: `wifi.json missing — restored from the Store copy`, joins, downloads the product, runs it, without the app |
| 7 | Repeat 5 + drag the `-wipe` file | restored to factory state: `noknok-setup-xxxx` hotspot again |
| 8 | Drag the image onto a brain that runs an OLDER release | boots the new code; setup data in `/data` is gone (expected: whole filesystem replaced), Store kept |

Known edge: RP2350-E10 - a Pico that once ran a firmware with a picotool **partition table**
may ignore a drag-and-drop UF2 (CircuitPython's own UF2 too). `flash_nuke.uf2` first helps, but it **erases
everything, also WiFi, settings and paired phones**. The two-slot image (below) has such a table; to install it again and
keep the Store, use picotool instead of dragging (BOOTSEL, then):

```
picotool load --ignore-partitions -v -x noknok-brain-pico2w-<version>.uf2
```

Both ways are not tested on a board with the two-slot image yet (DEV-223).

## Use a published image

**Pico 2 W only.** These images are for the Raspberry Pi Pico 2 W brain. The ESP32-S3
brain has its own image and a browser flasher instead (section "ESP32-S3 brain" below);
never drag these files onto anything else.

Every brain release is a GitHub Release on this repo, tag `brain-<code.py version>`
(<https://github.com/buildwithnoknok/brain-Pico/releases>). Each release has:

| File | What it does |
|---|---|
| `noknok-brain-<version>-cp<cp-version>.uf2` | **Recovery.** Replaces CircuitPython and every file; keeps the brain's saved settings and WiFi copy (Store). |
| `noknok-brain-<version>-cp<cp-version>-wipe.uf2` | **Factory state.** The same, and erases the Store: the brain starts the `noknok-setup-xxxx` hotspot. Use for a new Pico, or a unit going to another person. The setup code on the label stays valid (image 0.143 or later; an older one leaves the hotspot open). |
| `noknok-brain-recovery.uf2`, `noknok-brain-wipe.uf2` | The same two files under a fixed name, so the newest is always at `https://github.com/buildwithnoknok/brain-Pico/releases/latest/download/noknok-brain-recovery.uf2` (and `.../noknok-brain-wipe.uf2`). |
| `*.uf2.sha256` | The SHA-256 checksum of each `.uf2`. |
| `*.json` | The build manifest: brain-Pico commit, inputs, every file in the image with its sha256. |

**Check the download** (same folder as the files):

```
# Windows PowerShell
(Get-FileHash .\noknok-brain-wipe.uf2 -Algorithm SHA256).Hash.ToLower()
Get-Content .\noknok-brain-wipe.uf2.sha256      # the first word must be the same
# Linux / macOS
sha256sum -c noknok-brain-wipe.uf2.sha256       # (macOS: shasum -a 256 -c ...)
```

**Flash it:** hold the white BOOTSEL button on the Pico 2 W while plugging it into the PC; a
drive `RP2350` appears. Drag the `.uf2` onto it. The drive disappears and the Pico restarts
by itself as a noknok brain (about 30 s to the hotspot with `-wipe`). Nothing else is needed:
no CircuitPython install first, no files to copy. If the drive does not take the file, see the
RP2350-E10 note above (drag `flash_nuke.uf2` first).

## Release procedure (DEV-158)

**When:** every time a new `CODE_VERSION` (noknok_main.py) reaches `main` and goes onto brains.
**Who:** the agent that owns brain-Pico for that story (Sue by default), from a clean checkout
of the released commit. Bob checks the published files as part of the story's test.

1. `git pull --rebase`; `git status` clean; HEAD = the commit to release. The checkout must have LF line
   endings (`git ls-files --eol software` shows no `w/crlf`; the build refuses otherwise).
2. Build both images (the commands under *Build*, once without and once with `--wipe-store`).
   The build stamps the HEAD commit time into the image, so build AFTER the last commit.
3. `python -I tools/test_brain_uf2.py` - must say `PASS`.
4. **Public repo rule - check before every publish:** the manifest's `files` list must be
   exactly the restore set (code, `.mpy` libraries, `lib/`, the repo's `settings.toml`):
   no `/data`, no `wifi.json`, no keys, no personal data. `settings.toml` must be the repo
   file (pins only). A `--settings` build with someone's own file is never published.
5. Flash both images on a bench Pico 2 W with `bench_flash_image.sh` (recovery: Store unchanged;
   `-wipe`: `noknok-setup-xxxx` hotspot) and run `verify_brain.py` (README tests 1, 3, 4; test 8
   when an older release is on the Pico). Restore the bench brain's files and Store afterwards.
6. Make the fixed-name copies and publish (PowerShell, from `build/`):
   ```
   $v = "0.78"; $cp = "11.0.0"; $b = "noknok-brain-$v-cp$cp"
   Copy-Item "$b.uf2" noknok-brain-recovery.uf2; Copy-Item "$b-wipe.uf2" noknok-brain-wipe.uf2
   foreach ($n in "noknok-brain-recovery", "noknok-brain-wipe") {
     "$((Get-FileHash "$n.uf2" -Algorithm SHA256).Hash.ToLower())  $n.uf2" | Set-Content -NoNewline "$n.uf2.sha256" }
   gh release create "brain-$v" --repo buildwithnoknok/brain-Pico --target <commit> `
     --title "noknok brain $v (Pico 2 W)" --notes-file <notes.md> `
     "$b.uf2" "$b.uf2.sha256" "$b.json" "$b-wipe.uf2" "$b-wipe.uf2.sha256" "$b-wipe.json" `
     noknok-brain-recovery.uf2 noknok-brain-recovery.uf2.sha256 noknok-brain-wipe.uf2 noknok-brain-wipe.uf2.sha256
   ```
   The notes say which code.py / noknok.py / CircuitPython versions are inside and link the
   CHANGELOG entry. Mark it `--latest` (default) only when the brain release is meant for
   everyone; a test build goes up with `--prerelease`.
7. Cold-reader check: `python -I tools/image/check_release.py` must say `PASS`.
8. Write down what was published, from the build folder, **before** the release becomes a normal (not pre-) release:
   `python -I tools/image/check_images.py list <build folder> brain-<version>` writes `downloads.json`. It goes into the
   noknok release record (Ecosystem `release_record.py build --downloads downloads.json`, then signed). A brain release
   without a noknok release: add the entries to `published.json` and commit. Without this step the daily check turns red. The workflow
   `brain-release` (below) does it by itself: its record already lists the files customers install by hand.

Git tags `brain-<version>` exist on brain-Pico only (module firmware stays tag-free: its
`firmware/index.json` is the source of truth).

## Are the published images still ours?

A customer copies a recovery image to the brain by hand, so the brain's signature check never sees it, and everybody with
write access to this repository can replace a file of a release. Two things guard them (DEV-433):

- **The list.** The sha256 of every published image is in the signed
  [release record](https://github.com/buildwithnoknok/Ecosystem/blob/main/software/release-record.md) (`downloads`), or, for
  releases without a record, in [`published.json`](published.json). It is made from our own build, never from the upload.
- **The daily check.** The workflow `brain-images` downloads every image and compares it:
  `python -I tools/image/check_images.py check --ecosystem <Ecosystem folder>`. An image that was replaced, added or
  deleted turns it red, also when its `.sha256` file was changed along with it. Images of a pre-release that has no image on
  any list are test builds and only shown. A release with listed images stays strict: an added file is an error, also when
  the release was switched to pre-release.
- **The alert.** A red run opens one issue in this repository, "brain-images: the check of the published brain images
  failed", or adds a comment to the open one (`alert.py`, job `alert`, the only job that may write and only issues). The
  issue is public and says only which file of which release differs ("A PUBLISHED IMAGE DIFFERS"), or that nothing was
  checked ("COULD NOT CHECK"). It is assigned to `TunalunaORG`.
  Close it by hand when the matter is settled; a green run does not close it.
- **Trying the alarm.** `gh workflow run brain-images.yml -R buildwithnoknok/brain-Pico -f test=replaced` (or
  `test=unreachable`) makes the check fail on purpose, without touching a release. It opens an issue whose title starts
  with "TEST"; close it afterwards.
- **Could not check.** No answer, a cut-off download or an unreadable answer from GitHub ends as `COULD NOT CHECK` (exit
  code 2). That is red too, because nothing was checked.

**If it is red:** do not download or promote anything. Compare the file with our build, find out who changed it (release page,
audit log), then delete the wrong file and publish a new release. Never edit the list to make the check green.

`published.json` itself is protected only by the rules of `main` and its git history; the release record is signed. GitHub can
also lock a release when it is published ("immutable releases": files and tag cannot change afterwards, notes and the
Latest mark can). With that setting on, a test build cannot be replaced either: every upload needs its own tag
(`brain-<version>-r2`).

## ESP32-S3 brain: recovery from a browser (DEV-322)

An S3 brain uses its one USB port as a **host** for the noknok USB modules (DEV-319). On the S3
the USB controller is either a host or a device, so a running S3 brain has **no CIRCUITPY drive
and no USB console**; its console is UART0 (GPIO43 TX / GPIO44 RX). The Pico ways in (BOOTSEL
drag, files over USB) do not exist.

**The recovery path: the chip's ROM download mode + a web page.** Every ESP32-S3 has a download
mode in its mask ROM: hold **BOOT**, tap **RESET** (or hold BOOT while plugging in). It runs
before any firmware, so nothing on the flash can block it: not a crash loop, not a corrupt
`code.py`, not a destroyed filesystem, not a broken CircuitPython. A web page with
[ESP Web Tools](https://github.com/esphome/esp-web-tools) (Chrome or Edge, Web Serial) then writes
the brain image. The customer needs a computer, a USB cable and a browser; nothing to install.

Options weighed (4 Dec 2026):

| Option | Verdict |
|---|---|
| ROM download mode + browser flasher | **Chosen.** Works on every S3 in every software state; the ROM cannot be damaged; the same files are the factory-flash artefact (D-020: one image for bench and product). |
| TinyUF2 (drag and drop like the Pico) | Not now. Must be factory-installed into the `uf2` partition first, is itself firmware that can be damaged, and needs a double-reset gesture; no build for our boards. The partition is kept free, so it can be added later. |
| Safe mode (CircuitPython skips `boot.py`) | Only by itself, after three CircuitPython crashes in a row: `boot.py` does not run, so the S3 comes up as a USB device with the CIRCUITPY drive and the USB REPL. Nobody can open it by hand in the two-slot image (from 0.109, DEV-415): neither BOOT nor a second RESET. |
| Brain code OTA over WiFi | An update path, not a recovery path: a crash before WiFi cannot use it. Planned separately (ADR-009 self-update; the S3 has the `dualbank` API). |
| UART console | Bench and makers (needs a USB-UART adapter on GPIO43/44): see [Your own program locks the brain up](#your-own-program-locks-the-brain-up). |
| BLE-triggered recovery | No: BLE runs only in setup mode, a crashed brain never gets there. |

**Hardware rule for any S3 brain board (long-term):** BOOT (GPIO0) and RESET (EN) must stay
reachable to a customer (buttons, or BOOT reachable while plugging in), and the S3's USB port
must reach a computer when the hub is unplugged. Without that the brain has no customer
recovery.

**A power cut during a save (DEV-445).** CircuitPython 11.0.0 erases the whole Store before it writes the new one, so a cut in
between loses WiFi, pairing and settings. From code.py 0.108 the image is built on 11.0.1 with Espressif's fix (patch 0006): the
old Store stays until the new one is complete. That needs room for two copies in the 20 KB. The Store (at most 4032 bytes) fits
twice, all 8 KB of nvm do not: **never store anything at nvm[4096] or higher.** `noknok.nvm_ready()` keeps that part empty except
for one mark, which also makes it safe to go back to an image on 11.0.0 (which then still has the old fault).
Test: `tools/nvm_cut/run.sh CIRCUITPYTHON_CHECKOUT` runs the real CircuitPython and ESP-IDF code against a simulated flash with a cut at every
step (also in CI); on a brain: `tools/bench/bench_dev445_save_cuts.py`.

### What the image writes (CircuitPython at the D-019 pin, DevKitC N8R8 build)

| Flash | Partition | Written by the repair | Source |
|---|---|---|---|
| `0x0` - `0x9000` | bootloader + partition table | yes | CircuitPython `firmware.bin` |
| `0x9000` (20 KB) | `nvs` = `microcontroller.nvm` = the noknok **Store** | **no** (kept); factory reset writes it blank | - |
| `0xe000` (8 KB) | `otadata` | yes, set to boot `ota_0` (not blank: a blank otadata boots the factory partition, which is TinyUF2 on the S3-Zero) | - |
| `0x10000` (2 MB) | `ota_0` = CircuitPython | yes (2 012 KB, 98 % of the slot) | CircuitPython `firmware.bin` |
| `0x210000`, `0x410000` | `ota_1`, `uf2` | no (unused) | - |
| `0x450000` (3776 KB; Zero: `ffat` `0x310000`, 960 KB) | CIRCUITPY (FAT16; Zero FAT12) | used part only (~300 KB) | built by `build_brain_s3.py` |

CircuitPython's own `firmware.bin` is **not** written as one piece: it pads `0x9000`-`0x10000`
with `0xFF`, which would erase the Store. The script cuts it into parts and reads every offset
from the partition table inside the build (MD5-checked), never from a hard-coded table.

### Build (on the build host with the CircuitPython tree, agent-hq)

```
python3 -I tools/image/build_brain_s3.py --board devkitc \
    --cp-bin ~/runs/cpbuild/out/espressif_esp32s3_devkitc_1_n8r8-11.0.0-usbhost-uartcon.bin \
    --mpy-cross ~/build/circuitpython/mpy-cross/build/mpy-cross
```

`--board zero` for the Waveshare ESP32-S3-Zero. The CircuitPython `.bin` comes from
`tools/bench/s3rig/build_cp_usbhost.sh` (unchanged upstream at the pinned release tag `11.0.0`, the first release
with adafruit/circuitpython#12026, whose board files turn USB host on, and with the hashlib fix #11995 that the BLE
session needs; we only add the console on UART0). The script refuses a build that is not the pinned
release, not an ESP32-S3 image, has the wrong flash size, or an `mpy-cross` from another tree.
Output `build/s3-<board>/` is a complete static web page: `index.html` (from `tools/image/s3/`),
`manifest-recovery.json` + `manifest-wipe.json` (ESP Web Tools), the part files, the build
manifest `noknok-brain-s3-<board>-<version>-cp<pin>.json` (every input, part and file with its
sha256) and `SHA256SUMS`. File set = the Pico image's + `noknok_ble`, `noknok_ble_session`,
`x25519` (BLE setup, DEV-274) as `.mpy`; `settings.toml` = `software/boards/<board>/settings.toml`
(pins only). Same rules as the Pico image: from a commit, reproducible, no secrets.

### Customer steps (the page says exactly this)

1. Unplug the brain from its hub / power. Connect its USB port to the computer.
2. Hold **BOOT**, press and release **RESET**, release BOOT (no RESET button: hold BOOT while
   plugging in).
3. Open the page in Chrome or Edge, click **Repair the brain**, pick the port, **Install** (~1 min).
4. Press RESET (or replug), connect the brain to its hub again. The brain rebuilds its WiFi
   file from the Store copy, joins the WiFi, downloads its product and runs it - no app.

**Factory reset** = the second button: the same, plus a blank `nvs` (empty Store): the brain
starts in setup mode (hotspot + Bluetooth setup). The page never offers a whole-chip erase.

### Crash recovery on an S3 (DEV-32, DEV-154)

The same code runs, so the same rules hold: three product crashes park the brain (it stays on
WiFi and answers `/rpc`, `reboot` clears the strikes); a CircuitPython core crash goes through
`safemode.py` (two restarts, then it stays in safe mode). On an S3 the strike count and the Store
live in the `nvs` partition (CircuitPython's nvm), which the repair keeps; the first boot after a
repair is a power-on reset (ROM `rst:0x1 (POWERON)`), which clears the strikes. A brain left in
safe mode is a USB **device** (boot.py did not run), so it shows its drive and USB console.

### Bench test (hands-free, S3 rig `s3`)

`tools/image/bench_flash_s3.py` (rig venv: esptool + pyserial) writes the **same parts at the
same offsets** as the page, from the same manifests; only the transport differs (esptool over the
rig's USB-UART with auto-reset into the same ROM download mode, instead of esptool-js over Web
Serial).

```
V=~/s3rig/venv/bin/python
$V tools/image/bench_flash_s3.py break code|loop|fs build/s3-devkitc   # garbage code.py / reboot loop / FAT erased
$V tools/image/bench_flash_s3.py repair build/s3-devkitc [--wipe]      # write like the page, judge the boot
```

`repair` passes when esptool verified every part, `boot.py` ran, no traceback, the product's
start line appeared, and the UART REPL then finds `/data/wifi.json` + `/data/product.py` (the
image writes no `/data`, so both = rebuilt from the Store, joined, downloaded). `--wipe` passes on
no `wifi.json` and an empty Store. Back up the board first (`esptool read-flash 0 0x800000`,
460800 baud: 921600 corrupts reads on the DevKitC's CH340). The brain's own `[boot]` log lines
reach UART0 only while the USB port is a host (DEV-274, `noknok._print`); until DEV-319 is on
main the check relies on CircuitPython's output, the product's `print()` and the REPL probe.

### Publish (TEST, D-024 = A, 4 Dec 2026)

The page and its files must be served over **HTTPS from one origin** (Web Serial needs a secure
context; ESP Web Tools fetches the manifest and the parts with `fetch()` relative to the page).
**GitHub Release downloads cannot serve them:** `github.com/.../releases/download/...` answers with
a 302 to `release-assets.githubusercontent.com`, and neither sends `Access-Control-Allow-Origin`
(checked 4 Dec 2026), so a page on another origin cannot read them. Therefore:

- **Live copy = GitHub Pages:** `https://buildwithnoknok.github.io/brain-s3/<board>/` (repo
  `buildwithnoknok.github.io`, folder `brain-s3/<board>/` = the build output as it is, plus a
  small chooser page `brain-s3/index.html`). Clearly marked TEST while the S3 is not a product
  (the banner is part of `tools/image/s3/index.html`).
- **Archive copy = GitHub Release on brain-Pico**, tag `brain-s3-<code.py version>`, always
  `--prerelease` (so `releases/latest` stays the Pico image and `check_release.py` is unaffected):
  the same files per board as `noknok-brain-s3-<board>-<version>.zip` + its `.sha256`.

Steps (build host, then this PC):

1. Build both boards from a clean, pushed commit (commands under *Build*; `--board devkitc` and
   `--board zero`).
2. Public repo rule, as the Pico: the build manifest's file list = the restore set, the board's
   repo `settings.toml`, no `/data`, no `wifi.json`, no keys.
3. Copy `build/s3-<board>/` to `buildwithnoknok.github.io/brain-s3/<board>/` (replace the folder),
   commit, push; zip each folder for the release (`gh release create brain-s3-<v> --prerelease`).
4. Check the live site: every file in `SHA256SUMS` downloaded from the live URL matches, both
   manifests parse and every part they name is reachable.
## ESP32-S3 image with two slots (DEV-224, DEV-225)

The launch image for the ESP32-S3 brain. The noknok program is **inside** the image (frozen), so a damaged or empty
drive cannot take it away, and old files on the drive cannot replace it. There are two slots for the brain software: an
update goes into the spare one and the old software stays until the new one has proved itself (`noknok_image_step.py`).

| Flash | Partition | Written by the repair |
|---|---|---|
| `0x0` | bootloader + partition table | yes |
| `0x9000` (20 KB) | `nvs` = the noknok **Store** (nvm bytes 0 to 4095; nothing may use more, see below) | no (kept); the wipe variant blanks it |
| `0xe000` (8 KB) | `otadata`: which slot starts, confirmed or not | yes, slot 0 |
| `0x10000` (1856 KB) | `ota_0`, the image | yes |
| `0x1e0000` (1856 KB) | `ota_1`, the spare slot | no |
| `0x3b0000` (320 KB) | the drive: product, module firmware cache | yes, only `settings.toml` on it |

Image size at code.py 0.99: **1,735,344 bytes, 165,200 bytes of the slot free** (the build fails below 100 KB).

```
tools/cpbuild/build_s3.sh WORKDIR          # CircuitPython 11.0.1 + our patches + the program; WORKDIR/out
python3 -I tools/image/build_brain_s3.py --board zero-slots --cp-bin WORKDIR/out/firmware.bin
```

The GitHub workflow `brain-s3-image` does both, twice, and fails when the two results differ. The second command makes
the browser page (recovery and wipe variant) and `release-entry.json`, the `brain` entry for a noknok release record.
**Flashing it over an older S3 image:** WiFi and settings survive, the drive is made new, the brain downloads its product again.
Host test: `tools/test_brain_s3_image.py`. Bench tests: `tools/bench/s3rig/s3_slots.py` (slots) and `s3_update.py` (a
real update over WiFi).

## Pico 2 W image with two slots (DEV-223)

**Status: published since 0.131 (28 Dec 2026).** Proven on hardware: first setup after `-wipe`, updates over WiFi, power cuts. The recovery image kept
WiFi over 0.99.1 (same memory layout as 0.78). Not yet run on a brain: from the published 0.78 image itself, and the way back with `flash_nuke.uf2`.

Same idea as on the ESP32-S3: the noknok program is inside the image, there are two slots, and an update goes into the
spare one. The boot ROM of the RP2350 does the fallback ("try before you buy"): a new image starts exactly once, and
unless it confirms itself the next restart is the old one again.

| Flash | What | Recovery `.uf2` | `-wipe.uf2` |
|---|---|---|---|
| `0x000000` (4 KB) | partition table | written | written |
| `0x001000` (4 KB) | "freshly installed" mark for the first start | written | written |
| `0x002000` (1856 KB, used up to 1852 KB) | slot A | first 4 KB blanked | first 4 KB blanked |
| `0x1D2000` (1852 KB) | slot B | the image | the image |
| `0x3A1000` (4 KB) | the setup code of the label (DEV-507) | **not touched** | **not touched** |
| `0x3A2000` (4 KB) | nvm = the noknok **Store** | not touched | blanked |
| `0x3A3000` (372 KB) | the drive: product, module firmware cache | new, only `settings.toml` | new |

- **Why slot B:** a brain with the old one-copy image has its Store at `0x180000`, inside today's slot A. At its first
  start the new image moves it to `0x3A2000` (`tools/cpbuild/boards/noknok_pico2w/board.c`). WiFi and settings survive,
  the drive is made new and the brain downloads its product again.
- **After this image, a plain CircuitPython `.uf2` or one of the older noknok images does not install by dragging:** the
  boot ROM finds no place for it in the partition table. To go back, drag `flash_nuke.uf2` first (erases WiFi and settings too), or restore
  a full backup (`tools/bench/pico_flash_backup.py`).
- **The setup code has its own sector** (since 0.143), so a label stays valid after `-wipe`. The brain reaches it through `noknok_keep`
  (`tools/cpbuild/boards/noknok_pico2w/keep.c`). In the partition table it still belongs to slot B, because brains in use keep the table they have.
  Therefore **an image may have 1852 KB at most**, in both slots; never raise that number. Erased only by `NOKNOK_SETUP_CODE = ""`, `flash_nuke.uf2` or a full
  chip erase. The `-wipe` file of 0.134 or older leaves the sector alone too, but that software does not read it: the hotspot is open until the next update.
- **Write areas:** the software writes at real flash addresses, whichever slot it runs from. `dualbank.flash` refuses anything
  outside the spare slot and reads every page back; Store and drive writes refuse anything in front of `0x3A2000`.
- The board reports itself to the app as `raspberry_pi_pico2_w`, like before.

Image size at code.py 0.129: **1,248,760 bytes, 647,688 bytes of the 1852 KB free** (the build fails below 100 KB). At 0.126 it was 1,797,284 bytes
with 103,260 free; DEV-470 took out what no noknok brain uses (`NOKNOK_OFF` in `tools/cpbuild/boards/noknok_pico2w/mpconfigboard.mk`, and the
`adafruit_ble` library in `freeze_set.py`). The brain's own data in RAM went from 85,100 to 71,240 bytes, so Python has about 13 KB more.
Keep the 100 KB: CircuitPython alone grew by about 69,000 bytes within version 10, and the slot size of a sold brain never changes.

```
tools/cpbuild/build_pico.sh WORKDIR        # CircuitPython 11.0.0 + our patches + the program; WORKDIR/out
python3 -I tools/image/build_brain_pico_slots.py --fw WORKDIR/out/firmware.bin
```

The GitHub workflow `brain-pico-image` does both, twice, and fails when the two results differ. Host test:
`tools/test_brain_pico_slots.py`. Bench test: `tools/bench/pico_slots.py` (over the USB console, no WiFi, no hands).
`tools/image/release.txt` holds the noknok release the image is built for (DEV-59): change it before the first build of a new release.
`*-app.bin` is what an update installs, `release-entry.json` the `brain` entry `pico2w` for a noknok release record.

## Your own program locks the brain up

For the two-slot images from 0.109. Your program is `/data/product.py`. It cannot damage the noknok program, `boot.py` or
CircuitPython, because those are inside the image. **No case needs a full wipe.** Written from the code, not tried on a brain yet.

| What happens | What the brain does | What you do | Lost |
|---|---|---|---|
| Your program stops with an error | restarts it, parks after three times, stays on WiFi | app: install another product or a corrected one | nothing |
| Your program hangs, the app gets no answer | keeps hanging, also after a replug | the console or the repair below | see below |
| CircuitPython itself crashes | restarts twice, then stays in safe mode | USB drive and USB console are open; or the repair below | nothing |

**1. The console: nothing is lost.** Pico 2 W: the USB cable, any serial program. ESP32-S3: its USB port belongs to the modules, so
you need a USB-serial adapter (**3.3 V**) on GPIO43 (TX) / GPIO44 (RX) and GND, 115200 baud. Press Ctrl-C, then a key, until `>>>` appears.

- To take the program away: `import os, noknok`, then `with noknok.writable(): os.remove("/data/product.py")`. At the next start the brain
  downloads its product again. If that is the same faulty program, put a corrected version at its address first, or go on with 3.
- Pico, to edit the file on a PC: `import noknok; noknok.set_usb_drive(True)`, then replug: the drive appears. Set `NOKNOK_USB_DRIVE = 0`
  again afterwards, a brain with a visible drive cannot save its own files.
- Ctrl-C does not work when your program catches it (a bare `except:` in a loop) or blocks inside a driver. Then use 2.

**2. The repair image: only the drive is made new.** It works in every state, because it starts in the chip's own ROM. WiFi, pairing and app settings stay.
**Lost: `/data/product.py`, other files of your own, your own lines in `settings.toml`.** So keep a copy of your program elsewhere.

- ESP32-S3: hold BOOT, tap RESET, then the browser page, "Repair the brain" ([steps](#customer-steps-the-page-says-exactly-this)). Never the
  second button, that is the full wipe.
- Pico 2 W: hold BOOTSEL while plugging in, then `picotool load --ignore-partitions -v -x noknok-brain-pico2w-<version>.uf2`. Dragging the file onto the
  `RP2350` drive may not work on a brain that already has this image. Do not use `flash_nuke.uf2`: it erases WiFi and settings too.

**3. The same program comes back and hangs again.** After a repair the brain downloads the product it had. To choose another one, repair it
and start it **where its WiFi is not reachable** (router off): without a product and without WiFi it opens the setup hotspot, and the app can
install another product. Or hold a button of an LED Button or Knob while plugging in, for 3 seconds: a factory reset, it runs before your
program, but WiFi, pairing and settings are gone.

**What the BOOT button used to do** (stock CircuitPython, and our images before 0.109): pressed in the first second it opened safe mode, on the S3 with the drive and
console on its USB port. That way is gone. On an S3 without a serial adapter you can no longer read your program back over USB before
the repair, other than with a copy of the flash: `esptool read-flash 0x3b0000 0x50000 drive.img` in download mode.

## Release of the whole set (DEV-227)

A **noknok release** is one number for the brain images, the module firmware and the bootloaders
([release record](https://github.com/buildwithnoknok/Ecosystem/blob/main/software/release-record.md)). The workflow
`brain-release` prepares it. It publishes nothing and holds no key.

```
gh workflow run brain-release.yml -R buildwithnoknok/brain-Pico -f release=2.0.0 -f notes="What is new"
```

| Step | Who | What |
|---|---|---|
| 1 | GitHub | builds the images from the commit, twice; assembles the artifact `noknok-candidate` (`release_candidate.py make`) |
| 2 | agent | tests the images on bench brains |
| 3 | the owner of the release key | signs `release.json` on their own computer (`nk_sign.py sign`): compares the sha256, then types `SIGN` and the passphrase |
| 4 | agent | `python -I tools/image/release_candidate.py verify <folder>`: files and signature, with the brain's own check |
| 5 | agent, after the owner's go | publishes the images as GitHub releases, then record + signature + `newest.json` in Ecosystem |

`NEXT-STEPS.md` in the artifact has the exact commands of steps 3 to 5. The artifact is refused when an image is a test
image, comes from another commit, holds a password, a key, a bench setting or a personal file, or when its tag already serves other bytes.
Every new image needs a new `code.py` version.

Both images are in it, ESP32-S3 and Pico 2 W (since 31 Dec 2026). If the brain version is already published, add
`-f commit=<full sha>` of that release: the build stamps the commit time into the images, so another commit gives other files.
Then the Pico release `brain-<version>` exists already. Do not create it again; its slot image `...-app.bin` must be among its files.

Publish these with `--latest=false`: the recovery links of the Pico 2 W point to the newest `brain-<version>` release.

Host test: `python tools/test_dev227_candidate.py` (needs an Ecosystem clone next to this one).

## Repair a release (DEV-59)

A repair is the released software plus the fix and nothing else. So it is not built from `main`, which already holds unfinished work.
Each released line has a branch here: `release/2.0` starts at the commit of release 2.0.0. Example: 2.0.1.

1. **Fix it on `main` first**, with its test, so that the next regular release has it too.
2. **Brain software:** `git switch release/2.0`, `git cherry-pick -x <commit>`. Give `CODE_VERSION` in `software/noknok_main.py` a third
   number (0.134 -> 0.134.1) and write a changelog entry. From release 2.1 on, also set `tools/image/release.txt` to the new number. Push the branch.
   **No change in the brain software:** use the commit of the released image, nothing to do here.
3. **Module firmware:** in the module's repository a branch from the commit in the released record (it is in the `url`). Fix, higher version,
   new `.bin` and `firmware/index.json`, push. Note the full commit.
4. **Build:**

   ```
   gh workflow run brain-release.yml -R buildwithnoknok/brain-Pico -f release=2.0.1 -f base=2.0.0 \
      -f commit=<full sha on release/2.0> [-f take="knob@<full sha> buzzer@<full sha>"] -f notes="What is repaired"
   ```

   Every module and bootloader comes from the signed record of `base`; only the parts in `take` are read anew. Without `@<sha>` a part comes
   from the newest `main` of its repository. A commit from a `release/*` branch without `base` is refused.
5. **Then as always:** test, signature, `verify`, publication. `NEXT-STEPS.md` lists every part as `unchanged` or `CHANGED` against the
   old release. Anything `CHANGED` that is not part of the repair: do not sign.

Refused as well: a base without a good signature, a number that was used before, and a part that is older than in any release that was public.
A brain never goes back to an older version, so such a part would silently stay as it is.

## Take a release back (DEV-59)

In an Ecosystem checkout, then push to `main`:

```
python software/tools/release_record.py withdraw software/releases 2.1.0
git add -A software/releases && git commit -m "release 2.1.0 withdrawn: <why>"
```

- The record moves to `software/releases/withdrawn/2.1.0/` and `newest.json` names the release before it. Apps stop offering it, and orders that
  still wait fail and end. GitHub can serve the old files for about 5 minutes. Leave the images in the GitHub release: the daily check expects them.
- Brains that already have it keep running. They get no module updates until the next release, because their record is gone.
- **Repair forward:** a withdrawn number is never used again. To go back to the old content, build 2.1.1 with `base=2.0.0` and give every
  part that was newer in 2.1.0 a version above that one. The tool names the parts where this is missing.
- A brain image that does not start goes back by itself. That does not cover module firmware.
- Product: publish the old content with a higher version, signed. App: stop the rollout in Google Play, then a higher version.

## Still open

- Consumer instructions (website support page, Max) and the optional "Recover my device"
  page in the app (DEV-159, DEV-161). The factory procedure ticket DEV-160 was cancelled.
- ESP32-S3: the browser run itself with a person
  (DEV-322 "Not covered"); the ways in "Your own program locks the brain up" on both boards.
