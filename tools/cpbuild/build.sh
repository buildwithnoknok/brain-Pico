#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# build.sh - DEV-182 (ADR-007 step 1): build UNCHANGED upstream CircuitPython for the Pico 2 W brain, the way
# Adafruit's CI does, plus our patch series (tools/cpbuild/patches/*.patch, applied in name order; EMPTY today).
# Same script in GitHub Actions (.github/workflows/cp-build.yml) and on a Linux PC.
#
#   bash tools/cpbuild/build.sh [TAG] [WORKDIR]      defaults: 10.3.1, ./cpbuild-work
# Output: WORKDIR/out/ firmware.uf2, firmware.elf, firmware.elf.map, SHA256SUMS, patches.txt
#
# Reproducibility: SOURCE_DATE_EPOCH = the tag's commit time (CircuitPython's version header and the gzip'd
# web-workflow files read it), full tag history (git describe gives the same string as upstream's CI),
# Arm GNU 15.2.Rel1 = the compiler of Adafruit's 10.x CI.
set -euo pipefail
TAG=${1:-10.3.1}
W=$(realpath -m "${2:-cpbuild-work}")
HERE=$(cd "$(dirname "$0")" && pwd)
BOARD=raspberry_pi_pico2_w
GCC_URL=https://developer.arm.com/-/media/Files/downloads/gnu/15.2.rel1/binrel/arm-gnu-toolchain-15.2.rel1-x86_64-arm-none-eabi.tar.xz
mkdir -p "$W/out" && cd "$W"

if [ ! -x gcc/bin/arm-none-eabi-gcc ]; then
  curl -fsSL -o gcc.tar.xz "$GCC_URL"
  mkdir -p gcc && tar xf gcc.tar.xz -C gcc --strip-components=1 && rm gcc.tar.xz
fi
export PATH=$W/gcc/bin:$PATH
arm-none-eabi-gcc --version | head -1

if [ ! -d circuitpython ]; then
  git clone -q --branch "$TAG" https://github.com/adafruit/circuitpython.git   # full history: git describe
fi
cd circuitpython
git checkout -q "$TAG"
export SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
python3 -m pip install -q -r requirements-dev.txt cmake ninja
make -C ports/raspberrypi fetch-port-submodules >/dev/null

# Patch series (ADR-007). Each patch: reason + test + upstream link in its header. Applied in name order.
: > "$W/out/patches.txt"
for p in "$HERE"/patches/*.patch; do
  [ -e "$p" ] || continue
  git apply --index "$p"
  echo "$(basename "$p") $(sha256sum "$p" | cut -c1-16)" >> "$W/out/patches.txt"
done
echo "patches applied: $(wc -l < "$W/out/patches.txt")"

make -C mpy-cross -j"$(nproc)" >/dev/null
# Reproducibility without touching CircuitPython's source (DEV-182):
#  - py.mk lists ulab with an unsorted `find`, so the filesystem's directory order decides ulab's link order and the
#    qstr order: two runners give two images. A make command-line variable overrides the makefile's ULAB_SRCS.
#  - gzip headers of the web-workflow files carry the build clock: pyshim/sitecustomize.py uses SOURCE_DATE_EPOCH.
# same path form as py.mk ($(TOP) = ../.. seen from the port), so its $(TOP)/ strip and the object names stay the same
ULAB_SORTED=$(cd ports/raspberrypi && find ../../extmod/ulab/code -type f -name "*.c" | LC_ALL=C sort | tr '\n' ' ')
export PYTHONPATH="$HERE/pyshim${PYTHONPATH:+:$PYTHONPATH}"
make -C ports/raspberrypi BOARD=$BOARD TRANSLATION=en_US ULAB_SRCS="$ULAB_SORTED" -j"$(nproc)"
B=ports/raspberrypi/build-$BOARD
cp $B/firmware.uf2 $B/firmware.elf $B/firmware.elf.map "$W/out/"
(cd "$W/out" && sha256sum firmware.* > SHA256SUMS && cat SHA256SUMS)
