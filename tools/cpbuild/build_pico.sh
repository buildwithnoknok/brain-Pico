#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# build_pico.sh - DEV-223: the Pico 2 W brain image for two slots. CircuitPython at the pinned tag + our
# patches + the noknok board + the noknok program frozen in.
#   tools/cpbuild/build_pico.sh WORKDIR [extra freeze_set.py options, e.g. --test-version 9.0.1]
# WORKDIR/cp = CircuitPython checkout (made when missing), WORKDIR/out = firmware.bin (one slot as linked),
# firmware.elf, version.txt, SHA256SUMS. tools/image/build_brain_pico_slots.py makes the files to install.
set -euo pipefail
TAG=11.0.0; COMMIT=490c2d0460ba38a6e25a71f16db35cf96d3fe7e5
BOARD=noknok_pico2w; SLOT=$((1856 * 1024)); FREE=$((100 * 1024))
GCC_URL='https://gitlab.arm.com/api/v4/projects/tooling%2Fgnu-toolchains-for-arm/packages/generic/gnu-toolchain/15.3.rel1/arm-gnu-toolchain-15.3.rel1-x86_64-arm-none-eabi.tar.xz'
W=$(mkdir -p "$1" && cd "$1" && pwd); shift
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../.." && pwd); CP=$W/cp
if [ ! -x "$W/gcc/bin/arm-none-eabi-gcc" ]; then
  mkdir -p "$W/gcc"; curl -fsSL "$GCC_URL" | tar xJ -C "$W/gcc" --strip-components=1
fi
export PATH=$W/gcc/bin:$PATH
if [ ! -d "$CP/.git" ]; then
  git clone -q --depth 1 --branch $TAG https://github.com/adafruit/circuitpython "$CP"
  make -C "$CP/ports/raspberrypi" fetch-port-submodules >/dev/null
fi
cd "$CP"
[ "$(git rev-parse HEAD)" = $COMMIT ] || { echo "not CircuitPython $TAG"; exit 1; }
P=ports/raspberrypi; B=$P/boards/$BOARD
rm -rf "$B" $P/common-hal/dualbank
git checkout -q -- main.c py $P shared-bindings supervisor
git -C $P/lib/cyw43-driver checkout -q -- .   # a submodule: the line above does not reset it (patch 0002)
export SOURCE_DATE_EPOCH; SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
# The shared parts come from the S3's series: dualbank.confirm() / info(), frozen code first.
git apply --include='shared-bindings/*' "$HERE"/patches/espressif/0002-*.patch
git apply "$HERE"/patches/espressif/0003-*.patch
for p in "$HERE"/patches/raspberrypi/*.patch; do git apply "$p"; done
grep -q "auth == CYW43_AUTH_WPA2_AES_PSK) {" $P/lib/cyw43-driver/src/cyw43_ll.c || { echo "FAIL: patch 0002 is not in the submodule"; exit 1; }
# patches 0003 and 0004 (DEV-448) are official changes: these files must be exactly the official ones
[ "$(cd $P && git hash-object common-hal/wifi/Radio.c lib/cyw43-driver/src/cyw43.h lib/cyw43-driver/src/cyw43_ctrl.c | cut -c1-12 | xargs)" \
  = "39c5ce05f030 1505ff2958f4 666b738d44b6" ] || { echo "FAIL: the files of patches 0003 and 0004 are not the official ones"; exit 1; }
cp -r "$HERE/boards/$BOARD" "$B"
cp $P/boards/raspberry_pi_pico2_w/{pins.c,pico-sdk-configboard.h} "$B/"
VER=$(python3 -I "$REPO/tools/image/freeze_set.py" --board pico2w --out "$CP/$B/frozen" "$@")
# The boot ROM starts the slot with the higher number: 0.99.1 -> 0 . 99*256+1
IFS=. read -r V1 V2 V3 <<< "$VER"
cat >> "$B/mpconfigboard.mk" <<EOT
CFLAGS += -DPICO_CRT0_VERSION_MAJOR=$V1 -DPICO_CRT0_VERSION_MINOR=$((10#${V2:-0} * 256 + 10#${V3:-0}))
CFLAGS += -DCIRCUITPY_DUALBANK_VERSION='"noknok-$VER"'
EOT
python3 -m pip install -q -r requirements-dev.txt cmake ninja
make -C mpy-cross -j"$(nproc)" >/dev/null
# byte-identical builds: see build.sh
ULAB_SORTED=$(cd $P && find ../../extmod/ulab/code -type f -name "*.c" | LC_ALL=C sort | tr '\n' ' ')
export PYTHONPATH="$HERE/pyshim${PYTHONPATH:+:$PYTHONPATH}"
rm -rf $P/build-$BOARD
make -k -C $P BOARD=$BOARD TRANSLATION=en_US ULAB_SRCS="$ULAB_SORTED" -j"$(nproc)"
mkdir -p "$W/out"; cp $P/build-$BOARD/firmware.{bin,elf} "$W/out/"
echo "$VER" > "$W/out/version.txt"
N=$(stat -c %s "$W/out/firmware.bin")
echo "RESULT noknok $VER: slot image $N bytes, $((SLOT - N)) bytes free of $SLOT"
[ $((SLOT - N)) -ge $FREE ] || { echo "FAIL: less than 100 KB free in the slot"; exit 1; }
(cd "$W/out" && sha256sum firmware.* version.txt > SHA256SUMS && cat SHA256SUMS)
