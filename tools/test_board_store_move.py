#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
#
# test_board_store_move.py - DEV-437: the real tools/cpbuild/boards/noknok_pico2w/board.c on a flash in
# memory. The power fails at every erase and every page write, also a second time during the repair.
# Whatever happens, the Store must arrive complete and nothing may be erased in a slot A in use.
#
#   python3 -I tools/test_board_store_move.py      (needs a C compiler; without one it is skipped)
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BOARD = os.path.join(HERE, "cpbuild", "boards", "noknok_pico2w", "board.c")
cc = next((c for c in ("cc", "gcc", "clang") if shutil.which(c)), None)
if not cc:
    print("SKIP no C compiler here (runs in the GitHub workflow brain-pico-image)")
    sys.exit(0)

STUB = r"""
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#define FLASH_SECTOR_SIZE 4096
#define FLASH_PAGE_SIZE 256
#define CIRCUITPY_INTERNAL_NVM_OFFSET 0x3A2000
#define CIRCUITPY_DUALBANK_SLOT_A 0x002000
extern uint8_t flash[];
#define CIRCUITPY_FLASH_DATA_BASE flash
int dualbank_running_slot(void);
void supervisor_flash_pre_write(void);
void supervisor_flash_post_write(void);
void flash_range_erase(uint32_t at, size_t n);
void flash_range_program(uint32_t at, const uint8_t *p, size_t n);
void board_init(void);
"""
MAIN = r"""
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "board.c"
#define SIZE 0x400000
#define SEC FLASH_SECTOR_SIZE
uint8_t flash[SIZE];
static uint8_t before[SIZE], store[SEC];
static int cut, ops, slot = 1, fails, tests;
static jmp_buf off;
int dualbank_running_slot(void) { return slot; }
void supervisor_flash_pre_write(void) {}
void supervisor_flash_post_write(void) {}
// kind of cut: 0 nothing done yet, 1 first half done, 2 done, 3 random bits, 4 second half done
static int kind;
static void op(uint32_t at, const uint8_t *p, size_t n) {
    ops++;
    for (size_t i = 0; i < n; i++) {
        uint8_t have = flash[at + i], want = p ? (have & p[i]) : 0xFF, got = want;
        if (ops == cut) {
            uint8_t r = rand();
            got = kind == 0 ? have : kind == 1 ? (i < n / 2 ? want : have) : kind == 2 ? want
                : kind == 4 ? (i < n / 2 ? have : want) : (have & r) | (want & ~r);
        }
        flash[at + i] = got;
    }
    if (ops == cut) longjmp(off, 1);
}
void flash_range_erase(uint32_t at, size_t n) { op(at, NULL, n); }
void flash_range_program(uint32_t at, const uint8_t *p, size_t n) { op(at, p, n); }
static bool start(int at, int k) {          // true = the power failed
    cut = at, kind = k, ops = 0;
    if (setjmp(off)) return true;
    board_init();
    return false;
}
static bool blank(uint32_t at) {
    for (int i = 0; i < SEC; i++) if (flash[at + i] != 0xFF) return false;
    return true;
}
static void check(const char *what, bool ok, int a, int b, int k) {
    tests++;
    if (!ok && fails++ < 20) printf("FAIL %s (cuts at %d, %d, kind %d)\n", what, a, b, k);
}
enum { OLD_BRAIN, TWO_SLOTS, NEW_PICO, SLOT_A_USED };
static const char *names[] = {"old brain", "two-slot brain", "new Pico", "slot A in use"};
static void setup(int s) {
    static uint8_t rnd[SIZE]; static int have_rnd;
    if (!have_rnd) { for (int i = 0; i < SIZE; i++) rnd[i] = rand(); have_rnd = 1; }
    memcpy(flash, rnd, SIZE);
    for (int i = 0; i < SEC; i++) store[i] = i < 3000 ? rand() : 0xFF;
    memcpy(store + STORE_AT, STORE_MAGIC, 4);
    memset(flash + 0x1000, 0xFF, SEC);
    memcpy(flash + 0x1000, FRESH_MARK, 8);
    if (s != SLOT_A_USED) memset(flash + 0x2000, 0xFF, SEC);
    if (s == OLD_BRAIN) memcpy(flash + OLD_NVM_OFFSET, store, SEC);
    if (s == TWO_SLOTS || s == SLOT_A_USED) memcpy(flash + CIRCUITPY_INTERNAL_NVM_OFFSET, store, SEC);
    memcpy(before, flash, SIZE);
}
static void result(int s, int a, int b, int k) {
    const uint8_t *now = flash + CIRCUITPY_INTERNAL_NVM_OFFSET;
    check(names[s], s == NEW_PICO ? blank(CIRCUITPY_INTERNAL_NVM_OFFSET) : memcmp(now, store, SEC) == 0, a, b, k);
    if (s == SLOT_A_USED) check("slot A untouched", memcmp(flash + 0x2000, before + 0x2000, 0x1D0000) == 0, a, b, k);
    else check("no old Store left", blank(OLD_NVM_OFFSET), a, b, k);
    check("mark gone", memcmp(flash + 0x1000, FRESH_MARK, 8) != 0, a, b, k);
    check("slot B and drive untouched", memcmp(flash + 0x1D2000, before + 0x1D2000, 0x1D0000) == 0
        && memcmp(flash + 0x3A3000, before + 0x3A3000, SIZE - 0x3A3000) == 0, a, b, k);
}
int main(void) {
    srand(1);
    for (int s = 0; s < 4; s++) {
        setup(s);
        start(0, 0);
        int n = ops;
        result(s, 0, 0, 0);
        for (int k = 0; k < 5; k++) for (int a = 1; a <= n; a++) for (int b = 0; b <= n; b++) {
            setup(s);
            start(a, k);
            if (b) start(b, k == 4 ? 4 : 3);
            start(0, 0);
            result(s, a, b, k);
        }
        printf("%s: %d flash steps\n", names[s], n);
    }
    setup(SLOT_A_USED);
    slot = 0;
    start(0, 0);
    check("running from slot A: nothing touched", memcmp(flash, before, SIZE) == 0, 0, 0, 0);
    printf("RESULT %s: %d checks, %d failed\n", fails ? "FAIL" : "PASS", tests, fails);
    return fails != 0;
}
"""
with tempfile.TemporaryDirectory() as t:
    for h in ("supervisor/board.h", "py/mpconfig.h", "common-hal/dualbank/__init__.h",
              "supervisor/internal_flash.h", "hardware/flash.h"):
        p = os.path.join(t, *h.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write('#include "stub.h"\n')
    open(os.path.join(t, "stub.h"), "w").write(STUB)
    open(os.path.join(t, "main.c"), "w").write(MAIN)
    source = open(sys.argv[1] if len(sys.argv) > 1 else BOARD, encoding="utf-8").read()

    def run(text, quiet=False):
        open(os.path.join(t, "board.c"), "w", encoding="utf-8").write(text)
        exe = os.path.join(t, "t")
        subprocess.check_call([cc, "-O2", "-Wall", "-Wno-unused", "-I", t, os.path.join(t, "main.c"), "-o", exe])
        return subprocess.call([exe], stdout=subprocess.DEVNULL if quiet else None)

    bad = run(source)
    # the test must notice when the protection is missing
    for name, part in (("the 'copy complete' mark", "        program(MOVED_OFFSET, mark);\n"), ("its check", "!moved && ")):
        found = source.count(part) == 1 and run(source.replace(part, ""), True) == 1
        print("%s: without %s the test fails" % ("PASS" if found else "FAIL", name))
        bad = bad or not found
    sys.exit(1 if bad else 0)
