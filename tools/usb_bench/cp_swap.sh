#!/bin/sh
: "${BENCH_SUDO_PW:?set BENCH_SUDO_PW (Pi sudo password) in the environment}"
# SPDX-License-Identifier: MIT
# cp_swap.sh - run ON THE BENCH HOST (Pi4): install a CircuitPython .uf2 on the bench Pico
# without touching it (DEV-45 A/B tests). Files on CIRCUITPY survive a UF2 install.
#   PICO_SERIAL=<serial> sh cp_swap.sh <firmware.uf2> [pico.py dir, default ~/dev/pico]
# DEV-326: the Pico is named (PICO_SERIAL, or PICO_PORT=/dev/serial/by-id/...); the RP2350 drive
# used is the one on THAT Pico's USB connection (tools/usbdrive.py), never "the first RP2350 drive".
# Steps: pico.py runs a 3-line script that reboots into the UF2 loader -> the RP2350 drive
# appears -> mount, copy, sync -> the Pico reboots into the new CircuitPython -> print
# boot_out.txt. Needs sudo (password on stdin, as for uhubctl on the bench Pis).
set -u
UF2="$1"; P="${2:-$HOME/dev/pico}"; MNT=/mnt/rp2uf2
[ -f "$UF2" ] || { echo "no such uf2: $UF2"; exit 2; }
UD="python3 $(cd "$(dirname "$0")/.." && pwd)/usbdrive.py"
if [ -n "${PICO_PORT:-}" ]; then PORT=$($UD port --port "$PICO_PORT") || exit 2
elif [ -n "${PICO_SERIAL:-}" ]; then PORT=$($UD port --serial "$PICO_SERIAL") || exit 2
else echo "name the Pico: PICO_SERIAL=<serial> (or PICO_PORT=/dev/serial/by-id/...)"; exit 2; fi
export PICO_PORT="$PORT"
USBDEV=$($UD usbpath "$PORT") || exit 2
cat > /tmp/to_uf2.py <<'EOF'
import microcontroller
microcontroller.on_next_reset(microcontroller.RunMode.UF2)
microcontroller.reset()
EOF
( cd "$P" && timeout 30 python3 pico.py run /tmp/to_uf2.py 10 ) >/dev/null 2>&1
i=0; DRV=""; while [ -z "$DRV" ] && [ $i -lt 30 ]; do sleep 1; i=$((i+1)); DRV=$($UD drive "$USBDEV" RP2350 2>/dev/null); done
[ -n "$DRV" ] || { echo "UF2 drive of $PORT did not appear (Pico wedged? needs a replug)"; exit 3; }
echo "$BENCH_SUDO_PW" | sudo -S -p "" mkdir -p $MNT
echo "$BENCH_SUDO_PW" | sudo -S -p "" mount "$DRV" $MNT || exit 4
echo "$BENCH_SUDO_PW" | sudo -S -p "" cp "$UF2" $MNT/ ; sync
echo "$BENCH_SUDO_PW" | sudo -S -p "" umount $MNT 2>/dev/null
i=0; while [ ! -e "$PORT" ] && [ $i -lt 40 ]; do sleep 1; i=$((i+1)); done
sleep 5
cat > /tmp/ver.py <<'EOF'
import os; print(os.uname().version)
EOF
cd "$P"; for t in 1 2 3; do timeout 30 python3 pico.py run /tmp/ver.py 10 && break; sleep 3; done
