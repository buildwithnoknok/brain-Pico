#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_no_mount.sh --serial S [restore options] - DEV-349 bench test (QA T-BRAIN-124), runs on the bench host.
# Proves that restore_brain.sh stops BEFORE the erase when this host cannot mount the brain's fresh drive.
#
# It puts a fake `sudo` (always "a password is required") and a fake `pkcheck` (always "not authorized") first
# on the PATH, with no terminal and no PICO_SUDO_PASS, runs restore_brain.sh --yes --no-backup, and checks:
#   - the script refused with "nothing erased" and exit code 1,
#   - it never printed "2/4 reformat",
#   - the brain still has its code.py afterwards (pico.py ls /), i.e. nothing was wiped.
# The brain is NOT erased by this test, but reserve the rig: it stops code.py for a moment (REPL), then resets it.
# Prints RESULT PASS / RESULT FAIL.
set -u
[ "${1:-}" = "--serial" ] && [ -n "${2:-}" ] || { echo "usage: test_no_mount.sh --serial SERIAL [restore options]"; exit 2; }
SER=$2
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
FAKE=$(mktemp -d)
trap 'rm -rf "$FAKE"' EXIT
printf '#!/bin/sh\necho "sudo: a password is required" >&2\nexit 1\n' > "$FAKE/sudo"
printf '#!/bin/sh\necho "Not authorized." >&2\nexit 2\n' > "$FAKE/pkcheck"
chmod +x "$FAKE/sudo" "$FAKE/pkcheck"

OUT=$(env -u PICO_SUDO_PASS PATH="$FAKE:$PATH" bash "$HERE/restore_brain.sh" "$@" --yes --no-backup </dev/null 2>&1)
RC=$?
echo "$OUT" | sed 's/^/  | /'
PORT=$(python3 "$REPO/tools/usbdrive.py" port --serial "$SER" 2>/dev/null | head -n 1)
LS=$(PICO_PORT=$PORT python3 "$REPO/tools/pico.py" ls / 2>&1)
PICO_PORT=$PORT python3 "$REPO/tools/pico.py" reset >/dev/null 2>&1     # leave code.py running
v=PASS
[ $RC -eq 1 ] || { echo "  exit code $RC, expected 1"; v=FAIL; }
echo "$OUT" | grep -q "nothing erased" || { echo "  no 'nothing erased' line"; v=FAIL; }
echo "$OUT" | grep -q -- "--- 2/4 reformat" && { echo "  it reached the reformat step"; v=FAIL; }
echo "$LS" | tr -d '\r' | grep -qx "code.py" || { echo "  code.py missing on the brain afterwards"; v=FAIL; }
echo "RESULT $v"
[ $v = PASS ]
