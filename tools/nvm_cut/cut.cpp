// SPDX-FileCopyrightText: 2026 noknok (Christopher Houben)
// SPDX-License-Identifier: MIT
// DEV-445: power cuts while the ESP32-S3 saves microcontroller.nvm (= the noknok Store). Runs the real
// nvs_flash of the pinned ESP-IDF and the real common-hal/nvm/ByteArray.c on a model of the 20 KB "nvs"
// partition. Every life of the brain is its own process; a power cut is _exit() in the middle of a flash
// operation. Built and started by run.sh.
#include "sim.h"
#include "nvs_flash.h"
#include "nvs.h"
#include <functional>
#include <random>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

typedef struct { mp_obj_base_t base; uint8_t *start_address; uint32_t len; } nvm_t;
extern "C" {
bool old_set(const nvm_t *, uint32_t, uint8_t *, uint32_t);
void old_get(const nvm_t *, uint32_t, uint32_t, uint8_t *);
bool new_set(const nvm_t *, uint32_t, uint8_t *, uint32_t);
void new_get(const nvm_t *, uint32_t, uint32_t, uint8_t *);
}
static const uint32_t PART = 5 * 4096, NVM = 8192, STORE = 64, STORE_END = 4096;
typedef std::vector<uint8_t> Bytes;

struct Shared {
    uint8_t flash[PART];
    uint8_t read[NVM];
    int ops, cut_at, cut_how;       // flash operations so far, the one the power fails in, what it leaves
    int done, erased_first, past_end;
    uint32_t cut_seed;
};
static Shared *S;
static std::mt19937 rnd(445);
static uint32_t r(uint32_t n) { return rnd() % n; }

// ---- flash (NOR: a write only clears bits) ----
static esp_partition_t part = {0x9000, PART, 4096, "nvs", false, false};
static bool cut_now() { return ++S->ops == S->cut_at; }
extern "C" {
const esp_partition_t *esp_partition_find_first(esp_partition_type_t, esp_partition_subtype_t, const char *) { return &part; }
esp_err_t esp_partition_read(const esp_partition_t *, size_t o, void *d, size_t n) {
    if (o + n > PART) return ESP_ERR_INVALID_SIZE;
    memcpy(d, S->flash + o, n); return ESP_OK;
}
esp_err_t esp_partition_write(const esp_partition_t *, size_t o, const void *s, size_t n) {
    if (o + n > PART) return ESP_ERR_INVALID_SIZE;
    const uint8_t *b = (const uint8_t *)s;
    bool cut = cut_now();
    std::mt19937 g(S->cut_seed);
    size_t upto = !cut ? n : S->cut_how == 0 ? 0 : S->cut_how == 1 ? g() % n : n;
    for (size_t i = 0; i < upto; i++) S->flash[o + i] &= b[i] | (cut && S->cut_how == 2 ? (uint8_t)g() : 0);
    if (cut) _exit(9);
    return ESP_OK;
}
esp_err_t esp_partition_read_raw(const esp_partition_t *p, size_t o, void *d, size_t n) { return esp_partition_read(p, o, d, n); }
esp_err_t esp_partition_write_raw(const esp_partition_t *p, size_t o, const void *s, size_t n) { return esp_partition_write(p, o, s, n); }
esp_err_t esp_partition_erase_range(const esp_partition_t *, size_t o, size_t n) {
    for (size_t at = o; at < o + n; at += 4096) {
        bool cut = cut_now();
        std::mt19937 g(S->cut_seed);
        for (size_t i = 0; i < 4096; i++) {
            if (!cut || (S->cut_how == 1 && i < S->cut_seed % 4096)) S->flash[at + i] = 0xFF;
            else if (S->cut_how == 2) S->flash[at + i] |= (uint8_t)g();
        }
        if (cut) _exit(9);
    }
    return ESP_OK;
}
uint32_t esp_rom_crc32_le(uint32_t crc, const uint8_t *b, uint32_t n) {
    crc = ~crc;
    while (n--) { crc ^= *b++; for (int k = 0; k < 8; k++) crc = crc & 1 ? (crc >> 1) ^ 0xEDB88320u : crc >> 1; }
    return ~crc;
}
void sim_fatal(const char *m, int e) { fprintf(stderr, "fatal: %s 0x%x\n", m, e); _exit(8); }
// The MicroPython heap: other things lie behind the buffer (0xEE). A write into them is a broken heap.
static const size_t BEHIND = 2 * NVM;
void *m_malloc_without_collect(size_t n) {
    uint8_t *p = (uint8_t *)malloc(16 + n + BEHIND);
    memcpy(p, &n, sizeof n); memset(p + 16, 0xDD, n); memset(p + 16 + n, 0xEE, BEHIND);
    return p + 16;
}
void gc_free(void *q) {
    if (!q) return;
    uint8_t *p = (uint8_t *)q - 16; size_t n; memcpy(&n, p, sizeof n);
    for (size_t i = 0; i < BEHIND; i++) if (p[16 + n + i] != 0xEE) { S->past_end++; break; }
    free(p);
}
esp_err_t sim_erase_all(nvs_handle_t h) { S->erased_first++; return nvs_erase_all(h); }
}

// ---- lives ----
struct W { uint32_t at; Bytes b; };
static nvm_t nvm = {{0}, 0, NVM};
static int life(const std::function<void()> &f, int cut_at = 0, int how = 0) {
    S->ops = S->done = S->erased_first = S->past_end = 0; S->cut_at = cut_at; S->cut_how = how; S->cut_seed = rnd();
    pid_t p = fork();
    if (!p) { f(); _exit(0); }
    int st; waitpid(p, &st, 0);
    return WIFEXITED(st) ? WEXITSTATUS(st) : 7;
}
static int writes(bool newer, const std::vector<W> &ws, int cut_at = 0, int how = 0) {
    return life([&] { for (auto &w : ws) { (newer ? new_set : old_set)(&nvm, w.at, (uint8_t *)w.b.data(), w.b.size()); S->done++; } }, cut_at, how);
}
static Bytes image(bool newer) {
    int e = life([&] { (newer ? new_get : old_get)(&nvm, 0, NVM, S->read); });
    if (e) { printf("FAIL: reading nvm ended with %d\n", e); exit(1); }
    return Bytes(S->read, S->read + NVM);
}
static Bytes some(uint32_t n) { Bytes b(n); for (auto &x : b) x = 1 + r(255); return b; }
static void put(Bytes &m, const W &w) { std::copy(w.b.begin(), w.b.end(), m.begin() + w.at); }
static void fresh() {                         // empty partition + a few entries of somebody else (BLE keys)
    memset(S->flash, 0xFF, PART);
    int e = life([] { nvs_handle_t h; ESP_ERROR_CHECK(nvs_flash_init()); ESP_ERROR_CHECK(nvs_open("nimble_bond", NVS_READWRITE, &h));
        uint8_t k[80]; memset(k, 5, 80); for (int i = 0; i < 5; i++) { char n[8]; snprintf(n, 8, "k%d", i); ESP_ERROR_CHECK(nvs_set_blob(h, n, k, 80)); } });
    if (e) { puts("FAIL: fresh"); exit(1); }
}
static const W MARK = {STORE_END, [] { Bytes b(NVM - STORE_END, 0); b[0] = 0xA5; return b; }()};   // noknok.nvm_ready()

struct Result { int cuts = 0, lost = 0, unsafe = 0; };
// The brain's life: marker bytes and Store records of up to `most` bytes, power cut in `cuts` lives.
static Result soak(bool newer, uint32_t most, int cuts, bool mark, uint32_t tail = 0) {
    Result q; fresh();
    Bytes now(NVM, 0);
    if (mark) { writes(newer, {MARK}); put(now, MARK); }
    if (tail) { W w = {STORE_END, some(tail)}; writes(newer, {w}); put(now, w); }
    while (q.cuts < cuts) {
        std::vector<W> ws;
        for (uint32_t i = 0, n = 1 + r(5); i < n; i++)
            ws.push_back(r(3) ? W{STORE, some(r(4) ? most - r(most / 8) : 1 + r(most))} : W{r(29), some(1)});
        Bytes before(S->flash, S->flash + PART);
        if (writes(newer, ws)) { puts("FAIL: a write failed"); exit(1); }
        int ops = S->ops; q.unsafe += newer ? S->erased_first : 0;
        if (r(4)) {
            memcpy(S->flash, before.data(), PART);
            if (writes(newer, ws, 1 + r(ops), r(3)) != 9) { puts("FAIL: no cut"); exit(1); }
            q.cuts++;
            for (int i = 0; i < S->done; i++) put(now, ws[i]);
            Bytes next = now; put(next, ws[S->done]);
            Bytes is = image(newer);
            if (is != now && is != next) q.lost++;
            now = is;
        } else for (auto &w : ws) put(now, w);
    }
    if (image(newer) != now) q.lost++;
    return q;
}
// One write, the power cut at every one of its flash operations, three ways each.
static Result every(const W &w, bool newer) {
    Result q; Bytes from(S->flash, S->flash + PART), was = image(newer), want = was; put(want, w);
    writes(newer, {w}); int ops = S->ops; q.unsafe = S->erased_first;
    for (int k = 1; k <= ops; k++) for (int how = 0; how < 3; how++) {
        memcpy(S->flash, from.data(), PART);
        writes(newer, {w}, k, how); q.cuts++;
        Bytes is = image(newer);
        if (is != was && is != want) q.lost++;
    }
    memcpy(S->flash, from.data(), PART);
    writes(newer, {w});
    return q;
}
static int bad = 0;
static void check(bool ok, const char *what) { printf("%s  %s\n", ok ? "PASS" : "FAIL", what); bad += !ok; }
static void line(const char *w, const Result &q) { printf("      %-62s %5d cuts, %4d lost, %4d saves erased first\n", w, q.cuts, q.lost, q.unsafe); }

int main(int argc, char **argv) {
    int n = argc > 1 ? atoi(argv[1]) : 3000;
    S = (Shared *)mmap(0, sizeof *S, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    setvbuf(stdout, 0, _IOLBF, 0);
    const uint32_t FULL = STORE_END - STORE;
    Result a = soak(false, FULL, n / 6, false); line("11.0.0, full Store", a);
    check(a.lost > 0, "11.0.0 loses the Store in a power cut (the fault of DEV-445)");
    a = soak(true, 1200, n, true); line("this version, small Store", a); check(!a.lost && !a.unsafe, "small Store: old or new, always");
    a = soak(true, FULL, n, true); line("this version, full Store (4032 bytes)", a); check(!a.lost && !a.unsafe, "full Store: two copies always fit, old or new, always");
    a = soak(true, FULL, n / 6, false, 4096); line("this version, all 8 KB in use", a);
    check(a.unsafe > 0 && a.lost > 0, "control: with all 8 KB in use it would still be lost, so nothing may use the upper half");

    Result up, back; int broke = 0, kept = 0, damaged = 0, m = n / 60;
    for (int i = 0; i < m; i++) {
        fresh(); Bytes want(NVM, 0);
        W rec{STORE, some(i % 2 ? FULL : 1 + r(FULL))};
        for (uint32_t k = 0, c = 1 + r(9); k < c; k++) writes(false, {W{r(29), some(1)}, W{STORE, some(1 + r(FULL))}});
        writes(false, {W{STORE, Bytes(FULL, 0)}, rec});
        Bytes was = image(false);
        Result q = every(MARK, true); up.cuts += q.cuts; up.lost += q.lost; up.unsafe += q.unsafe;
        kept += image(true) == [&] { Bytes b = was; put(b, MARK); return b; }();
        writes(true, {W{3, some(1)}, W{STORE, some(FULL)}, rec});
        // back to 11.0.0: it reads the same Store and saves a full one
        Bytes o = image(false); kept += std::equal(rec.b.begin(), rec.b.end(), o.begin() + STORE);
        W full{STORE, some(FULL)}; writes(false, {full, W{4, some(1)}}); broke += S->past_end;
        // and forward again: whatever lay behind is cleared
        q = every(MARK, true); back.cuts += q.cuts; back.lost += q.lost; back.unsafe += q.unsafe;
        Bytes e = image(true); kept += std::equal(full.b.begin(), full.b.end(), e.begin() + STORE) && e[STORE_END] == 0xA5 && e[NVM - 1] == 0;
        // the same way back without the mark
        fresh(); writes(true, {W{STORE, some(200)}}); writes(false, {full}); damaged += S->past_end;
    }
    line("11.0.0 -> this version, first save", up); check(!up.lost && !up.unsafe, "update: the Store of 11.0.0 survives, also with a cut in the first save");
    line("11.0.0 -> this version -> 11.0.0 -> this version", back); check(!back.lost && !back.unsafe, "second update: the same");
    check(kept == 3 * m, "every step reads the Store the step before wrote");
    check(!broke, "back on 11.0.0 with the mark: no write behind the buffer");
    check(damaged == m, "control: without the mark 11.0.0 writes behind its buffer (broken heap)");
    printf(bad ? "RESULT FAIL %d\n" : "RESULT PASS\n", bad);
    return bad != 0;
}
