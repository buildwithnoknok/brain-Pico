#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# build_cp_usbhost.sh - DEV-319 / D-019: build CircuitPython for the S3 brain boards from UNCHANGED upstream
# source at a pinned commit. USB host comes from upstream itself: adafruit/circuitpython#12026 (merged 4 Dec 2026,
# merge commit 22f8155, first upstream commit with it; first release with it: 11.0.0 = the pin since DEV-301) sets
# CIRCUITPY_USB_HOST = 1 and CIRCUITPY_MAX3421E = 0 in the board files of both boards. (MAX3421E=0 matters: with
# the espressif default 1, TinyUSB uses the MAX3421E SPI driver and usb_host.Port() panics in hcd_init.) The
# script refuses a pin whose board files lack them. Default pin: the tag 11.0.0 (13 Dec 2026, DEV-301; also has the
# hashlib fix #11995). Any tag or commit can be given as $1. No fork, no patches. Unattended: logs to ~/runs/cpbuild/<time>.log, verdict to ~/runs/cpbuild/VERDICT.
#   nohup bash build_cp_usbhost.sh [commit] > /dev/null 2>&1 &
# Output: ~/runs/cpbuild/out/<board>-<short>-usbhost-uartcon.{bin,uf2} + SHA256SUMS
#
# Console on UART0 (TX GPIO43, RX GPIO44), always: decision D-020 option B (Christopher, 4 Dec 2026) = ONE S3
# brain image for bench and product. The upstream DevKitC / Zero board files have no UART console, so without it a
# brain whose USB port is a host has no console at all. Added through build flags only (COPT), source unchanged;
# not pushed upstream. Output <board>-<short>-usbhost-uartcon.{bin,uf2}. Becomes part of the DEV-158 brain image
# pipeline (CP image + our files), DEV-322.
set -u
PIN=${1:-11.0.0}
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
# Our own files first (submodule pointers still point at the previous build's commit after a checkout), then
# sync the submodules to this commit and check again: everything, submodules included, must be upstream as-is.
git status --porcelain --ignore-submodules=all | grep -q . && verdict "FAIL tree not clean (would not be unchanged upstream)"
(cd ports/espressif && make fetch-port-submodules >/dev/null) || verdict "FAIL submodules"
git status --porcelain | grep -q . && verdict "FAIL submodules not at this commit (would not be unchanged upstream)"
cd ports/espressif
[ -d ~/.espressif ] || ./esp-idf/install.sh esp32s3 || verdict "FAIL idf install"
. ./esp-idf/export.sh >/dev/null || verdict "FAIL idf export"
pip install -q -r $SRC/requirements-dev.txt || verdict "FAIL pip"
make -C $SRC/mpy-cross -j4 >/dev/null || verdict "FAIL mpy-cross"
SHORT=${PIN:0:7}
SUF=usbhost-uartcon
# single quotes INSIDE the value: make pastes CFLAGS into a shell command line, where ( and & are special
COPTS="'-DCIRCUITPY_CONSOLE_UART_TX=(&pin_GPIO43)' '-DCIRCUITPY_CONSOLE_UART_RX=(&pin_GPIO44)'"
for B in $BOARDS; do
  echo "== build $B"
  D=build-$B-uartcon
  MK=boards/$B/mpconfigboard.mk
  grep -q '^CIRCUITPY_USB_HOST *= *1' $MK && grep -q '^CIRCUITPY_MAX3421E *= *0' $MK \
    || verdict "FAIL $B: upstream board file at this pin lacks USB_HOST=1 / MAX3421E=0 (pin older than 22f8155?)"
  rm -rf $D   # always clean: make does not notice a changed flag (stale max3421e_module link error, 4 Dec)
  make -j3 BOARD=$B BUILD=$D ${COPTS:+COPT="$COPTS"} || verdict "FAIL build $B"
  for e in bin uf2; do cp $D/firmware.$e $R/out/$B-$SHORT-$SUF.$e 2>/dev/null; done
  mkdir -p $R/elf && cp $D/firmware.elf $R/elf/$B-$SHORT-$SUF.elf   # to decode a crash address later
  grep -a -q usb_host $D/firmware.bin || verdict "FAIL $B built but no usb_host module in it"
done
(cd $R/out && sha256sum *-usbhost* > SHA256SUMS)   # every build kept in out/, not only this pin
verdict "PASS"
