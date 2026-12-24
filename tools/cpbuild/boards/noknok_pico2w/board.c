// SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
// SPDX-License-Identifier: MIT
//
// noknok brain Pico 2 W with two slots (DEV-223): bring the Store along from a brain with one copy.
//
// Such a brain has its Store (nvm) at 0x180000, which is now inside slot A. The recovery image
// therefore goes to slot B, leaves that sector alone, erases the start of slot A and writes a mark at
// 0x1000. The first start finds the mark and settles where the Store is:
//   the new place holds a Store   -> keep it (the brain already had two slots)
//   else the old place holds one  -> copy it
//   else                          -> empty Store (the new place holds bytes of the old drive)
// The mark goes last, so a power cut in between only repeats this.

#include "supervisor/board.h"

#include <string.h>

#include "py/mpconfig.h"
#include "common-hal/dualbank/__init__.h"
#include "supervisor/internal_flash.h"
#include "hardware/flash.h"

#define FRESH_OFFSET (0x001000)
#define OLD_NVM_OFFSET (0x180000)
#define FRESH_MARK "NKFRESH1"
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

static void program(uint32_t to, uint32_t from) {
    uint8_t page[FLASH_PAGE_SIZE];
    memcpy(page, FLASH_PTR(from), sizeof(page));
    supervisor_flash_pre_write();
    flash_range_program(to, page, sizeof(page));
    supervisor_flash_post_write();
}

void board_init(void) {
    if (memcmp(FLASH_PTR(FRESH_OFFSET), FRESH_MARK, 8) != 0) {
        return;
    }
    // The old Store lies inside slot A: never touch it when the program itself runs from there.
    if (dualbank_running_slot() != 1) {
        return;
    }
    if (!is_store(CIRCUITPY_INTERNAL_NVM_OFFSET)) {
        bool old = is_store(OLD_NVM_OFFSET);
        erase(CIRCUITPY_INTERNAL_NVM_OFFSET);
        // The first page, with the magic in it, last: a cut leaves no half Store that looks whole.
        for (int32_t at = FLASH_SECTOR_SIZE - FLASH_PAGE_SIZE; old && at >= 0; at -= FLASH_PAGE_SIZE) {
            program(CIRCUITPY_INTERNAL_NVM_OFFSET + at, OLD_NVM_OFFSET + at);
        }
        // The old one is the only other copy: keep it, and the mark, until the new one reads back right.
        if (old && memcmp(FLASH_PTR(CIRCUITPY_INTERNAL_NVM_OFFSET), FLASH_PTR(OLD_NVM_OFFSET), FLASH_SECTOR_SIZE) != 0) {
            return;
        }
    }
    erase(OLD_NVM_OFFSET);          // no old WiFi password left behind in slot A
    erase(FRESH_OFFSET);
}
