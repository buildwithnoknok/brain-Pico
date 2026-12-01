#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-190: online OTA pass only (due + hard reset), then read + probe. usage: due_cycle.sh <label>
B=~/dev/brain-Pico/tools/bench; T=~/dev/brain-Pico/tools; L=~/dev/dev190/runs/$1.log
: > $L
run() { for i in 1 2 3 4; do timeout $(( ${2:-40} + 30 )) python3 $T/pico.py run "$1" ${2:-40} > /tmp/d190_out.txt 2>&1; grep -q "$3" /tmp/d190_out.txt && return 0; sleep 6; done; return 1; }
echo "=== $(date +%T) due" >> $L
timeout 60 python3 $T/pico.py run $B/bench_dev133_due.py 30 >> $L 2>&1
sleep ${2:-210}
echo "=== $(date +%T) read after due" >> $L
run $B/bench_dev133_read.py 40 "nvm" ; cat /tmp/d190_out.txt >> $L
echo "=== $(date +%T) probe" >> $L
run ~/dev/dev190/probe.py 60 "enumerate_all" ; cat /tmp/d190_out.txt >> $L
echo "DONE $(date +%T)" >> $L
