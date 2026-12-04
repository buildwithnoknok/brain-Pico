#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev249_thirdparty_t1.sh - DEV-249 rig test part 1 for third-party boards:
# hello, status, check, the error codes, naming a board + its Store entry.
# Runs on a bench Pi (or any Linux/Git Bash with python3) against a brain that runs
# software/bench_dev249_product.py as /data/product.py.
#
#   tools/bench/bench_dev249_thirdparty_t1.sh <brain-ip> <noknok-module-addr> [board-addr]
#     brain-ip            the brain on the bench network (find_brain.py; check the device id)
#     noknok-module-addr  I2C address (decimal or 0x..) of a noknok module on bus A: the
#                         "it is a noknok module" error case is sent there
#     board-addr          address of an identified third-party board on bus A (default 16 =
#                         0x10, VEML7700); it is renamed to soldered_pir at the end
#
# DEV-294: was sue249_t1.sh + sue249_ops.sh, kept only on the Pi4RFID, with the brain IP and
# the noknok module address 0x0d hard-coded for that rig. Both are parameters now.
set -u
if [ $# -lt 2 ]; then
    sed -n '10,15p' "$0"; exit 2
fi
B=$1
NK=$(( $2 ))
BOARD=$(( ${3:-16} ))
RPC="python3 $(cd "$(dirname "$0")/.." && pwd)/rpc_call.py"

status() {
    $RPC "$B" status | python3 -c '
import json, sys
s = json.loads(sys.stdin.read())
s = s.get("result", s)
print("bytes", len(json.dumps(s)), "events", len(s.get("events", [])),
      "since", s.get("events_since"), "total", s.get("events_total"))
for m in s.get("modules", []):
    print("  ", json.dumps(m, sort_keys=True))'
}
e() { $RPC "$B" "$@" | grep -E '"(error|detail|ok)"' | tr -d ' \n'; echo; }

echo "--- hello versions + ops"
$RPC "$B" hello | grep -E '"(code|noknok|rpc)"|"thirdparty'
echo "--- status"; status
echo "--- check"; $RPC "$B" thirdparty.check
echo "--- errors (expect bad bus, bad address, unknown type, noknok module, no answer, not supported)"
e thirdparty.assign '{"bus":"C","address":'"$BOARD"',"type":"veml7700"}'
e thirdparty.assign '{"bus":"A","address":200,"type":"veml7700"}'
e thirdparty.assign '{"bus":"A","address":'"$BOARD"',"type":"bme280"}'
e thirdparty.assign '{"bus":"A","address":'"$NK"',"type":"veml7700"}'
e thirdparty.assign '{"bus":"A","address":48,"type":"soldered_pir"}'
e thirdparty.set '{"bus":"A","address":'"$BOARD"',"height":64}'
e thirdparty.set '{"bus":"A","address":60,"height":64}'
echo "--- name the board at $BOARD as soldered_pir (user override of an identified board)"
$RPC "$B" thirdparty.assign '{"bus":"A","address":'"$BOARD"',"type":"soldered_pir"}'
echo "--- status after naming"; status
