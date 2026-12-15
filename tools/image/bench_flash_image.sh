#!/bin/bash
# SPDX-License-Identifier: MIT
# bench_flash_image.sh - flash a one-file brain image onto a bench Pico 2 W WITHOUT pressing
# BOOTSEL, and prove it boots (DEV-158, QA T-BRAIN-062). Runs on a bench Pi (noknok-pi / Pi4RFID).
#
#   BENCH_SUDO_PW=... ./bench_flash_image.sh <image.uf2|recovery|wipe> [console_seconds] [outdir]
#
# recovery / wipe = download the fixed-name file of the LATEST GitHub Release and check its .sha256.
# Steps: read the Store (nvm) sha256 + file list (before) -> REPL: on_next_reset(UF2) + reset ->
# mount the RP2350 drive -> copy the image -> log the console -> read Store sha256 + file list (after).
# Verdict lines at the end:
#   recovery image: Store sha256 unchanged, and the brain boots (a "[boot]" or "[ap]" line)
#   -wipe image:    Store holds no module state (no "cdab" UID), and the "Hotspot started" line
#   both:           file list = the image manifest + boot_out.txt (when the .json is next to the .uf2)
# WARNING: the image replaces the WHOLE filesystem (bench files, /data). The -wipe image also
# erases the Store (WiFi copy). Back up first (see tools/restore/), never on someone's brain.
# Needs ~/dev/pico/pico.py (the bench REPL tool) and the Pico on USB.
set -u
IMG=${1:?image.uf2, recovery or wipe}; SECS=${2:-60}; OUT=${3:-$HOME/flash_image_$(date +%Y%m%d_%H%M%S)}
PICO=${PICO_PY:-$HOME/dev/pico/pico.py}; mkdir -p "$OUT"; cd "$OUT" || exit 2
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
for i in $(seq 1 30); do DEV=$(lsblk -rno NAME,LABEL | awk '$2=="RP2350"{print "/dev/"$1}'); [ -n "$DEV" ] && break; sleep 1; done
[ -z "$DEV" ] && { echo "VERDICT FAIL no RP2350 drive"; exit 1; }
S() { sudo -S "$@" <<<"${BENCH_SUDO_PW:?export BENCH_SUDO_PW}" 2>/dev/null; }
S mkdir -p /mnt/rp2350 && S mount "$DEV" /mnt/rp2350 || { echo "VERDICT FAIL mount"; exit 1; }
T0=$(date +%s.%N); S cp "$IMG" /mnt/rp2350/; sync; S umount -l /mnt/rp2350
echo "copied $(basename "$IMG") to $DEV"
python3 - "$SECS" "$T0" > console.txt <<'PY'
import sys, time, glob, serial, subprocess
secs, t0 = float(sys.argv[1]), float(sys.argv[2]); port = None
while time.time() - t0 < 60 and not port:
    for p in sorted(glob.glob("/dev/ttyACM*")):
        info = subprocess.run(["udevadm", "info", "-q", "property", "-n", p], capture_output=True, text=True).stdout
        if "ID_VENDOR_ID=239a" in info and "ID_USB_INTERFACE_NUM=00" in info: port = p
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
