#!/bin/bash
# SPDX-License-Identifier: MIT
# bench_flash_image.sh - flash a one-file brain image onto a bench Pico 2 W WITHOUT pressing
# BOOTSEL, and prove it boots (DEV-158, QA T-BRAIN-062). Runs on a bench Pi (noknok-pi / Pi4RFID).
#
#   PICO_SERIAL=<serial> BENCH_SUDO_PW=... ./bench_flash_image.sh <image.uf2|recovery|wipe> [console_seconds] [outdir]
#
# Which board (DEV-444, the rule of tools/pico.py): PICO_SERIAL names it (or PICO_PORT=/dev/serial/by-id/...).
# Without a name there must be exactly one Pico; with two the script stops before it touches either.
# The RP2350 drive and the console after the copy are taken from that board's own USB connection
# (tools/usbdrive.py), never "the first one found".
# recovery / wipe = download the fixed-name file of the LATEST GitHub Release and check its .sha256.
# Steps: read the Store (nvm) sha256 + file list (before) -> REPL: on_next_reset(UF2) + reset ->
# mount the RP2350 drive -> copy the image -> log the console -> read Store sha256 + file list (after).
# Verdict lines at the end:
#   recovery image: Store sha256 unchanged, and the brain boots (a "[boot]" or "[ap]" line)
#   -wipe image:    Store holds no module state (no "cdab" UID), and the "Hotspot started" line
#   both:           file list = the image manifest + boot_out.txt (when the .json is next to the .uf2)
# WARNING: the image replaces the WHOLE filesystem (bench files, /data). The -wipe image also
# erases the Store (WiFi copy). Back up first (see tools/restore/), never on someone's brain.
# Needs the repo's tools folder (pico.py, usbdrive.py; PICO_PY=<path> = another pico.py) and the Pico on USB.
set -u
TOOLS=$(cd "$(dirname "$0")/.." && pwd) || exit 2
IMG=${1:?image.uf2, recovery or wipe}; SECS=${2:-60}; OUT=${3:-$HOME/flash_image_$(date +%Y%m%d_%H%M%S)}
PICO=${PICO_PY:-$TOOLS/pico.py}
USBDRIVE() { python3 "$TOOLS/usbdrive.py" "$@"; }

# --- the board, before anything is downloaded, stopped or written ---
if [ -z "${PICO_PORT:-}" ]; then
  PICO_SERIAL=$(python3 "$TOOLS/pico.py" serial) || { echo "VERDICT FAIL which board? name it with PICO_SERIAL (nothing touched)"; exit 2; }
  [ -n "$PICO_SERIAL" ] || { echo "VERDICT FAIL no Pico on USB (nothing touched)"; exit 2; }
  PICO_PORT=$(USBDRIVE port --serial "$PICO_SERIAL") || { echo "VERDICT FAIL Pico $PICO_SERIAL not found (nothing touched)"; exit 2; }
fi
# A ttyACM number can belong to another board after the reset, and only a Pico has a RP2350 drive.
case "$PICO_PORT" in /dev/serial/by-id/usb-Raspberry_Pi_Pico*) ;;
  *) echo "VERDICT FAIL $PICO_PORT is not a Pico's /dev/serial/by-id/ name (nothing touched)"; exit 2;; esac
USBDEV=$(USBDRIVE usbpath "$PICO_PORT") || { echo "VERDICT FAIL $PICO_PORT is not a Pico on USB (nothing touched)"; exit 2; }
echo "board: $PICO_PORT ($USBDEV)"
export PICO_PORT; unset PICO_SERIAL      # every pico.py call below talks to this board only

mkdir -p "$OUT"; cd "$OUT" || exit 2
if [ "$IMG" = recovery ] || [ "$IMG" = wipe ]; then
  U=https://github.com/buildwithnoknok/brain-Pico/releases/latest/download/noknok-brain-$IMG.uf2
  curl -sSLO "$U" && curl -sSLO "$U.sha256" && sha256sum -c "noknok-brain-$IMG.uf2.sha256" || { echo "VERDICT FAIL download"; exit 1; }
  IMG=$OUT/noknok-brain-$IMG.uf2
fi
IMG=$(readlink -f "$IMG"); WIPE=0; case "$IMG" in *wipe*) WIPE=1;; esac

cat > probe.py <<'EOF'
import microcontroller, os, binascii, hashlib
nv = bytes(microcontroller.nvm[0:4096])
print("NVM_SHA", binascii.hexlify(hashlib.new("sha256", nv).digest()).decode())
print("NVM_UIDS", nv.count(b"cdab"))
def walk(p):
    for n in sorted(os.listdir(p)):
        q = p.rstrip("/") + "/" + n
        if os.stat(q)[0] & 0x4000: walk(q)
        else: print("FILE", q)
walk("/")
EOF
printf 'import microcontroller\nmicrocontroller.on_next_reset(microcontroller.RunMode.UF2)\nmicrocontroller.reset()\n' > bootsel.py

timeout 120 python3 "$PICO" run probe.py > before.txt 2>&1
grep -q NVM_SHA before.txt || { echo "VERDICT FAIL no REPL before flashing"; exit 1; }
timeout 30 python3 "$PICO" run bootsel.py > /dev/null 2>&1
# The USB device path stays the same while the board is in its UF2 loader. Exit 2 = several drives on it: stop.
DEV=
for i in $(seq 1 30); do
  DEV=$(USBDRIVE drive "$USBDEV" RP2350 2> drive_err.txt); RC=$?
  [ $RC = 1 ] || break
  sleep 1
done
[ $RC = 0 ] && [ -n "$DEV" ] || { echo "VERDICT FAIL no RP2350 drive of this board: $(cat drive_err.txt)"; exit 1; }
S() { sudo -S "$@" <<<"${BENCH_SUDO_PW:?export BENCH_SUDO_PW}" 2>/dev/null; }
S mkdir -p /mnt/rp2350 && S mount "$DEV" /mnt/rp2350 || { echo "VERDICT FAIL mount"; exit 1; }
T0=$(date +%s.%N); S cp "$IMG" /mnt/rp2350/; sync; S umount -l /mnt/rp2350
echo "copied $(basename "$IMG") to $DEV"
python3 - "$SECS" "$T0" "$TOOLS" > console.txt <<'PY'
import sys, time, serial
secs, t0 = float(sys.argv[1]), float(sys.argv[2]); port = None
sys.path.insert(0, sys.argv[3])
import pico
while time.time() - t0 < 60 and not port:
    port = pico.brain_port()        # PICO_PORT: this board's console only, None while it is away
    time.sleep(0.5)
print("console %s at +%.1fs" % (port, time.time() - t0)); sys.stdout.flush()
if port:
    s = serial.Serial(port, 115200, timeout=0.5); end = time.time() + secs
    while time.time() < end:
        l = s.readline()
        if l: print("+%5.1f %s" % (time.time() - t0, l.decode(errors="replace").rstrip())); sys.stdout.flush()
PY
cat console.txt | head -12
timeout 120 python3 "$PICO" run probe.py > after.txt 2>&1
# DEV-357: the probe stops the program in the REPL; restart it so the brain serves /rpc again
timeout 30 python3 "$PICO" reset > /dev/null 2>&1

V=PASS
if [ $WIPE = 1 ]; then
  grep -q "Hotspot started" console.txt && echo "hotspot: yes" || { echo "hotspot: NO"; V=FAIL; }
  [ "$(grep NVM_UIDS after.txt | awk '{print $2}' | tr -d '\015')" = 0 ] && echo "Store: no module state (wiped)" || { echo "Store: still holds module state"; V=FAIL; }
else
  grep -qE "\[boot\]|\[ap\]" console.txt && echo "boot: yes" || { echo "boot: NO"; V=FAIL; }
  [ "$(grep NVM_SHA before.txt)" = "$(grep NVM_SHA after.txt)" ] && echo "Store: unchanged" || { echo "Store: CHANGED"; V=FAIL; }
fi
J=${IMG%.uf2}.json
if [ -f "$J" ]; then
  python3 - "$J" after.txt <<'PY' || V=FAIL
import json, sys
m = json.load(open(sys.argv[1]))
want = {"/" + (f["path"] if isinstance(f, dict) else f) for f in m["files"]} | {"/boot_out.txt"}
got = {l.split()[1] for l in open(sys.argv[2]) if l.startswith("FILE ")}
got = {g for g in got if not g.startswith("/data/")}   # /data appears after setup
print("files: extra", sorted(got - want), "missing", sorted(want - got))
sys.exit(0 if got == want else 1)
PY
else
  echo "files: not checked (no manifest .json next to the image)"
fi
echo "VERDICT $V  (log folder $OUT)"
