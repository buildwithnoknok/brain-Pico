// SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
// SPDX-License-Identifier: MIT
//
// noknok brain on a Waveshare ESP32-S3-Zero (4 MB flash, 2 MB PSRAM), DEV-224 / DEV-225.
#pragma once

#define MICROPY_HW_BOARD_NAME       "noknok brain S3-Zero"
#define MICROPY_HW_MCU_NAME         "ESP32S3"

#define MICROPY_HW_NEOPIXEL_ORDER (STATUS_NEOPIXEL_ORDER_RGB)
#define MICROPY_HW_NEOPIXEL (&pin_GPIO21)

#define DEFAULT_UART_BUS_RX (&pin_GPIO44)
#define DEFAULT_UART_BUS_TX (&pin_GPIO43)

// The USB port is the host for noknok modules, so the console is UART0 (D-020).
#define CIRCUITPY_CONSOLE_UART_TX (&pin_GPIO43)
#define CIRCUITPY_CONSOLE_UART_RX (&pin_GPIO44)

// Reduce wifi.radio.tx_power due to the antenna design of this board
#define CIRCUITPY_WIFI_DEFAULT_TX_POWER   (15)

// The noknok program is part of the image and wins over files on the drive (patch 0003).
#define CIRCUITPY_FROZEN_FIRST (1)
// Needed also on a brain without a settings.toml (DEV-186).
#define CIRCUITPY_PYSTACK_SIZE 8192
// A failed new image may be installed again; the brain counts the attempts (DEV-226, patch 0004).
#define CIRCUITPY_DUALBANK_RETRY_INVALID (1)
