#!/bin/bash
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-222 S5 chain 1: refusal of the known-bad version, T2 hang+watchdog, T3 confirm, T4 corrupt image, T5 interrupted download
export PYTHONIOENCODING=utf-8
cd "$(dirname "$0")"
R="python s5run.py"
echo "## B again (expect 'Firmware is invalid')"; $R stream img/s5_B.bin --stop-at 8192 | tail -1
echo "## T2 hang + watchdog"; $R stream img/s5_C.bin | tail -1; $R switch; $R reset | tail -1; $R hangwdt 5 | tail -1
echo "## T3 confirm"; $R stream img/s5_D.bin | tail -1; $R switch; $R reset | tail -1; $R confirm; $R reset | tail -1; $R reset | tail -1
echo "## T4 corrupt image"; $R stream img/s5_X_corrupt.bin | tail -1; $R switch; $R reset | tail -1
echo "## T5 interrupted download"; $R stream img/s5_E.bin --stop-at 700000 | tail -1; $R reset | tail -1; $R info
echo "## CHAIN1 DONE"
