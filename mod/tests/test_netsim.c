/* Host-side tests for netsim.h: the QA network impairment's schedule. gcc -O1 -I../src test_netsim.c && ./a.out */
#include "netsim.h"
#include <stdio.h>

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static net_queue_t q;
static void fresh(int seed) { memset(&q, 0, sizeof q); q.rng = net_seed_state(seed); }

/* Queue one message as main.c does. */
static net_msg_t *put(const net_cfg_t *c, double now, int sender, int obj, int seq, int kind)
{
    net_msg_t m = { .arrived = now, .sender = sender, .obj = obj, .seq = seq, .kind = kind };
    return net_send(&q, c, now, &m);
}
static int send1(const net_cfg_t *c, double now, int obj, int seq, int kind) { return put(c, now, 1, obj, seq, kind) != NULL; }

/* Everything that comes out of the queue up to time t, in steps of 1 ms from the last call on: out[] and its number. */
typedef struct { double at; int seq, lost, sender, obj; } got_t;
static got_t got[20000];
static int gots;
static double clock_ms;
static void until(const net_cfg_t *c, double t)
{
    int i;
    net_msg_t m;
    for (; clock_ms <= t; clock_ms += 1) {
        net_run(&q, c, clock_ms);
        while ((i = net_next(&q, clock_ms)) >= 0) {
            net_take(&q, i, &m);
            got[gots++] = (got_t){ m.due, m.seq, m.lost, m.sender, m.obj };
        }
    }
}
static void begin(int seed) { fresh(seed); gots = 0; clock_ms = 0; }
static const got_t *of(int seq)
{
    static const got_t none = { -1, -1, -1, -1, -1 };
    for (int i = 0; i < gots; i++) if (got[i].seq == seq) return &got[i];
    return &none;
}

static void test_kinds(void)
{
    CHECK(net_norm_kind(0x19) == NET_NORM && net_norm_kind(0x18) == NET_TERSE, "bit 0 tells NormHB from HBTerse");
    for (int k = 0; k < NET_KINDS; k++) {
        CHECK(net_guaranteed(k) == (k == NET_FULL || k == NET_NORM), "guaranteed, kind %d", k);
        CHECK(net_payload(k) > 0 && net_payload(k) <= NET_DATA, "payload, kind %d", k);
        CHECK(net_kind_name(k)[0], "name, kind %d", k);
    }
    /* docs/engine.md: FullHB, NormHB and HBTerse 0x22, MiniHB and ObjHB 0x18, RotHB 6, AIHB reads to +0x14 */
    CHECK(net_payload(NET_FULL) == 0x22 && net_payload(NET_NORM) == 0x22 && net_payload(NET_TERSE) == 0x22, "0x22");
    CHECK(net_payload(NET_MINI) == 0x18 && net_payload(NET_OBJ) == 0x18, "0x18");
    CHECK(net_payload(NET_ROT) == 6 && net_payload(NET_AI) == 0x14, "rot and ai");
    static const char *const name[] = { "full", "norm", "terse", "mini", "obj", "rot", "ai" };
    for (int k = 0; k < NET_KINDS; k++) CHECK(!strcmp(net_kind_name(k), name[k]), "name %d", k);
    CHECK(net_norm_kind(0xfffe) == NET_TERSE && net_norm_kind(0xffff) == NET_NORM, "only bit 0 counts");
}

static void test_on(void)
{
    net_cfg_t off = { 0, 0, 0, 1, 0 }, stress = { 0, 0, 0, 1, 1 }, d = { 1, 0, 0, 1, 0 }, j = { 0, 1, 0, 1, 0 }, l = { 0, 0, 1, 1, 0 };
    CHECK(!net_on(&off) && !net_on(&stress), "a seed or reorder alone impairs nothing");
    CHECK(net_on(&d) && net_on(&j) && net_on(&l), "delay, jitter or loss alone");
}

static void test_delay_and_jitter(void)
{
    net_cfg_t c = { 60, 30, 0, 1, 1 };   /* reorder: each message on its own */
    double lo = 1e9, hi = 0, sum = 0, due = 0;
    int r;
    fresh(1);
    for (int i = 0; i < 20000; i++) {
        CHECK(net_schedule(&q, &c, 1000, 0, &due, &r) == 1 && r == 0, "no loss, nothing lost");
        double d = due - 1000;
        if (d < lo) lo = d;
        if (d > hi) hi = d;
        sum += d;
    }
    CHECK(lo == 30 && hi == 90, "delay +- jitter: %g..%g", lo, hi);
    CHECK(sum / 20000 > 59 && sum / 20000 < 61, "mean %g", sum / 20000);
    net_cfg_t wide = { 10, 50, 0, 1, 1 };   /* jitter larger than the delay: never due before it arrived */
    int now = 0;
    for (int i = 0; i < 1000; i++) {
        net_schedule(&q, &wide, 1000, 0, &due, &r);
        CHECK(due >= 1000 && due <= 1060, "due %g", due);
        now += due == 1000;
    }
    CHECK(now > 300 && now < 500, "jitter below -10 (40 %%) is due at once, not after the delay: %d", now);
}

static void test_loss(void)
{
    net_cfg_t c = { 100, 0, 25, 1, 1 };
    double lo, hi;
    int lost = 0, r, hist[NET_RETRIES + 1] = { 0 };
    double due;
    fresh(3);
    for (int i = 0; i < 40000; i++) lost += !net_schedule(&q, &c, 0, 0, &due, &r);
    CHECK(lost > 9600 && lost < 10400, "25 %% of the unguaranteed ones lost: %d of 40000", lost);
    /* guaranteed: never lost, one round trip (2 x 100 ms) per loss, and the retransmission can be lost too */
    for (int i = 0; i < 40000; i++) {
        CHECK(net_schedule(&q, &c, 0, 1, &due, &r) == 1, "a guaranteed message is never lost");
        CHECK(due == 100 + 200.0 * r, "due %g after %d retransmissions", due, r);
        hist[r]++;
    }
    CHECK(hist[0] > 29400 && hist[0] < 30600, "75 %% at the first try: %d", hist[0]);
    CHECK(hist[1] > 7100 && hist[1] < 7900, "18.75 %% at the second: %d", hist[1]);
    CHECK(hist[2] > 1650 && hist[2] < 2100, "4.7 %% at the third: %d", hist[2]);
    /* the jitter counts once, not per retransmission; a retransmission is lost as often as the first try */
    net_cfg_t worst = { 100, 40, 100, 1, 1 }, one = { 100, 0, 1, 1, 1 };
    lo = 1e9; hi = 0;
    for (int i = 0; i < 20000; i++) {
        net_schedule(&q, &worst, 0, 1, &due, &r);
        if (due < lo) lo = due;
        if (due > hi) hi = due;
    }
    CHECK(NET_RETRIES == 10 && lo == 60 + 2000 && hi == 140 + 2000, "ten retransmissions and one jitter: %g..%g", lo, hi);
    int r1 = 0, r2 = 0;
    for (int i = 0; i < 2000000; i++) { net_schedule(&q, &one, 0, 1, &due, &r); r1 += r > 0; r2 += r > 1; }
    CHECK(r2 * 1000.0 / r1 > 7 && r2 * 1000.0 / r1 < 13, "1 %% of the retransmissions lost: %d of %d", r2, r1);
    net_cfg_t all = { 100, 0, 100, 1, 0 };
    CHECK(net_schedule(&q, &all, 0, 0, &due, &r) == 0, "100 %% loss: every unguaranteed one");
    CHECK(net_schedule(&q, &all, 0, 1, &due, &r) == 1 && r == NET_RETRIES && due == 100 + 200.0 * NET_RETRIES,
          "100 %% loss: a guaranteed one still ends: %d, %g", r, due);
}

/* Messages every so often for several ghosts through a bad link: what is delivered, in which order. */
static void run(const net_cfg_t *c, double every, int *older, int *lost_g, int *early, int *delivered)
{
    enum { N = 4000, OBJS = 3 };
    static char got[OBJS][N];
    int last[OBJS];
    memset(got, 0, sizeof got);
    *older = *lost_g = *early = *delivered = 0;
    for (int o = 0; o < OBJS; o++) last[o] = -1;
    fresh(c->seed);
    for (int i = 0; i < N + 4000; i++) {
        double now = every * i;
        int k;
        net_msg_t m;
        net_run(&q, c, now);
        while ((k = net_next(&q, now)) >= 0) {
            net_take(&q, k, &m);
            if (m.lost) continue;
            int o = m.obj - 10;
            if (m.due > now || m.due < m.arrived) ++*early;
            if (m.seq < last[o]) ++*older;
            last[o] = m.seq;
            got[o][m.seq]++;
            ++*delivered;
        }
        for (int o = 0; o < OBJS && i < N; o++) send1(c, now, 10 + o, i, i % 7 ? NET_TERSE : NET_NORM);
    }
    CHECK(q.n == 0, "everything delivered in the end, %d pending", q.n);
    for (int o = 0; o < OBJS; o++)
        for (int i = 0; i < N; i++) {
            if (i % 7 == 0 && !got[o][i]) ++*lost_g;
            CHECK(got[o][i] <= 1, "delivered twice: obj %d seq %d", o, i);
        }
}

static void test_order(void)
{
    net_cfg_t c = { 150, 75, 10, 7, 0 };
    int older, lost_g, early, delivered;
    run(&c, 120, &older, &lost_g, &early, &delivered);
    CHECK(older == 0, "in order by default: %d older ones", older);
    CHECK(lost_g == 0 && early == 0, "guaranteed ones lost %d, delivered early %d", lost_g, early);
    CHECK(delivered > 10000 && delivered < 11600, "about 10 %% of the packets lost, with their 6/7 unguaranteed: %d of 12000", delivered);
    c.reorder = 1;
    run(&c, 16, &older, &lost_g, &early, &delivered);
    CHECK(older > 1000, "the stress mode reorders: %d older ones", older);
    CHECK(lost_g == 0 && early == 0, "reorder: guaranteed ones lost %d, delivered early %d", lost_g, early);
}

/* ---------- the link: DirectPlay as the relay saw it (docs/results/2026-12-27-real-transport-under-loss.md) ---------- */

#define NEAR(a, b) (fabs((a) - (b)) < 1e-6)
enum { TRIP = 60 + NET_ANSWER_MS + 60 };       /* at 60 ms: a packet sent -> acknowledged */

/* Heartbeat i (seq i) at 1000 + every * i ms, n of them, all from one sender; one guaranteed (-1: none). */
static void walk(const net_cfg_t *c, int n, int every, int guaranteed, double end)
{
    for (int i = 0; i < n; i++) { until(c, 1000 + every * i - 1); send1(c, 1000 + every * i, 5, i, i == guaranteed ? NET_NORM : NET_TERSE); }
    until(c, end);
}

static void test_window(void)
{
    net_cfg_t c = { 60, 0, 0, 1, 0 };
    begin(1);
    walk(&c, 10, 20, -1, 3000);
    CHECK(gots == 10, "all delivered: %d", gots);
    CHECK(of(0)->at == 1060 && of(1)->at == 1080, "two packets go at once: %g %g", of(0)->at, of(1)->at);
    /* the third waits for the first acknowledgement and takes along what came meanwhile (2..6, sent by 1131) */
    for (int i = 2; i <= 6; i++) CHECK(of(i)->at == 1000 + TRIP + 60, "%d shares the third packet: %g", i, of(i)->at);
    CHECK(of(7)->at == 1020 + TRIP + 60, "the fourth packet waits for the second acknowledgement: %g", of(7)->at);
    for (int i = 1; i < gots; i++) CHECK(got[i].seq > got[i - 1].seq && got[i].at >= got[i - 1].at, "in order");
    CHECK(q.packets == 5 && q.packets_lost == 0 && q.resent == 0, "%u packets, %u lost, %u repeated", q.packets, q.packets_lost, q.resent);
    /* packets that arrive within one answer's time share it */
    begin(1);
    walk(&c, 14, 10, -1, 3000);
    CHECK(of(2)->at == 1000 + TRIP + 60 && of(13)->at == of(2)->at && q.packets == 3, "one answer opens the window for both: %g, %u", of(2)->at, q.packets);
    /* a slow sender never waits */
    begin(1);
    for (int i = 0; i < 5; i++) { until(&c, 1000 + 100 * i - 1); send1(&c, 1000 + 100 * i, 5, i, NET_TERSE); }
    until(&c, 3000);
    for (int i = 0; i < 5; i++) CHECK(of(i)->at == 1060 + 100 * i, "%d: %g", i, of(i)->at);
}

static void test_packet_size(void)
{
    net_cfg_t c = { 60, 0, 0, 1, 0 };
    begin(1);
    until(&c, 999);
    for (int i = 0; i < 80; i++) send1(&c, 1000, 5, i, NET_TERSE);     /* 0, 1 leave alone; 78 wait */
    until(&c, 3000);
    int n = 0;
    for (int i = 0; i < gots; i++) n += got[i].at == 1000 + TRIP + 60;
    CHECK(NET_PACKET_BYTES / (0x22 + NET_MSG_BYTES) == 31 && n == 62, "two packets of 31 heartbeats after the first answer: %d", n);
    CHECK(gots == 80 && of(79)->at == 1000 + 2 * TRIP + 60, "the rest one round trip later: %g", of(79)->at);
    CHECK(q.packets == 5, "%u", q.packets);
}

/* the first packet of a run is lost: lone_ms drops the first and then one every so often */
static net_cfg_t lone(int delay) { return (net_cfg_t){ .delay_ms = delay, .seed = 1, .lone_ms = 100000 }; }

static void test_lost_unguaranteed(void)
{
    net_cfg_t c = lone(60);
    double pause = 2.5 * TRIP + NET_RETRY_MS + NET_GIVE_UP_MS, word = 1000 + pause + 60;
    begin(1);
    walk(&c, 40, 60, -1, 5000);
    CHECK(of(0)->lost == 1 && of(0)->at == 1000, "what was in it is lost: %d", of(0)->lost);
    CHECK(q.packets_lost == 1 && q.resent == 1, "%u lost, %u words that it won't come", q.packets_lost, q.resent);
    CHECK(NEAR(of(1)->at, word) && !of(1)->lost, "the packet behind it waits for that word: %g, want %g", of(1)->at, word);
    CHECK(word - 1000 > 550 && word - 1000 < 580, "measured 566 ms: %g", word - 1000);
    /* the window (the lost one and the one behind it) stays full until the receiver's late answer is back */
    CHECK(NEAR(of(2)->at, word + NET_LATE_ANSWER_MS + 60 + 60), "then the sender goes on: %g", of(2)->at);
    double fresh_at = 0;
    for (int i = 1; i < gots && !fresh_at; i++) if (!got[i].lost && got[i].at - (1000 + 60 * got[i].seq) <= 155) fresh_at = got[i].at;
    CHECK(fresh_at - 1000 > 750 && fresh_at - 1000 < 830, "measured 791 ms until a fresh one: %g", fresh_at - 1000);
    CHECK(gots == 40, "%d", gots);
    c = lone(150);
    begin(1);
    walk(&c, 40, 60, -1, 6000);
    CHECK(of(1)->at - 1000 > 1090 && of(1)->at - 1000 < 1140, "measured 1117 ms at 150: %g", of(1)->at - 1000);
}

static void test_lost_guaranteed(void)
{
    net_cfg_t c = lone(60);
    double back = 1000 + 2.5 * TRIP + NET_RETRY_MS + 60;
    begin(1);
    walk(&c, 40, 60, 0, 5000);
    CHECK(!of(0)->lost && NEAR(of(0)->at, back), "repeated after the full timer: %g, want %g", of(0)->at, back);
    CHECK(NEAR(of(1)->at, back), "and what is behind it: %g", of(1)->at);
    CHECK(NEAR(of(2)->at, back + NET_ANSWER_MS + 60 + 60), "a repeat is answered at once: %g", of(2)->at);
    CHECK(gots == 40 && q.resent == 1, "%d, %u", gots, q.resent);
    /* a shared packet: only its guaranteed heartbeat is repeated */
    begin(1);
    c.lone_ms = 0;
    until(&c, 999);
    send1(&c, 1000, 5, 0, NET_TERSE); send1(&c, 1000, 5, 1, NET_TERSE);
    until(&c, 1050);
    for (int i = 2; i < 6; i++) send1(&c, 1051, 5, i, i == 4 ? NET_FULL : NET_TERSE);
    c.lone_ms = 100000;                 /* the third packet, at 1131 */
    until(&c, 3000);
    for (int i = 2; i < 6; i++) CHECK(of(i)->lost == (i != 4), "%d lost: %d", i, of(i)->lost);
    CHECK(NEAR(of(4)->at, 1000 + TRIP + 2.5 * TRIP + NET_RETRY_MS + 60), "%g", of(4)->at);
}

static void test_retry_pauses(void)
{
    /* nothing passes for 13 s: the pauses are 1, 1, 2, 3 times the first one, then 5 s */
    net_cfg_t c = { .delay_ms = 60, .seed = 1, .blackout_every_ms = 100000, .blackout_ms = 13000 };
    double pause = 2.5 * TRIP + NET_RETRY_MS, want[] = { pause, 2 * pause, 4 * pause, 7 * pause, 7 * pause + 5000, 7 * pause + 10000 };
    int n = 0;
    unsigned was = 0;
    begin(1);
    until(&c, 0);
    send1(&c, 0, 5, 0, NET_NORM);
    until(&c, 100100);
    send1(&c, 100100, 5, 1, NET_NORM);
    for (double t = 100100; t < 120000; t += 1) {
        until(&c, t);
        if (q.resent != was) {
            CHECK(n < 6 && t >= 100100 + want[n] && t < 100100 + want[n] + 1.01, "repeat %d at %g, want %g", n, t - 100100, want[n < 6 ? n : 5]);
            was = q.resent; n++;
        }
    }
    CHECK(n == 6 && NEAR(of(1)->at, 100100 + want[5] + 60), "%d repeats, there at %g", n, of(1)->at);
    /* a link that loses everything still ends */
    net_cfg_t all = { .delay_ms = 10, .loss_pct = 100, .seed = 1 };
    begin(1);
    until(&all, 9);
    send1(&all, 10, 5, 0, NET_NORM);
    until(&all, 60000);
    CHECK(gots >= 1 && !got[0].lost && NEAR(got[0].at, 10 + 7 * (2.5 * 31 + NET_RETRY_MS) + 5000 * (NET_RETRIES + 1 - 4) + 10), "%d, %g", gots, got[0].at);
    for (int i = 1; i < 10; i++) send1(&all, 60001, 5, i, NET_NORM);
    until(&all, 400000);
    CHECK(gots == 10, "and goes on: %d", gots);
    /* no number of repeats gets through a blackout */
    net_cfg_t dark = { .delay_ms = 1, .seed = 1, .blackout_every_ms = 200000, .blackout_ms = 100000 };
    begin(1);
    until(&dark, 0);
    send1(&dark, 0, 5, 0, NET_NORM);
    until(&dark, 200000);
    send1(&dark, 200001, 5, 1, NET_NORM);
    until(&dark, 310000);
    CHECK(of(1)->at > 300000 && q.resent > NET_RETRIES, "%g after %u repeats", of(1)->at, q.resent);
}

static void test_round_trip(void)
{
    /* the timer follows the measured round trip: what waited behind a loss raises it, good answers bring it back */
    net_cfg_t c = lone(60);
    begin(1);
    walk(&c, 12, 10, -1, 1110);
    CHECK(q.link[0].rtt == TRIP, "starts at the link's own: %g", q.link[0].rtt);
    until(&c, 1900);
    double up = q.link[0].rtt;
    CHECK(up > TRIP + 50 && up < TRIP + 120, "an eighth of a wait of ~730 ms more: %g", up);
    for (int i = 0; i < 40; i++) { until(&c, 3000 + 200 * i - 1); send1(&c, 3000 + 200 * i, 5, 200 + i, NET_TERSE); }
    until(&c, 12000);
    CHECK(q.link[0].rtt < TRIP + 2 && q.link[0].rtt >= TRIP, "and back: %g", q.link[0].rtt);
}

static void test_probe(void)
{
    net_cfg_t c = { 60, 0, 0, 1, 0 };
    int most = 0, wide = 0, n = 0;
    begin(1);
    for (int i = 0; i < 3000; i++) {
        until(&c, 1000 + 10 * i - 1);
        send1(&c, 1000 + 10 * i, 5, i, NET_TERSE);
        int out = (int)(q.link[0].sent - q.link[0].oldest);
        if (out > most) most = out;
        n++; wide += out == 3;
    }
    CHECK(most == NET_WINDOW + 1, "never more than one above the window: %d", most);
    CHECK(wide * 100 / n >= 3 && wide * 100 / n <= 10, "3 in flight for ~0.9 of ~14.4 s: %d %%", wide * 100 / n);
    CHECK(q.packets > 440 && q.packets < 490, "about 2 packets per round trip, 15 to 17 a second: %u in 30 s", q.packets);
}

static void test_wide_after_loss(void)
{
    /* the window is one larger for a while after a repaired loss, however short the last such spell was ago */
    net_cfg_t c = lone(60);
    begin(1);
    walk(&c, 12, 60, -1, 1700);
    CHECK(q.link[0].wide == 0, "not before the answer");
    until(&c, 1750);
    CHECK(q.link[0].wide == 1, "wide after it");
    int from = (int)q.link[0].oldest, n = 0;
    for (int i = 0; i < 60; i++) {
        until(&c, 5000 + 60 * i - 1);
        send1(&c, 5000 + 60 * i, 5, 100 + i, NET_TERSE);
        if (q.link[0].wide) n = (int)q.link[0].oldest - from;
    }
    CHECK(n >= NET_PROBE_FOR - 2 && n <= NET_PROBE_FOR, "for %d packets: %d", NET_PROBE_FOR, n);
}

static void test_answers_lost(void)
{
    /* a lost answer goes with the receiver's next own packet; if those are lost too, the packets are repeated, but handed over once */
    net_cfg_t c = { 60, 0, 0, 1, 0 };
    for (int all = 0; all < 2; all++) {
        begin(1);
        until(&c, 999);
        send1(&c, 1000, 5, 0, NET_NORM);
        send1(&c, 1000, 6, 1, NET_NORM);
        until(&c, 1065);
        c.loss_pct = 100;
        until(&c, all ? 1400 : 1090);
        CHECK(gots == 2 && q.link[0].oldest == 0, "both are there, unanswered");
        c.loss_pct = 0;
        until(&c, 1071 + NET_OWN_MS + 59);
        CHECK(q.link[0].oldest == 0, "not yet");
        until(&c, 1071 + NET_OWN_MS + 60);
        CHECK(q.link[0].oldest == (all ? 0 : 2), "answered with the next own packet: %u", q.link[0].oldest);
        until(&c, 3000);
        CHECK(gots == 2 && q.resent == (all ? 2 : 0), "handed over once: %d, repeated %u", gots, q.resent);
        CHECK(q.link[0].oldest == 2, "and answered now: %u", q.link[0].oldest);
    }
    begin(1);
    until(&c, 999);
    send1(&c, 1000, 5, 0, NET_NORM);
    until(&c, 1030);
    send1(&c, 1031, 5, 1, NET_NORM);
    until(&c, 1065);
    c.loss_pct = 100;
    until(&c, 1080);                    /* the first answer, at 1071, is lost; the second, at 1102, is not */
    c.loss_pct = 0;
    until(&c, 3000);
    CHECK(q.resent == 0 && q.link[0].oldest == 2, "the second answer covers both: %u, %u", q.resent, q.link[0].oldest);
}

static void test_senders(void)
{
    /* one link per sending player: its ghosts wait for each other, another player's don't */
    net_cfg_t c = lone(60);
    begin(1);
    until(&c, 999);
    put(&c, 1000, 11, 5, 0, NET_NORM);                 /* lost, repeated */
    c.lone_ms = 0;
    put(&c, 1000, 11, 6, 1, NET_TERSE);
    put(&c, 1000, 22, 7, 2, NET_TERSE);
    until(&c, 3000);
    CHECK(of(2)->at == 1060, "the other player's is on time: %g", of(2)->at);
    CHECK(of(1)->at == of(0)->at && of(0)->at > 1400, "the same player's other ghost waits: %g %g", of(0)->at, of(1)->at);
    /* a ghost keeps its link while something of it is pending, whoever seems to have sent it: its order holds */
    begin(1);
    c.lone_ms = 100000;
    until(&c, 999);
    put(&c, 1000, NET_UNKNOWN, 5, 0, NET_NORM);        /* lost, repeated */
    c.lone_ms = 0;
    until(&c, 1100);
    put(&c, 1101, 11, 5, 1, NET_TERSE);
    put(&c, 1101, 11, 6, 2, NET_TERSE);
    until(&c, 1150);
    put(&c, 1151, NET_UNKNOWN, 7, 3, NET_TERSE);       /* unknown: with the player heard last */
    until(&c, 3000);
    CHECK(of(1)->at >= of(0)->at && of(0)->at > 1400, "seq 1 after seq 0: %g %g", of(0)->at, of(1)->at);
    CHECK(of(2)->at == 1161 && of(3)->at == 1211, "the rest on player 11's link: %g %g", of(2)->at, of(3)->at);
    CHECK(q.links == 2, "no third link: %d", q.links);
    put(&c, 5000, 11, 5, 4, NET_TERSE);
    until(&c, 6000);
    CHECK(q.links == 2 && of(4)->at == 5060, "back on its player's link: %g", of(4)->at);
    /* players come and go (each join is a new sender): links are used again, but never one with something on its way */
    begin(1);
    c.lone_ms = 0;
    until(&c, 999);
    put(&c, 1000, 1, 5, 0, NET_TERSE);
    until(&c, 1001);
    for (int i = 1; i < 40; i++) {
        until(&c, 1000 + 500 * i - 1);
        CHECK(put(&c, 1000 + 500 * i, 100 + i, 5, i, NET_TERSE) != NULL, "sender %d", i);
    }
    until(&c, 30000);
    CHECK(gots == 40, "%d", gots);
    for (int i = 0; i < 40; i++) CHECK(of(i)->at == 1060 + 500 * i, "sender %d: %g", i, of(i)->at);
    begin(1);
    until(&c, 999);
    for (int i = 0; i < NET_LINKS + 3; i++) put(&c, 1000, 100 + i, 5, i, NET_TERSE);    /* more at once than there are links */
    until(&c, 3000);
    CHECK(gots == NET_LINKS + 3, "none lost: %d", gots);
}

/* From the review of refine item 9eb: each of these fails on a mutant that the tests above let live. */
static void test_link_details(void)
{
    net_cfg_t c = { .delay_ms = 60, .seed = 1 }, j = { .delay_ms = 60, .jitter_ms = 50, .seed = 1 }, l;
    const double pause = 2.5 * TRIP + NET_RETRY_MS;
    /* jitter both ways, and yet no packet and no answer overtakes another */
    double lo = 1e9, hi = 0, back_lo = 1e9, back_hi = 0;
    for (int s = 1; s < 300; s++) {
        begin(s);
        put(&j, 1000, 1, 5, 0, NET_TERSE);
        put(&j, 1000, 1, 5, 1, NET_TERSE);
        double a = q.link[0].p[0].arrives, b = q.link[0].p[1].arrives;
        CHECK(b >= a, "seed %d: the second packet at %g, the first at %g", s, b, a);
        lo = fmin(lo, a); hi = fmax(hi, a);
        net_run(&q, &j, a + NET_ANSWER_MS + 0.5);
        double back = q.link[0].a[0].at - a - NET_ANSWER_MS;
        back_lo = fmin(back_lo, back); back_hi = fmax(back_hi, back);
        if (b + NET_ANSWER_MS + 0.5 < q.link[0].a[0].at) net_run(&q, &j, b + NET_ANSWER_MS + 0.5);
        if (q.link[0].answers == 2) CHECK(q.link[0].a[1].at >= q.link[0].a[0].at, "seed %d: answers out of order", s);
    }
    CHECK(lo < 1015 && hi > 1105 && back_lo < 15 && back_hi > 105, "10..110 ms: %g..%g there, %g..%g back", lo, hi, back_lo, back_hi);
    /* lone: new packets only, and the time counts from the last loss */
    l = lone(60); l.lone_ms = 100;
    begin(1); until(&l, 999);
    put(&l, 1000, 1, 5, 0, NET_NORM);
    until(&l, 5000);
    CHECK(q.resent == 1, "the repeat passes: %u", q.resent);
    l.lone_ms = 5000;
    begin(1); until(&l, 999);
    put(&l, 1000, 1, 5, 0, NET_NORM);
    until(&l, 5499);
    put(&l, 5500, 1, 5, 1, NET_TERSE);
    until(&l, 6000);
    CHECK(q.packets_lost == 1, "%u", q.packets_lost);
    /* two players' packets have the same number: only one player's is lost */
    l = lone(60);
    begin(1); until(&c, 999);
    put(&c, 1000, 22, 7, 0, NET_TERSE);
    put(&l, 1001, 11, 5, 1, NET_TERSE);
    until(&c, 1100);
    CHECK(!of(0)->lost && of(1)->lost, "%d %d", of(0)->lost, of(1)->lost);
    /* the word that a packet won't come, lost twice: only its first pause is NET_GIVE_UP_MS longer */
    net_cfg_t b = { .delay_ms = 60, .seed = 1, .blackout_every_ms = 100000, .blackout_ms = 1200 };
    begin(1); until(&b, 0);
    put(&b, 0, 1, 5, 0, NET_TERSE);
    until(&b, 100000);
    put(&b, 100001, 1, 5, 1, NET_TERSE);
    until(&b, 101200);
    put(&b, 101201, 1, 5, 2, NET_TERSE);
    until(&b, 105000);
    CHECK(NEAR(of(2)->at, 100001 + 4 * pause + NET_GIVE_UP_MS + 60), "%g", of(2)->at);
    /* a packet's pauses are multiples of its own first one, whatever the round trip is meanwhile */
    b.blackout_ms = 800;
    begin(1); until(&b, 0);
    put(&b, 0, 1, 5, 0, NET_NORM);
    until(&b, 100000);
    put(&b, 100001, 1, 5, 1, NET_NORM);
    q.link[0].rtt = 300;
    until(&b, 105000);
    CHECK(NEAR(of(1)->at, 100001 + 2 * pause + 60), "%g", of(1)->at);
    /* a repeated packet's answer says nothing about the round trip; a second loss leaves a wide window wide */
    l = lone(60);
    begin(1); until(&l, 999);
    put(&l, 1000, 1, 5, 0, NET_NORM);
    until(&l, 1999);
    CHECK(q.link[0].oldest == 1 && q.link[0].rtt == TRIP && q.link[0].wide, "%g", q.link[0].rtt);
    q.link[0].next_lone = 0;
    q.link[0].acks = NET_PROBE_FOR - 1;
    put(&l, 2000, 1, 5, 1, NET_NORM);
    until(&l, 4000);
    CHECK(q.link[0].oldest == 2 && q.link[0].wide && q.link[0].acks == 0, "still wide, counted anew: %d", q.link[0].acks);
    /* a new player's window starts narrow, however long the game has run */
    begin(1); until(&c, 99999);
    put(&c, 100000, 1, 5, 0, NET_NORM);
    until(&c, 101000);
    CHECK(q.link[0].oldest == 1 && !q.link[0].wide, "narrow");
    /* no frame between an answer and a new message: that one doesn't leave before it came */
    begin(1); until(&c, 999);
    put(&c, 1000, 1, 5, 0, NET_TERSE); put(&c, 1000, 1, 5, 1, NET_TERSE); put(&c, 1005, 1, 5, 2, NET_TERSE);
    put(&c, 1200, 1, 5, 3, NET_TERSE);
    clock_ms = 1300; until(&c, 1400);
    CHECK(of(3)->at == 1260, "%g", of(3)->at);
}

/* More players than links, each with a ghost of its own: who gives up the link? */
static void test_link_reuse(void)
{
    net_cfg_t c = { .delay_ms = 60, .seed = 1 }, l = lone(60);
#define PLAYERS(from, kind) do { begin(1); until(&c, from - 1); for (int i = 0; i < NET_LINKS; i++) put(&c, from + i, 1 + i, 1 + i, i, kind); } while (0)
    PLAYERS(1000, NET_TERSE);
    until(&c, 1074);
    put(&c, 1075, 99, 99, 8, NET_TERSE);
    CHECK(gots == 8 && q.links == NET_LINKS, "all unacknowledged: none is taken: %d", q.links);
    PLAYERS(1000, NET_NORM);
    put(&l, 1200, 99, 99, 8, NET_NORM);
    clock_ms = 1200; until(&c, 1201);
    CHECK(gots == 8 && q.links == NET_LINKS, "all acknowledged but not handed over: %d", q.links);
    for (int i = 0; i < 8; i++) CHECK(of(i)->at == 1060 + i, "%d at %g", i, of(i)->at);
    PLAYERS(1000, NET_TERSE);
    until(&c, 1999);
    put(&c, 2000, 1, 1, 8, NET_TERSE);
    until(&c, 2999);
    put(&c, 3000, 99, 99, 9, NET_TERSE);
    CHECK(q.link[0].sender == 1 && q.link[1].sender == 99, "the longest unused one goes: %d %d", q.link[0].sender, q.link[1].sender);
    PLAYERS(1000, NET_TERSE);
    for (int i = 0; i < 100; i++) { until(&c, 1050 + 50 * i - 1); put(&c, 1050 + 50 * i, 1, 1, 100 + i, NET_TERSE); }   /* always something pending */
    until(&c, 6400);
    put(&c, 6401, 99, 99, 999, NET_TERSE);
    CHECK(q.link[0].sender == 1, "not the busiest player's: %d", q.link[0].sender);
#undef PLAYERS
}

static void test_link_stall(void)
{
    net_cfg_t c = { .delay_ms = 60, .seed = 1, .stall_every_ms = 5000, .stall_min_ms = 800, .stall_max_ms = 800 };
    begin(1);
    until(&c, 0);
    send1(&c, 0, 5, 0, NET_TERSE);
    for (int i = 1; i < 200; i++) { until(&c, 4000 + 20 * i - 1); send1(&c, 4000 + 20 * i, 5, i, NET_TERSE); }
    until(&c, 9999);
    int held = 0;
    for (int i = 0; i < gots; i++) {
        CHECK(!(got[i].at >= 5000 && got[i].at < 5800), "delivered in the stall: %g", got[i].at);
        CHECK(!got[i].lost, "a stall loses nothing");
        held += got[i].at == 5800;
    }
    CHECK(gots == 200 && held >= 2, "%d, %d at its end", gots, held);
}

static void test_link_burst(void)
{
    /* loss counts per packet, whatever is in it, repeats included */
    net_cfg_t c = { 60, 30, 10, 3, 0 };
    begin(3);
    for (int i = 0; i < 9000; i++) { until(&c, 1000 + 60 * i - 1); send1(&c, 1000 + 60 * i, 5, i, i % 9 ? NET_TERSE : NET_NORM); }
    until(&c, 1000 + 60 * 9000 + 30000);
    int lost = 0, last = -1;
    for (int i = 0; i < gots; i++) {
        lost += got[i].lost;
        CHECK(!(got[i].lost && got[i].seq % 9 == 0), "a guaranteed one lost: %d", got[i].seq);
        if (!got[i].lost) { CHECK(got[i].seq > last, "order at %d", got[i].seq); last = got[i].seq; }
    }
    CHECK(gots == 9000, "every one accounted for: %d", gots);
    double pct = 100.0 * q.packets_lost / q.packets;
    CHECK(pct > 8.5 && pct < 11.5, "10 %% of the packets: %g", pct);
    CHECK(lost > 500 && lost < 1300, "%d heartbeats", lost);
    CHECK(q.resent >= q.packets_lost, "each repaired: %u of %u", q.resent, q.packets_lost);
}

static void test_queue(void)
{
    fresh(1);
    double dues[] = { 30, 10, 20, 10, 40 };
    net_msg_t out;
    CHECK(net_next(&q, 1e9) == -1, "empty queue");
    for (int i = 0; i < 5; i++) { net_msg_t *m = net_push(&q); m->due = dues[i]; m->seq = i; m->obj = 100 + i % 2; }
    CHECK(net_next(&q, 9.9) == -1, "nothing due yet");
    CHECK(net_next(&q, 10) == 1, "due now counts; a tie goes to the earlier arrival: %d", net_next(&q, 10));
    int want[] = { 1, 3, 2, 0 };
    for (int i = 0; i < 4; i++) {
        net_take(&q, net_next(&q, 35), &out);
        CHECK(out.seq == want[i], "delivery %d: seq %d, want %d", i, out.seq, want[i]);
    }
    CHECK(q.n == 1 && q.m[0].seq == 4 && net_next(&q, 35) == -1, "the one due at 40 stays");
    /* a removed ghost's messages go, the others stay in order */
    fresh(1);
    for (int i = 0; i < 6; i++) { net_msg_t *m = net_push(&q); m->seq = i; m->obj = i % 3; }
    int k, gone = 0;
    while ((k = net_find(&q, 1)) >= 0) { net_take(&q, k, &out); gone++; CHECK(out.obj == 1, "obj %d", out.obj); }
    CHECK(gone == 2 && q.n == 4, "flushed %d, left %d", gone, q.n);
    CHECK(q.m[0].seq == 0 && q.m[1].seq == 2 && q.m[2].seq == 3 && q.m[3].seq == 5, "the rest in arrival order");
    /* full */
    CHECK(NET_QUEUE >= 1024, "8 players, and the 137 messages at a mission start");
    fresh(1);
    for (int i = 0; i < NET_QUEUE; i++) CHECK(net_push(&q) != NULL, "slot %d", i);
    CHECK(net_push(&q) == NULL && q.n == NET_QUEUE, "a full queue takes no more");
    net_take(&q, NET_QUEUE - 1, &out);
    CHECK(q.n == NET_QUEUE - 1 && net_push(&q) == &q.m[NET_QUEUE - 1], "the last slot is free again");
}

static void test_seeds(void)
{
    CHECK(net_seed_state(1640531527) == 1, "the seed that scrambles to 0 (xorshift would stay there)");
    /* lanes.py gives each lane its own seed (seed + 1000 x lane number): other seeds, other losses; same seed, same run */
    int seeds[] = { 1, 1001, 2001, 7, 1007, 2, 0 };
    static char lost[7][1000];
    net_cfg_t c = { 60, 30, 20, 0, 1 };
    for (int s = 0; s < 7; s++)
        for (int rep = 0; rep < 2; rep++) {
            fresh(seeds[s]);
            CHECK(q.rng != 0, "seed %d: xorshift needs a state other than 0", seeds[s]);
            for (int i = 0; i < 1000; i++) {
                double due;
                int r, l = !net_schedule(&q, &c, 0, 0, &due, &r);
                CHECK(!rep || lost[s][i] == l, "seed %d is not repeatable", seeds[s]);
                lost[s][i] = (char)l;
            }
        }
    for (int a = 0; a < 7; a++)
        for (int b = 0; b < a; b++) {
            int both = 0;
            for (int i = 0; i < 1000; i++) both += lost[a][i] && lost[b][i];
            CHECK(both > 10 && both < 80, "seeds %d and %d lose the same ones: %d (40 by chance)", seeds[a], seeds[b], both);
        }
}

/* ---------- outages (refine item 9b) ---------- */

static net_cfg_t with(net_cfg_t base, int kind)
{
    if (kind & NET_BURST) { base.burst_good_ms = 3000; base.burst_bad_ms = 300; base.burst_loss_pct = 80; }
    if (kind & NET_STALL) { base.stall_every_ms = 7000; base.stall_min_ms = 500; base.stall_max_ms = 2000; }
    if (kind & NET_BLACKOUT) { base.blackout_every_ms = 25000; base.blackout_ms = 5000; }
    return base;
}

static void test_outage_config(void)
{
    net_cfg_t zero = { .seed = 1 }, half;
    CHECK(net_on(&(net_cfg_t){ .burst_good_ms = 1, .burst_bad_ms = 1, .burst_loss_pct = 1 }), "bursts alone impair");
    CHECK(net_on(&(net_cfg_t){ .stall_every_ms = 1, .stall_max_ms = 1 }), "stalls alone");
    CHECK(net_on(&(net_cfg_t){ .blackout_every_ms = 1, .blackout_ms = 1 }), "blackouts alone");
    CHECK(net_on(&(net_cfg_t){ .lone_ms = 1 }), "lone losses alone");
    half = zero; half.burst_good_ms = half.burst_bad_ms = 9; CHECK(!net_on(&half), "bursts without loss");
    half = zero; half.burst_good_ms = half.burst_loss_pct = 9; CHECK(!net_on(&half), "bursts without length");
    half = zero; half.burst_bad_ms = half.burst_loss_pct = 9; CHECK(!net_on(&half), "bursts without a good spell");
    half = zero; half.stall_every_ms = 9; CHECK(!net_on(&half), "a stall's period alone");
    half = zero; half.stall_every_ms = half.stall_min_ms = 9; CHECK(!net_on(&half), "stalls without length");
    half = zero; half.stall_min_ms = half.stall_max_ms = 9; CHECK(!net_on(&half), "stalls without a period");
    half = zero; half.blackout_every_ms = 9; CHECK(!net_on(&half), "blackouts without length");
    half = zero; half.blackout_ms = 9; CHECK(!net_on(&half), "blackouts without a period");

    char s[256];
    net_cfg_t c = { 150, 75, 10, 7, 0 };
    net_describe(&c, s, sizeof s);
    CHECK(!strcmp(s, "delay 150 ms, jitter +-75 ms, loss 10%, seed 7, in order"), "%s", s);
    c = with(c, NET_BURST | NET_STALL | NET_BLACKOUT);
    c.reorder = 1;
    net_describe(&c, s, sizeof s);
    CHECK(!strcmp(s, "delay 150 ms, jitter +-75 ms, loss 10%, seed 7, REORDERED (stress), burst 3000/300 ms 80%, "
                     "stall every 7000 ms 500..2000 ms, blackout every 25000 ms 5000 ms"), "%s", s);
    c = lone(60);
    net_describe(&c, s, sizeof s);
    CHECK(!strcmp(s, "delay 60 ms, jitter +-0 ms, loss 0%, seed 1, in order, one lost every 100000 ms"), "%s", s);
}

static void test_burst(void)
{
    net_cfg_t c = with((net_cfg_t){ 60, 0, 2, 1, 1 }, NET_BURST);
    double due;
    int r, in = 0, lost_in = 0, lost_out = 0, n = 0, starts = 0, was = 0;
    fresh(1);
    CHECK(!net_in_burst(&q, &c, 5) && !q.bursts, "no message yet: no bursts");
    for (double t = 1000; t < 4e6; t += 10, n++) {     /* 66 min, one message per 10 ms */
        int lost = !net_schedule(&q, &c, t, 0, &due, &r), b = net_in_burst(&q, &c, t);
        CHECK(q.bursts >= 1 && q.bursts <= 3, "old bursts are forgotten: %d", q.bursts);
        in += b; starts += b && !was; was = b;
        if (b) lost_in += lost; else lost_out += lost;
    }
    CHECK(starts > 1000 && starts < 1400, "one burst per 3.3 s: %d in 4000 s", starts);
    CHECK(in * 10.0 / starts > 260 && in * 10.0 / starts < 340, "300 ms on average: %g", in * 10.0 / starts);
    CHECK(lost_in * 100.0 / in > 78 && lost_in * 100.0 / in < 82, "80 %% lost in a burst: %g", lost_in * 100.0 / in);
    CHECK(lost_out * 100.0 / (n - in) > 1.8 && lost_out * 100.0 / (n - in) < 2.2, "2 %% outside: %g", lost_out * 100.0 / (n - in));

    /* exponential: about 37 % of the spells are longer than their mean; the same bursts whatever the traffic */
    static double at[2][300];
    int longer = 0;
    for (int run = 0; run < 2; run++) {
        int k = 0;
        double begin = 0;
        fresh(run ? 77 : 1);        /* another message stream, the same net_seed */
        was = 0;
        for (double t = 1000; k < 300; t += 1) {
            if (t == 1000 || (run ? (int)t % 16 == 0 : (int)t % 700 == 0)) net_schedule(&q, &c, t, 0, &due, &r);
            int b = net_in_burst(&q, &c, t);
            if (b && !was) { at[run][k++] = t; begin = t; }
            if (!b && was && !run) longer += t - begin > 300;
            was = b;
        }
    }
    CHECK(longer > 80 && longer < 140, "exponential lengths: %d of 299 longer than the mean", longer);
    for (int i = 0; i < 300; i++) CHECK(at[0][i] == at[1][i], "burst %d at %g and %g", i, at[0][i], at[1][i]);
    net_cfg_t other = c;
    other.seed = 1001;
    fresh(1);
    net_schedule(&q, &other, 1000, 0, &due, &r);
    net_in_burst(&q, &other, 1000);
    CHECK(q.burst[0].start != at[0][0] && fabs(q.burst[0].start - at[0][0]) > 1, "another lane, other bursts");

    /* a retransmission meets the burst or the good link of its own time */
    net_cfg_t hard = { .delay_ms = 100, .seed = 1, .burst_good_ms = 1000, .burst_bad_ms = 1000, .burst_loss_pct = 100 };
    int tried = 0;
    fresh(1);
    for (double t = 0; t < 1e5; t += 7) {
        CHECK(net_schedule(&q, &hard, t, 1, &due, &r) == 1, "guaranteed");
        double s = t;
        int want = 0;
        while (want < NET_RETRIES && net_in_burst(&q, &hard, s)) { s += 200; want++; }
        CHECK(r == want && fabs(due - (t + 100 + 200.0 * want)) < 1e-6, "at %g: %d retries, want %d", t, r, want);
        tried += want > 0;
    }
    CHECK(tried > 2000, "%d", tried);
    /* far ahead: the plan is bounded, what lies beyond counts as good */
    fresh(1);
    net_schedule(&q, &hard, 0, 0, &due, &r);
    CHECK(!net_in_burst(&q, &hard, 1e9) && q.bursts == NET_BURSTS, "%d planned", q.bursts);
}

static void test_blackout(void)
{
    net_cfg_t c = with((net_cfg_t){ 60, 0, 0, 1, 0 }, NET_BLACKOUT);
    double due;
    int r;
    fresh(1);
    CHECK(net_blackout_end(&q, &c, 26000) == 0, "no message yet");
    net_schedule(&q, &c, 1000, 0, &due, &r);         /* t0 = 1000: dark in 26000..31000, 51000..56000, ... */
    CHECK(net_blackout_end(&q, &c, 1000) == 0 && net_blackout_end(&q, &c, 5999) == 0, "not at the start");
    CHECK(net_blackout_end(&q, &c, 25999.9) == 0 && net_blackout_end(&q, &c, 26000) == 31000, "from one period on");
    CHECK(net_blackout_end(&q, &c, 30999.9) == 31000 && net_blackout_end(&q, &c, 31000) == 0, "5 s");
    CHECK(net_blackout_end(&q, &c, 51000) == 56000 && net_blackout_end(&q, &c, 1000 + 40 * 25000.0) == 1000 + 40 * 25000.0 + 5000, "again");
    CHECK(net_schedule(&q, &c, 25999, 0, &due, &r) == 1 && due == 26059, "sent just before: arrives, %g", due);
    CHECK(net_schedule(&q, &c, 26000, 0, &due, &r) == 0 && net_schedule(&q, &c, 30999, 0, &due, &r) == 0, "lost");
    CHECK(net_schedule(&q, &c, 31000, 0, &due, &r) == 1 && due == 31060, "back");
    CHECK(net_schedule(&q, &c, 26001, 1, &due, &r) == 1, "guaranteed");
    CHECK(r == 42 && due == 26001 + 42 * 120 + 60, "the first round trip after the end: %d, %g", r, due);
    CHECK(net_schedule(&q, &c, 26200, 1, &due, &r) == 1 && r == 40 && due == 26200 + 40 * 120 + 60, "exactly at the end is out: %d %g", r, due);
    net_cfg_t bare = with((net_cfg_t){ .seed = 1 }, NET_BLACKOUT);
    CHECK(net_schedule(&q, &bare, 27000, 1, &due, &r) == 1 && due == 31000 && r == 1, "without delay: when it ends, %g", due);
    /* after a blackout the base loss still counts, with all its retransmissions */
    net_cfg_t worst = c;
    worst.loss_pct = 100;
    CHECK(net_schedule(&q, &worst, 26200, 1, &due, &r) == 1 && r == 40 + NET_RETRIES, "%d", r);
}

static void test_stall(void)
{
    net_cfg_t c = with((net_cfg_t){ 60, 30, 0, 1, 0 }, NET_STALL);
    double due, lo = 1e9, hi = 0;
    int r, kinds = 0;
    fresh(1);
    CHECK(net_stall_end(&q, &c, 8000) == 0, "no message yet");
    net_schedule(&q, &c, 1000, 0, &due, &r);
    CHECK(net_stall_end(&q, &c, 1000) == 0 && net_stall_end(&q, &c, 7999.9) == 0, "the first after one period");
    double prev = 0;
    for (int k = 1; k <= 2000; k++) {
        double start = 1000 + 7000.0 * k, end = net_stall_end(&q, &c, start), len = end - start;
        CHECK(end > 0 && net_stall_end(&q, &c, end - 0.1) == end && net_stall_end(&q, &c, end) == 0, "stall %d", k);
        if (len < lo) lo = len;
        if (len > hi) hi = len;
        kinds += len != prev;
        prev = len;
    }
    CHECK(lo >= 500 && lo < 510 && hi <= 2000 && hi > 1990 && kinds > 1900, "500..2000 ms: %g..%g, %d", lo, hi, kinds);
    net_cfg_t one = c, other = c;
    one.stall_min_ms = one.stall_max_ms = 800;
    other.seed = 1001;
    CHECK(net_stall_end(&q, &one, 8000) == 8800, "a fixed length");
    CHECK(net_stall_end(&q, &other, 8000) != net_stall_end(&q, &c, 8000), "another lane, another length");

    /* everything due in the stall comes at its end, in arrival order, all ghosts; nothing is lost, the rest is on time */
    fresh(1);
    send1(&c, 1000, 5, 0, NET_TERSE);
    double end = net_stall_end(&q, &c, 8000);
    c.reorder = 1;                      /* each message on its own; test_link_stall() has the link */
    int seq = 1, held = 0;
    for (double t = 7800; t < end + 200; t += 10, seq++) CHECK(send1(&c, t, 5 + seq % 2, seq, NET_TERSE), "lost");
    for (int i = 1; i < q.n; i++) {
        double d = q.m[i].due;
        CHECK(!(d >= 8000 && d < end), "delivered in the stall: %g", d);
        held += d == end;
        CHECK(d == end || d - q.m[i].arrived <= 90, "held outside a stall: %g", d);
    }
    CHECK(held > 45, "held: %d", held);
    net_msg_t out;
    int n = 0, last = -1, i;
    while ((i = net_next(&q, end - 0.01)) >= 0) net_take(&q, i, &out);
    while ((i = net_next(&q, end)) >= 0) { net_take(&q, i, &out); n++; CHECK(out.seq > last, "order"); last = out.seq; }
    CHECK(n == held, "all at once: %d of %d", n, held);
}

static void test_outage_state(void)
{
    net_cfg_t c = with((net_cfg_t){ 60, 30, 2, 1, 0 }, NET_BURST | NET_STALL | NET_BLACKOUT), none = { 60, 30, 2, 1, 0 };
    double due;
    int r, seen = 0;
    fresh(1);
    CHECK(net_outage(&q, &c, 1e5) == 0, "no message yet");
    net_schedule(&q, &c, 0, 0, &due, &r);
    for (double t = 0; t < 60000; t += 5) {
        int o = net_outage(&q, &c, t);
        CHECK(o == ((net_in_burst(&q, &c, t) ? NET_BURST : 0) + (net_stall_end(&q, &c, t) > 0 ? NET_STALL : 0) +
                    (net_blackout_end(&q, &c, t) > 0 ? NET_BLACKOUT : 0)), "at %g: %d", t, o);
        seen |= o;
        CHECK(net_outage(&q, &none, t) == 0, "none asked for");
    }
    CHECK(seen == 7, "all three seen: %d", seen);
}

/* From the review of refine item 9b: edges, long pauses, and the random sequence from before the outages. */
static void test_outage_edges(void)
{
    static const double before[] = { 1544, 1162, 1057, 1039, 1044, 1181, 1047, 1057 };    /* netsim.h of item 9a */
    double due;
    int r;
    net_cfg_t g = { 60, 30, 50, 1, 1 };
    fresh(1);
    for (int i = 0; i < 8; i++)
        CHECK(net_schedule(&q, &g, 1000, 1, &due, &r) == 1 && due == before[i], "without outages as before, %d: %g", i, due);

    net_cfg_t c = with((net_cfg_t){ 60, 0, 0, 1, 0 }, NET_BURST);
    fresh(1);
    net_schedule(&q, &c, 1000, 0, &due, &r);
    uint32_t own = net_seed_state(c.seed);
    CHECK(fabs(q.burst[0].start - (1000 - 3000 * log((net_step(&own) + 1.0) / 4294967296.0))) > 1e-6, "the bursts have their own stream");
    CHECK(net_in_burst(&q, &c, q.burst[0].start) && !net_in_burst(&q, &c, q.burst[0].end), "its start is in, its end is out");
    net_cfg_t sh = { .delay_ms = 400, .seed = 1, .burst_good_ms = 100, .burst_bad_ms = 20, .burst_loss_pct = 80 };
    fresh(1);
    net_schedule(&q, &sh, 0, 0, &due, &r);
    net_in_burst(&q, &sh, 2.0 * sh.delay_ms * NET_RETRIES);
    CHECK(q.burst_end > 2.0 * sh.delay_ms * NET_RETRIES, "planned to the last retransmission: %g", q.burst_end);
    /* half an hour without a message or a frame: the same bursts as for a busy link */
    static net_queue_t busy;
    int in = 0;
    fresh(1);
    net_schedule(&q, &c, 0, 0, &due, &r);
    busy = q;
    for (double t = 0; t < 1.8e7; t += 100) {
        int b = net_outage(&busy, &c, t);
        if ((long)t % 1800000 >= 3000) continue;
        CHECK(net_outage(&q, &c, t) == b, "after a pause, at %g", t);
        in += b;
    }
    CHECK(in > 5, "bursts compared: %d", in);

    net_cfg_t s = with((net_cfg_t){ 0, 500, 0, 1, 0 }, NET_STALL), s3 = s, bad = s;
    s3.seed = s.seed ^ 3;
    fresh(1);
    net_schedule(&q, &s, 0, 0, &due, &r);
    CHECK(net_stall_end(&q, &s, 7000) - 7000 != net_stall_end(&q, &s3, 14000) - 14000, "seeds share no lengths");
    for (int i = 0; i < 100; i++)
        CHECK(net_schedule(&q, &s, 7000 + i, 0, &due, &r) == 1 && due >= net_stall_end(&q, &s, 7000), "jitter > delay, due in the stall: %g", due);
    bad.stall_max_ms = bad.stall_min_ms - 1;
    CHECK(!net_on(&(net_cfg_t){ .stall_every_ms = 9, .stall_min_ms = 6, .stall_max_ms = 5 }) && net_stall_end(&q, &bad, 7000) == 0, "MAX < MIN: off");

    net_cfg_t b = with((net_cfg_t){ 60, 0, 30, 1, 1 }, NET_BLACKOUT), p = { 60, 0, 30, 1, 1 };
    fresh(1);
    busy = q;
    for (double t = 0; t < 60000; t += 50) {
        int x = net_schedule(&q, &b, t, 0, &due, &r), y = net_schedule(&busy, &p, t, 0, &due, &r);
        CHECK(x == y || net_blackout_end(&q, &b, t) > 0, "outside a blackout the losses are those without it, at %g", t);
    }
    /* each repeat meets the next blackout (lanes.py refuses such settings): it ends all the same */
    net_cfg_t trap = { .delay_ms = 50, .seed = 1, .blackout_every_ms = 100, .blackout_ms = 60 }, dark = trap;
    dark.blackout_ms = 100;
    fresh(1);
    net_schedule(&q, &trap, 0, 1, &due, &r);
    CHECK(net_schedule(&q, &trap, 110, 1, &due, &r) == 1 && r >= NET_REPEATS, "%d", r);
    CHECK(net_schedule(&q, &dark, 120, 1, &due, &r) == 1 && r >= NET_REPEATS, "%d", r);
    /* the longest blackout lanes.py takes, with the shortest round trip, is waited out in full */
    net_cfg_t slow = { .delay_ms = 1, .seed = 1, .blackout_every_ms = 60000, .blackout_ms = 30000 }, endless = slow;
    endless.blackout_every_ms = 10000000;
    endless.blackout_ms = 9999000;
    fresh(1);
    net_schedule(&q, &slow, 0, 0, &due, &r);
    CHECK(net_schedule(&q, &slow, 60000, 1, &due, &r) == 1 && r == 15000 && due == 90001, "%d repeats, %g", r, due);
    net_schedule(&q, &endless, 10000000, 1, &due, &r);
    CHECK(r >= NET_REPEATS && r <= NET_REPEATS + 1, "%d", r);
}

/* link_fix on: every packet and acknowledgement crosses 1 + copies times. */
static void test_link_fix(void)
{
    net_cfg_t c = { .delay_ms = 60, .seed = 1, .lone_ms = 5000 }, on = c;
    on.copies = 3; on.copy_ms = 20; on.pause_max_ms = 1000;
    begin(1);                                   /* the first packet of all is the lone one that gets lost */
    for (int i = 0; i < 20; i++) { until(&on, 1000 + 60 * i - 1); send1(&on, 1000 + 60 * i, 5, i, NET_TERSE); }
    until(&on, 4000);
    CHECK(of(0)->at == 1080 && !of(0)->lost, "a lost packet's first copy arrives 20 ms after it would have: %g", of(0)->at);
    CHECK(q.packets_lost == 1 && q.loss[0].at == 1000 && q.resent == 0, "it still counts as lost, nothing is repeated");
    for (int i = 1; i < 20; i++) CHECK(!of(i)->lost && of(i)->at < 1000 + 60 * i + 60 + 125, "heartbeat %d isn't held: %g", i, of(i)->at);
    begin(1);
    for (int i = 0; i < 20; i++) { until(&c, 1000 + 60 * i - 1); send1(&c, 1000 + 60 * i, 5, i, NET_TERSE); }
    until(&c, 4000);
    CHECK(of(0)->lost && of(1)->at > 1400, "without link_fix it is gone and the next one held: %g", of(1)->at);
    /* the packet itself and two copies in a blackout: the third gets through */
    net_cfg_t b = { .delay_ms = 60, .seed = 1, .blackout_every_ms = 10000, .blackout_ms = 100, .copies = 3, .copy_ms = 20, .pause_max_ms = 1000 };
    begin(1);
    until(&b, 999); send1(&b, 1000, 5, 0, NET_TERSE);
    until(&b, 10999); send1(&b, 11000, 5, 1, NET_TERSE);
    until(&b, 12000);
    CHECK(of(1)->at == 11180, "sent again at 11020, 11060 and 11120: %g", of(1)->at);
    /* loss: about the third power, for packets and for acknowledgements */
    net_cfg_t l = { .delay_ms = 20, .seed = 1, .loss_pct = 40, .copies = 2, .copy_ms = 1, .pause_max_ms = 1000 };
    begin(3);
    for (int i = 0; i < 4000; i++) { until(&l, 1000 + 100 * i - 1); send1(&l, 1000 + 100 * i, 5, i, NET_TERSE); }
    until(&l, 1000 + 100 * 4000 + 9000);
    int gone = 0;
    for (int i = 0; i < gots; i++) gone += got[i].lost;
    CHECK(gone > 4000 * 0.064 * 0.7 && gone < 4000 * 0.064 * 1.3, "of 40 %%, 6.4 %% stay lost: %d of 4000", gone);
    CHECK(q.packets_lost > 0.37 * q.packets && q.packets_lost < 0.43 * q.packets, "the first ones: %u of %u", q.packets_lost, q.packets);
    /* where nothing is lost, copies change nothing */
    net_cfg_t j = { .delay_ms = 100, .jitter_ms = 90, .seed = 1 };
    double plain[300];
    for (int on = 0; on < 2; on++) {
        if (on) { j.copies = 3; j.copy_ms = 1; j.pause_max_ms = 1000; }
        begin(4);
        for (int i = 0; i < 300; i++) { until(&j, 1000 + 60 * i - 1); send1(&j, 1000 + 60 * i, 5, i, NET_TERSE); }
        until(&j, 30000);
        for (int i = 0; i < 300; i++) if (on) CHECK(of(i)->at == plain[i], "heartbeat %d: %g, not %g", i, of(i)->at, plain[i]); else plain[i] = of(i)->at;
    }
    /* acknowledgements have copies too: at 50 % loss nearly every one gets through, so few packets are repeated for want of one */
    net_cfg_t a = { .delay_ms = 20, .seed = 1, .loss_pct = 50, .copies = 3, .copy_ms = 1, .pause_max_ms = 1000 };
    int put_off = 0;
    begin(5);
    net_link_t *k = &q.link[0];
    k->used = 1; k->answer = HUGE_VAL; k->sent = k->next = 1;
    for (int i = 0; i < 1000; i++) { k->answers = 0; net_answer(&q, &a, k, 1000 * i); put_off += !k->answers; }
    CHECK(put_off > 1000 / 16 * 0.6 && put_off < 1000 / 16 * 1.5, "of 1000 acknowledgements a sixteenth is lost: %d", put_off);
    /* a newer acknowledgement isn't held up by an older one's late copy, and makes it superfluous */
    begin(6);
    net_cfg_t none = { .delay_ms = 20, .seed = 1 };
    k->used = 1; k->answer = HUGE_VAL; k->oldest = 1; k->sent = 5; k->next = 2; k->answers = 1;
    k->a[0].at = 1100; k->a[0].next = 1;
    net_answer(&q, &none, k, 1000);
    CHECK(k->answers == 1 && k->a[0].at == 1020 && k->a[0].next == 2, "%d waiting, the first at %g", k->answers, k->a[0].at);
    /* the lone loss comes once per period, to a packet that would have got through */
    net_cfg_t once = { .delay_ms = 60, .seed = 1, .lone_ms = 5000 };
    begin(7);
    for (int i = 0; i < 340; i++) { until(&once, 1000 + 60 * i - 1); send1(&once, 1000 + 60 * i, 5, i, NET_TERSE); }
    CHECK(q.packets_lost == 5, "20.4 s: 5 lone losses, not %u", q.packets_lost);
}

static net_link_t *busy(void)
{
    begin(1);
    net_link_t *k = &q.link[0];
    k->used = 1; k->answer = HUGE_VAL; k->oldest = 1; k->sent = 5; k->next = 4;
    return k;
}

static void test_crossing(void)
{
    net_cfg_t one = { .delay_ms = 60, .seed = 1, .copies = 1, .copy_ms = 50 }, plain = { .delay_ms = 20, .seed = 1 };
    double last = 7;
    int first = NET_LONE;
    busy();
    CHECK(net_cross(&q, &one, 1000, &last, &first) == 1110 && last == 7, "a copy doesn't hold up what comes after its packet: %g", last);
    last = 5000; first = NET_LONE;
    CHECK(net_cross(&q, &one, 1000, &last, &first) == 5000, "nor does it overtake what left before");
    net_cfg_t all = { .delay_ms = 60, .seed = 1, .loss_pct = 100, .lone_ms = 5000 };
    net_link_t *k = busy();
    k->p[1] = (net_packet_t){ .sent = 1000, .arrives = HUGE_VAL };
    net_fly(&q, &all, k, 1, 1000);
    CHECK(k->next_lone == 0 && q.packets_lost == 1, "a packet lost anyway doesn't use up the lone loss");
    k = busy();
    k->answers = 2; k->a[0].at = 1100; k->a[1].at = 1110;
    net_answer(&q, &plain, k, 1000);
    CHECK(k->answers == 1 && k->a[0].next == 4, "every later one that says less goes: %d left", k->answers);
    k = busy();
    k->answers = 1; k->a[0].at = 1020; k->a[0].next = 3;
    net_answer(&q, &plain, k, 1000);
    CHECK(k->answers == 2, "one that arrives at the same time stays");
    k = busy();
    k->answers = NET_ANSWERS;
    for (int i = 0; i < NET_ANSWERS; i++) k->a[i].at = i;
    net_answer(&q, &plain, k, 1000);
    CHECK(k->answers == NET_ANSWERS && k->answer == 1000 + NET_OWN_MS, "no room: later");
}

static void test_short_pauses(void)
{
    /* seen through the relay at 60 ms: 436, 430, 860, 1008, 1007 with 1000; 432 each with 100; 435, 432, 868, 1300, 5008 stock */
    static const double want[3][6] = { { 430, 430, 860, 1000, 1000, 1000 }, { 430, 430, 430, 430, 430, 430 }, { 430, 430, 860, 1290, 5000, 5000 } };
    static const double max[3] = { 1000, 100, 5000 };
    for (int m = 0; m < 3; m++)
        for (int k = 0; k < 6; k++) CHECK(net_pause(430, k, max[m]) == want[m][k], "max %g, pause %d: %g", max[m], k, net_pause(430, k, max[m]));
    CHECK(net_pause(6000, 0, 1000) == NET_PAUSE_MAX_MS && net_pause(1500, 3, 1000) == 1500, "a first pause longer than the limit");
    CHECK(net_pause(6000, 2, 5000) == NET_PAUSE_MAX_MS && net_pause(6000, 2, 1000) == NET_PAUSE_MAX_MS, "never more than 5 s");
    /* a 5 s blackout: the first heartbeat after it comes within a pause, not up to 5 s later */
    for (int on = 0; on < 2; on++) {
        net_cfg_t c = { .delay_ms = 60, .seed = 1, .blackout_every_ms = 10000, .blackout_ms = 5000, .pause_max_ms = on ? 1000 : 0 };
        begin(1);
        for (int i = 0; i < 250; i++) { until(&c, 1000 + 60 * i - 1); send1(&c, 1000 + 60 * i, 5, i, NET_NORM); }
        until(&c, 30000);
        double first = 1e9;
        for (int i = 0; i < gots; i++) if (got[i].at > 11200 && got[i].at < first) first = got[i].at;
        CHECK(on ? first >= 16000 && first < 17100 : first > 18000 && first < 21100, "link_fix %d: back at %g", on, first);
    }
}

int main(void)
{
    test_link_fix();
    test_crossing();
    test_short_pauses();
    test_outage_edges();
    test_outage_config();
    test_burst();
    test_blackout();
    test_stall();
    test_outage_state();
    test_kinds();
    test_on();
    test_delay_and_jitter();
    test_loss();
    test_order();
    test_window();
    test_packet_size();
    test_lost_unguaranteed();
    test_lost_guaranteed();
    test_retry_pauses();
    test_round_trip();
    test_probe();
    test_wide_after_loss();
    test_answers_lost();
    test_senders();
    test_link_details();
    test_link_reuse();
    test_link_stall();
    test_link_burst();
    test_queue();
    test_seeds();
    printf(fails ? "netsim: %d FAILED\n" : "netsim: all passed\n", fails);
    return fails != 0;
}
