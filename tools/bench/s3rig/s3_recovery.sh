#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# s3_recovery.sh - DEV-225: flash the recovery set of build_brain_s3.py --board zero-slots on a bench S3 over its console.
#
#   PICO_PORT=<S3 console> bash s3_recovery.sh RECOVERY wipe|keep|restore [BACKUP folder, default ./s3bak]
#
#   wipe      saves the Store and the drive to BACKUP, erases the WHOLE chip, writes the wipe set: setup mode
#   keep      writes everything except the Store: WiFi and settings survive, the product is downloaded again
#   restore   writes the Store and the drive of BACKUP back (RECOVERY is not used, give any word)
# No hands needed: download mode is entered from the running program. About 3 minutes at 115200 baud.
# ESPTOOL = the esptool command, default "esptool" (5.x).
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
R=$1; MODE=$2; BAK=${3:-./s3bak}; P=${PICO_PORT:?}
E="${ESPTOOL:-esptool} --port $P --before no-reset"
mkdir -p "$BAK"
(cd "$HERE/../.." && python3 - <<'PY'
import os, time, pico
p = pico.Pico(os.environ["PICO_PORT"]); p.enter_raw()
p.ser.write(b"import microcontroller as m\nm.on_next_reset(m.RunMode.BOOTLOADER)\nm.reset()\n\x04")
time.sleep(1)
PY
) || exit 1
sleep 1
flash() { $E --after watchdog-reset write-flash "$@" | tee /dev/stderr | grep -c "Hash of data verified"; }
case $MODE in
  wipe)
    $E --after no-reset read-flash 0x9000 0x5000 "$BAK/nvs.bin" >/dev/null
    $E --after no-reset read-flash 0x3b0000 0x50000 "$BAK/drive.bin" >/dev/null
    [ "$(stat -c %s "$BAK/nvs.bin")" = 20480 ] && [ "$(stat -c %s "$BAK/drive.bin")" = 327680 ] || {
      echo "RESULT SETUP: backup not complete, nothing erased"; exit 2; }
    $E --after no-reset erase-flash >/dev/null || exit 1
    N=$(flash 0 "$R"/*-boot.bin 0x9000 "$R"/*-nvs-blank.bin 0xe000 "$R"/*-otadata.bin 0x10000 "$R"/*-app.bin 0x3b0000 "$R"/*-fs.bin); W=5 ;;
  keep)
    N=$(flash 0 "$R"/*-boot.bin 0xe000 "$R"/*-otadata.bin 0x10000 "$R"/*-app.bin 0x3b0000 "$R"/*-fs.bin); W=4 ;;
  restore)
    N=$(flash 0x9000 "$BAK/nvs.bin" 0x3b0000 "$BAK/drive.bin"); W=2 ;;
  *) echo "RESULT SETUP: wipe, keep or restore"; exit 2 ;;
esac
[ "$N" = "$W" ] && echo "RESULT PASS: $N parts written and verified" || { echo "RESULT FAIL: $N of $W parts verified"; exit 1; }
