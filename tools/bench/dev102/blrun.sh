#!/bin/sh
# SPDX-License-Identifier: MIT
# blrun.sh '<extra CFG items>' <log> : 0xB0 to the 16x app + brain reset, then (before code.py's USB pass)
# run d102_bl.py with the extra CFG items on the module in its bootloader. Full output -> <log>.
P=/dev/serial/by-id/usb-Raspberry_Pi_Pico_2_W_308F05591B251092-if00
S=cdabd9f333bcd95b39e339e3
cd ~/dev102
./r.sh d102_bl.py "{\"serial\": \"$S\", \"enter\": True}" 60 > "$2" 2>&1
sleep 1; i=0; while [ ! -e $P ] && [ $i -lt 60 ]; do sleep 0.5; i=$((i+1)); done
./r.sh d102_bl.py "{\"serial\": \"$S\", $1}" 120 >> "$2" 2>&1
grep -E "^(0xB|apps|app |flash|BOOT|serial|hard|FLASH|Usb|.*Error:)" "$2"
