#!/bin/sh
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# planx_forensic.sh - DEV-317 test plan X, Pi side. READ-ONLY look at a PicoHub power manager (CH32X035) that
# went silent, BEFORE anything erases the evidence. Needs the WCH-LinkE clamped on the PicoHub's J8 pads.
#   sh planx_forensic.sh [label]          -> ~/runs/dev317/forensic_<time>_<label>.txt
# It NEVER writes, erases or unprotects: no -w, no -p, no -u, no -E. Recovery is a separate, deliberate step:
#   minichlink -p ; minichlink -w picohub_swd.bin 0x08000000 ; minichlink -b
# Note: minichlink reads halt the core, so run this only after the chip has already failed.
ML=/home/noknok/dev/ch32fun/minichlink/minichlink
OUT=~/runs/dev317
mkdir -p "$OUT"
F="$OUT/forensic_$(date +%Y%m%d_%H%M%S)_${1:-x035}.txt"
{
  echo "== DEV-317 forensic $(date -Is) label=${1:-x035}"
  echo "== lsusb (LinkE must be 1a86:8010)"; lsusb | grep -i 1a86
  echo "== chip info (-i)";               $ML -i 2>&1
  echo "== option bytes 0x1FFFF800 x16 (RDPR byte 0: 0xA5 = not protected)"; $ML -r + 0x1FFFF800 16 2>&1
  echo "== stage-0 head 0x08000000 x64";  $ML -r + 0x08000000 64 2>&1
  echo "== stage-1 head 0x08000400 x64";  $ML -r + 0x08000400 64 2>&1
  echo "== app head (layout 3) 0x08001400 x64"; $ML -r + 0x08001400 64 2>&1
  echo "== SRAM head 0x20000000 x64";     $ML -r + 0x20000000 64 2>&1
} > "$F" 2>&1
echo "RESULT forensic written: $F"
grep -E "RDPR|Read protection|protect|rror|0x1FFFF800" "$F" | head -8
