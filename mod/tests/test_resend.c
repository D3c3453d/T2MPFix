/* Host-side tests for resend.h: link_fix's copies of DirectPlay's packets. */
#include "resend.h"
#include <stdio.h>

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static rs_queue_t q;
static rs_packet_t out;
static uint8_t b[RS_BYTES + 1] = { 0x3d, 0, 7, 9, 0x4c };
static const uint8_t to[RS_ADDR] = { 2, 0, 0x14, 0x4e, 10, 0, 0, 7 };
static void fresh(void) { memset(&q, 0, sizeof q); }
static void send_(double now, int len, int copies, double gap) { rs_sent(&q, now, 77, b, len, to, 16, copies, gap); }

static void test_wanted(void)
{
    static const struct { uint8_t b[12]; int len, want; const char *what; } t[] = {
        { { 0x3d, 0, 0x83, 0xa2 }, 16, 1, "data" }, { { 0x3f, 1, 0x83, 0xa2 }, 16, 1, "guaranteed data, repeated" },
        { { 0x80, 6, 3, 0, 0xa3, 0x83 }, 12, 0, "SACK" }, { { 0x88, 1, 0, 6 }, 12, 0, "connect" }, { { 0x80, 4 }, 12, 0, "hard disconnect" },
        { { 0x81, 6, 3, 0 }, 12, 0, "a control packet with bit 0 set" },
        { { 0x00, 2, 0x71, 0xa5 }, 6, 0, "enumeration" }, { { 0x3d, 0, 1 }, 3, 0, "too short" } };
    for (unsigned i = 0; i < sizeof t / sizeof t[0]; i++) CHECK(rs_wanted(t[i].b, t[i].len) == t[i].want, "%s", t[i].what);
    CHECK(rs_wanted(b, RS_BYTES) && !rs_wanted(b, RS_BYTES + 1), "the largest");
    CHECK(rs_wanted(b, 4), "the smallest");
}

static void test_ipv4(void)
{
    static const struct { const char *s; int ok; uint8_t ip[4]; } t[] = {
        { "10.0.0.7", 1, { 10, 0, 0, 7 } }, { "255.255.255.255", 1, { 255, 255, 255, 255 } }, { "0.0.0.0", 1, { 0 } }, { "256.1.1.1", 0, { 0 } }, { "1.2.3", 0, { 0 } },
        { "1.2.3.", 0, { 0 } }, { "1.2.3.4.5", 0, { 0 } }, { "1.2.3.4 ", 0, { 0 } }, { "1..2.3", 0, { 0 } }, { "0001.2.3.4", 0, { 0 } }, { "host", 0, { 0 } }, { "", 0, { 0 } }, { "fe80::1", 0, { 0 } } };
    for (unsigned i = 0; i < sizeof t / sizeof t[0]; i++) {
        uint16_t w[32] = { 0 };
        uint8_t ip[4] = { 9, 9, 9, 9 };
        for (int k = 0; t[i].s[k]; k++) w[k] = (uint8_t)t[i].s[k];
        CHECK(rs_ipv4(w, ip) == t[i].ok && (!t[i].ok || !memcmp(ip, t[i].ip, 4)), "\"%s\"", t[i].s);
    }
}

static void test_copies(void)
{
    fresh();
    send_(1000, 100, 3, 20);
    CHECK(!rs_next(&q, 1019.9, &out), "nothing before 20 ms");
    CHECK(rs_next(&q, 1020, &out) && !rs_next(&q, 1059.9, &out), "one after 20 ms");
    CHECK(out.sock == 77 && out.len == 100 && out.addr_len == 16 && !memcmp(out.data, b, 100) && !memcmp(out.addr, to, 16), "the same packet to the same place");
    CHECK(rs_next(&q, 1060, &out) && !rs_next(&q, 1119.9, &out) && rs_next(&q, 1120, &out) && !rs_next(&q, 9999, &out), "then after 60 and 120 ms");
    CHECK(q.budget == RS_BURST - 300, "each copy is paid for: %g", q.budget);
    CHECK(q.copied == 3 && q.n == 0, "%u copied", q.copied);
    send_(2000, 100, 0, 20);
    CHECK(q.n == 0, "0 copies");
    send_(2000, 100, 9, 20);
    CHECK(q.n == RS_MAX_COPIES, "never more than RS_MAX_COPIES: %d", q.n);
    b[0] = 0x88; b[1] = 1;
    send_(2000, 100, 1, 20);
    b[0] = 0x3d; b[1] = 0;
    CHECK(q.n == RS_MAX_COPIES, "no copy of a connect packet");
    rs_sent(&q, 2000, 77, b, 100, to, RS_ADDR + 1, 1, 20);
    rs_sent(&q, 2000, 77, b, 100, to, 0, 1, 20);
    CHECK(q.n == RS_MAX_COPIES, "no address, or one that doesn't fit");
}

static void test_order(void)
{
    fresh();
    b[4] = 1; send_(1000, 50, 2, 20);           /* due 1020, 1060 */
    b[4] = 2; send_(1010, 60, 2, 20);           /* due 1030, 1070 */
    b[4] = 3; send_(1045, 70, 1, 20);           /* due 1065 */
    static const int want[] = { 1, 2, 1, 3, 2 };
    for (int i = 0; i < 5; i++) CHECK(rs_next(&q, 1100, &out) && out.data[4] == want[i] && out.len == 40 + 10 * want[i], "copy %d is of packet %d", i, out.data[4]);
    b[4] = 0x4c;
}

/* The game stood still: what is long overdue is dropped, the rest goes out. */
static void test_late(void)
{
    fresh();
    for (int i = 0; i < 30; i++) { b[4] = (uint8_t)i; send_(1000 + 20 * i, 50, 3, 20); }       /* the last one's: 1600, 1640, 1700 */
    int n = 0, oldest = 99;
    while (rs_next(&q, 1640, &out)) { n++; if (out.data[4] < oldest) oldest = out.data[4]; CHECK(out.due >= 1540 && out.due <= 1640, "due %g", out.due); }
    CHECK(q.late + (unsigned)n + (unsigned)q.n == 90, "every copy went out, was dropped or waits");
    CHECK(q.late > 0 && n > 0 && oldest == 21, "the oldest packet still repeated: %d", oldest);
    fresh();
    for (int i = 0; i < RS_SLOTS; i++) send_(1000, 10, 1, 20);
    send_(1000 + 21 + RS_LATE, 10, 1, 20);
    CHECK(q.n == 1 && q.late == RS_SLOTS && !q.full, "a full queue lets go of what is too late: %d, %u", q.n, q.late);
    fresh();
    send_(1000, 100, 1, 20);
    CHECK(!rs_next(&q, 2000, &out) && q.budget == RS_BURST - 100, "a dropped copy isn't paid back: %g", q.budget);
    fresh();
    send_(1000, 50, 1, 20);
    CHECK(rs_next(&q, 1020 + RS_LATE, &out), "just in time");
    send_(1000, 50, 1, 20);
    CHECK(!rs_next(&q, 1021 + RS_LATE, &out) && q.late == 1 && q.n == 0, "just too late");
    b[4] = 0x4c;
}

static void test_budget(void)
{
    fresh();
    for (int i = 0; i < RS_BURST / 1800 + 1; i++) send_(1000, 600, 3, 20);
    CHECK(q.n == RS_BURST / 600 && q.over_budget == 1, "a packet whose copies don't fit counts once: %u", q.over_budget);
    fresh();
    send_(1000, 600, 3, 20);
    send_(900, 600, 3, 20);
    CHECK(q.budget == RS_BURST - 3600 && q.filled == 1000, "time going back gives and takes nothing: %g", q.budget);
    fresh();
    for (int i = 0; i < 100; i++) send_(1000, 600, 1, 20);
    CHECK(q.n == RS_BURST / 600 && q.over_budget == 100u - RS_BURST / 600, "a burst of %d bytes: %d copies, %u left out", RS_BURST, q.n, q.over_budget);
    send_(1000 + 599.0 / RS_RATE, 600, 1, 20);
    CHECK(q.n == RS_BURST / 600, "not yet");
    send_(1000 + 601.0 / RS_RATE, 600, 1, 20);
    CHECK(q.n == RS_BURST / 600 + 1, "it fills again at %d bytes per ms", RS_RATE);
    send_(900, 600, 1, 20);                    /* the clock never goes back; if it did, no bytes for it */
    CHECK(q.n == RS_BURST / 600 + 1, "time going back");
    fresh();
    send_(1000, 100, 1, 20);
    for (int i = 0; i < 100; i++) send_(1e6, 600, 1, 20);
    CHECK(q.n == 1 + RS_BURST / 600, "never more than a burst saved up: %d", q.n);
    /* a host with 7 players, ~70 packets a second to each (data and acknowledgements), ~50 bytes, three copies each: none left out */
    fresh();
    for (double t = 0; t < 60000; t += 1000.0 / 490) { send_(t, 50, 3, 20); while (rs_next(&q, t, &out)) ; }
    CHECK(!q.over_budget && !q.full, "8 players: %u over the budget, %u full", q.over_budget, q.full);
}

static void test_full(void)
{
    fresh();
    for (int i = 0; i < RS_SLOTS + 5; i++) { b[4] = i >= RS_SLOTS; send_(1000, 10, 1, 20); }
    b[4] = 0x4c;
    CHECK(q.n == RS_SLOTS && q.full == 5, "full: %d, %u left out", q.n, q.full);
    int n = 0;
    while (rs_next(&q, 1020, &out)) { n++; CHECK(!out.data[4], "one that came too late took a slot"); }
    CHECK(n == RS_SLOTS, "all of them come out: %d", n);
}

int main(void)
{
    test_wanted();
    test_ipv4();
    test_copies();
    test_order();
    test_late();
    test_budget();
    test_full();
    printf(fails ? "resend: %d FAILED\n" : "resend: all passed\n", fails);
    return fails != 0;
}
