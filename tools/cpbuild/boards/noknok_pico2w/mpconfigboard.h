// SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
// SPDX-License-Identifier: MIT
//
// noknok brain on a Raspberry Pi Pico 2 W (4 MB flash) with two slots, DEV-223.
#pragma once

#include "boards/raspberry_pi_pico2_w/mpconfigboard.h"
#undef MICROPY_HW_BOARD_NAME
#define MICROPY_HW_BOARD_NAME "noknok brain Pico 2 W"

// Flash: 0x000000 partition table, 0x001000 "fresh" mark, 0x002000 slot A, 0x1D2000 slot B,
// 0x3A1000 the setup code (keep.c), 0x3A2000 nvm (the Store; set in mpconfigboard.mk, the port reads it before this file), 0x3A3000 to
// the end CIRCUITPY. See tools/image/README.md.
#define CIRCUITPY_DUALBANK_SLOT_A (0x002000)
#define CIRCUITPY_DUALBANK_SLOT_B (0x1D2000)

// The noknok program is part of the image and wins over files on the drive (patch 0003).
#define CIRCUITPY_FROZEN_FIRST (1)
// Needed also on a brain without a settings.toml (DEV-186).
#define CIRCUITPY_PYSTACK_SIZE 8192
