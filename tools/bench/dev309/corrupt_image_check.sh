#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# corrupt_image_check.sh - DEV-309 / QA-Testing T-MOD-004, unattended, runs on the bench host
# (agent-hq for rig3). Reserve the rig first: ~/bench/rig reserve rig3 30m "T-MOD-004" --as <you>
#
#   1. probe.py (read-only): every module and its installed firmware, BEFORE
#   2. corrupt_image_check.py on the brain: corrupted downloads and cache files must be refused
#      by the brain's own gates (noknok_fetch + noknok_main), an intact image accepted
#   3. probe.py AFTER: the same modules with the same versions (nothing touched, nothing parked)
#   4. verdict -> $OUT/verdict.txt, exit 0 only on PASS
#
# usage: corrupt_image_check.sh [ROUNDS]     (default 3; T-MOD-004 asks for 3 of 3)
# env:   PICO_PORT  brain serial port (default: rig3's Pico on agent-hq)
#        OUT        result folder (default ~/runs/t-mod-004/<date_time>)
#        BP         brain-Pico checkout on this host (default ~/brain-Pico)
# No module is flashed, parked or sent any command; the test slot /data/fw_t004test.* is removed.
set -u
ROUNDS=${1:-3}
HERE=$(cd "$(dirname "$0")" && pwd)
BP=${BP:-$HOME/brain-Pico}
export PICO_PORT=${PICO_PORT:-/dev/serial/by-id/usb-Raspberry_Pi_Pico_2_W_308F05591B251092-if00}
OUT=${OUT:-$HOME/runs/t-mod-004/$(date +%Y%m%d_%H%M%S)}
mkdir -p "$OUT"
PICO="python3 $BP/tools/pico.py"
PROBE=$BP/tools/bench/dev190/probe.py
log() { echo "$(date +%T) $*" | tee -a "$OUT/run.log"; }

[ -e "$PICO_PORT" ] || { log "ERROR brain port $PICO_PORT not found"; echo "RESULT ERROR no brain port" > "$OUT/verdict.txt"; exit 2; }

# modules + versions as one sorted line per module: "type uid installed"
modules() {
  for i in 1 2 3; do
    timeout 120 $PICO run "$PROBE" 90 > "$OUT/$1.txt" 2>&1
    grep -q "enumerate_all" "$OUT/$1.txt" && break
    sleep 5
  done
  grep "^REP " "$OUT/$1.txt" | python3 -c '
import sys, ast
rows = []
for line in sys.stdin:
    d = ast.literal_eval(line[4:].strip())
    rows.append("%s %s %s" % (d.get("type"), d.get("uid"), d.get("installed")))
print("\n".join(sorted(rows)))' > "$OUT/$1.modules"
}

log "T-MOD-004 start: $ROUNDS round(s), port $PICO_PORT, out $OUT"
modules before
log "modules before: $(tr '\n' ';' < "$OUT/before.modules")"
[ -s "$OUT/before.modules" ] || { log "ERROR probe found no module"; echo "RESULT ERROR probe found no module" > "$OUT/verdict.txt"; exit 2; }

pass=0
for r in $(seq 1 "$ROUNDS"); do
  timeout 150 $PICO run "$HERE/corrupt_image_check.py" 120 > "$OUT/round$r.txt" 2>&1
  res=$(grep "^RESULT " "$OUT/round$r.txt" | tail -1)
  grep "^CASE \|^noknok_main\|slot removed" "$OUT/round$r.txt" | sed "s/^/  r$r /" | tee -a "$OUT/run.log" > /dev/null
  log "round $r: ${res:-no RESULT line (see round$r.txt)}"
  if echo "$res" | grep -Eq "corrupt rejected ([0-9]+) of \1, control ok" && grep -q "slot removed: True" "$OUT/round$r.txt"; then
    pass=$((pass + 1))
  fi
done

modules after
same=no; cmp -s "$OUT/before.modules" "$OUT/after.modules" && same=yes
crash=$(grep -l "Traceback\|\[CRASH\]" "$OUT"/round*.txt 2>/dev/null | wc -l)
log "modules after:  $(tr '\n' ';' < "$OUT/after.modules")"

verdict=FAIL
[ "$pass" -eq "$ROUNDS" ] && [ "$same" = yes ] && [ "$crash" -eq 0 ] && verdict=PASS
line="RESULT T-MOD-004 $verdict: corrupt images refused in $pass of $ROUNDS rounds, modules unchanged $same, tracebacks $crash"
echo "$line" > "$OUT/verdict.txt"
log "$line"
[ "$verdict" = PASS ]
