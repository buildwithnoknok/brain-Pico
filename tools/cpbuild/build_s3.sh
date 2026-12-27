#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# build_s3.sh - DEV-224 / DEV-225: the ESP32-S3 brain image. CircuitPython at the pinned tag + our
# espressif patches + the noknok board (two slots) + the noknok program frozen in.
#   tools/cpbuild/build_s3.sh WORKDIR [extra freeze_set.py options, e.g. --test-version 9.0.1]
# WORKDIR/cp = CircuitPython checkout (made when missing), WORKDIR/out = firmware.bin (merged),
# circuitpython-firmware.bin (= one slot, what an update installs), firmware.elf, SHA256SUMS.
set -euo pipefail
OFFICIAL=${OFFICIAL:-}
TAG=11.0.1; COMMIT=228e03512682270807d8d6384144f4b55b30454d   # DEV-445; the Pico has its own pin (build_pico.sh)
# CP_MAIN=1: CircuitPython main of 25 Dec 2026 instead of the release (only with OFFICIAL=1). ONLY_FIX=1: patch 0008 and nothing else.
[ -z "${CP_MAIN:-}" ] || { TAG=main; COMMIT=7d57f00ffae18a5b1322410199de5411ee848f19; }
BOARD=noknok_s3_zero; SLOT=$((1856 * 1024)); FREE=$((100 * 1024))
W=$(mkdir -p "$1" && cd "$1" && pwd); shift
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../.." && pwd); CP=$W/cp
if [ ! -d "$CP/.git" ]; then
  if [ -n "${CP_MAIN:-}" ]; then
    git clone -q --filter=blob:none https://github.com/adafruit/circuitpython "$CP"; git -C "$CP" checkout -q $COMMIT
  else
    git clone -q --depth 1 --branch $TAG https://github.com/adafruit/circuitpython "$CP"
  fi
  make -C "$CP/ports/espressif" fetch-port-submodules
fi
cd "$CP"
[ "$(git rev-parse HEAD)" = $COMMIT ] || { echo "not CircuitPython $TAG"; exit 1; }
git checkout -q -- main.c py ports/espressif shared-bindings supervisor
git -C ports/espressif/esp-idf checkout -q -- components   # a submodule: the line above does not reset it (patches 0006, 0007)
export SOURCE_DATE_EPOCH; SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
# DEV-462 DIAGNOSTIC BRANCH, never for a product: SKIP_PATCH=0001 leaves that patch out (control image).
# OFFICIAL=1: no patch at all and no program inside, only our board settings (reproduces the crash on official source).
for p in "$HERE"/patches/espressif/*.patch; do
  [ -z "${OFFICIAL:-}" ] || continue
  case "$(basename "$p")" in "${SKIP_PATCH:-none}"-*) echo "SKIPPED $(basename "$p")"; continue ;; esac
  git apply "$p"
done
[ -n "${OFFICIAL:-}" ] || grep -q "item.datatype != nvs::ItemType::BLOB_DATA) {" ports/espressif/esp-idf/components/nvs_flash/src/nvs_page.cpp || { echo "FAIL: patch 0006 is not in the submodule"; exit 1; }
[ -n "${OFFICIAL:-}" ] || grep -q "threadptr -= (8 + align" ports/espressif/esp-idf/components/esp_system/port/cpu_start.c || { echo "FAIL: patch 0007 is not in the submodule"; exit 1; }
B=ports/espressif/boards/$BOARD
rm -rf "$B"; cp -r "$HERE/boards/$BOARD" "$B"
cp ports/espressif/boards/waveshare_esp32_s3_zero/{pins.c,board.c} "$B/"
VER=$(python3 -I "$REPO/tools/image/freeze_set.py" --board zero --out "$CP/$B/frozen" "$@")
echo "CONFIG_APP_PROJECT_VER=\"noknok-$VER\"" >> "$B/sdkconfig"
# DEV-462: a crash prints its address and backtrace on UART0 (the console) before the restart.
printf '%s\n' '# CONFIG_ESP_CONSOLE_NONE is not set' CONFIG_ESP_CONSOLE_UART_DEFAULT=y CONFIG_ESP_CONSOLE_UART_NUM=0 \
  '# CONFIG_ESP_SYSTEM_PANIC_SILENT_REBOOT is not set' CONFIG_ESP_SYSTEM_PANIC_PRINT_REBOOT=y >> "$B/sdkconfig"
if [ -n "${OFFICIAL:-}" ]; then
  git diff --quiet HEAD -- main.c py shared-bindings supervisor ports/espressif || { echo "FAIL: the source is not official"; exit 1; }
  [ -z "${ONLY_FIX:-}" ] || git apply "$HERE"/patches/espressif/0008-*.patch
  echo "SOURCE $(git describe --tags --always), changed files: $(git diff --name-only HEAD | tr '\n' ' ')"
  sed -i '/^FROZEN_MANIFEST/d' "$B/mpconfigboard.mk"; rm -rf "$B/frozen"
  sed -i 's/^CONFIG_BOOTLOADER_WDT_DISABLE_IN_USER_CODE=y/# CONFIG_BOOTLOADER_WDT_DISABLE_IN_USER_CODE is not set/' "$B/sdkconfig"   # nobody feeds it there
fi
pip install -q -r requirements-dev.txt
make -C mpy-cross -j"$(nproc)" >/dev/null
cd ports/espressif
./esp-idf/install.sh esp32s3 >/dev/null
set +u; . ./esp-idf/export.sh >/dev/null; set -u
pip install -q -r ../../requirements-dev.txt      # export.sh switched to the ESP-IDF venv
rm -rf build-$BOARD
make BOARD=$BOARD TRANSLATION=en_US -j"$(nproc)"
O=build-$BOARD
for c in BOOTLOADER_APP_ROLLBACK_ENABLE BOOTLOADER_WDT_DISABLE_IN_USER_CODE ESP_SYSTEM_PANIC_PRINT_REBOOT ESP_CONSOLE_UART_DEFAULT; do
  [ "$c$OFFICIAL" != BOOTLOADER_WDT_DISABLE_IN_USER_CODE1 ] || continue
  grep -q "CONFIG_$c 1" $O/esp-idf/config/sdkconfig.h || { echo "FAIL: $c is not on"; exit 1; }; done
grep -aq usb_host $O/firmware.bin || { echo "FAIL: no usb_host in the image"; exit 1; }
mkdir -p "$W/out"; cp $O/firmware.bin $O/circuitpython-firmware.bin $O/firmware.elf "$W/out/"
echo "$VER" > "$W/out/version.txt"
N=$(stat -c %s "$W/out/circuitpython-firmware.bin")
echo "RESULT noknok $VER: slot image $N bytes, $((SLOT - N)) bytes free of $SLOT"
[ $((SLOT - N)) -ge $FREE ] || { echo "FAIL: less than 100 KB free in the slot"; exit 1; }
(cd "$W/out" && sha256sum * > SHA256SUMS && cat SHA256SUMS)
