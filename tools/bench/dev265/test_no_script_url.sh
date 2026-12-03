#!/bin/sh
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# T-BRAIN-010 / DEV-265: a brain whose saved credentials carry no script_url (and no product.py)
# must download the fallback product and run it - never a 404 and never the setup hotspot.
#   sh test_no_script_url.sh [SECONDS=150]     (on the rig Pi; brain on WiFi with internet; rig reserved)
# Steps: prep (strip script_url, remove product.py) -> hard reset -> boot_capture -> verdict -> restore
# (own credentials back, own product downloads on the next boot) -> hard reset.
# Env: PICO=path to pico.py (default ~/dev/pico/pico.py), LOG=boot log (default ~/dev265_boot.log).
# Exit 0 PASS, 1 FAIL. The password stays on the brain (copied there, never printed).
D=$(cd "$(dirname "$0")" && pwd)
P=${PICO:-$HOME/dev/pico/pico.py}
N=${1:-150}
L=${LOG:-$HOME/dev265_boot.log}

hard_reset() { python3 "$P" exec 'import microcontroller;microcontroller.reset()' >/dev/null 2>&1; }

OUT=$(python3 "$P" run "$D/prep_no_script_url.py" 40 2>&1)
echo "$OUT" | grep -E "PREP|backup|stripped"
echo "$OUT" | grep -q "PREP OK" || { echo "T-BRAIN-010 FAIL (prep did not run, brain untouched?)"; exit 1; }
python3 -u "$D/../boot_capture.py" "$N" > "$L" 2>&1 &
CAP=$!
sleep 2
hard_reset
wait $CAP

grep -aE "script_url|\[download\] (resolved|HTTP|Attempt)|download (OK|failed)|product.py present|offering setup" "$L" | head -20
V=PASS
grep -aq "script_url source: fallback SCRIPT_URL" "$L" || { echo "FAIL: fallback URL not used"; V=FAIL; }
grep -aq "download OK" "$L"                            || { echo "FAIL: no 'download OK'"; V=FAIL; }
grep -aq "product.py present" "$L"                     || { echo "FAIL: product did not start"; V=FAIL; }
grep -aqE "HTTP 404|offering setup" "$L"               && { echo "FAIL: 404 / setup hotspot"; V=FAIL; }

sleep 5
for i in 1 2 3; do                                      # console is ~25 s late after a reset: retry
    R=$(python3 "$P" run "$D/restore_creds.py" 40 2>&1 | grep -E "RESTORE"); echo "$R"
    echo "$R" | grep -q "RESTORE OK" && break
    sleep 10
done
hard_reset
echo "T-BRAIN-010 $V (log $L)"
[ "$V" = PASS ]
