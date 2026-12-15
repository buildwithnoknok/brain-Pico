#!/bin/sh
# SPDX-License-Identifier: MIT
# r.sh <script.py> '<CFG python dict>' [timeout] : run a dev102 bench script on the rig3 brain with CFG filled in
export PICO_PORT=/dev/serial/by-id/usb-Raspberry_Pi_Pico_2_W_308F05591B251092-if00
cd ~/dev102
sed "s|^CFG = {}\$|CFG = $2|" "$1" > /tmp/r_$$.py
timeout ${3:-120} python3 ~/brain-Pico/tools/pico.py run /tmp/r_$$.py 2>&1
rm -f /tmp/r_$$.py
