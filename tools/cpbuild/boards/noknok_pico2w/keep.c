// SPDX-FileCopyrightText: 2027 noknok (Christopher Houben)
// SPDX-License-Identifier: MIT
//
// noknok_keep (DEV-507): one 4 KB flash sector of its own for the setup code, the code on the label.
//
//   noknok_keep.read()        the first 256 bytes
//   noknok_keep.write(data)   erases the sector, then writes up to 256 bytes. b"" = only erase.
//                             OSError when the flash does not hold what was written.
//
// It is the last sector of slot B in the partition table. An image may use CIRCUITPY_FIRMWARE_SIZE,
// which ends in front of it, so no update gets here; the recovery and the -wipe file leave it alone.
// What the bytes mean is decided in software/noknok_secret.py. This code reaches no other address.
// Host test with a power cut at every step: tools/test_dev507_keep.py

#include <string.h>

#include "py/mperrno.h"
#include "py/obj.h"
#include "py/runtime.h"
#include "supervisor/internal_flash.h"
#include "hardware/flash.h"

#define KEEP_OFFSET (0x3A1000)
#define KEEP_PTR ((const uint8_t *)(CIRCUITPY_FLASH_DATA_BASE + KEEP_OFFSET))

#if CIRCUITPY_DUALBANK_SLOT_B + CIRCUITPY_FIRMWARE_SIZE > KEEP_OFFSET || \
    KEEP_OFFSET + 4096 > CIRCUITPY_INTERNAL_NVM_OFFSET
#error "The sector of the setup code overlaps a slot or the Store"
#endif

static mp_obj_t keep_read(void) {
    return mp_obj_new_bytes(KEEP_PTR, FLASH_PAGE_SIZE);
}
static MP_DEFINE_CONST_FUN_OBJ_0(keep_read_obj, keep_read);

static mp_obj_t keep_write(mp_obj_t data) {
    mp_buffer_info_t buf;
    mp_get_buffer_raise(data, &buf, MP_BUFFER_READ);
    mp_arg_validate_length_max(buf.len, FLASH_PAGE_SIZE, MP_QSTR_data);
    // A copy in RAM: the flash cannot be read while it is written.
    uint8_t page[FLASH_PAGE_SIZE];
    memset(page, 0xff, sizeof(page));
    memcpy(page, buf.buf, buf.len);
    supervisor_flash_pre_write();
    flash_range_erase(KEEP_OFFSET, FLASH_SECTOR_SIZE);
    if (buf.len > 0) {
        flash_range_program(KEEP_OFFSET, page, sizeof(page));
    }
    supervisor_flash_post_write();
    if (memcmp(KEEP_PTR, page, sizeof(page)) != 0) {
        mp_raise_OSError(MP_EIO);
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(keep_write_obj, keep_write);

static const mp_rom_map_elem_t keep_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_noknok_keep) },
    { MP_ROM_QSTR(MP_QSTR_read), MP_ROM_PTR(&keep_read_obj) },
    { MP_ROM_QSTR(MP_QSTR_write), MP_ROM_PTR(&keep_write_obj) },
};
static MP_DEFINE_CONST_DICT(keep_globals, keep_globals_table);

const mp_obj_module_t noknok_keep_module = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&keep_globals,
};

MP_REGISTER_MODULE(MP_QSTR_noknok_keep, noknok_keep_module);
