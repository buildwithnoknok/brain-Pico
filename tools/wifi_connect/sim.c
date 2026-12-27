// SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
// SPDX-License-Identifier: MIT
// DEV-447: a simulated ESP32 radio and the cases for connect(). real.c holds the code under test.
// Model (ESP-IDF docs + bench DEV-399/DEV-418): a new configuration is refused while connecting; a wrong
// password ends after 3 s, a network that is not there after 2.4 s, a good join takes 1 s + 1 s DHCP;
// disconnect raises DISCONNECTED (reason ASSOC_LEAVE) a few ms later, and nothing when there is no join.
#include "sim.h"
#include "real.c"

static EventBits_t bits;
static wifi_radio_obj_t radio;
static uint32_t now, limit;
static enum { IDLE, CONNECTING, ASSOCIATED, ONLINE } st;
static uint32_t at, left_at;             // when the state ends; when the "left" event is due (0 = never)
static wifi_config_t drv;                // what the driver really uses
static bool router = true, dhcp = true;
static int joins, disconnects;
#define NET "home"
#define GOOD "right-password"

static void event(const char *base, int id, uint8_t reason) {
    wifi_event_sta_disconnected_t d = { reason };
    event_handler(&radio, base, id, &d);
}
uint32_t common_hal_time_monotonic_ms(void) { return now; }
bool sim_gave_up(void) { return now > limit; }
EventBits_t xEventGroupWaitBits(EventBits_t *g, EventBits_t want, int clear, int all, int ticks) {
    EventBits_t b = *g;
    if (clear && (b & want) == want) { *g &= ~want; }
    return b;
}
void sim_step(void) {
    now++;
    if (left_at && now >= left_at) {
        left_at = 0;
        event(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, WIFI_REASON_ASSOC_LEAVE);
    }
    if (st == IDLE || st == ONLINE || now < at) { return; }
    if (st == ASSOCIATED) {
        if (dhcp) { st = ONLINE; event(IP_EVENT, IP_EVENT_STA_GOT_IP, 0); }
        return;
    }
    if (router && !strcmp((char *)drv.sta.ssid, NET) && !strcmp((char *)drv.sta.password, GOOD)) {
        st = ASSOCIATED; at = now + 1000;
        event(WIFI_EVENT, WIFI_EVENT_STA_CONNECTED, 0);
        return;
    }
    bool seen = router && !strcmp((char *)drv.sta.ssid, NET);
    st = IDLE;
    event(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, seen ? WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT : WIFI_REASON_NO_AP_FOUND);
}
esp_err_t esp_wifi_disconnect(void) {
    disconnects++;
    if (st != IDLE) { st = IDLE; left_at = now + 5; }
    return ESP_OK;
}
esp_err_t esp_wifi_set_mode(wifi_mode_t m) {
    if ((m == WIFI_MODE_NULL || m == WIFI_MODE_AP) && st != IDLE) { esp_wifi_disconnect(); }
    return ESP_OK;
}
esp_err_t esp_wifi_set_config(int ifx, wifi_config_t *c) {
    if (st == CONNECTING) { return ESP_ERR_WIFI_STATE; }
    drv = *c;
    return ESP_OK;
}
esp_err_t esp_wifi_connect(void) {
    if (st != IDLE) { return ESP_OK; }
    joins++;
    bool there = router && !strcmp((char *)drv.sta.ssid, NET);
    bool good = there && !strcmp((char *)drv.sta.password, GOOD);
    st = CONNECTING; at = now + (good ? 1000 : there ? 3000 : 2400);
    return ESP_OK;
}

static uint32_t took;
static int join(const char *ssid, const char *pw, float timeout) {
    uint32_t t = now;
    limit = now + 120000;                // a call that is still waiting after 2 minutes "never returns"
    int e = common_hal_wifi_radio_connect(&radio, (uint8_t *)ssid, strlen(ssid), (uint8_t *)pw, strlen(pw), 0, timeout, NULL, 0);
    took = now - t;
    return e;
}
static void wait(uint32_t ms) { while (ms--) { sim_step(); } }
static void fresh(void) {
    memset(&radio, 0, sizeof radio); memset(&drv, 0, sizeof drv);
    radio.event_group_handle = &bits; bits = 0; st = IDLE; left_at = 0; router = dhcp = true; joins = disconnects = 0;
}
static int bad;
#define CHECK(name, ok) do { bool o_ = (ok); printf("%s  %s (%u ms)\n", o_ ? "ok  " : "FAIL", name, took); bad += !o_; } while (0)

int main(void) {
    int e;
    // 1. the time limit
    fresh(); e = join(NET, GOOD, 0.5); CHECK("limit 0.5 s: returns on time", e == 1 && took < 510);
    wait(3000); CHECK("limit 0.5 s: the join ends in the background", st == ONLINE);
    e = join(NET, GOOD, 0.5); CHECK("connect() again when online: at once, no error", e == 0 && took == 0);
    fresh(); router = false; e = join(NET, GOOD, 0.5); CHECK("router off: returns on time", e == 1 && took < 510);
    fresh(); dhcp = false; e = join(NET, GOOD, 5); CHECK("no DHCP answer: returns on time", e == 1 && took < 5010);
    fresh(); e = join(NET, GOOD, 15); CHECK("limit 15 s: joins", e == 0 && took < 2100);
    fresh(); router = false; e = join(NET, GOOD, 15); CHECK("limit 15 s, no network: says so", e == WIFI_RADIO_ERROR_NO_AP_FOUND);
    // the reason of a try that failed is not lost when the limit ends during the next one
    fresh(); e = join(NET, "wrong-password", 0.5); CHECK("wrong password, limit 0.5 s: no reason yet, on time", e == 1 && took < 510);
    fresh(); e = join(NET, "wrong-password", 5); CHECK("wrong password, limit 5 s: says so, on time", e == WIFI_RADIO_ERROR_AUTH_FAIL && took < 5010);
    fresh(); e = join(NET, "wrong-password", 15); CHECK("wrong password, limit 15 s: says so, on time", e == WIFI_RADIO_ERROR_AUTH_FAIL && took < 15010);
    dhcp = false; e = join(NET, GOOD, 5); CHECK("then no DHCP answer: the old reason is gone", e == 1 && took < 5510);
    // 2. new data after a call that timed out
    static const float limits[] = { 0.5, 2, 5, 15 };
    for (int i = 0; i < 4; i++) for (uint32_t gap = 0; gap <= 20000; gap += 250) {
        fresh(); e = join(NET, "wrong-password", limits[i]); wait(gap);
        e = join(NET, GOOD, 15);
        if (e || st != ONLINE || took > 2600) { printf("     limit %.1f s, pause %u ms: error %d\n", limits[i], gap, e); bad++; goto next; }
    }
    CHECK("wrong, then right password, any pause: joins", true);
next:
    for (uint32_t gap = 0; gap <= 30000; gap += 1000) {
        fresh(); dhcp = false; join("home", GOOD, 0.5 + gap % 3000 / 1000.0f); wait(gap);
        dhcp = true; e = join(NET, GOOD, 15);
        if (e || st != ONLINE) { printf("     no DHCP, then DHCP back, pause %u ms: error %d\n", gap, e); bad++; goto next2; }
    }
    CHECK("no DHCP answer, then a working one: joins", true);
next2:
    fresh(); dhcp = false; join(NET, GOOD, 5); wait(1000);
    e = join("other", GOOD, 15); CHECK("no DHCP answer, then another network: that one is tried", e == WIFI_RADIO_ERROR_NO_AP_FOUND);
    fresh(); join("other", GOOD, 0.5); e = join(NET, GOOD, 15); CHECK("another network, then ours: joins", e == 0 && st == ONLINE);
    fresh(); join(NET, "wrong-password", 0.5); common_hal_wifi_radio_stop_station(&radio); set_mode_station(&radio, true); wait(10);
    e = join(NET, GOOD, 15); CHECK("station restarted between the two: joins, no extra wait", e == 0 && took < 2100);
    fresh(); join(NET, "wrong-password", 0.5); st = IDLE; left_at = 0;      // the radio was turned off and on
    e = join(NET, GOOD, 15); CHECK("radio restarted between the two: joins, 0.5 s later at most", e == 0 && took < 2600);
    // DEV-387: the radio says "connected" but nothing gets through: leave, then a 0.5 s join must really join
    fresh(); join(NET, GOOD, 15); e = join(NET, GOOD, 0.5); CHECK("online, joined again without leaving: does nothing", e == 0 && joins == 1);
    common_hal_wifi_radio_stop_station(&radio); wait(50); e = join(NET, GOOD, 0.5); wait(3000);
    CHECK("online, left, 0.5 s join: joins anew in the background", e == 1 && joins == 2 && st == ONLINE);
    // 3. no time limit: nothing may change (run.sh compares these lines with the official code)
    #define SAME(name) printf("same  %s: error %d, %u ms, %d joins, %d disconnects\n", name, e, took, joins, disconnects)
    fresh(); e = join(NET, GOOD, 0); SAME("no limit, good");
    e = join(NET, GOOD, 0); SAME("no limit, online already");
    e = join("other", GOOD, 0); SAME("no limit, change of network");
    fresh(); e = join(NET, "wrong-password", 0); SAME("no limit, wrong password");
    e = join(NET, GOOD, 0); SAME("no limit, then the right one");
    fresh(); router = false; e = join(NET, GOOD, 0); SAME("no limit, router off");
    fresh(); dhcp = false; e = join(NET, GOOD, 0); SAME("no limit, no DHCP answer");
    printf("%d failed\n", bad);
    return bad != 0;
}
