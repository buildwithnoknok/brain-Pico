#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# cp_trim_builds.sh - DEV-222 / D-045: measure how much each CircuitPython 11.0.0 module group / setting trim saves
# on waveshare_esp32_s3_zero (same flags as build_cp_usbhost.sh: USB host + UART console). Source unchanged:
# make variables, sdkconfig trims via a temporary board-folder copy (removed after each build). Unattended:
#   copy cp_mapsize.py next to it in ~/dev222/size; nohup bash cp_trim_builds.sh > /dev/null 2>&1 &     results: ~/dev222/size/results.txt, VERDICT
set -u
W=~/dev222/size; cd ~/build/circuitpython/ports/espressif || exit 1
. ./esp-idf/export.sh >/dev/null 2>&1
B=waveshare_esp32_s3_zero
COPTS="'-DCIRCUITPY_CONSOLE_UART_TX=(&pin_GPIO43)' '-DCIRCUITPY_CONSOLE_UART_RX=(&pin_GPIO44)'"
RES=$W/results.txt; LOG=$W/builds.log; : > $LOG
[ -f $RES ] || echo "variant bin_bytes bin_KB status" > $RES
off() { for f in "$@"; do printf 'CIRCUITPY_%s=0 ' $f; done; }

G_DISPLAY="DISPLAYIO BUSDISPLAY EPAPERDISPLAY FOURWIRE I2CDISPLAYBUS PARALLELDISPLAYBUS VECTORIO TERMINALIO TERMINALIO_VT100 FRAMEBUFFERIO RGBMATRIX SHARPDISPLAY BITMAPTOOLS BITMAPFILTER GIFIO LVFONTIO FONTIO TILEPALETTEMAPPER _EVE PERSIST_USER_DISPLAY JPEGIO JPEGIO_FAST QRIO"
G_CAMERA="ESPCAMERA"
G_AUDIO="AUDIOBUSIO AUDIOBUSIO_I2SOUT AUDIOBUSIO_PDMIN AUDIOCORE AUDIOI2SIN AUDIOMIXER AUDIOMP3 AUDIOPWMIO SYNTHIO USB_AUDIO USB_MIDI"
G_ULAB="ULAB"
G_WEBWF="WEB_WORKFLOW"
G_BLEWF="BLE_FILE_SERVICE BLE_SERIAL_SERVICE"
G_HW="CANIO ESPULP PS2IO ONEWIREIO SDCARDIO SDIOIO TOUCHIO COUNTIO ROTARYIO FREQUENCYIO PULSEIO ANALOGBUFIO BITBANGIO KEYPAD KEYPAD_DEMUX KEYPAD_KEYMATRIX KEYPAD_KEYS KEYPAD_SHIFTREGISTERKEYS PIXELMAP RAINBOWIO"
G_USBDEV="USB_HID"   # USB_KEYBOARD_WORKFLOW stays: usb_host needs usb_keymap_set
G_MISC="ALARM MSGPACK"

build() {  # name, make-args, extra sdkconfig file (or "")
  local N=$1 ARGS=$2 SDK=$3 D=build-trim-$1 BB=$B
  grep -q "^$N " $RES && { echo "skip $N (done)" >>$LOG; return; }
  echo "== $N $(date -Is) args: $ARGS sdk: $SDK" >>$LOG
  rm -rf $D
  # sdkconfig trims: a temporary copy of the board folder whose (empty upstream) sdkconfig = the trim file.
  # (Passing SDKCONFIGS on the make command line leaks into sub-makes: runaway recursion, OOM, 16 Dec.)
  if [ -n "$SDK" ]; then BB=noknok_trim_$N; rm -rf boards/$BB; cp -r boards/$B boards/$BB; cp $SDK boards/$BB/sdkconfig; fi
  if eval make -j4 BOARD=$BB BUILD=$D COPT=\"\$COPTS\" $ARGS >>$LOG 2>&1 && [ -f $D/firmware.bin ]; then
    local S=$(stat -c %s $D/firmware.bin); echo "$N $S $((S/1024)) OK" >> $RES
    python3 $W/cp_mapsize.py $D/firmware.elf.map > $W/map-$N.txt 2>/dev/null
    grep -a -q usb_host $D/firmware.bin || sed -i "s/^$N \(.*\) OK$/$N \1 OK-but-no-usb_host/" $RES
    case $N in BEST*) mkdir -p $W/out; cp $D/firmware.bin $W/out/$B-11.0.0-$N.bin; cp $D/firmware.elf $W/out/$B-11.0.0-$N.elf;; esac
  else
    echo "$N - - FAIL" >> $RES
  fi
  rm -rf $D; [ "$BB" != "$B" ] && rm -rf boards/$BB
}

# settings trims (no maker-facing module removed)
cat > $W/trim-net.defaults <<'EOF'
# CONFIG_ESP_WIFI_ENTERPRISE_SUPPORT is not set
# CONFIG_ESP_WIFI_ENABLE_WPA3_OWE_STA is not set
# CONFIG_ESP_WIFI_ENABLE_WPA3_OWE_SOFTAP is not set
# CONFIG_MBEDTLS_SSL_PROTO_DTLS is not set
# CONFIG_MBEDTLS_X509_CRL_PARSE_C is not set
# CONFIG_MBEDTLS_X509_CSR_PARSE_C is not set
CONFIG_MBEDTLS_CERTIFICATE_BUNDLE_DEFAULT_CMN=y
EOF
cat > $W/trim-tlsclient.defaults <<'EOF'
CONFIG_MBEDTLS_TLS_CLIENT_ONLY=y
# CONFIG_MBEDTLS_SSL_CACHE_C is not set
EOF
cat > $W/trim-ipv6.defaults <<'EOF'
# CONFIG_LWIP_IPV6 is not set
EOF
cat > $W/trim-ble.defaults <<'EOF'
# CONFIG_BT_NIMBLE_ROLE_CENTRAL is not set
# CONFIG_BT_NIMBLE_ROLE_OBSERVER is not set
# CONFIG_BT_NIMBLE_50_FEATURE_SUPPORT is not set
EOF
cat $W/trim-net.defaults $W/trim-tlsclient.defaults > $W/trim-s.defaults
cat $W/trim-s.defaults $W/trim-ipv6.defaults > $W/trim-s6.defaults

M1="$G_DISPLAY $G_WEBWF $G_CAMERA $G_AUDIO $G_ULAB $G_HW MSGPACK"   # web workflow needs displayio
M2="$M1 $G_BLEWF $G_USBDEV ALARM"

build base        ""                         ""
build jpegfast    "$(off JPEGIO_FAST)"       ""
build net         ""                         "$W/trim-net.defaults"
build tlsclient   ""                         "$W/trim-tlsclient.defaults"
build ipv6        "$(off SOCKETPOOL_IPV6)"   "$W/trim-ipv6.defaults"
build blerole     ""                         "$W/trim-ble.defaults"
build displaywf   "$(off $G_DISPLAY $G_WEBWF)" ""
build camera      "$(off $G_CAMERA)"         ""
build audio       "$(off $G_AUDIO)"          ""
build ulab        "$(off $G_ULAB)"           ""
build webwf       "$(off $G_WEBWF)"          ""
build blewf       "$(off $G_BLEWF)"          ""
build hw          "$(off $G_HW)"             ""
build usbdev      "$(off $G_USBDEV)"         ""
build misc        "$(off $G_MISC)"           ""
build M1          "$(off $M1)"               ""
build M2          "$(off $M2)"               ""
build BEST1       "$(off $M1 JPEGIO_FAST SOCKETPOOL_IPV6)" "$W/trim-s6.defaults"
build BEST2       "$(off $M2 JPEGIO_FAST SOCKETPOOL_IPV6)" "$W/trim-s6.defaults"
echo "DONE $(date -Is) $(grep -c FAIL $RES) failed" > $W/VERDICT
