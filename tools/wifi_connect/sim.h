// SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
// SPDX-License-Identifier: MIT
// Stand-ins for ESP-IDF, FreeRTOS and CircuitPython, so that the real connect() and the real WiFi event
// handler of the espressif port run on a PC against a simulated radio (sim.c). See run.sh.
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "names.h"                       // WIFI_REASON_* and WIFI_EVENT_*, made by run.sh
typedef float mp_float_t;
typedef uint32_t EventBits_t;
typedef int esp_err_t, wifi_mode_t;
typedef const char *esp_event_base_t;
#define WIFI_EVENT "wifi"
#define IP_EVENT "ip"
#define IP_EVENT_STA_GOT_IP 0
enum { ESP_OK, ESP_ERR_WIFI_STATE = 6, ESP_ERR_OTHER };
enum { WIFI_MODE_NULL, WIFI_MODE_STA, WIFI_MODE_AP, WIFI_MODE_APSTA };
enum { WIFI_ALL_CHANNEL_SCAN, WIFI_FAST_SCAN };
enum { WIFI_SCAN_DONE_BIT = 1, WIFI_CONNECTED_BIT = 2, WIFI_DISCONNECTED_BIT = 4 };
typedef enum { WIFI_RADIO_ERROR_NONE, WIFI_RADIO_ERROR_UNSPECIFIED, WIFI_RADIO_ERROR_NO_AP_FOUND = 1001,
               WIFI_RADIO_ERROR_AUTH_FAIL } wifi_radio_error_t;
typedef struct { struct { uint8_t ssid[32], password[65], channel, bssid[6]; bool bssid_set; int scan_method; } sta; } wifi_config_t;
typedef struct { uint8_t reason; } wifi_event_sta_disconnected_t;
typedef struct {
    EventBits_t *event_group_handle;
    wifi_config_t sta_config;
    bool ap_mode, sta_mode, join_timed_out;
    uint8_t retries_left, starting_retries, last_disconnect_reason;
} wifi_radio_obj_t;
#define pdTRUE 1
#define WIFI_IF_STA 0
#define ESP_LOGW(...)
#define ESP_LOGI(...)
#define MP_ERROR_TEXT(x) x
#define mp_raise_RuntimeError(x)
#define common_hal_wifi_radio_get_enabled(s) true
#define mp_hal_is_interrupted() sim_gave_up()
#define RUN_BACKGROUND_TASKS sim_step()
#define CONFIG_ESP_MAIN_TASK_AFFINITY 0
#define esp_ipc_call(...)
void sim_step(void);
bool sim_gave_up(void);
uint32_t common_hal_time_monotonic_ms(void);
EventBits_t xEventGroupWaitBits(EventBits_t *g, EventBits_t want, int clear, int all, int ticks);
#define xEventGroupGetBits(g) (*(g))
#define xEventGroupClearBits(g, b) (*(g) &= ~(b))
#define xEventGroupSetBits(g, b) (*(g) |= (b))
esp_err_t esp_wifi_set_mode(wifi_mode_t m);
esp_err_t esp_wifi_set_config(int ifx, wifi_config_t *c);
esp_err_t esp_wifi_connect(void);
esp_err_t esp_wifi_disconnect(void);
