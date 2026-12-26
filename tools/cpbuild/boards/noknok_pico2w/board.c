// SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
// SPDX-License-Identifier: MIT
//
// noknok brain Pico 2 W with two slots (DEV-223): bring the Store along from a brain with one copy.
//
// Such a brain has its Store (nvm) at 0x180000, which is now inside slot A. The recovery image
// therefore goes to slot B, leaves that sector alone, erases the start of slot A and writes a mark at
// 0x1000. The first start finds the mark and settles where the Store is:
//   slot A holds an image         -> the old place is part of it: nothing to move, nothing to erase there
//   the old place holds a Store   -> copy it, unless the copy is there already and equal
//   the new place holds a Store   -> keep it (the brain already had two slots)
//   else                          -> empty Store (the new place holds bytes of the old drive)
// A second mark says "the copy is complete" before the old Store is erased: a half erased one must not
// be copied again. The marks go last, so a power cut at any point only repeats this.
// Host test with a power cut at every step: tools/test_board_store_move.py

#include "supervisor/board.h"

#include <string.h>

#include "py/mpconfig.h"
#include "common-hal/dualbank/__init__.h"
#include "supervisor/internal_flash.h"
#include "hardware/flash.h"

#define FRESH_OFFSET (0x001000)
#define OLD_NVM_OFFSET (0x180000)
#define FRESH_MARK "NKFRESH1"
#define MOVED_OFFSET (FRESH_OFFSET + FLASH_PAGE_SIZE)
#define MOVED_MARK "NKMOVED1"
// noknok.py: STORE_MAGIC at STORE_NVM_OFFSET
#define STORE_MAGIC "NKS1"
#define STORE_AT (64)
#define FLASH_PTR(offset) ((const uint8_t *)(CIRCUITPY_FLASH_DATA_BASE + (offset)))

static bool is_store(uint32_t offset) {
    return memcmp(FLASH_PTR(offset + STORE_AT), STORE_MAGIC, 4) == 0;
}

static void erase(uint32_t offset) {
    supervisor_flash_pre_write();
    flash_range_erase(offset, FLASH_SECTOR_SIZE);
    supervisor_flash_post_write();
}

static void program(uint32_t to, const uint8_t *from) {
    uint8_t page[FLASH_PAGE_SIZE];
    memcpy(page, from, sizeof(page));
    supervisor_flash_pre_write();
    flash_range_program(to, page, sizeof(page));
    supervisor_flash_post_write();
}

// The recovery image blanks the first sector of slot A; an update writes it.
static bool slot_a_used(void) {
    const uint8_t *p = FLASH_PTR(CIRCUITPY_DUALBANK_SLOT_A);
    for (uint32_t i = 0; i < FLASH_SECTOR_SIZE; i++) {
        if (p[i] != 0xFF) {
            return true;
        }
    }
    return false;
}

void board_init(void) {
    if (memcmp(FLASH_PTR(FRESH_OFFSET), FRESH_MARK, 8) != 0) {
        return;
    }
    // The old Store lies inside slot A: never touch it when the program itself runs from there.
    if (dualbank_running_slot() != 1) {
        return;
    }
    bool used = slot_a_used();
    bool moved = memcmp(FLASH_PTR(MOVED_OFFSET), MOVED_MARK, 8) == 0;
    if (!used && !moved && is_store(OLD_NVM_OFFSET)) {
        if (memcmp(FLASH_PTR(CIRCUITPY_INTERNAL_NVM_OFFSET), FLASH_PTR(OLD_NVM_OFFSET), FLASH_SECTOR_SIZE) != 0) {
            erase(CIRCUITPY_INTERNAL_NVM_OFFSET);
            for (uint32_t at = 0; at < FLASH_SECTOR_SIZE; at += FLASH_PAGE_SIZE) {
                program(CIRCUITPY_INTERNAL_NVM_OFFSET + at, FLASH_PTR(OLD_NVM_OFFSET + at));
            }
            // The old one is the only other copy: keep it, and the mark, until the new one reads back right.
            if (memcmp(FLASH_PTR(CIRCUITPY_INTERNAL_NVM_OFFSET), FLASH_PTR(OLD_NVM_OFFSET), FLASH_SECTOR_SIZE) != 0) {
                return;
            }
        }
        uint8_t mark[FLASH_PAGE_SIZE];
        memset(mark, 0xFF, sizeof(mark));
        memcpy(mark, MOVED_MARK, 8);
        program(MOVED_OFFSET, mark);
    } else if (!is_store(CIRCUITPY_INTERNAL_NVM_OFFSET)) {
        erase(CIRCUITPY_INTERNAL_NVM_OFFSET);
    }
    if (!used) {
        erase(OLD_NVM_OFFSET);      // no old WiFi password left behind in slot A
    }
    erase(FRESH_OFFSET);            // both marks
}
