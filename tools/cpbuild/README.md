# CircuitPython build for the Pico 2 W brain (DEV-182, ADR-007 step 1)

We build CircuitPython ourselves from **unchanged upstream at a pinned tag** plus a small patch series
(`patches/`, **empty today**). This first step proves our build of the pinned tag matches Adafruit's official
image before any patch exists; the brain still ships the official image.

| File | What it does |
|---|---|
| `build.sh [TAG] [WORKDIR]` | Adafruit's CI compiler for the tag (Arm GNU 15.2.Rel1 for 10.x, 15.3.Rel1 for 11.x, DEV-357), clone of the tag with full history, `SOURCE_DATE_EPOCH` = the tag's commit time, port submodules, patch series, `make BOARD=raspberry_pi_pico2_w TRANSLATION=en_US`. Output `WORKDIR/out/`: `firmware.uf2`, `firmware.elf`, `firmware.elf.map`, `SHA256SUMS`, `patches.txt` |
| `compare_uf2.py OURS OFFICIAL [--elf ELF]` | Byte compare of two `.uf2` images; prints every differing address range and the symbols in it. `RESULT IDENTICAL` / `RESULT DIFFERENT ranges=... symbols=...` |
| `patches/` | The patch series (see its README) |
| `../../.github/workflows/cp-build.yml` | CI: builds twice (reproducibility), compares run a with run b and with the official image, uploads the images, the elf and the report as artifacts |

## Build locally (Linux, or WSL on Windows)

```
bash tools/cpbuild/build.sh 10.3.1 ~/cpbuild-work
curl -fsSL -o official.uf2 https://downloads.circuitpython.org/bin/raspberry_pi_pico2_w/en_US/adafruit-circuitpython-raspberry_pi_pico2_w-en_US-10.3.1.uf2
python3 tools/cpbuild/compare_uf2.py ~/cpbuild-work/out/firmware.uf2 official.uf2 --elf ~/cpbuild-work/out/firmware.elf
```

Needs git, curl, Python 3.12, about 3 GB of disk. In CI: Actions tab -> cp-build -> Run workflow (input `tag`),
or `gh workflow run cp-build.yml -R buildwithnoknok/brain-Pico -f tag=10.3.1`. A push to `tools/cpbuild/` runs it too.

## Adding a patch (ADR-007)

1. Make the change on the pinned tag in a CircuitPython clone and `git format-patch -1` it.
2. Name it `NNNN-short-name.patch` in `patches/`. Its header (the commit message) gives the reason (ticket), the
   test that shows the fix, and the upstream issue/PR link. Prefer fixes that are also offered upstream.
3. Run the workflow: the build applies every patch in name order and lists it in `patches.txt`; the compare report
   then shows only the patched functions as different from the official image.
4. Review triggers (ADR-007): more than 10 patches, an upgrade taking more than about a day, or more than a third
   of the patches failing to apply on a new tag.

## Pico 2 W brain image with two slots (DEV-223)

```
bash tools/cpbuild/build_pico.sh ~/picobuild    # Linux; the first run fetches CircuitPython and the compiler
gh workflow run brain-pico-image.yml -R buildwithnoknok/brain-Pico     # the same in CI, built twice
```

`out/firmware.bin` is one slot; `tools/image/build_brain_pico_slots.py` makes the update file and the two `.uf2` files.
Flash layout and status: [tools/image/README.md](../image/README.md#pico-2-w-image-with-two-slots-dev-223).

**Calls:** the same as on the ESP32-S3 (next section). Different on the Pico:

- `flash()` takes offsets that are a multiple of 4096. It refuses an image that is not marked "try first" at offset 0.
- `switch()` checks the SHA-256 at the end of the image in the flash. The start of the new version is done by the next
  `microcontroller.reset()`, and only by that: after a power cut in between, the old version starts.
- The 45 seconds are a hardware watchdog that a timer feeds 45 times, once a second; it also ends a program that hangs with interrupts off.
- States in `info()`: `confirmed`, `pending` (running, not confirmed), `new` (in the spare slot, not confirmed), `unknown`.

## ESP32-S3 brain image (DEV-224, DEV-225)

One command builds the complete S3 brain software as one image: CircuitPython 11.0.1 (DEV-445; the Pico
image stays on 11.0.0), our espressif patches, the noknok board with two slots, and the noknok program frozen in.

```
bash tools/cpbuild/build_s3.sh ~/s3build        # Linux, about 8 GB of disk; the first run fetches CircuitPython
gh workflow run brain-s3-image.yml -R buildwithnoknok/brain-Pico [-f tests=yes]     # the same in CI, built twice
```

`out/circuitpython-firmware.bin` is one slot = what an update installs. `out/firmware.bin` also holds the bootloader
and the partition table; `tools/image/build_brain_s3.py --board zero-slots` turns it into the recovery image.

| Flash (4 MB) | What |
|---|---|
| `0x9000`, 20 KB | `nvs` = the Store |
| `0xe000`, 8 KB | `otadata` = which slot starts |
| `0x10000` and `0x1e0000`, 1856 KB each | slot `ota_0` and slot `ota_1` |
| `0x3b0000`, 320 KB | the drive (settings, product files) |

**Calls:** `dualbank.flash(data, offset=n)`, `dualbank.switch()`, restart. `dualbank.info()` gives (running, other),
each as (slot, version, state). The new image must call `dualbank.confirm()` within 45 seconds. If it crashes,
hangs, restarts or loses power before that, the old one comes back by itself. CircuitPython refuses an image with
the same version as the running or the last failed one: the version is `noknok-<CODE_VERSION>`.

**Test on a brain:** `tools/bench/s3rig/s3_slots.py` with the CI artifacts `brain-s3-good` (9.0.1) and
`brain-s3-hang` (9.0.2).
