/* Host-side tests for sender_class.h (recv_fix's sender classification): gcc -O1 -I../src test_class.c && ./a.out
 *
 * Streams are simulated end to end: the sender's frames (send_fix: every 50 ms rounded up to whole frames while it
 * moves; stock: every 100 ms at most, or sparse), loss, a one-way delay with uniform jitter (reordering included),
 * and the receiver's frames (60 fps: a heartbeat is seen at the receiver's next frame, several in one frame show only
 * the newest, an older seq after a newer one is dropped as 0x5539d0 does). */
#include "sender_class.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static uint32_t rng = 1;
static double frand(void) { rng = rng * 1664525u + 1013904223u; return (rng >> 8) / 16777216.0; }

typedef struct { double sent, arrive; uint16_t seq; int moving; } pkt_t;
#define MAXP 20000
static pkt_t pk[MAXP];
static int np;

/* Sender pattern: the player moves (or the lift under them moves) in [t0, t1) of every period. */
typedef struct {
    double fps;          /* sender frame rate */
    int    fixed;        /* 1: send_fix (50 ms, rounded up to frames); 0: stock */
    double stock_gap;    /* stock: ms between sends while moving (100 = changing every frame; 0 = random sparse) */
    double period, t0, t1;
    int    moving_flag;  /* the heartbeats' |vel| >= 1 while moving (0: a rider standing on a moving lift) */
    double dur;          /* total ms */
    uint16_t seq0;
} sender_t;

static void send_stream(const sender_t *s)
{
    np = 0;
    double frame = 1000.0 / s->fps, last = -1e9;
    uint16_t seq = s->seq0;
    double next_stock = 0;
    int was_moving = 0, rest_left = 0;
    for (double t = 0; t < s->dur && np < MAXP; t += frame) {
        double ph = t - s->period * (int)(t / s->period);
        int moving = ph >= s->t0 && ph < s->t1;
        int send = 0;
        if (s->fixed) {
            send = (moving || was_moving) && t - last >= 50;     /* one final "stopped" heartbeat after a stop */
            if (moving || was_moving) rest_left = 4;             /* then the rest state 4 more times, 300 ms apart */
            else if (rest_left && t - last >= 300) { send = 1; rest_left--; }   /* (send_rule.h, refine item 7) */
        } else if (moving) {
            double gap = s->stock_gap > 0 ? s->stock_gap : 300 + frand() * 1700;
            if (t >= next_stock && t - last >= 100) { send = 1; next_stock = t + gap; }
        } else if (was_moving && t - last >= 100) {
            send = 1;                                            /* stock: the stop changes the state */
        }
        if (send) {
            pk[np].sent = t;
            pk[np].seq = ++seq;
            pk[np].moving = moving && s->moving_flag;
            np++;
            last = t;
        }
        if (moving) was_moving = 1;
        else if (send) was_moving = 0;                           /* the stop was sent */
    }
}

/* Deliver with loss and delay ± jitter at a 60 fps receiver; feed sc_update. Returns the first time (sender ms)
 * the class became fast, -1 if never; counts flips. */
typedef struct { int to_fast, to_slow, resets; double first_fast, first_slow; int fast_at_end; } result_t;

static int cmp_arrive(const void *a, const void *b)
{
    double d = ((const pkt_t *)a)->arrive - ((const pkt_t *)b)->arrive;
    return d < 0 ? -1 : d > 0;
}

static result_t deliver(double loss, double delay, double jitter, sender_class_t *c)
{
    result_t r = { 0, 0, 0, -1, -1, 0 };
    int n = 0;
    for (int i = 0; i < np; i++) {
        if (frand() < loss) continue;
        pk[n] = pk[i];
        pk[n].arrive = pk[i].sent + delay + (frand() * 2 - 1) * jitter;
        n++;
    }
    qsort(pk, n, sizeof pk[0], cmp_arrive);
    const double rf = 1000.0 / 60;
    int have = 0;
    uint16_t newest = 0;
    int newest_moving = 0;
    for (int i = 0; i < n;) {
        int k = (int)(pk[i].arrive / rf) + 1;                          /* the receiver's next frame */
        double frame_t = rf * k;
        int got = 0;
        for (; i < n && (int)(pk[i].arrive / rf) < k; i++) {
            if (have && (uint16_t)(pk[i].seq - newest) >= 0x8000) continue;   /* older: dropped */
            if (have && pk[i].seq == newest) continue;
            newest = pk[i].seq;
            newest_moving = pk[i].moving;
            have = got = 1;
        }
        if (!got) continue;
        int f = sc_update(c, frame_t, newest, newest_moving);
        if (f == SC_TO_FAST) { r.to_fast++; if (r.first_fast < 0) r.first_fast = frame_t - delay; }
        if (f == SC_TO_SLOW) { r.to_slow++; if (r.first_slow < 0) r.first_slow = frame_t - delay; }
        if (f == SC_RESET) r.resets++;
    }
    r.fast_at_end = c->fast;
    return r;
}

static result_t run(const sender_t *s, double loss, double delay, double jitter, uint32_t seed)
{
    static sender_class_t c;
    memset(&c, 0, sizeof c);
    rng = seed;
    send_stream(s);
    return deliver(loss, delay, jitter, &c);
}

/* The old rule (fix_recv.c before item 5), for comparison: >= 18 received snapshots in 1.5 s while the newest
 * heartbeat moves; slow at <= 4 with 1.5 s of history. Snapshots here = the receiver frames that saw a new seq. */
static result_t run_old(const sender_t *s, double loss, double delay, double jitter, uint32_t seed)
{
    result_t r = { 0, 0, 0, -1, -1, 0 };
    rng = seed;
    send_stream(s);
    int n = 0;
    for (int i = 0; i < np; i++) {
        if (frand() < loss) continue;
        pk[n] = pk[i];
        pk[n].arrive = pk[i].sent + delay + (frand() * 2 - 1) * jitter;
        n++;
    }
    qsort(pk, n, sizeof pk[0], cmp_arrive);
    static double snap_t[MAXP];
    int ns = 0, fast = 0, have = 0;
    uint16_t newest = 0;
    const double rf = 1000.0 / 60;
    for (int i = 0; i < n;) {
        int fk = (int)(pk[i].arrive / rf) + 1;
        double frame_t = rf * fk;
        int got = 0, mv = 0;
        for (; i < n && (int)(pk[i].arrive / rf) < fk; i++) {
            if (have && (uint16_t)(pk[i].seq - newest) >= 0x8000) continue;
            if (have && pk[i].seq == newest) continue;
            newest = pk[i].seq; mv = pk[i].moving; have = got = 1;
        }
        if (!got) continue;
        snap_t[ns++] = frame_t;
        if (!mv || ns < 2) continue;
        int k = 0;
        for (int j = ns - 1; j >= 0 && j >= ns - 32 && snap_t[j] >= frame_t - 1500; j--) k++;
        double oldest = snap_t[ns > 32 ? ns - 32 : 0];
        if (k >= 18 && !fast) { fast = 1; r.to_fast++; if (r.first_fast < 0) r.first_fast = frame_t - delay; }
        else if (oldest <= frame_t - 1500 && k <= 4 && fast) { fast = 0; r.to_slow++; }
    }
    r.fast_at_end = fast;
    return r;
}

/* Walk 6 s, stand 3 s, repeated for 60 s: walk starts after a stand longer than 1.5 s (the old rule's slow flip). */
static sender_t walker(double fps, int fixed)
{
    sender_t s = { fps, fixed, 0, 9000, 0, 6000, 1, 60000, 0 };
    return s;
}

int main(void)
{
    const double losses[] = { 0, 0.10, 0.20, 0.30 };
    char what[160];

    /* send_fix at 60 and 33 fps, every loss, localhost and 150±75 ms: fast within 1 s of the first step, never slow
     * again (also when walking starts after a 3 s stand), still fast at the end. */
    const double fps_ok[] = { 60, 33 };
    for (int f = 0; f < 2; f++)
        for (int l = 0; l < 4; l++)
            for (int net = 0; net < 2; net++)
                for (uint32_t seed = 1; seed <= 5; seed++) {
                    sender_t s = walker(fps_ok[f], 1);
                    result_t r = run(&s, losses[l], net ? 150 : 0, net ? 75 : 0, seed);
                    snprintf(what, sizeof what, "send_fix %.0f fps, %.0f %% loss, %s, seed %u", fps_ok[f],
                             losses[l] * 100, net ? "150±75 ms" : "localhost", seed);
                    CHECK(r.first_fast >= 0 && r.first_fast <= 1000, "%s: fast after %.0f ms", what, r.first_fast);
                    CHECK(r.to_slow == 0 && r.to_fast == 1 && r.fast_at_end, "%s: %d slow flips, %d fast flips",
                          what, r.to_slow, r.to_fast);
                }

    /* 25 fps (12.5/s): fast within 1.2 s on localhost at any loss, within 6 s at 150±75 ms (the margin needs a
     * longer run there); never slow. */
    for (int l = 0; l < 4; l++)
        for (int net = 0; net < 2; net++)
            for (uint32_t seed = 1; seed <= 5; seed++) {
                sender_t s = walker(25, 1);
                result_t r = run(&s, losses[l], net ? 150 : 0, net ? 75 : 0, seed);
                snprintf(what, sizeof what, "send_fix 25 fps, %.0f %% loss, %s, seed %u", losses[l] * 100,
                         net ? "150±75 ms" : "localhost", seed);
                CHECK(r.first_fast >= 0 && r.first_fast <= (net ? 6000 : 1200), "%s: fast after %.0f ms", what,
                      r.first_fast);
                CHECK(r.to_slow == 0 && r.fast_at_end, "%s: %d slow flips", what, r.to_slow);
            }

    /* 22 fps (11/s, frames of 45.5 ms: two per send): too close to stock's 10/s for the margin, not recognised on
     * localhost (with 150±75 ms jitter it gets fast by chance after 3-6 s). Never classified slow either. */
    for (int l = 0; l < 4; l++) {
        sender_t s = walker(22, 1);
        result_t r = run(&s, losses[l], 0, 0, 7);
        CHECK(r.to_fast == 0 && r.to_slow == 0, "send_fix 22 fps, %.0f %% loss, localhost: %d fast flips (limit)",
              losses[l] * 100, r.to_fast);
    }

    /* The old rule on the same streams (simulated, 5 seeds; numbers in NOTES): it flips a send_fix walker slow at
     * every walk start after a stand > 1.5 s (6 per run here; Observed 4 per regress run, ~0.9 s of stock steering
     * each), and at 25 fps with 20-30 % loss it gets fast late or never. */
    {
        sender_t s = walker(60, 1);
        result_t r = run_old(&s, 0, 0, 0, 1);
        CHECK(r.to_slow == 6, "old rule, 60 fps localhost: slow after each stand (%d)", r.to_slow);
        s = walker(25, 1);
        int late = 0;
        for (uint32_t seed = 1; seed <= 5; seed++) {
            r = run_old(&s, 0.30, 150, 75, seed);
            late += r.first_fast < 0 || r.first_fast > 5000;
        }
        CHECK(late >= 3, "old rule, 25 fps, 30 %% loss at 150±75: late or never in %d of 5", late);
    }

    /* Stock senders are never fast: sparse walking (0.3-2 s gaps), changing state every frame (100 ms: turning while
     * walking), with jitter compressing the receive gaps, at any loss; at 60 and 144 fps. */
    const double stock_fps[] = { 60, 144 };
    for (int f = 0; f < 2; f++)
        for (int l = 0; l < 4; l++)
            for (int net = 0; net < 2; net++)
                for (uint32_t seed = 1; seed <= 5; seed++) {
                    sender_t sparse = walker(stock_fps[f], 0), busy = walker(stock_fps[f], 0);
                    busy.stock_gap = 100;
                    result_t r1 = run(&sparse, losses[l], net ? 150 : 0, net ? 75 : 0, seed);
                    result_t r2 = run(&busy, losses[l], net ? 150 : 0, net ? 75 : 0, seed);
                    snprintf(what, sizeof what, "stock %.0f fps, %.0f %% loss, %s, seed %u", stock_fps[f],
                             losses[l] * 100, net ? "150±75 ms" : "localhost", seed);
                    CHECK(r1.to_fast == 0 && r1.to_slow == 0, "%s, sparse: %d fast, %d slow", what, r1.to_fast,
                          r1.to_slow);
                    CHECK(r2.to_fast == 0 && r2.to_slow == 0, "%s, every 100 ms: %d fast, %d slow", what, r2.to_fast,
                          r2.to_slow);
                }

    /* A rider standing on a moving lift: send_fix sends ~18/s with velocity 0 (relative); stock ~0.2/s. */
    {
        sender_t lift = { 60, 1, 0, 20000, 2000, 8000, 0, 40000, 0 };
        for (int l = 0; l < 4; l++) {
            result_t r = run(&lift, losses[l], 150, 75, 3);
            CHECK(r.first_fast >= 2000 && r.first_fast <= 2700, "lift rider, send_fix, %.0f %% loss: fast at %.0f ms "
                  "(lift starts at 2000)", losses[l] * 100, r.first_fast);
            CHECK(r.to_slow == 0, "lift rider: slow");
        }
        sender_t slift = { 60, 0, 5000, 20000, 2000, 8000, 0, 40000, 0 };
        result_t r = run(&slift, 0, 0, 0, 3);
        CHECK(r.to_fast == 0, "lift rider, stock: fast");
    }

    /* Slow: a fast-classified stream turns sparse while moving (a stock sender reusing the object id without a seq
     * restart, or send_fix stalling) -> slow within ~1-2 s. Fed directly. */
    {
        sender_class_t c;
        memset(&c, 0, sizeof c);
        double t = 0;
        uint16_t seq = 100;
        for (int i = 0; i < 20; i++) sc_update(&c, t += 55, ++seq, 1);
        CHECK(c.fast == 1, "fast after 20 sends at 18/s");
        int f = 0;
        double t_fast_end = t;
        while (f != SC_TO_SLOW && t < t_fast_end + 10000) f = sc_update(&c, t += 700, ++seq, 1);
        CHECK(f == SC_TO_SLOW && t - t_fast_end <= 2200, "slow %.0f ms into a 1.4/s moving stream", t - t_fast_end);
        CHECK(c.rate_hz > 1.0 && c.rate_hz <= 3.0, "slow rate %.2f", c.rate_hz);
        /* sparse but standing (|vel| < 1) after the "stopped" heartbeat: no evidence */
        memset(&c, 0, sizeof c);
        t = 0;
        for (int i = 0; i < 20; i++) sc_update(&c, t += 55, ++seq, 1);
        sc_update(&c, t += 55, ++seq, 0);
        for (int i = 0; i < 20; i++) f = sc_update(&c, t += 1500, ++seq, 0);
        CHECK(c.fast == 1, "sparse heartbeats at rest keep fast");
        /* the "stopped" heartbeat lost: the next one comes 5 s later when the player walks on (seq +2) */
        memset(&c, 0, sizeof c);
        t = 0;
        for (int i = 0; i < 20; i++) sc_update(&c, t += 55, ++seq, 1);
        seq++;
        f = sc_update(&c, t += 5000, ++seq, 1);
        for (int i = 0; i < 10; i++) f |= sc_update(&c, t += 55, ++seq, 1);
        CHECK(c.fast == 1 && f == SC_NONE, "the stopped heartbeat lost: still fast (%d)", f);
        /* a send_fix sender walking through a 2 s blackout: the seq advanced 36 during the gap -> not slow */
        memset(&c, 0, sizeof c);
        t = 0;
        for (int i = 0; i < 20; i++) sc_update(&c, t += 55, ++seq, 1);
        seq += 36;
        f = sc_update(&c, t += 2000, ++seq, 1);
        for (int i = 0; i < 10; i++) f |= sc_update(&c, t += 55, ++seq, 1);
        CHECK(c.fast == 1 && f == SC_NONE, "blackout while moving: still fast");
        /* the sender's game paused for 2 s while moving (seq +1): slow, then fast again once it sends again */
        memset(&c, 0, sizeof c);
        t = 0;
        for (int i = 0; i < 20; i++) sc_update(&c, t += 55, ++seq, 1);
        f = sc_update(&c, t += 2000, ++seq, 1);
        CHECK(f == SC_TO_SLOW, "a 2 s pause while moving: slow (%d)", f);
        int back = 0;
        for (int i = 0; i < 12 && !back; i++) back = sc_update(&c, t += 55, ++seq, 1) == SC_TO_FAST;
        CHECK(back, "fast again after the pause");
    }

    /* Known limit (review of item 5, M1): a stock player who turns every frame (100 ms sends) and jumps every 650 ms
     * (takeoff and landing are mode changes: two extra sends past the minimum interval) looks like send_fix. Once
     * they walk straight (~770 ms between sends, Δseq 1) the slow rule flips them back within 2.5 s. */
    {
        sender_class_t c;
        memset(&c, 0, sizeof c);
        double t = 0, next_hop = 650;
        uint16_t q = 0;
        int f = SC_NONE;
        while (t < 5000) {
            t += 100;
            f |= sc_update(&c, t, ++q, 1);
            if (t >= next_hop) { f |= sc_update(&c, t + 5, ++q, 1); next_hop += 650; }
        }
        CHECK(c.fast, "bunny-hopping stock sender: fast (the known limit)");
        double straight = t;
        f = SC_NONE;
        while (f != SC_TO_SLOW && t < straight + 10000) f = sc_update(&c, t += 770, ++q, 1);
        CHECK(f == SC_TO_SLOW && t - straight <= 2500, "then walking straight: slow after %.0f ms", t - straight);
    }

    /* Thresholds, exactly. Fast: 8 sends need span + 100 <= 8000 / 11 = 727.27 ms. */
    {
        sender_class_t c;
        double spans[] = { 627.0, 628.0 };
        for (int k = 0; k < 2; k++) {
            memset(&c, 0, sizeof c);
            sc_update(&c, 1000, 10, 0);
            for (int i = 1; i < 8; i++) sc_update(&c, 1000 + i * 70, (uint16_t)(10 + i), 0);
            int f = sc_update(&c, 1000 + spans[k], 18, 0);
            CHECK((f == SC_TO_FAST) == (k == 0), "8 sends over %.0f ms: %d", spans[k], f);
        }
        memset(&c, 0, sizeof c);
        sc_update(&c, 1000, 10, 0);
        int f = sc_update(&c, 1001, 17, 0);
        CHECK(f == SC_NONE && !c.fast, "7 sends, however fast, are not enough");
        f = sc_update(&c, 1002, 18, 0);
        CHECK(f == SC_TO_FAST, "the 8th send");
        /* run gap: 500 ms keeps the run, 501 ends it */
        for (int k = 0; k < 2; k++) {
            memset(&c, 0, sizeof c);
            sc_update(&c, 1000, 10, 0);
            sc_update(&c, 1500 + k, 11, 0);        /* gap 500 / 501 */
            f = sc_update(&c, 1500 + k + 1, 18, 0); /* 8 sends since seq 10 over 501-502 ms: fast unless cut */
            CHECK((f == SC_TO_FAST) == (k == 0), "run gap %d ms: %d", 500 + k, f);
        }
        /* window: a long, continuous but slow run (2.2/s, gaps of 450 ms) before a dense one (18/s) counts only for
         * its last 2000 ms: fast ~1.2 s into the dense part (an unlimited window would dilute it for much longer) */
        memset(&c, 0, sizeof c);
        double tt = 0;
        uint16_t q = 10;
        for (int i = 0; i < 25; i++) sc_update(&c, tt += 450, ++q, 0);
        CHECK(!c.fast, "2.2/s is not fast");
        double dense = tt;
        f = SC_NONE;
        while (f != SC_TO_FAST && tt < dense + 5000) f = sc_update(&c, tt += 55, ++q, 0);
        CHECK(f == SC_TO_FAST && tt - dense >= 800 && tt - dense <= 1300, "fast %.0f ms into the dense run",
              tt - dense);
        /* fast needs >= 11/s: 22 sends over 1900 ms (+100 = 2000 -> 11.0/s) fast, 21 not */
        for (int k = 0; k < 2; k++) {
            memset(&c, 0, sizeof c);
            uint16_t s = 10;
            sc_update(&c, 0, s, 0);
            for (int i = 1; i < 19; i++) sc_update(&c, i * 100.0, ++s, 0);    /* 10/s: never fast */
            CHECK(!c.fast, "10/s for 1.8 s is not fast");
            f = sc_update(&c, 1900, (uint16_t)(10 + 22 - k), 0);
            CHECK((f == SC_TO_FAST) == (k == 0), "%d sends over 1900 ms: %d", 22 - k, f);
        }
        /* slow: three consecutive moving gaps adding up to 1000 ms are slow (3/s), four are not; 999 ms is not
         * enough */
        struct { double gap[4]; int n; int slow; } sl[] = {
            { { 300, 300, 400 }, 3, 1 }, { { 250, 250, 250, 250 }, 4, 0 }, { { 300, 300, 399 }, 3, 0 } };
        for (int k = 0; k < 3; k++) {
            memset(&c, 0, sizeof c);
            c.fast = 1;
            double tt = 0;
            uint16_t q = 100;
            f = sc_update(&c, tt, q, 1);
            for (int i = 0; i < sl[k].n; i++) f = sc_update(&c, tt += sl[k].gap[i], ++q, 1);
            CHECK((f == SC_TO_SLOW) == sl[k].slow, "slow case %d: %d", k, f);
        }
        /* the rate edge with enough time: four moving gaps of 333.0 ms (3.003/s) stay fast, of 333.5 ms flip (at the
         * third: 1000.5 ms, 2.999/s);
         * and the time edge with a rate far below: {500, 499} ms is not enough, {500, 500} is */
        struct { double gap[4]; int n; int slow; } sl2[] = {
            { { 333.0, 333.0, 333.0, 333.0 }, 4, 0 }, { { 333.5, 333.5, 333.5, 333.5 }, 4, 1 },
            { { 500, 499 }, 2, 0 }, { { 500, 500 }, 2, 1 } };
        for (int k = 0; k < 4; k++) {
            memset(&c, 0, sizeof c);
            c.fast = 1;
            double tt = 0;
            uint16_t q = 100;
            int any = sc_update(&c, tt, q, 1) == SC_TO_SLOW;
            for (int i = 0; i < sl2[k].n; i++) any |= sc_update(&c, tt += sl2[k].gap[i], ++q, 1) == SC_TO_SLOW;
            CHECK(any == sl2[k].slow, "slow edge case %d: %d", k, any);
        }
        /* slow: a gap starting at rest doesn't count, nor one with a lost seq */
        memset(&c, 0, sizeof c);
        c.fast = 1;
        sc_update(&c, 0, 100, 0);
        f = sc_update(&c, 5000, 101, 1);
        CHECK(f == SC_NONE && c.fast, "a gap after a heartbeat at rest is no evidence");
        memset(&c, 0, sizeof c);
        c.fast = 1;
        sc_update(&c, 0, 100, 1);
        f = sc_update(&c, 5000, 102, 1);
        CHECK(f == SC_NONE && c.fast, "a gap with a lost seq is no evidence");
        memset(&c, 0, sizeof c);
        c.fast = 1;
        sc_update(&c, 0, 100, 1);
        f = sc_update(&c, 1000, 101, 1);
        CHECK(f == SC_TO_SLOW && c.rate_hz == 1.0 && c.span_ms == 1000, "one moving gap of 1000 ms: slow (%d)", f);
        /* the slow window: a gap ending 2000 ms back counts, 2001 doesn't (900 ms + 700 ms = 1600 ms, 2 sends) */
        for (int k = 0; k < 2; k++) {
            memset(&c, 0, sizeof c);
            c.fast = 1;
            sc_update(&c, 0, 100, 1);
            sc_update(&c, 700, 101, 0);
            sc_update(&c, 1800, 102, 1);
            f = sc_update(&c, 2700 + k, 103, 1);
            CHECK((f == SC_TO_SLOW) == (k == 0), "slow window edge %d: %d", 2000 + k, f);
        }
        memset(&c, 0, sizeof c);
        c.fast = 1;
        sc_update(&c, 0, 100, 1);
        sc_update(&c, 600, 101, 1);
        sc_update(&c, 1000, 102, 1);                /* 1000 ms moving, 2 sends: slow (2/s) */
        CHECK(!c.fast, "two moving gaps add up");
    }

    /* seq: u16 wrap, duplicates, a new ghost (seq back or jumping), a long gap that is not a reset */
    {
        sender_t s = walker(60, 1);
        s.seq0 = 65500;
        result_t r = run(&s, 0.1, 0, 0, 2);
        CHECK(r.to_fast == 1 && r.to_slow == 0 && r.resets == 0 && r.fast_at_end, "seq wraps: %d %d %d",
              r.to_fast, r.to_slow, r.resets);
        CHECK(sc_dseq(65535, 2) == 3 && sc_dseq(5, 5) == 0 && sc_dseq(6, 5) == 65535, "dseq wrap");

        sender_class_t c;
        memset(&c, 0, sizeof c);
        double t = 0;
        uint16_t q = 500;
        for (int i = 0; i < 20; i++) sc_update(&c, t += 55, ++q, 1);
        CHECK(c.fast, "fast");
        int f = sc_update(&c, t += 16, q, 1);
        CHECK(f == SC_NONE && c.count == 20, "same seq again: ignored");
        f = sc_update(&c, t += 55, 3, 1);
        CHECK(f == SC_RESET && !c.fast && c.count == 1, "seq back from 520 to 3: new ghost, reset");
        for (int i = 0; i < 20; i++) sc_update(&c, t += 55, (uint16_t)(3 + i + 1), 1);
        CHECK(c.fast, "fast again on the new ghost");
        f = sc_update(&c, t += 55, 30000, 1);
        CHECK(f == SC_RESET && !c.fast, "seq jumps 29976 in 55 ms: reset");
        /* the seq goes back after a long absence (660 s: the jump rule alone would allow any forward step) */
        memset(&c, 0, sizeof c);
        t = 0;
        for (uint16_t i = 100; i < 120; i++) sc_update(&c, t += 55, i, 1);
        CHECK(c.fast, "fast at seq 119");
        f = sc_update(&c, t += 660000, 3, 1);
        CHECK(f == SC_RESET && !c.fast, "seq 119 -> 3 after 660 s: reset (%d)", f);
        memset(&c, 0, sizeof c);
        q = 7;
        sc_update(&c, 0, q, 0);
        f = sc_update(&c, 0, (uint16_t)(q + 65), 0);
        CHECK(c.count == 1 && f == SC_NONE, "a jump of 65 in 0 ms: reset (not fast before: SC_NONE)");
        memset(&c, 0, sizeof c);
        sc_update(&c, 0, 7, 0);
        sc_update(&c, 1, 71, 0);
        CHECK(c.count == 2, "a jump of 64 is allowed");
        memset(&c, 0, sizeof c);
        sc_update(&c, 0, 7, 0);
        sc_update(&c, 5000, 7 + 500, 0);
        CHECK(c.count == 2, "500 sends in 5 s (a blackout at 100/s): not a reset");
        memset(&c, 0, sizeof c);
        sc_update(&c, 0, 7, 0);
        sc_update(&c, 5000, 7 + 501, 0);
        CHECK(c.count == 1, "501 in 5 s: reset");
        memset(&c, 0, sizeof c);
        sc_update(&c, 0, 7, 0);
        sc_update(&c, 0, (uint16_t)(7 + 0x8000), 0);
        CHECK(c.count == 1, "half the u16 range: back");
        /* the ring keeps the newest SC_SLOTS */
        memset(&c, 0, sizeof c);
        for (int i = 0; i < 100; i++) sc_update(&c, i * 10.0, (uint16_t)i, 0);
        CHECK(c.count == SC_SLOTS && sc_at(&c, SC_SLOTS - 1)->seq == 99 && sc_at(&c, 0)->seq == 100 - SC_SLOTS,
              "ring of %d", SC_SLOTS);
    }

    if (fails) { printf("class: %d FAILED\n", fails); return 1; }
    printf("class: all passed\n");
    return 0;
}
