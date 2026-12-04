#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# bench_dev335_power_cycles.sh [N] [BRAIN_IP] - DEV-335 on hardware (Pi4RFID).
# N full power cycles of the PicoHub J1 supply (Shelly Test2, rig/shelly.py), each: passive console capture
# (bench_dev335_cap.py), 150 s of pings to the brain, then one /rpc hello. Before code.py 0.67 the brain went
# deaf ~1 s after the product started on every boot (no ping, no /rpc). PASS per cycle = no ping gap > 2 s
# after the first reply, hello answers, no [CRASH] line. Reserve pi4rfid (and mango) first.
# Logs in ~/dev335/pc<i>.{ping,console,shelly}.
D=$(cd "$(dirname "$0")" && pwd)
N=${1:-3}; IP=${2:-192.168.8.211}
mkdir -p ~/dev335 && cd ~/dev335
fail=0
for i in $(seq 1 $N); do
  python3 "$D/rig/shelly.py" cycle Test2 --seconds 8 > pc$i.shelly 2>&1
  python3 "$D/bench_dev335_cap.py" 160 pc$i.console &
  sleep 9
  timeout 150 ping -D -i 1 -W 1 "$IP" > pc$i.ping 2>&1
  wait
  H=$(curl -s -m 8 -X POST -H 'Content-Type: application/json' -d '{"id":1,"op":"hello"}' "http://$IP/rpc")
  gaps=$(awk '/bytes from/ { t = substr($1, 2, 14); if (p && t - p > 2) printf "%.0fs@+%.0f ", t - p, p - f; if (!f) f = t; p = t }' pc$i.ping)
  code=$(echo "$H" | grep -o '"code": *"[0-9.]*"')
  crash=$(grep -c CRASH pc$i.console)
  v=PASS; { [ -n "$gaps" ] || [ -z "$code" ] || [ "$crash" != 0 ]; } && { v=FAIL; fail=1; }
  echo "cycle $i: $v replies=$(grep -c 'bytes from' pc$i.ping)/150 gaps=[$gaps] $code crash=$crash tls_run=$(grep -c 'TLS run' pc$i.console)"
done
exit $fail
