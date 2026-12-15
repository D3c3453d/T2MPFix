/* Host-side tests for netsim.h: the QA network impairment's schedule. gcc -O1 -I../src test_netsim.c && ./a.out */
#include "netsim.h"
#include <stdio.h>

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static net_queue_t q;
static void fresh(int seed) { memset(&q, 0, sizeof q); q.rng = net_seed_state(seed); }

/* Queue one message as main.c does; 1 = queued. */
static int send1(const net_cfg_t *c, double now, int obj, int seq, int kind)
{
    double due;
    int retries;
    if (!net_schedule(&q, c, now, obj, net_guaranteed(kind), &due, &retries)) return 0;
    net_msg_t *m = net_push(&q);
    if (!m) return 0;
    m->arrived = now; m->due = due; m->obj = obj; m->seq = seq; m->kind = kind;
    return 1;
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
        CHECK(net_schedule(&q, &c, 1000, 5, 0, &due, &r) == 1 && r == 0, "no loss, nothing lost");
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
        net_schedule(&q, &wide, 1000, 5, 0, &due, &r);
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
    for (int i = 0; i < 40000; i++) lost += !net_schedule(&q, &c, 0, 5, 0, &due, &r);
    CHECK(lost > 9600 && lost < 10400, "25 %% of the unguaranteed ones lost: %d of 40000", lost);
    /* guaranteed: never lost, one round trip (2 x 100 ms) per loss, and the retransmission can be lost too */
    for (int i = 0; i < 40000; i++) {
        CHECK(net_schedule(&q, &c, 0, 5, 1, &due, &r) == 1, "a guaranteed message is never lost");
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
        net_schedule(&q, &worst, 0, 5, 1, &due, &r);
        if (due < lo) lo = due;
        if (due > hi) hi = due;
    }
    CHECK(NET_RETRIES == 10 && lo == 60 + 2000 && hi == 140 + 2000, "ten retransmissions and one jitter: %g..%g", lo, hi);
    int r1 = 0, r2 = 0;
    for (int i = 0; i < 2000000; i++) { net_schedule(&q, &one, 0, 5, 1, &due, &r); r1 += r > 0; r2 += r > 1; }
    CHECK(r2 * 1000.0 / r1 > 7 && r2 * 1000.0 / r1 < 13, "1 %% of the retransmissions lost: %d of %d", r2, r1);
    net_cfg_t all = { 100, 0, 100, 1, 0 };
    CHECK(net_schedule(&q, &all, 0, 5, 0, &due, &r) == 0, "100 %% loss: every unguaranteed one");
    CHECK(net_schedule(&q, &all, 0, 5, 1, &due, &r) == 1 && r == NET_RETRIES && due == 100 + 200.0 * NET_RETRIES,
          "100 %% loss: a guaranteed one still ends: %d, %g", r, due);
}

/* Messages every 16 ms for several ghosts through a bad link: what is delivered, in which order. */
static void run(const net_cfg_t *c, int *older, int *lost_g, int *early, int *delivered)
{
    enum { N = 4000, OBJS = 3 };
    static char got[OBJS][N];
    int last[OBJS];
    memset(got, 0, sizeof got);
    *older = *lost_g = *early = *delivered = 0;
    for (int o = 0; o < OBJS; o++) last[o] = -1;
    fresh(c->seed);
    for (int i = 0; i < N + 1000; i++) {
        double now = 16.0 * i;
        int k;
        net_msg_t m;
        while ((k = net_next(&q, now)) >= 0) {
            net_take(&q, k, &m);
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
    run(&c, &older, &lost_g, &early, &delivered);
    CHECK(older == 0, "in order per ghost by default: %d older ones", older);
    CHECK(lost_g == 0 && early == 0, "guaranteed ones lost %d, delivered early %d", lost_g, early);
    CHECK(delivered > 10800 && delivered < 11100, "about 10 %% of the 6/7 unguaranteed lost: %d of 12000", delivered);
    c.reorder = 1;
    run(&c, &older, &lost_g, &early, &delivered);
    CHECK(older > 1000, "the stress mode reorders: %d older ones", older);
    CHECK(lost_g == 0 && early == 0, "reorder: guaranteed ones lost %d, delivered early %d", lost_g, early);
}

static void test_hold(void)
{
    /* a pending message holds up the later ones of its own ghost only, and not in the stress mode */
    net_cfg_t c = { 50, 0, 0, 1, 0 };
    double due;
    int r;
    fresh(1);
    net_msg_t *m = net_push(&q);
    m->obj = 7; m->due = 900;
    net_schedule(&q, &c, 100, 7, 0, &due, &r);
    CHECK(due == 900, "the same ghost waits: %g", due);
    net_schedule(&q, &c, 100, 8, 0, &due, &r);
    CHECK(due == 150, "another ghost does not: %g", due);
    net_schedule(&q, &c, 1000, 7, 0, &due, &r);
    CHECK(due == 1050, "a pending one due earlier holds up nothing: %g", due);
    c.reorder = 1;
    net_schedule(&q, &c, 100, 7, 0, &due, &r);
    CHECK(due == 150, "reorder: nothing waits: %g", due);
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
                int r, l = !net_schedule(&q, &c, 0, 5, 0, &due, &r);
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

int main(void)
{
    test_kinds();
    test_on();
    test_delay_and_jitter();
    test_loss();
    test_order();
    test_hold();
    test_queue();
    test_seeds();
    printf(fails ? "netsim: %d FAILED\n" : "netsim: all passed\n", fails);
    return fails != 0;
}
