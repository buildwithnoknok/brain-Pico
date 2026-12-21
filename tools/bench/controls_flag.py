# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# controls_flag.py - DEV-356: switch the app controls of a BENCH brain on or off. Runs on the
# brain: python3 tools/pico.py run tools/bench/controls_flag.py   (then hard-reset or power-cycle).
# Writes NOKNOK_APP_CONTROLS = <VALUE> into /settings.toml and changes nothing else.
# Needed since code.py 0.81 for every bench script that uses the `factory_reset` op or a product
# switch over the home WiFi (rpc_failure_modes.sh, bench_dev120_multifile.py, poc dev_install.py).
# Edit VALUE (1 = on, 0 = off, the shipped setting) before the run.
VALUE = 1

import noknok as nk

KEY = "NOKNOK_APP_CONTROLS"
old = open("/settings.toml").read()
keep = [ln for ln in old.rstrip("\n").split("\n") if not ln.strip().startswith(KEY)]
new = "\n".join(keep + ["%s = %d" % (KEY, VALUE)]) + "\n"
if new != old:
    nk.write_atomic("/settings.toml", new)
print("RESULT", "PASS" if open("/settings.toml").read() == new else "FAIL",
      "%s = %d - reset the brain now" % (KEY, VALUE))
