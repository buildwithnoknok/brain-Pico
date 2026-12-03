#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# build_cp_usbhost.sh - DEV-319 / D-019: build CircuitPython for the S3 brain boards from UNCHANGED upstream
# source at a pinned commit, with ONE build flag: CIRCUITPY_USB_HOST=1 (official builds leave it off).
# No fork, no patches. Unattended: logs to ~/runs/cpbuild/<time>.log, verdict to ~/runs/cpbuild/VERDICT.
#   nohup bash build_cp_usbhost.sh [commit] > /dev/null 2>&1 &
# Output: ~/runs/cpbuild/out/<board>-<short>-usbhost.{bin,uf2} + SHA256SUMS
#
# BENCH console variant (DEV-319, 3 Dec 2026): CONSOLE_UART=1 bash build_cp_usbhost.sh
# The upstream DevKitC / Zero board files have NO UART console: the REPL runs only on the USB port, so a
# board whose USB port is a HOST has no console at all. This variant adds the console on UART0
# (TX GPIO43, RX GPIO44) through build flags only (COPT), source still unchanged, separate build dir;
# output <board>-<short>-usbhost-uartcon.{bin,uf2}. For bench rigs; the product image question is D-020.
set -u
PIN=${1:-8a92441725222be40f2b3ae5649dccd150859588}
BOARDS="waveshare_esp32_s3_zero espressif_esp32s3_devkitc_1_n8r8"
R=~/runs/cpbuild; mkdir -p $R/out; LOG=$R/$(date +%Y%m%d_%H%M%S).log
exec >>"$LOG" 2>&1
verdict() { echo "$1 $(date -Is) pin=$PIN log=$LOG" > $R/VERDICT; echo "VERDICT $1"; exit 0; }
echo "== start $(date -Is) pin $PIN"
sudo -n apt-get install -y -q git wget flex bison gperf cmake ninja-build ccache libffi-dev libssl-dev dfu-util \
  libusb-1.0-0 python3-venv gettext >/dev/null || verdict "FAIL apt"
SRC=~/build/circuitpython
if [ ! -d $SRC/.git ]; then mkdir -p ~/build && git clone -q --filter=blob:none https://github.com/adafruit/circuitpython.git $SRC || verdict "FAIL clone"; fi
cd $SRC && git fetch -q origin && git checkout -q --detach $PIN || verdict "FAIL checkout"
git status --porcelain | grep -q . && verdict "FAIL tree not clean (would not be unchanged upstream)"
cd ports/espressif && make fetch-port-submodules >/dev/null || verdict "FAIL submodules"
[ -d ~/.espressif ] || ./esp-idf/install.sh esp32s3 || verdict "FAIL idf install"
. ./esp-idf/export.sh >/dev/null || verdict "FAIL idf export"
pip install -q -r $SRC/requirements-dev.txt || verdict "FAIL pip"
make -C $SRC/mpy-cross -j4 >/dev/null || verdict "FAIL mpy-cross"
SHORT=${PIN:0:7}
SUF=usbhost; COPTS=""
if [ "${CONSOLE_UART:-0}" = 1 ]; then
  SUF=usbhost-uartcon
  # single quotes INSIDE the value: make pastes CFLAGS into a shell command line, where ( and & are special
  COPTS="'-DCIRCUITPY_CONSOLE_UART_TX=(&pin_GPIO43)' '-DCIRCUITPY_CONSOLE_UART_RX=(&pin_GPIO44)'"
fi
for B in $BOARDS; do
  echo "== build $B"
  D=build-$B; [ -n "$COPTS" ] && D=build-$B-uartcon
  make -j3 BOARD=$B BUILD=$D CIRCUITPY_USB_HOST=1 ${COPTS:+COPT="$COPTS"} || verdict "FAIL build $B"
  for e in bin uf2; do cp $D/firmware.$e $R/out/$B-$SHORT-$SUF.$e 2>/dev/null; done
  grep -a -q usb_host $D/firmware.bin || verdict "FAIL $B built but no usb_host module in it"
done
(cd $R/out && sha256sum *-$SHORT-usbhost* > SHA256SUMS)
verdict "PASS"
