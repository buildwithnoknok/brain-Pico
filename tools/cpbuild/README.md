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
