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
    --cp-uf2 adafruit-circuitpython-raspberry_pi_pico2_w-en_US-10.3.1.uf2 \
    --mpy-cross mpy-cross-10.3.1.exe          # Linux: the Linux mpy-cross 10.3.1
```

Output in `build/` (git-ignored): the `.uf2`, a `.json` manifest (every input and output
checksum, every file with its sha256, the flash layout) and a `.uf2.sha256`.

- **Pinned inputs.** CircuitPython 10.3.1 for `raspberry_pi_pico2_w` (sha256 pinned in the
  script; md5 = Adafruit's S3 ETag) and mpy-cross 10.3.1 (version checked). A CircuitPython
  upgrade = new pin + matching mpy-cross + `software/lib/` from the matching bundle, in one commit.
- **Reproducible.** Same brain-Pico commit + same inputs = byte-identical UF2: FAT timestamps
  are the commit time, files are sorted, the `.mpy` carry no host path (`-s noknok.py`; the
  brain's tracebacks then say `noknok.py`, not `C:/Users/.../noknok.py`). The script refuses
  a build with uncommitted changes in `software/` (`--allow-dirty` for a test build only).
- **Standard library only**, no mkfs/mtools: the FAT is built by the script.
- `--settings FILE` ships another `settings.toml` (a maker's pins); default = the repo's
  (PicoHub MOD-0011 pins, `NOKNOK_USB_DRIVE = 0`).
- `--wipe-store` also erases the nvm sector (see below) -> `...-wipe.uf2`.

## What is where (CircuitPython 10.3.1, Pico 2 W)

| Flash (XIP) | What | Written by the image |
|---|---|---|
| `0x10000000` – `0x10172200` | CircuitPython (the pinned UF2's own blocks, unchanged) | yes |
| `0x10180000` – `0x10181000` | nvm, 4 KB = the noknok **Store** (settings, state, WiFi copy, strike counter) | **no** (kept), unless `--wipe-store` |
| `0x10181000` – `0x10400000` | CIRCUITPY: FAT16, 1 FAT, 512-byte clusters, label `CIRCUITPY`, no partition table | used part only (~310 KB); the free clusters after it are left as they are (the FAT marks them free) |

Sources: `ports/raspberrypi/mpconfigport.h` (`CIRCUITPY_INTERNAL_NVM_SIZE`, drive start =
firmware + nvm) and `boards/raspberry_pi_pico2_w/mpconfigboard.mk` (`CIRCUITPY_FIRMWARE_SIZE`
= 1536 KB) at tag 10.3.1. Another board or CircuitPython version = re-check these numbers.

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
- Bench Pico 2 W, no button press: `tools/image/bench_flash_image.sh <image.uf2|recovery|wipe>` on a
  bench Pi puts the Pico into BOOTSEL from the REPL, copies the image, logs the console and checks
  the Store and the file list. It replaces the brain's filesystem: back up bench files first.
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
`noknok-brain-<version>-cp10.3.1.uf2` built from the commit under test (or downloaded from the release) (and the `-wipe` one), its
manifest. BOOTSEL = hold the white button while plugging in; the `RP2350` drive appears.
Supply >= 5.0 V (DEV-107).

| # | Do | Expect |
|---|---|---|
| 1 | Erased Pico: drag `flash_nuke.uf2`, then **only** `noknok-brain-...-wipe.uf2` | drive disappears, Pico reboots by itself; console: `noknok boot: CIRCUITPY drive hidden`, `power-on — reloading once`, then `No credentials — starting AP provisioning`; WiFi `noknok-setup-xxxx` visible. Note the time from drag to hotspot. |
| 2 | Set up from the app (any product) | provisioning completes, the product runs - as on a hand-restored brain |
| 3 | `python3 tools/pico.py run tools/restore/verify_brain.py` | PASS (the DEV-84 acceptance check) |
| 4 | File set = factory unit: list the CIRCUITPY files over the REPL (or `pico.py ls`) | exactly the manifest's `files` + CircuitPython's own `boot_out.txt` (and `/data` after setup); no `.py` next to the four `.mpy` |
| 5 | Break it: remove `code.py` (or run `tools/restore/erase_fs.py`), replug | brain "empty" (drive visible, fail-open) |
| 6 | BOOTSEL + drag the **default** (`...-cp10.3.1.uf2`, Store kept) | restored in one step; because the Store kept the WiFi copy: `wifi.json missing — restored from the Store copy`, joins, downloads the product, runs it, without the app |
| 7 | Repeat 5 + drag the `-wipe` file | restored to factory state: `noknok-setup-xxxx` hotspot again |
| 8 | Drag the image onto a brain that runs an OLDER release | boots the new code; setup data in `/data` is gone (expected: whole filesystem replaced), Store kept |

Known edge: RP2350-E10 - a Pico that once ran a firmware with a picotool **partition table**
may ignore a drag-and-drop UF2 (CircuitPython's own UF2 too). Drag `flash_nuke.uf2` first.

## Use a published image

**Pico 2 W only.** These images are for the Raspberry Pi Pico 2 W brain. A future ESP32-S3
brain (DEV-320, DEV-322) needs its own image and its own download path; never drag these
files onto anything else.

Every brain release is a GitHub Release on this repo, tag `brain-<code.py version>`
(<https://github.com/buildwithnoknok/brain-Pico/releases>). Each release has:

| File | What it does |
|---|---|
| `noknok-brain-<version>-cp<cp-version>.uf2` | **Recovery.** Replaces CircuitPython and every file; keeps the brain's saved settings and WiFi copy (Store). |
| `noknok-brain-<version>-cp<cp-version>-wipe.uf2` | **Factory state.** The same, and erases the Store: the brain starts the `noknok-setup-xxxx` hotspot. Use for a new Pico, or a unit going to another person. |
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

1. `git pull --rebase`; `git status` clean; HEAD = the commit to release.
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
   $v = "0.56"; $cp = "10.3.1"; $b = "noknok-brain-$v-cp$cp"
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

Git tags `brain-<version>` exist on brain-Pico only (module firmware stays tag-free: its
`firmware/index.json` is the source of truth).

## Still open

- Consumer instructions (website support page, Max) and the optional "Recover my device"
  page in the app (DEV-159, DEV-161). The factory procedure ticket DEV-160 was cancelled.
