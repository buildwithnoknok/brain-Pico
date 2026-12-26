// SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
// SPDX-License-Identifier: MIT
// The few ESP-IDF and CircuitPython names that nvs_flash and ByteArray.c need on a PC (see run.sh).
#pragma once
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef __cplusplus
#include <new>
extern "C" {
#endif
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_SIZE 0x104
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_NOT_SUPPORTED 0x106
#define ESP_ERR_NOT_FINISHED 0x10C
#define ESP_ERR_NOT_ALLOWED 0x10D
#define ESP_ERR_FLASH_OP_FAIL 0x6001
#define ESP_ERROR_CHECK(x) do { int e_ = (x); if (e_) sim_fatal("ESP_ERROR_CHECK", e_); } while (0)
#define ESP_LOGE(...) do {} while (0)
#define ESP_LOGW(...) do {} while (0)
#define ESP_LOGI(...) do {} while (0)
#define ESP_LOGD(...) do {} while (0)
#define ESP_LOGV(...) do {} while (0)
#define IDF_DEPRECATED(x)
#define IRAM_ATTR
#define __NOINIT_ATTR
#define SPI_FLASH_SEC_SIZE 4096
typedef enum { ESP_PARTITION_TYPE_DATA = 1 } esp_partition_type_t;
typedef enum { ESP_PARTITION_SUBTYPE_DATA_NVS = 2, ESP_PARTITION_SUBTYPE_DATA_NVS_KEYS = 4 } esp_partition_subtype_t;
typedef void *esp_blockdev_handle_t;
typedef struct { uint32_t address, size, erase_size; char label[17]; bool encrypted, readonly; } esp_partition_t;
const esp_partition_t *esp_partition_find_first(esp_partition_type_t, esp_partition_subtype_t, const char *);
esp_err_t esp_partition_read(const esp_partition_t *, size_t, void *, size_t);
esp_err_t esp_partition_write(const esp_partition_t *, size_t, const void *, size_t);
esp_err_t esp_partition_read_raw(const esp_partition_t *, size_t, void *, size_t);
esp_err_t esp_partition_write_raw(const esp_partition_t *, size_t, const void *, size_t);
esp_err_t esp_partition_erase_range(const esp_partition_t *, size_t, size_t);
uint32_t esp_rom_crc32_le(uint32_t, const uint8_t *, uint32_t);
void sim_fatal(const char *, int) __attribute__((noreturn));
// CircuitPython
typedef struct { void *type; } mp_obj_base_t;
typedef struct { int x; } mp_obj_type_t;
#define MP_ERROR_TEXT(x) x
#define mp_raise_RuntimeError(m) sim_fatal(m, 0)
#define raise_esp_error(e) sim_fatal("OSError", e)
void *m_malloc_without_collect(size_t);
void gc_free(void *);
#ifdef __cplusplus
}
#endif
