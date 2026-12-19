#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-222 S5 (throwaway spike build): the D-045 S3 launch set (1410 KB, same flags as pi4_build_1410.sh)
# + CIRCUITPY_DUALBANK=1 + ESP-IDF app rollback + a two-slot 4 MB table (2 x 1856 KB + 320 KB user_fs)
# + s5_patch.py (dualbank.confirm/info/_cuttest). Upstream source restored afterwards.
set -u
W=~/dev222b; S5=$W/s5; mkdir -p $S5/out; LOG=$S5/build.log; exec >>"$LOG" 2>&1
verdict() { echo "$1 $(date -Is)" > $S5/VERDICT; echo "VERDICT $1"; exit 0; }
echo "== start $(date -Is)"
SRC=~/build/circuitpython
cd $SRC && git checkout -q -- shared-bindings/dualbank ports/espressif/common-hal/dualbank
python3 $S5/s5_patch.py || verdict "FAIL patch"
cd ports/espressif
. ./esp-idf/export.sh >/dev/null || verdict "FAIL idf export"
off() { for f in "$@"; do printf 'CIRCUITPY_%s=0 ' $f; done; }
G_DISPLAY="DISPLAYIO BUSDISPLAY EPAPERDISPLAY FOURWIRE I2CDISPLAYBUS PARALLELDISPLAYBUS VECTORIO TERMINALIO TERMINALIO_VT100 FRAMEBUFFERIO RGBMATRIX SHARPDISPLAY BITMAPTOOLS BITMAPFILTER GIFIO LVFONTIO FONTIO TILEPALETTEMAPPER _EVE PERSIST_USER_DISPLAY JPEGIO JPEGIO_FAST QRIO"
G_REST="WEB_WORKFLOW BLE_FILE_SERVICE BLE_SERIAL_SERVICE ESPCAMERA AUDIOBUSIO AUDIOBUSIO_I2SOUT AUDIOBUSIO_PDMIN AUDIOCORE AUDIOI2SIN AUDIOMIXER AUDIOMP3 AUDIOPWMIO SYNTHIO USB_AUDIO USB_MIDI ULAB CANIO ESPULP PS2IO ONEWIREIO SDCARDIO SDIOIO TOUCHIO COUNTIO ROTARYIO FREQUENCYIO PULSEIO ANALOGBUFIO BITBANGIO KEYPAD KEYPAD_DEMUX KEYPAD_KEYMATRIX KEYPAD_KEYS KEYPAD_SHIFTREGISTERKEYS PIXELMAP RAINBOWIO MSGPACK USB_HID"
B=waveshare_esp32_s3_zero; BB=noknok_s5_dual; D=build-$BB
rm -rf boards/$BB; cp -r boards/$B boards/$BB
cat > boards/$BB/partitions-s5.csv <<'EOF'
# DEV-222 S5: two brain slots on 4 MB (D-045 slot math), shared FAT after them
nvs,      data, nvs,   0x9000,   20K
otadata,  data, ota,   0xe000,   8K
ota_0,    app,  ota_0, 0x10000,  1856K
ota_1,    app,  ota_1, 0x1e0000, 1856K
user_fs,  data, fat,   0x3b0000, 320K
EOF
cat > boards/$BB/sdkconfig <<EOF
# CONFIG_ESP_WIFI_ENABLE_WPA3_OWE_STA is not set
# CONFIG_ESP_WIFI_ENABLE_WPA3_OWE_SOFTAP is not set
# CONFIG_MBEDTLS_SSL_PROTO_DTLS is not set
# CONFIG_MBEDTLS_X509_CRL_PARSE_C is not set
# CONFIG_MBEDTLS_X509_CSR_PARSE_C is not set
CONFIG_MBEDTLS_CERTIFICATE_BUNDLE_DEFAULT_CMN=y
CONFIG_PARTITION_TABLE_CUSTOM=y
CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="boards/$BB/partitions-s5.csv"
CONFIG_PARTITION_TABLE_FILENAME="boards/$BB/partitions-s5.csv"
CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y
EOF
COPTS="'-DCIRCUITPY_CONSOLE_UART_TX=(&pin_GPIO43)' '-DCIRCUITPY_CONSOLE_UART_RX=(&pin_GPIO44)'"
echo "== build $(date -Is)"
eval make -j2 BOARD=$BB BUILD=$D CIRCUITPY_DUALBANK=1 COPT=\"\$COPTS\" $(off $G_DISPLAY $G_REST) || { verdict "FAIL build"; }
grep -q "CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE 1" $D/esp-idf/config/sdkconfig.h || verdict "FAIL no rollback in sdkconfig"
cp $D/circuitpython-firmware.bin $S5/out/s5_app.bin 2>/dev/null || cp $D/firmware.bin $S5/out/s5_app_full.bin
cp $D/esp-idf/bootloader/bootloader.bin $S5/out/s5_bootloader.bin
cp $D/esp-idf/partition_table/partition-table.bin $S5/out/s5_partition-table.bin
cp $D/firmware.elf $S5/out/s5.elf; cp $D/firmware.bin $S5/out/s5_firmware_merged.bin
cp boards/$BB/partitions-s5.csv $S5/out/
(cd $S5/out && sha256sum *.bin > SHA256SUMS)
rm -rf boards/$BB
cd $SRC && git checkout -q -- shared-bindings/dualbank ports/espressif/common-hal/dualbank
verdict "PASS app $(stat -c %s $S5/out/s5_app.bin 2>/dev/null) bytes"
