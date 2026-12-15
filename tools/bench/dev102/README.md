# DEV-102 bench: USB three strikes (stage-1 2.1.0) on rig3

Run on agent-hq (rig3: Pico 2 W brain + PicoHub MOD-0011, LEDs 16x on J2). The serial of the 16x and the
brain's port are hard-coded in the shell scripts; edit them for another module or rig. Reserve the rig first.

| Script | What |
|---|---|
| `r.sh <script.py> '<CFG>'` | run a `d102_*.py` on the brain with its `CFG = {}` line filled in |
| `d102_state.py` | versions, Store "usb" record, events, liveness loop (`live_s`) |
| `d102_seed.py` | seed the on-device cache (apps, `stage1_4`) and schedule a brain stage-1 visit (DEV-298) |
| `d102_bl.py` | right after a brain reset: 0xB0 (`enter`), or read 0xB1 / 0xB2 / status of the module in its bootloader, install a stage-1 (`s1`), write an app (`app`) or BOOT |
| `blrun.sh '<CFG items>' <log>` | 0xB0 + brain reset, then `d102_bl.py` before code.py's USB pass |
| `d102_hold.py`, `d102_cuthold.py` | keep code.py off for N s (optionally cut J2 via the PicoHub CYCLE_RAIL), then reset |
| `b_run.sh` / `c_run.sh` | step (b) park + rescue, step (c) the same with two J2 power cuts during the count |

Results 15 Dec 2026: DEV-102 HANDOFF.
