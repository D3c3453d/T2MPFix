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
}

static void test_burst(void)
{
    net_cfg_t c = with((net_cfg_t){ 60, 0, 2, 1, 1 }, NET_BURST);
    double due;
    int r, in = 0, lost_in = 0, lost_out = 0, n = 0, starts = 0, was = 0;
    fresh(1);
    CHECK(!net_in_burst(&q, &c, 5) && !q.bursts, "no message yet: no bursts");
    for (double t = 1000; t < 4e6; t += 10, n++) {     /* 66 min, one message per 10 ms */
        int lost = !net_schedule(&q, &c, t, 5, 0, &due, &r), b = net_in_burst(&q, &c, t);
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
            if (t == 1000 || (run ? (int)t % 16 == 0 : (int)t % 700 == 0)) net_schedule(&q, &c, t, 5, 0, &due, &r);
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
    net_schedule(&q, &other, 1000, 5, 0, &due, &r);
    net_in_burst(&q, &other, 1000);
    CHECK(q.burst[0].start != at[0][0] && fabs(q.burst[0].start - at[0][0]) > 1, "another lane, other bursts");

    /* a retransmission meets the burst or the good link of its own time */
    net_cfg_t hard = { .delay_ms = 100, .seed = 1, .burst_good_ms = 1000, .burst_bad_ms = 1000, .burst_loss_pct = 100 };
    int tried = 0;
    fresh(1);
    for (double t = 0; t < 1e5; t += 7) {
        CHECK(net_schedule(&q, &hard, t, 5, 1, &due, &r) == 1, "guaranteed");
        double s = t;
        int want = 0;
        while (want < NET_RETRIES && net_in_burst(&q, &hard, s)) { s += 200; want++; }
        CHECK(r == want && fabs(due - (t + 100 + 200.0 * want)) < 1e-6, "at %g: %d retries, want %d", t, r, want);
        tried += want > 0;
    }
    CHECK(tried > 2000, "%d", tried);
    /* far ahead: the plan is bounded, what lies beyond counts as good */
    fresh(1);
    net_schedule(&q, &hard, 0, 5, 0, &due, &r);
    CHECK(!net_in_burst(&q, &hard, 1e9) && q.bursts == NET_BURSTS, "%d planned", q.bursts);
}

static void test_blackout(void)
{
    net_cfg_t c = with((net_cfg_t){ 60, 0, 0, 1, 0 }, NET_BLACKOUT);
    double due;
    int r;
    fresh(1);
    CHECK(net_blackout_end(&q, &c, 26000) == 0, "no message yet");
    net_schedule(&q, &c, 1000, 5, 0, &due, &r);         /* t0 = 1000: dark in 26000..31000, 51000..56000, ... */
    CHECK(net_blackout_end(&q, &c, 1000) == 0 && net_blackout_end(&q, &c, 5999) == 0, "not at the start");
    CHECK(net_blackout_end(&q, &c, 25999.9) == 0 && net_blackout_end(&q, &c, 26000) == 31000, "from one period on");
    CHECK(net_blackout_end(&q, &c, 30999.9) == 31000 && net_blackout_end(&q, &c, 31000) == 0, "5 s");
    CHECK(net_blackout_end(&q, &c, 51000) == 56000 && net_blackout_end(&q, &c, 1000 + 40 * 25000.0) == 1000 + 40 * 25000.0 + 5000, "again");
    CHECK(net_schedule(&q, &c, 25999, 5, 0, &due, &r) == 1 && due == 26059, "sent just before: arrives, %g", due);
    CHECK(net_schedule(&q, &c, 26000, 5, 0, &due, &r) == 0 && net_schedule(&q, &c, 30999, 5, 0, &due, &r) == 0, "lost");
    CHECK(net_schedule(&q, &c, 31000, 5, 0, &due, &r) == 1 && due == 31060, "back");
    CHECK(net_schedule(&q, &c, 26001, 6, 1, &due, &r) == 1, "guaranteed");
    CHECK(r == 42 && due == 26001 + 42 * 120 + 60, "the first round trip after the end: %d, %g", r, due);
    CHECK(net_schedule(&q, &c, 26200, 6, 1, &due, &r) == 1 && r == 40 && due == 26200 + 40 * 120 + 60, "exactly at the end is out: %d %g", r, due);
    net_cfg_t bare = with((net_cfg_t){ .seed = 1 }, NET_BLACKOUT);
    CHECK(net_schedule(&q, &bare, 27000, 7, 1, &due, &r) == 1 && due == 31000 && r == 1, "without delay: when it ends, %g", due);
    /* after a blackout the base loss still counts, with all its retransmissions */
    net_cfg_t worst = c;
    worst.loss_pct = 100;
    CHECK(net_schedule(&q, &worst, 26200, 8, 1, &due, &r) == 1 && r == 40 + NET_RETRIES, "%d", r);
}

static void test_stall(void)
{
    net_cfg_t c = with((net_cfg_t){ 60, 30, 0, 1, 0 }, NET_STALL);
    double due, lo = 1e9, hi = 0;
    int r, kinds = 0;
    fresh(1);
    CHECK(net_stall_end(&q, &c, 8000) == 0, "no message yet");
    net_schedule(&q, &c, 1000, 5, 0, &due, &r);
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
    net_schedule(&q, &c, 0, 5, 0, &due, &r);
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
        CHECK(net_schedule(&q, &g, 1000, 5, 1, &due, &r) == 1 && due == before[i], "without outages as before, %d: %g", i, due);

    net_cfg_t c = with((net_cfg_t){ 60, 0, 0, 1, 0 }, NET_BURST);
    fresh(1);
    net_schedule(&q, &c, 1000, 5, 0, &due, &r);
    uint32_t own = net_seed_state(c.seed);
    CHECK(fabs(q.burst[0].start - (1000 - 3000 * log((net_step(&own) + 1.0) / 4294967296.0))) > 1e-6, "the bursts have their own stream");
    CHECK(net_in_burst(&q, &c, q.burst[0].start) && !net_in_burst(&q, &c, q.burst[0].end), "its start is in, its end is out");
    net_cfg_t sh = { .delay_ms = 400, .seed = 1, .burst_good_ms = 100, .burst_bad_ms = 20, .burst_loss_pct = 80 };
    fresh(1);
    net_schedule(&q, &sh, 0, 5, 0, &due, &r);
    net_in_burst(&q, &sh, 2.0 * sh.delay_ms * NET_RETRIES);
    CHECK(q.burst_end > 2.0 * sh.delay_ms * NET_RETRIES, "planned to the last retransmission: %g", q.burst_end);
    /* half an hour without a message or a frame: the same bursts as for a busy link */
    static net_queue_t busy;
    int in = 0;
    fresh(1);
    net_schedule(&q, &c, 0, 5, 0, &due, &r);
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
    net_schedule(&q, &s, 0, 5, 0, &due, &r);
    CHECK(net_stall_end(&q, &s, 7000) - 7000 != net_stall_end(&q, &s3, 14000) - 14000, "seeds share no lengths");
    for (int i = 0; i < 100; i++)
        CHECK(net_schedule(&q, &s, 7000 + i, 5, 0, &due, &r) == 1 && due >= net_stall_end(&q, &s, 7000), "jitter > delay, due in the stall: %g", due);
    bad.stall_max_ms = bad.stall_min_ms - 1;
    CHECK(!net_on(&(net_cfg_t){ .stall_every_ms = 9, .stall_min_ms = 6, .stall_max_ms = 5 }) && net_stall_end(&q, &bad, 7000) == 0, "MAX < MIN: off");

    net_cfg_t b = with((net_cfg_t){ 60, 0, 30, 1, 1 }, NET_BLACKOUT), p = { 60, 0, 30, 1, 1 };
    fresh(1);
    busy = q;
    for (double t = 0; t < 60000; t += 50) {
        int x = net_schedule(&q, &b, t, 5, 0, &due, &r), y = net_schedule(&busy, &p, t, 5, 0, &due, &r);
        CHECK(x == y || net_blackout_end(&q, &b, t) > 0, "outside a blackout the losses are those without it, at %g", t);
    }
    /* each repeat meets the next blackout (lanes.py refuses such settings): it ends all the same */
    net_cfg_t trap = { .delay_ms = 50, .seed = 1, .blackout_every_ms = 100, .blackout_ms = 60 }, dark = trap;
    dark.blackout_ms = 100;
    fresh(1);
    net_schedule(&q, &trap, 0, 5, 1, &due, &r);
    CHECK(net_schedule(&q, &trap, 110, 5, 1, &due, &r) == 1 && r >= NET_REPEATS, "%d", r);
    CHECK(net_schedule(&q, &dark, 120, 6, 1, &due, &r) == 1 && r >= NET_REPEATS, "%d", r);
    /* the longest blackout lanes.py takes, with the shortest round trip, is waited out in full */
    net_cfg_t slow = { .delay_ms = 1, .seed = 1, .blackout_every_ms = 60000, .blackout_ms = 30000 }, endless = slow;
    endless.blackout_every_ms = 10000000;
    endless.blackout_ms = 9999000;
    fresh(1);
    net_schedule(&q, &slow, 0, 5, 0, &due, &r);
    CHECK(net_schedule(&q, &slow, 60000, 5, 1, &due, &r) == 1 && r == 15000 && due == 90001, "%d repeats, %g", r, due);
    net_schedule(&q, &endless, 10000000, 6, 1, &due, &r);
    CHECK(r >= NET_REPEATS && r <= NET_REPEATS + 1, "%d", r);
}

int main(void)
{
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
    test_hold();
    test_queue();
    test_seeds();
    printf(fails ? "netsim: %d FAILED\n" : "netsim: all passed\n", fails);
    return fails != 0;
}
