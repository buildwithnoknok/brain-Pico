# SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
# SPDX-License-Identifier: MIT
# DEV-222 S5 throwaway patch for CircuitPython 11.0.0 (espressif dualbank). NOT for upstream / brain-Pico.
# Adds: dualbank.confirm(), dualbank.info(), dualbank._cuttest(ms, mode).
# Run from the circuitpython checkout root. Revert with: git checkout -- shared-bindings/dualbank ports/espressif/common-hal/dualbank
import pathlib, sys

hal = pathlib.Path("ports/espressif/common-hal/dualbank/__init__.c")
bind = pathlib.Path("shared-bindings/dualbank/__init__.c")
hdr = pathlib.Path("shared-bindings/dualbank/__init__.h")
MARK = "DEV222_S5"
if MARK in hal.read_text():
    print("already patched"); sys.exit(0)

hal.write_text(hal.read_text() + r'''
// ---- DEV222_S5 spike additions (throwaway) ----
#include "hal/wdt_hal.h"
#include "soc/rtc_cntl_reg.h"
extern uint32_t rtc_clk_slow_freq_get_hz(void);  // esp_hw_support, header not on CP include path
#include "py/objtuple.h"

int common_hal_dualbank_confirm(void) {
    return (int)esp_ota_mark_app_valid_cancel_rollback();
}

static mp_obj_t s5_part(const esp_partition_t *p) {
    if (p == NULL) {
        return mp_const_none;
    }
    esp_ota_img_states_t st;
    int state = -1;
    if (esp_ota_get_state_partition(p, &st) == ESP_OK) {
        state = (int)st;
    }
    esp_app_desc_t d;
    mp_obj_t ver = mp_const_none;
    if (esp_ota_get_partition_description(p, &d) == ESP_OK) {
        ver = mp_obj_new_str(d.version, strnlen(d.version, sizeof(d.version)));
    }
    mp_obj_t items[3] = { mp_obj_new_str(p->label, strlen(p->label)), ver, MP_OBJ_NEW_SMALL_INT(state) };
    return mp_obj_new_tuple(3, items);
}

// (running, boot, last_invalid, ota_0, ota_1); each = (label, version, state) or None.
// state: 0 NEW, 1 PENDING_VERIFY, 2 VALID, 3 INVALID, 4 ABORTED, -1 UNDEFINED (0xFFFFFFFF) / no entry.
mp_obj_t common_hal_dualbank_info(void) {
    const esp_partition_t *o0 = esp_partition_find_first(ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_0, NULL);
    const esp_partition_t *o1 = esp_partition_find_first(ESP_PARTITION_TYPE_APP, ESP_PARTITION_SUBTYPE_APP_OTA_1, NULL);
    mp_obj_t items[5] = {
        s5_part(esp_ota_get_running_partition()),
        s5_part(esp_ota_get_boot_partition()),
        s5_part(esp_ota_get_last_invalid_partition()),
        s5_part(o0),
        s5_part(o1),
    };
    return mp_obj_new_tuple(5, items);
}

// Arm the RTC watchdog (hardware, independent of interrupts / flash cache state) to give an
// RTC reset after `ms`, then: mode 0 = one esp_ota_set_boot_partition(other slot) and spin;
// mode 1 = toggle the boot partition between the two slots forever. Never returns.
void common_hal_dualbank_cuttest(uint32_t ms, int mode) {
    const esp_partition_t *run = esp_ota_get_running_partition();
    const esp_partition_t *other = esp_ota_get_next_update_partition(NULL);
    uint32_t ticks = (uint32_t)(((uint64_t)ms * rtc_clk_slow_freq_get_hz()) / 1000);
    if (ticks < 2) {
        ticks = 2;
    }
    // mode bit 2: SYSTEM reset (keeps RTC registers) + force ROM download mode, so the host can
    // read otadata exactly as the cut left it, before the 2nd-stage bootloader touches it.
    wdt_stage_action_t act = WDT_STAGE_ACTION_RESET_RTC;
    if (mode & 2) {
        act = WDT_STAGE_ACTION_RESET_SYSTEM;
        REG_WRITE(RTC_CNTL_OPTION1_REG, RTC_CNTL_FORCE_DOWNLOAD_BOOT);
    }
    mode &= 1;
    wdt_hal_context_t rtc = RWDT_HAL_CONTEXT_DEFAULT();
    wdt_hal_write_protect_disable(&rtc);
    wdt_hal_config_stage(&rtc, WDT_STAGE0, ticks, act);
    wdt_hal_enable(&rtc);
    wdt_hal_write_protect_enable(&rtc);
    if (mode == 0) {
        esp_ota_set_boot_partition(other);
    } else {
        const esp_partition_t *t = other;
        for (;;) {
            esp_ota_set_boot_partition(t);
            t = (t == other) ? run : other;
        }
    }
    for (;;) {
    }
}
''')

h = hdr.read_text()
h += '''
// DEV222_S5
extern int common_hal_dualbank_confirm(void);
extern mp_obj_t common_hal_dualbank_info(void);
extern void common_hal_dualbank_cuttest(uint32_t ms, int mode);
'''
hdr.write_text(h)

b = bind.read_text()
add = '''
// DEV222_S5 spike additions
static mp_obj_t dualbank_confirm(void) {
    return MP_OBJ_NEW_SMALL_INT(common_hal_dualbank_confirm());
}
static MP_DEFINE_CONST_FUN_OBJ_0(dualbank_confirm_obj, dualbank_confirm);

static mp_obj_t dualbank_info(void) {
    return common_hal_dualbank_info();
}
static MP_DEFINE_CONST_FUN_OBJ_0(dualbank_info_obj, dualbank_info);

static mp_obj_t dualbank_cuttest(mp_obj_t ms, mp_obj_t mode) {
    common_hal_dualbank_cuttest((uint32_t)mp_obj_get_int(ms), mp_obj_get_int(mode));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(dualbank_cuttest_obj, dualbank_cuttest);

static const mp_rom_map_elem_t dualbank_module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR_confirm), MP_ROM_PTR(&dualbank_confirm_obj) },
    { MP_ROM_QSTR(MP_QSTR_info), MP_ROM_PTR(&dualbank_info_obj) },
    { MP_ROM_QSTR(MP_QSTR__cuttest), MP_ROM_PTR(&dualbank_cuttest_obj) },'''
old = "\nstatic const mp_rom_map_elem_t dualbank_module_globals_table[] = {"
assert b.count(old) == 1
b = b.replace(old, add, 1)
bind.write_text(b)
print("patched")
