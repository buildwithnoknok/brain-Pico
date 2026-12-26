#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_safe_mode_mark.py - DEV-415: CircuitPython's real supervisor/shared/safe_mode.c (as patched for the image)
# on a computer. The brain is reset at every step of the first second; only the BOOT button may open "user"
# safe mode. All other safe-mode reasons must work as before.
#
#   python3 -I tools/test_safe_mode_mark.py CIRCUITPYTHON_CHECKOUT [IMAGE.bin]
#
# With IMAGE.bin: the finished image must not contain the mark (0xAD0012AF) either; the unpatched images hold it
# exactly once. Needs a C compiler; without one it is skipped.
import os
import shutil
import subprocess
import sys
import tempfile

if len(sys.argv) < 2:
    print("SKIP needs a CircuitPython checkout as argument (the GitHub image workflows pass it)")
    sys.exit(0)
CP = sys.argv[1]
MARK = 0xAD0012AF                       # SAFE_MODE_DATA_GUARD | SAFE_MODE_USER << 8
OLD_LINE = "    port_set_saved_word(SAFE_MODE_DATA_GUARD | (SAFE_MODE_USER << 8));\n"
PLACE = "    #if CIRCUITPY_STATUS_LED\n    status_led_init();"
cc = next((c for c in ("cc", "gcc", "clang") if shutil.which(c)), None)
if not cc:
    print("SKIP no C compiler here (runs in the GitHub image workflows)")
    sys.exit(0)

STUB = r"""
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <setjmp.h>
#define MP_NORETURN __attribute__((noreturn))
#define PLACE_IN_ITCM(x) x
#define MP_ERROR_TEXT(x) (x)
typedef const char *mp_rom_error_text_t;
typedef float mp_float_t;
#define CIRCUITPY_STATUS_LED 1
#define CIRCUITPY_SETTINGS_TOML 1
#define CIRCUITPY_SAFEMODE_PY 1
#define CIRCUITPY_SKIP_SAFE_MODE_WAIT 0
#define CIRCUITPY_BOOT_BUTTON_NO_GPIO 1
#define SAFE_MODE 1
#define BLACK 0
typedef enum { MCU_RESET_REASON_POWER_ON, MCU_RESET_REASON_BROWNOUT, MCU_RESET_REASON_SOFTWARE, MCU_RESET_REASON_DEEP_SLEEP_ALARM,
    MCU_RESET_REASON_RESET_PIN, MCU_RESET_REASON_WATCHDOG, MCU_RESET_REASON_UNKNOWN, MCU_RESET_REASON_RESCUE_DEBUG } mcu_reset_reason_t;
mcu_reset_reason_t common_hal_mcu_processor_get_reset_reason(void);
void port_set_saved_word(uint32_t);
uint32_t port_get_saved_word(void);
uint64_t supervisor_ticks_ms64(void);
bool port_boot_button_pressed(void);
void status_led_init(void);
void status_led_deinit(void);
void new_status_color(uint32_t);
int settings_get_float(const char *, mp_float_t *);
void serial_write_compressed(const char *);
void reset_cpu(void) MP_NORETURN;
"""
MAIN = r"""
#include <stdio.h>
#include "stub.h"
#include "safe_mode.c"
static jmp_buf chip;
static uint32_t word;                       // survives a reset
static uint64_t now;
static int64_t cut, press;                  // ms after the start; -1 = never
static mcu_reset_reason_t why;
static float delay_setting = -1;
static int fails, tests;
mcu_reset_reason_t common_hal_mcu_processor_get_reset_reason(void) { return why; }
void port_set_saved_word(uint32_t v) { word = v; }
uint32_t port_get_saved_word(void) { return word; }
uint64_t supervisor_ticks_ms64(void) { if (cut >= 0 && (int64_t)now >= cut) longjmp(chip, 1); return now++; }
bool port_boot_button_pressed(void) { return press >= 0 && (int64_t)now >= press && (int64_t)now < press + 50; }
void status_led_init(void) {}
void status_led_deinit(void) {}
void new_status_color(uint32_t c) {}
int settings_get_float(const char *n, mp_float_t *v) { if (delay_setting >= 0) *v = delay_setting; return 0; }
void serial_write_compressed(const char *s) {}
void reset_cpu(void) { longjmp(chip, 2); }
#define RESET (-1)
// one start; RESET = the chip was reset at `cut_at` ms
static int start(mcu_reset_reason_t reason, int64_t cut_at, int64_t press_at) {
    now = 0, cut = cut_at, press = press_at, why = reason;
    if (setjmp(chip)) return RESET;
    return wait_for_safe_mode_reset();
}
static void check(const char *what, bool ok, long a, long b) {
    tests++;
    if (!ok && fails++ < 12) printf("FAIL %s (%ld, %ld)\n", what, a, b);
}
int main(void) {
    const mcu_reset_reason_t all[] = {MCU_RESET_REASON_POWER_ON, MCU_RESET_REASON_BROWNOUT, MCU_RESET_REASON_SOFTWARE,
        MCU_RESET_REASON_RESET_PIN, MCU_RESET_REASON_WATCHDOG, MCU_RESET_REASON_UNKNOWN, MCU_RESET_REASON_RESCUE_DEBUG,
        MCU_RESET_REASON_DEEP_SLEEP_ALARM};
    const uint32_t words[] = {0, 0xAD0000AF, 0x12345678, 0xFFFFFFFF};   // normal, after an old safe mode, noise
    for (int w = 0; w < 4; w++) {
        for (int r = 0; r < 8; r++) {
            word = words[w];
            check("normal start", start(all[r], -1, -1) == SAFE_MODE_NONE && word == words[w], words[w], all[r]);
            // DEV-415: 1, 2 or 5 resets in the first second, at every ms, whatever the chip says about the reset
            for (int64_t at = 0; at < 1000; at++) for (int n = 1; n <= 5; n += n == 1 ? 1 : 3) {
                word = words[w];
                for (int i = 0; i < n; i++) check("cut", start(i ? MCU_RESET_REASON_RESET_PIN : MCU_RESET_REASON_POWER_ON, at, -1) == RESET, at, i);
                check("second reset: normal start", start(all[r], -1, -1) == SAFE_MODE_NONE, at, all[r]);
            }
        }
        // the BOOT button, at every ms of the second; the next normal restart leaves safe mode again
        for (int64_t at = 0; at < 1000; at++) {
            word = words[w];
            check("BOOT button opens user safe mode", start(MCU_RESET_REASON_RESET_PIN, -1, at) == SAFE_MODE_USER && get_safe_mode() == SAFE_MODE_NONE, at, w);
            check("one restart leaves it", start(MCU_RESET_REASON_RESET_PIN, -1, -1) == SAFE_MODE_NONE, at, w);
        }
        word = words[w];
        check("no button after the second", start(MCU_RESET_REASON_RESET_PIN, -1, 1100) == SAFE_MODE_NONE, w, 0);
    }
    // every other reason: marked by the core, seen once at the next start, then gone
    for (int s = SAFE_MODE_BROWNOUT; s <= SAFE_MODE_WATCHDOG; s++) for (int r = 0; r < 8; r++) {
        word = 0;
        set_safe_mode(SAFE_MODE_NONE);
        if (!setjmp(chip)) reset_into_safe_mode(s);
        check("reason kept over the reset", start(all[r], -1, -1) == s && get_safe_mode() == (safe_mode_t)s, s, all[r]);
        check("only once", start(MCU_RESET_REASON_SOFTWARE, -1, -1) == SAFE_MODE_NONE, s, all[r]);
        // the core crashes in the middle of the second
        word = 0;
        start(MCU_RESET_REASON_POWER_ON, 500, -1);
        safe_mode_on_next_reset(s);
        check("crash in the first second", start(all[r], -1, -1) == s, s, all[r]);
    }
    // CIRCUITPY_SAFE_MODE_DELAY = 0 switches the button off as well (why it is not the fix)
    delay_setting = 0, word = 0;
    check("delay 0: no button", start(MCU_RESET_REASON_RESET_PIN, -1, 0) == SAFE_MODE_NONE, 0, 0);
    printf("RESULT %s: %d checks, %d failed\n", fails ? "FAIL" : "PASS", tests, fails);
    return fails != 0;
}
"""
HEADERS = ("mphalport.h", "shared-bindings/microcontroller/Processor.h", "shared-bindings/microcontroller/ResetReason.h",
           "supervisor/linker.h", "supervisor/shared/rgb_led_colors.h", "supervisor/shared/serial.h",
           "supervisor/shared/status_leds.h", "supervisor/shared/translate/translate.h", "supervisor/shared/tick.h",
           "supervisor/shared/settings.h", "py/mpconfig.h")
bad = 0
with tempfile.TemporaryDirectory() as t:
    for h in HEADERS:
        p = os.path.join(t, *h.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write('#include "stub.h"\n')
    shutil.copy(os.path.join(CP, "supervisor", "shared", "safe_mode.h"), os.path.join(t, "supervisor", "shared", "safe_mode.h"))
    open(os.path.join(t, "stub.h"), "w").write(STUB)
    open(os.path.join(t, "main.c"), "w").write(MAIN)
    source = open(os.path.join(CP, "supervisor", "shared", "safe_mode.c"), encoding="utf-8").read()

    def run(text, quiet=False):
        open(os.path.join(t, "safe_mode.c"), "w", encoding="utf-8").write(text)
        exe = os.path.join(t, "t")
        subprocess.check_call([cc, "-O2", "-Wall", "-Wno-unused", "-Wno-clobbered", "-I", t, os.path.join(t, "main.c"), "-o", exe])
        return subprocess.call([exe], stdout=subprocess.DEVNULL if quiet else None)

    bad |= run(source) != 0
    # the test must notice when the patch, or the BOOT button, is missing
    for name, old, new in (("the patch", PLACE, OLD_LINE + PLACE),
                           ("the BOOT button", "port_boot_button_pressed()) {", "false) {")):
        found = source.count(old) == 1 and run(source.replace(old, new), True) == 1
        print("%s: without %s the test fails" % ("PASS" if found else "FAIL", name))
        bad |= not found
if len(sys.argv) > 2:
    n = open(sys.argv[2], "rb").read().count(MARK.to_bytes(4, "little"))
    print("%s: the image holds the second-reset mark %d time(s), expected 0" % ("FAIL" if n else "PASS", n))
    bad |= n != 0
sys.exit(1 if bad else 0)
