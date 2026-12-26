#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-447: does connect() of the espressif port keep its time limit and take a corrected password? Runs the
# real connect() and event handler on the PC, with a simulated radio (no proof for the real one: bench).
#   tools/wifi_connect/run.sh CIRCUITPYTHON_CHECKOUT      (patched; needs gcc and git, HEAD = the official code)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); CP=$(cd "$1" && pwd); D=ports/espressif/common-hal/wifi
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
build() {   # build NAME RADIO_C INIT_C
  mkdir "$W/$1"
  { sed -n '/^static void event_handler(/,/^}/p' "$3"
    sed -n '/^static void set_mode_station(/,/^}/p;/^void common_hal_wifi_radio_stop_station(/,/^}/p;/^wifi_radio_error_t common_hal_wifi_radio_connect(/,/^}/p' "$2"
  } > "$W/$1/real.c"
  [ "$(grep -c '^}' "$W/$1/real.c")" = 4 ] || { echo "FAIL: the four functions were not found"; exit 1; }
  { echo "enum {"; grep -oh 'WIFI_\(REASON\|EVENT\)_[A-Z0-9_]*' "$3" "$2" | sort -u | sed 's/$/,/'; echo "};"; } > "$W/$1/names.h"
  gcc -O1 -w -I"$W/$1" -I"$HERE" "$HERE/sim.c" -o "$W/$1/sim"
}
git -C "$CP" show "HEAD:$D/Radio.c" > "$W/official.c"; git -C "$CP" show "HEAD:$D/__init__.c" > "$W/official_init.c"
build new "$CP/$D/Radio.c" "$CP/$D/__init__.c"
build official "$W/official.c" "$W/official_init.c"
grep -v 'esp_wifi_disconnect();$' "$CP/$D/Radio.c" > "$W/nostop.c"        # control: the old join is not stopped
build nostop "$W/nostop.c" "$CP/$D/__init__.c"
"$W/new/sim" | tee "$W/new.txt"
for c in official nostop; do
  if "$W/$c/sim" > "$W/$c.txt"; then echo "FAIL: the test does not notice the fault ($c)"; exit 1; fi; done
grep -q '^FAIL.*no DHCP answer: returns on time' "$W/official.txt" || { echo "FAIL: control 'official'"; exit 1; }
grep -q 'limit 0.5 s, pause 0 ms: error' "$W/nostop.txt" || { echo "FAIL: control 'nostop'"; exit 1; }
diff <(grep ^same "$W/official.txt") <(grep ^same "$W/new.txt") || { echo "FAIL: without a time limit something changed"; exit 1; }
echo "ok: the official code and a patch that does not stop the old join both fail; no change without a time limit"
