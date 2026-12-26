#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-445: does a power cut during a save lose the Store on the ESP32-S3? Runs the real NVS code on the PC.
#   tools/nvm_cut/run.sh CIRCUITPYTHON_CHECKOUT [NVS_FLASH_DIR] [CUTS]     needs g++, git and network (11.0.0's file)
# NVS_FLASH_DIR: default = the checkout's ports/espressif/esp-idf/components/nvs_flash.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); CP=$(cd "$1" && pwd); NVS=${2:-$CP/ports/espressif/esp-idf/components/nvs_flash}
OLD_COMMIT=490c2d0460ba38a6e25a71f16db35cf96d3fe7e5      # CircuitPython 11.0.0, what the first S3 images ran
F=ports/espressif/common-hal/nvm/ByteArray.c
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
mkdir "$W/inc"
for h in esp_err esp_attr esp_log esp_partition esp_heap_caps esp_rom_crc spi_flash_mmap esp_blockdev sdkconfig \
         common-hal/nvm/ByteArray shared-bindings/nvm/ByteArray bindings/espidf/__init__ py/runtime py/gc; do
  mkdir -p "$W/inc/$(dirname $h)"; echo '#include "sim.h"' > "$W/inc/$h.h"; done
cat >> "$W/inc/common-hal/nvm/ByteArray.h" <<X
#ifndef NVM_T
#define NVM_T
typedef struct { mp_obj_base_t base; uint8_t *start_address; uint32_t len; } nvm_bytearray_obj_t;
#endif
X
curl -fsSL -o "$W/old.c" "https://raw.githubusercontent.com/adafruit/circuitpython/$OLD_COMMIT/$F"
cp "$CP/$F" "$W/new.c"
grep -q "CIRCUITPY_INTERNAL_NVM_SIZE (8 \* 1024)" "$CP/ports/espressif/mpconfigport.h" || { echo "FAIL: nvm is not 8 KB any more"; exit 1; }
I="-I$HERE -I$W/inc -I$NVS/include -I$NVS/private_include -I$NVS/src -DLINUX_TARGET -O2 -w -ffunction-sections"
for v in old new; do
  gcc $I -DCIRCUITPY_INTERNAL_NVM_SIZE=8192 -Dnvs_erase_all=sim_erase_all \
    -Dcommon_hal_nvm_bytearray_get_length=${v}_len -Dcommon_hal_nvm_bytearray_set_bytes=${v}_set \
    -Dcommon_hal_nvm_bytearray_get_bytes=${v}_get -c "$W/$v.c" -o "$W/$v.o"; done
for s in api cxx_api handle_locked handle_simple item_hash_list page pagemanager partition partition_lookup \
         partition_manager platform storage types; do
  g++ $I -std=c++20 -include sim.h -c "$NVS/src/nvs_$s.cpp" -o "$W/$s.o" & done; wait
g++ $I -std=c++20 -c "$HERE/cut.cpp" -o "$W/cut.o"
g++ "$W"/*.o -Wl,--gc-sections -o "$W/cut"   # NVS encryption is not built
"$W/cut" "${3:-3000}"
