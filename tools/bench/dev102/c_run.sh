#!/bin/sh
# SPDX-License-Identifier: MIT
# b_run.sh <hang|...> <log>: (b) put the flagged hang app on the 16x, hold the brain ~25 s while the module
# counts its IWDG strikes, then probe it in its bootloader (no reset), then hard reset for code.py's rescue.
P=/dev/serial/by-id/usb-Raspberry_Pi_Pico_2_W_308F05591B251092-if00
S=cdabd9f333bcd95b39e339e3
cd ~/dev102
L=$2
waitp() { sleep 1; i=0; while [ ! -e $P ] && [ $i -lt 60 ]; do sleep 0.5; i=$((i+1)); done; }
echo "t0 $(date +%T)" > $L
./blrun.sh "\"app\": \"/d102_leds16_hang.bin\"" $L.flash > /dev/null; cat $L.flash >> $L
echo "flashed+reset $(date +%T)" >> $L
waitp; ./r.sh d102_cuthold.py "{\"cuts\": [[4, 1500], [11, 1500]], \"s\": 40}" 60 >> $L 2>&1
echo "hold done $(date +%T)" >> $L
waitp; ./r.sh d102_bl.py "{\"serial\": \"$S\", \"reset\": False}" 60 >> $L 2>&1
echo "probe done $(date +%T)" >> $L
timeout 30 python3 ~/brain-Pico/tools/pico.py run ~/brain-Pico/tools/usb_bench/hard_reset.py >/dev/null 2>&1
echo "rescue reset $(date +%T)" >> $L
sleep 150
./r.sh d102_state.py "{\"live_s\": 30}" 150 >> $L 2>&1
echo "END $(date +%T)" >> $L
