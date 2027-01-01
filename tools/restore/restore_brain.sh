#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# restore_brain.sh - reformat a brain Pico and restore it from THIS repo checkout (DEV-84).
#
#   tools/restore/restore_brain.sh (--serial SERIAL | --port PATH) [--data DIR] [--mpy DIR]
#                                  [--settings FILE] [--allow-source] [--yes] [--no-backup] [--dry-run]
#                                  [--no-netcheck]
#
# Use it when a brain's filesystem is corrupted or code.py is gone after a power cut
# (DEV-18 / ADR-003). It takes the code straight from software/ in this checkout, so
# the brain always gets the current code - there is no second copy to go stale.
#
# What it does:
#   1. backs the Pico up (backup_brain.sh, read-only)           [skip: --no-backup]
#   2. reformats CIRCUITPY (erase_fs.py)                         DESTROYS the files
#   3. copies code, libraries, settings.toml, then boot.py LAST  (a fresh FS shows its
#      drive to the Pi; the files go over that mount - see below)
#   4. clears the crash-strike counter, hard-resets and verifies (verify_brain.py,
#      bench_fs_policy.py), then hard-resets once more so the brain is left running
#      code.py (product or noknok-setup-xxxx WiFi), never idle at the REPL (DEV-114)
#   5. DEV-349: when the restored brain has WiFi set up (data/wifi.json in --data), listens
#      to its console (net_check.py, sends nothing) until the product starts and pings it:
#      a brain that answers before its product starts and goes silent after it ("deaf",
#      the DEV-335 symptom) ends as RESTORE FAILED, not RESTORE OK.  [skip: --no-netcheck]
#
#   --serial S    REQUIRED (or --port): the brain Pico's USB serial number, as in
#                 /dev/serial/by-id/usb-Raspberry_Pi_Pico_2_W_<S>-if00 (e.g. 308F05591B251092).
#   --port PATH   the brain's serial port instead (/dev/serial/by-id/...).
#                 DEV-326: the script used "the first CIRCUITPY drive" and once wrote the Pico
#                 brain files onto another board's drive. Now everything (REPL, backup, drive)
#                 goes to the named board only, its drive is found through its own USB
#                 connection (tools/usbdrive.py), the board must be an RP2 (Pico), and the
#                 script refuses (before the erase) when any OTHER board shows a CIRCUITPY
#                 drive on this host: after the erase there would be two.
#
# Everything that decides what ends up on the brain is resolved BEFORE the erase, and the
# script stops there if it cannot do it properly (nothing is wiped on a half-plan).
#
#   --data DIR    put back a backup made by backup_brain.sh: data/ (wifi.json, product.py,
#                 firmware cache), noknok_state.json, noknok_roles.json AND the backup's
#                 settings.toml (the maker's pins, e.g. I2C on GP20/21) - see --settings.
#                 Without --data the brain comes back factory-fresh with the repo's
#                 settings.toml (PicoHub pins: I2C GP10/11 + GP20/21, USB GP0/1) and opens the noknok-setup-xxxx WiFi.
#   --settings F  use this settings.toml instead (wins over the backup's and the repo's).
#   --mpy DIR     directory with noknok.mpy, noknok_rpc.mpy, noknok_usb.mpy and
#                 module_flasher.mpy built by tools/build_mpy.ps1 for the CircuitPython
#                 version on the Pico. Libraries MUST be .mpy: noknok.py is ~190 KB of
#                 source and does not fit the Pico's RAM next to a product (MemoryError).
#                 Without --mpy the script uses, in this order: mpy-cross on this host
#                 ($MPY_CROSS or on the PATH; its version must match the Pico's), else the
#                 four .mpy found in the --data backup (the brain's own libraries).
#   --allow-source  no .mpy available? install the .py sources instead. Only for a small
#                 product: a big one (e.g. Smart Lamp Maxi) crashes with MemoryError.
#   --dry-run     resolve and print the plan, change nothing (no erase, no copy).
#   --no-netcheck skip step 5 (e.g. this host is not on the brain's WiFi network).
#   --yes         do not ask for the ERASE confirmation
#
# Runs on the bench host (Linux, e.g. the Pi4). Other boards may be attached, but while it
# runs only the named brain may show a CIRCUITPY drive (it refuses otherwise).
# Needs python3 + pyserial (tools/pico.py). Mounting the fresh drive uses udisksctl or,
# failing that, `sudo mount`: passwordless sudo, or a prompt in a terminal, or the
# password in the environment variable PICO_SUDO_PASS for an unattended run.
# Nothing is stored anywhere.
# DEV-349: which of these will work is PROVEN before the erase (udisks: polkit's pkcheck
# says this process may mount; sudo: `sudo -n true`, a checked PICO_SUDO_PASS, or the
# password typed now in a terminal). If none does, the script stops - nothing erased.
# (7 Dec 2026 it erased first and only then found that it could not mount: the brain was
# left empty.)
#
# Why a mount: after the reformat the drive is visible (there is no boot.py yet) and the
# Pi auto-mounts it. While the host holds the filesystem, the Pico cannot write to it
# over the REPL, so the files go through the mount. boot.py is copied last, so the drive
# only disappears again (read-only brain, NOKNOK_USB_DRIVE = 0) at the final reset.
set -u

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
SW=$REPO/software
PICO="python3 $REPO/tools/pico.py"
LIBS="noknok noknok_board noknok_rpc noknok_usb module_flasher noknok_fetch noknok_feeds noknok_clock noknok_ntp noknok_guard noknok_install noknok_release noknok_signed noknok_orders noknok_update noknok_sigverify noknok_main noknok_controls noknok_pair noknok_rewifi noknok_secret noknok_fit noknok_signal noknok_alerts noknok_thirdparty noknok_tp_rpc noknok_tp_info noknok_tp_veml7700 noknok_tp_tmp102 noknok_tp_lsm6dsox noknok_tp_ads1115 noknok_tp_msa311 noknok_tp_ssd1306 noknok_tp_soldered_pir"     # what code.py (and DEV-248: products) import, see build_mpy.ps1

DATA=""; MPYDIR=""; SETTINGS=""; ALLOW_SRC=0; YES=0; BACKUP=1; DRY=0; SERIAL=""; PORTARG=""; NETCHECK=1
while [ $# -gt 0 ]; do
  case "$1" in
    --serial) SERIAL=${2:-}; shift 2 ;;
    --port) PORTARG=${2:-}; shift 2 ;;
    --data) DATA=${2:-}; shift 2 ;;
    --mpy) MPYDIR=${2:-}; shift 2 ;;
    --settings) SETTINGS=${2:-}; shift 2 ;;
    --allow-source) ALLOW_SRC=1; shift ;;
    --yes) YES=1; shift ;;
    --no-backup) BACKUP=0; shift ;;
    --dry-run) DRY=1; shift ;;
    --no-netcheck) NETCHECK=0; shift ;;
    -h|--help) sed -n '2,75p' "$0"; exit 0 ;;
    *) echo "unknown option $1 (see --help)"; exit 2 ;;
  esac
done

# ── Resolve the plan (nothing is touched yet) ───────────────────────────────────
# DEV-326: the target board is named explicitly; pico.py (and backup_brain.sh through it) gets
# its port via PICO_PORT, so no step can fall back to "the first Pico found".
USBDRIVE="python3 $REPO/tools/usbdrive.py"
if [ -n "$SERIAL" ]; then PORT=$($USBDRIVE port --serial "$SERIAL") || exit 2
elif [ -n "$PORTARG" ]; then PORT=$($USBDRIVE port --port "$PORTARG") || exit 2
else echo "name the brain: --serial SERIAL or --port /dev/serial/by-id/... (see --help) - nothing erased"; exit 2
fi
export PICO_PORT=$PORT; unset PICO_SERIAL
USBDEV=$($USBDRIVE usbpath "$PORT") || exit 2
other_cp() { $USBDRIVE others "$USBDEV" CIRCUITPY | tr '\n' ' '; }
for f in code.py safemode.py settings.toml boot.py $(for l in $LIBS; do echo $l.py; done); do
  [ -f "$SW/$f" ] || { echo "missing $SW/$f - nothing erased"; exit 1; }
done
[ -d "$SW/lib" ] || { echo "missing $SW/lib - nothing erased"; exit 1; }
if [ -n "$DATA" ] && [ ! -d "$DATA" ]; then echo "--data $DATA is not a directory"; exit 1; fi
if [ -n "$SETTINGS" ] && [ ! -f "$SETTINGS" ]; then echo "--settings $SETTINGS is not a file"; exit 1; fi
if [ -n "$MPYDIR" ] && [ ! -d "$MPYDIR" ]; then echo "--mpy $MPYDIR is not a directory"; exit 1; fi

# settings.toml: --settings > the backup's > the repo default.
if [ -n "$SETTINGS" ]; then SETTINGS_SRC=$SETTINGS; SETTINGS_WHY="--settings"
elif [ -n "$DATA" ] && [ -f "$DATA/settings.toml" ]; then SETTINGS_SRC=$DATA/settings.toml; SETTINGS_WHY="the backup's (the maker's pins)"
else SETTINGS_SRC=$SW/settings.toml; SETTINGS_WHY="repo default (I2C on GP8/GP9)"
fi

# Libraries as .mpy: --mpy > mpy-cross on this host > the backup's own > (--allow-source) .py
have_all_mpy() { for l in $LIBS; do [ -f "$1/$l.mpy" ] || return 1; done; }
LIBMODE=""; LIBDIR=""; TMPMPY=""
if [ -n "$MPYDIR" ]; then
  have_all_mpy "$MPYDIR" || { echo "--mpy $MPYDIR must hold: $(for l in $LIBS; do printf '%s.mpy ' $l; done)- nothing erased"; exit 1; }
  LIBMODE=mpy; LIBDIR=$MPYDIR; LIBWHY="--mpy $MPYDIR"
else
  XC=${MPY_CROSS:-$(command -v mpy-cross 2>/dev/null || true)}
  if [ -n "$XC" ] && [ -x "$XC" ]; then
    TMPMPY=$(mktemp -d); ok=1
    for l in $LIBS; do "$XC" -O1 -o "$TMPMPY/$l.mpy" "$SW/$l.py" >/dev/null 2>&1 || ok=0; done
    if [ $ok -eq 1 ]; then LIBMODE=mpy; LIBDIR=$TMPMPY; LIBWHY="compiled here with $XC (version must match the Pico's CircuitPython)"
    else echo "(mpy-cross at $XC failed on the sources - trying the next source)"; fi
  fi
  if [ -z "$LIBMODE" ] && [ -n "$DATA" ] && have_all_mpy "$DATA"; then
    LIBMODE=mpy; LIBDIR=$DATA; LIBWHY="the backup's own .mpy (the brain's previous libraries)"
  fi
fi
if [ -z "$LIBMODE" ]; then
  if [ $ALLOW_SRC -eq 1 ]; then LIBMODE=src; LIBDIR=$SW; LIBWHY="--allow-source: .py sources (a big product will run out of RAM)"
  else
    echo "No .mpy libraries available - nothing erased."
    echo "  The Pico cannot import noknok.py as source next to a product (MemoryError). Give it .mpy:"
    echo "    --mpy DIR    built on the PC with tools/build_mpy.ps1 (copy the folder here), or"
    echo "    mpy-cross on this host (MPY_CROSS=/path or on the PATH), or"
    echo "    --data DIR   a backup that contains the brain's own .mpy files, or"
    echo "    --allow-source   to install .py sources anyway (small products only)."
    exit 1
  fi
fi

# ── DEV-349: prove BEFORE the erase that the fresh drive can be mounted ────────
# Root is needed only to mount/unmount the fresh drive, unless udisks may do it. Root, in
# this order: passwordless sudo; the password in PICO_SUDO_PASS (for unattended runs,
# checked here); a prompt in a terminal (asked here). A missing or wrong password stops
# the script now, with the brain untouched. The password is never written to a file.
ROOT_HOW=""
# "passwordless" also counts when sudo allows only mount + umount without a password (a bench
# host's sudoers.d rule for exactly this): `sudo -n -l CMD` asks without running anything.
if sudo -n true 2>/dev/null || { sudo -n -l mount >/dev/null 2>&1 && sudo -n -l umount >/dev/null 2>&1; }; then ROOT_HOW=nopass
elif [ -n "${PICO_SUDO_PASS:-}" ]; then
  printf '%s\n' "$PICO_SUDO_PASS" | sudo -S -p '' -v 2>/dev/null && ROOT_HOW=env
elif [ -t 0 ] && [ $DRY -eq 0 ]; then
  echo "root is needed to mount the brain's fresh drive after the erase (sudo):"
  sudo -v && ROOT_HOW=tty
elif [ -t 0 ]; then ROOT_HOW=tty            # dry run: would ask for the password
fi
UDISKS_OK=0
if command -v udisksctl >/dev/null 2>&1 && command -v pkcheck >/dev/null 2>&1 \
   && pkcheck --action-id org.freedesktop.udisks2.filesystem-mount --process $$ >/dev/null 2>&1; then
  UDISKS_OK=1
fi
as_root() {
  case "$ROOT_HOW" in
    nopass) sudo -n "$@" 2>/dev/null || sudo "$@" ;;
    env)    printf '%s\n' "$PICO_SUDO_PASS" | sudo -S -p '' "$@" ;;
    tty)    sudo "$@" ;;
    *)      echo "root is needed to mount the drive" >&2; return 1 ;;
  esac
}
if [ $UDISKS_OK -eq 1 ]; then MOUNT_WHY="udisksctl (polkit allows it)${ROOT_HOW:+, sudo as fallback}"
elif [ -n "$ROOT_HOW" ]; then MOUNT_WHY="sudo mount ($ROOT_HOW)"
else
  echo "Cannot mount the brain's drive on this host - nothing erased."
  echo "  After the reformat the files go onto the brain through a mount of its fresh drive, and"
  echo "  this host can do neither: udisksctl is not allowed (pkcheck), and sudo needs a password."
  echo "  Run it in a terminal (sudo asks), or set PICO_SUDO_PASS for an unattended run, or allow"
  echo "  passwordless sudo for mount/umount on this host."
  [ -n "$TMPMPY" ] && rm -rf "$TMPMPY"
  exit 1
fi

echo "Restore the brain from $SW"
echo "  target:        $PORT"
echo "  libraries:     $LIBMODE  ($LIBWHY)"
echo "  settings.toml: $SETTINGS_WHY"
[ -n "$DATA" ] && echo "  setup data:    $DATA"
echo "  mount with:    $MOUNT_WHY"
if [ $DRY -eq 1 ]; then echo "(dry run: nothing erased, nothing copied)"; [ -n "$TMPMPY" ] && rm -rf "$TMPMPY"; exit 0; fi
MACH=$($PICO exec "import os;print('MACH='+os.uname().machine)" 2>/dev/null | sed -n 's/.*MACH=//p' | head -n 1)
[ -n "$MACH" ] || { echo "cannot talk to the brain on $PORT (CircuitPython running?) - nothing erased"; exit 1; }
case "$MACH" in *[Rr][Pp]2*) ;; *) echo "the board on $PORT is '$MACH', not a Pico (RP2): this script installs the Pico brain - nothing erased"; exit 2 ;; esac
OTHER=$(other_cp)
if [ -n "$OTHER" ]; then
  echo "another board's CIRCUITPY drive is on this host ($OTHER) - refusing: after the erase there would be"
  echo "  more than one CIRCUITPY drive. Unplug or hide the other board's drive, then rerun. Nothing erased."; exit 2
fi
if [ $YES -ne 1 ]; then
  read -r -p "This ERASES every file on the Pico. Type ERASE to go on: " ans
  [ "$ans" = "ERASE" ] || { echo "aborted"; exit 1; }
fi

if [ $BACKUP -eq 1 ]; then
  echo "--- 1/4 backup"; "$HERE/backup_brain.sh" || echo "(backup incomplete - the filesystem may be damaged; going on)"
fi

echo "--- 2/4 reformat"
$PICO run "$HERE/erase_fs.py" >/dev/null 2>&1
for i in $(seq 1 30); do $USBDRIVE drive "$USBDEV" CIRCUITPY >/dev/null 2>&1 && break; sleep 1; done

echo "--- 3/4 copy files"
OTHER=$(other_cp)
if [ -n "$OTHER" ]; then echo "another CIRCUITPY drive appeared on this host ($OTHER) - refusing to copy (the brain is erased; rerun with --no-backup once only its drive is present)"; exit 2; fi
DEV=$($USBDRIVE drive "$USBDEV" CIRCUITPY 2>/dev/null || true)
[ -n "$DEV" ] || { echo "the fresh CIRCUITPY drive of $PORT did not show up on the host - cannot copy. Unplug/replug the Pico and rerun with --no-backup."; exit 1; }
MP=$(findmnt -rn -S "$DEV" -o TARGET | head -1); OWN=0
if [ -z "$MP" ]; then
  if [ $UDISKS_OK -eq 1 ] && udisksctl mount -b "$DEV" >/dev/null 2>&1; then
    MP=$(findmnt -rn -S "$DEV" -o TARGET | head -1)
  elif [ -n "$ROOT_HOW" ]; then
    MP=/mnt/circuitpy; as_root mkdir -p "$MP" && as_root mount -o "uid=$(id -u),gid=$(id -g)" "$DEV" "$MP" || {
      echo "could not mount $DEV - the brain is ERASED (empty drive). Fix the mount, then rerun with --no-backup;"
      echo "  if its console stays silent, unplug and replug the brain first."; exit 1; }
    OWN=1
  else
    echo "could not mount $DEV (udisksctl refused) - the brain is ERASED (empty drive). Rerun in a terminal"
    echo "  (sudo asks) with --no-backup; if its console stays silent, unplug and replug the brain first."; exit 1
  fi
fi
[ -n "$MP" ] || { echo "no mount point for $DEV"; exit 1; }
echo "  drive $DEV mounted at $MP"

rm -f "$MP/code.py" "$MP/settings.toml"                       # CircuitPython's samples
cp "$SW/code.py" "$MP/code.py" || exit 1
cp "$SW/safemode.py" "$MP/safemode.py" || exit 1   # DEV-154: restart out of safe mode
cp "$SETTINGS_SRC" "$MP/settings.toml" || exit 1
for l in $LIBS; do                                            # .mpy OR .py, never both
  if [ "$LIBMODE" = mpy ]; then cp "$LIBDIR/$l.mpy" "$MP/$l.mpy" || exit 1
  else cp "$LIBDIR/$l.py" "$MP/$l.py" || exit 1; fi
done
mkdir -p "$MP/lib" && cp -r "$SW/lib/." "$MP/lib/" || exit 1
if [ -n "$DATA" ]; then
  [ -d "$DATA/data" ] && cp -r "$DATA/data" "$MP/"
  for f in noknok_state.json noknok_roles.json; do [ -f "$DATA/$f" ] && cp "$DATA/$f" "$MP/"; done
fi
cp "$SW/boot.py" "$MP/boot.py" || exit 1                       # boot.py LAST
sync; sleep 2
echo "  on the drive: $(ls "$MP" | tr '\n' ' ')"
if [ $OWN -eq 1 ]; then as_root umount "$MP"; else udisksctl unmount -b "$DEV" >/dev/null 2>&1 || as_root umount "$DEV"; fi
sleep 1
[ -n "$TMPMPY" ] && rm -rf "$TMPMPY"

echo "--- 4/4 clear strikes, hard reset, verify"
# The crash-strike counter lives in nvm and survives a reformat: a brain that had parked
# itself after 3 crashes would stay parked until a power cycle even when it is repaired.
$PICO run "$HERE/clear_strikes.py" 2>&1 | grep -E 'strikes' | head -n 1
$PICO run "$HERE/hard_reset.py" >/dev/null 2>&1
sleep 12
if grep -Eq '^NOKNOK_USB_DRIVE *= *0' "$SETTINGS_SRC"; then
  if $USBDRIVE drive "$USBDEV" CIRCUITPY >/dev/null 2>&1; then echo "  FAIL: drive still visible (boot.py did not hide it)"; RC=1; else echo "  drive hidden (read-only brain): ok"; fi
fi
OUT=$($PICO run "$HERE/verify_brain.py" 60 2>&1); echo "$OUT" | tail -n 30
echo "$OUT" | grep -q "VERIFY OK" || RC=1
$PICO run "$SW/bench_fs_policy.py" 2>&1 | grep -E 'PASS|FAIL|SUMMARY|boot:' | tail -n 15
# DEV-114: every pico.py run above stopped code.py, so the brain would now sit at the REPL
# (lamp dark, no setup hotspot). End with a hard reset so it starts the product or the
# noknok-setup-xxxx WiFi on its own - also after a failed verify, so it is never left idle.
$PICO run "$HERE/hard_reset.py" >/dev/null 2>&1
echo "  final hard reset: the brain is starting code.py (product or noknok-setup-xxxx WiFi)"
# DEV-349: a restored brain once ran its product "deaf" (no ping, no /rpc ~1 s after the
# product start) and this script still said RESTORE OK. If WiFi is set up, listen to the
# console (sends nothing) until the product starts and check the brain still answers.
if [ $NETCHECK -eq 1 ] && [ -n "$DATA" ] && [ -f "$DATA/data/wifi.json" ]; then
  echo "--- network check after the product starts (DEV-349; listens only, up to ~3 min)"
  NC=$(python3 "$HERE/net_check.py" --port "$PORT" 2>&1); echo "$NC"
  echo "$NC" | grep -q "NETCHECK FAILED" && RC=1
else
  echo "  leave its console alone for ~30 s"
fi
[ "${RC:-0}" -eq 0 ] && echo "RESTORE OK" || { echo "RESTORE FAILED - see above"; exit 1; }
