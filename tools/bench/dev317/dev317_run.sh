#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# dev317_run.sh [N] [FIRST] - DEV-317 FINAL run, Pi4RFID side, unattended (start with nohup/setsid, see README.md).
# N times (default 10): the brain's OWN daily update pass installs PicoHub (CH32X035) stage-1 1.1.0
# (bench brain build whose registry URL points at the DEV-317 test channel on agent-hq, never the public one),
# then dev317_restore.py puts 1.0.0 + app 0.4.1 back and resets the remembered "bl" so the next pass repeats it.
#
# STOPS at the first failure and recovers NOTHING: it only runs the read-only probe (I2C) and the read-only
# SWD forensic (planx_forensic.sh: chip info, option bytes/RDPR, flash heads, SRAM) so the chip can be read
# exactly as it failed. Recovery (minichlink -p / -w / -b) is a separate, deliberate step by a human/agent.
#
# Output: ~/runs/dev317/final_<time>/ (per-pass console + restore logs, RESULT.txt) and ~/runs/dev317/VERDICT
# (one line: PASS n/N | FAIL pass i: ... | STOPPED ...).
set -u
N=${1:-10}
FIRST=${2:-1}                                     # pass number to start at (continue a stopped run)
D=${DEV317_DIR:-$HOME/dev/pico/dev317}           # this folder on the Pi (scripts + bins)
PICO=${PICO_PY:-$HOME/dev/pico/pico.py}            # brain-Pico tools/pico.py on the Pi
R=$HOME/runs/dev317/final_$(date +%Y%m%d_%H%M%S)
V=$HOME/runs/dev317/VERDICT
mkdir -p "$R"
RES=$R/RESULT.txt
say() { echo "$(date '+%F %T') $*" | tee -a "$RES"; }
verdict() { echo "$(date '+%F %T') $* (logs: $R)" > "$V"; say "VERDICT $*"; }

fail_readout() {   # $1 = pass number, $2 = what failed. Read-only from here on.
    say "STOP pass $1: $2 - no recovery, reading the chip as it is"
    sleep 3
    timeout 60 python3 "$PICO" run "$D/dev317_probe.py" 30 > "$R/p$1_probe.txt" 2>&1
    grep "P17" "$R/p$1_probe.txt" | tee -a "$RES"
    sh "$D/planx_forensic.sh" "final_p$1_fail" 2>&1 | tee -a "$RES"
    verdict "FAIL pass $1: $2 - forensic in ~/runs/dev317/forensic_*_final_p$1_fail.txt; chip NOT recovered"
    exit 1
}

echo "$(date '+%F %T') RUNNING since $(date +%T), $N passes (logs: $R)" > "$V"
say "START DEV-317 final run: $N passes; channel http://192.168.1.148:8317; $(lsusb | grep -c 1a86:8010) WCH-LinkE"
pass_ok=0
for i in $(seq "$FIRST" "$N"); do
    rc=2
    for try in 1 2 3; do                            # retries ONLY for "no attempt" (pass not due / no line)
        say "pass $i try $try: force the daily check due + reset"
        timeout 45 python3 "$PICO" run "$D/force_due.py" 15 > "$R/p${i}_t${try}_due.txt" 2>&1
        timeout 660 python3 "$D/dev317_watch.py" 600 > "$R/p${i}_t${try}_console.txt" 2>&1
        rc=$?
        say "pass $i try $try: $(grep 'W17 RESULT' "$R/p${i}_t${try}_console.txt" | tail -1) (rc $rc)"
        case $rc in
            0|1) break ;;
            4) verdict "STOPPED pass $i: test channel unreachable from the brain (no install tried)"; exit 4 ;;
        esac
        sleep 5
    done
    case $rc in
        0) ;;
        1) fail_readout "$i" "brain reported the PicoHub stage-1 install FAILED" ;;
        *) verdict "STOPPED pass $i: no PicoHub stage-1 attempt in 3 tries (see console logs)"; exit 2 ;;
    esac
    sleep 10                                        # let the product start before interrupting it
    for rtry in 1 2 3; do                           # retry ONLY when pico.py never reached the REPL (no R17 line =
        timeout 240 python3 "$PICO" run "$D/dev317_restore.py" 200 > "$R/p${i}_restore.txt" 2>&1   # nothing written;
        grep -q "R17" "$R/p${i}_restore.txt" && break                        # seen 4 Dec pass 4: product crash-restart)
        say "pass $i: restore try $rtry could not reach the brain console (no R17 line) - retry in 20 s"
        sleep 20
    done
    grep "R17" "$R/p${i}_restore.txt" | tee -a "$RES"
    if ! grep -q "R17 RESTORE OK" "$R/p${i}_restore.txt"; then
        fail_readout "$i" "check/restore after the install did not pass (see p${i}_restore.txt)"
    fi
    pass_ok=$((pass_ok + 1))
    say "PASS $i/$N: brain installed 1.1.0, chip confirmed 1.1.0, restored to 1.0.0 + app"
done
sh "$D/planx_forensic.sh" "final_after" 2>&1 | tee -a "$RES"
verdict "PASS $pass_ok/$N: brain daily pass installed X035 stage-1 1.1.0 every time; compare RDPR in forensic baseline vs final_after"
