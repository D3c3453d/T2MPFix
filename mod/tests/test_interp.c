/* Host-side tests for interp.c: gcc -O1 -I../src test_interp.c ../src/interp.c -lm && ./a.out */
#include "interp.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static const interp_cfg_t CFG = { 60, 300, 50, 100, 20.0f };

static snap_t mk(double t, float x, float y, float z, float vx, float vy, float vz, uint16_t h)
{
    snap_t s = { t, { x, y, z }, { vx, vy, vz }, h, 0 };
    return s;
}

/* A player walking at 15 u/s along x, sending every ~50 ms with +-10 ms jitter: the
 * displayed position equals the true position delay ms ago. */
static void test_steady_walk(void)
{
    interp_t b; interp_reset(&b);
    srand(1);
    double t = 0, maxerr = 0;
    for (int i = 0; i < 200; i++) {
        t += 50 + (rand() % 21 - 10);
        snap_t s = mk(t, (float)(15 * t / 1000), 0, 0, 15, 0, 0, 0);
        interp_push(&b, &CFG, &s);
        if (i < 5) continue;
        for (double now = t; now < t + 40; now += 7) {
            interp_out_t o;
            CHECK(interp_sample(&b, &CFG, now, &o), "sample failed");
            double truth = 15 * (now - o.delay_ms) / 1000;
            double err = fabs(o.pos[0] - truth);
            if (o.mode == 0 && err > maxerr) maxerr = err;
        }
    }
    CHECK(maxerr < 0.01, "steady walk error %.4f", maxerr);
}

/* Idle 5 s, then walk: the avatar must not slide slowly across the 5 s gap. */
static void test_idle_then_move(void)
{
    interp_t b; interp_reset(&b);
    snap_t s0 = mk(1000, 0, 0, 0, 0, 0, 0, 0);
    interp_push(&b, &CFG, &s0);
    snap_t s1 = mk(6000, 0.75f, 0, 0, 15, 0, 0, 0);
    interp_push(&b, &CFG, &s1);
    interp_out_t o;
    /* 4 s after s0 the player was still standing at 0 */
    interp_sample(&b, &CFG, 5000 + interp_delay(&b, &CFG), &o);
    CHECK(fabsf(o.pos[0]) < 1e-4f, "slid during idle gap: x=%.3f", o.pos[0]);
}

/* A teleport (respawn, FM teleporter) is shown as a jump, never as a 30 m slide. */
static void test_teleport_snaps(void)
{
    interp_t b; interp_reset(&b);
    for (int i = 0; i < 5; i++) { snap_t s = mk(i * 50, 0, 0, 0, 0, 0, 0, 0); interp_push(&b, &CFG, &s); }
    snap_t far = mk(250, 100, 0, 0, 0, 0, 0, 0);
    interp_push(&b, &CFG, &far);
    interp_out_t o;
    for (double now = 250; now < 600; now += 10) {
        interp_sample(&b, &CFG, now, &o);
        CHECK(o.pos[0] == 0 || o.pos[0] == 100, "intermediate position %.2f during teleport", o.pos[0]);
    }
    CHECK(o.pos[0] == 100, "did not arrive after teleport");
}

/* Heading crosses 0: interpolate the short way round. */
static void test_heading_wrap(void)
{
    interp_t b; interp_reset(&b);
    for (int i = 0; i < 4; i++) { snap_t s = mk(i * 50, 0, 0, 0, 0, 0, 0, 65000); interp_push(&b, &CFG, &s); }
    snap_t s = mk(200, 0, 0, 0, 0, 0, 0, 500); interp_push(&b, &CFG, &s);
    interp_out_t o;
    double d = interp_delay(&b, &CFG);
    interp_sample(&b, &CFG, 175 + d, &o);
    int dist = (int16_t)(uint16_t)(o.heading - 65000);
    CHECK(dist > 0 && dist < 1100, "heading went the long way: %u", o.heading);
}

/* Starved buffer: extrapolate a little, then hold still (no flying off). */
static void test_extrapolation_cap(void)
{
    interp_t b; interp_reset(&b);
    for (int i = 0; i < 5; i++) { snap_t s = mk(i * 50, (float)(i * 0.75), 0, 0, 15, 0, 0, 0); interp_push(&b, &CFG, &s); }
    interp_out_t o;
    interp_sample(&b, &CFG, 200 + interp_delay(&b, &CFG) + 5000, &o);
    CHECK(o.mode == 2, "mode %d", o.mode);
    CHECK(fabsf(o.pos[0] - (3.0f + 1.5f)) < 1e-3f, "held at %.3f, want 4.5", o.pos[0]);
    CHECK(o.vel[0] == 0, "held avatar still has velocity");
    static const struct { double ex; int mode; float x; } K[] = { { 99, 1, 4.485f }, { 101, 2, 4.5f } };
    for (int k = 0; k < 2; k++) {
        interp_reset(&b);
        for (int i = 0; i < 5; i++) { snap_t s = mk(i * 50, (float)(i * 0.75), 0, 0, 15, 0, 0, 0); interp_push(&b, &CFG, &s); }
        interp_sample(&b, &CFG, 200 + interp_delay(&b, &CFG) + K[k].ex, &o);
        CHECK(o.mode == K[k].mode && fabsf(o.pos[0] - K[k].x) < 1e-3f && o.vel[0] == (k ? 0 : 15), "%.0f ms past the newest: mode %d x %.3f v %.1f",
              K[k].ex, o.mode, o.pos[0], o.vel[0]);
    }
}

/* Delay adapts to jitter but stays inside the configured bounds. */
static void test_delay_bounds(void)
{
    interp_t b; interp_reset(&b);
    double t = 0;
    for (int i = 0; i < 100; i++) { t += (i % 2) ? 20 : 140; snap_t s = mk(t, (float)i, 0, 0, 1, 0, 0, 0); interp_push(&b, &CFG, &s); }
    double d = interp_delay(&b, &CFG);
    CHECK(d >= CFG.delay_min_ms && d <= CFG.delay_max_ms, "delay %.1f out of bounds", d);
    CHECK(d > 150, "delay %.1f does not cover 140 ms gaps", d);
}

/* A walker at 15 u/s over a link of 150+-75 ms with loss that keeps the order, 100 fps receiver: the avatar keeps moving
 * and its displayed time never runs backwards. */
static void test_loss_does_not_freeze(void)
{
    for (int loss = 0; loss <= 30; loss += 10) {
        interp_t b; interp_reset(&b);
        srand(7 + loss);
        double at_ms[400], arrived = 0, last_x = 0, last_rt = -1e9, sum = 0;
        int frozen = 0, frames = 0, n = 0, back = 0;
        for (int i = 0; i < 400; i++) {                  /* -1: lost */
            double a = i * 60 + 75 + rand() % 151;
            if (a > arrived) arrived = a;
            at_ms[i] = rand() % 100 < loss ? -1 : arrived;
        }
        for (double now = 0; now < 400 * 60; now += 10) {
            int newest = -1;
            for (; n < 400 && (at_ms[n] < 0 || at_ms[n] <= now); n++) if (at_ms[n] >= 0) newest = n;
            if (newest >= 0) {
                snap_t s = mk(now, newest * 0.9f, 0, 0, 15, 0, 0, 0);
                interp_push(&b, &CFG, &s);
            }
            interp_out_t o;
            if (!interp_sample(&b, &CFG, now, &o)) continue;
            if (now - o.delay_ms < last_rt) back++;
            last_rt = now - o.delay_ms;
            if (now > 2000) { frames++; sum += o.delay_ms; frozen += o.pos[0] - last_x < 0.2 * 0.15; }
            last_x = o.pos[0];
        }
        CHECK(frozen * 100 < frames * 2, "%d %% loss: %d of %d moving frames frozen", loss, frozen, frames);
        CHECK(back == 0, "%d %% loss: displayed time ran backwards %d times", loss, back);
        CHECK(sum / frames < 270, "%d %% loss: mean delay %.0f ms", loss, sum / frames);
    }
}

/* `n` snapshots of a walker, `gap` ms apart, ending at t = 0, x = 0. */
static void walk(interp_t *b, int n, double gap)
{
    interp_reset(b);
    for (int i = 1 - n; i <= 0; i++) { snap_t s = mk(i * gap, (float)(i * gap * 0.015), 0, 0, 15, 0, 0, 0); interp_push(b, &CFG, &s); }
}

/* One lost heartbeat of a 25 fps sender (80 ms -> 160 ms), or several: crossed at an even speed, and the delay grows. */
static void test_moving_gap(void)
{
    static const double gaps[] = { 160, 400, 1200 };
    for (int g = 0; g < 3; g++) {
        interp_t b; walk(&b, 20, 80);
        double before = interp_delay(&b, &CFG), gap = gaps[g];
        snap_t s = mk(gap, (float)(gap * 0.015), 0, 0, 15, 0, 0, 0);
        interp_push(&b, &CFG, &s);
        CHECK(interp_delay(&b, &CFG) > before + 10, "gap %.0f: delay %.1f -> %.1f", gap, before, interp_delay(&b, &CFG));
        CHECK(interp_delay(&b, &CFG) < before + 90, "gap %.0f: delay %.1f -> %.1f", gap, before, interp_delay(&b, &CFG));
        interp_out_t o;
        interp_sample(&b, &CFG, gap / 2 + interp_delay(&b, &CFG), &o);
        CHECK(o.mode == 0 && fabs(o.pos[0] - gap * 0.0075) < 1e-3, "gap %.0f: half way at %.3f", gap, o.pos[0]);
    }
}

/* Standing: the rest repeats (300 ms apart) and the start after them are no jitter, at any gap above 150 ms; shorter
 * gaps are measured. The avatar stands until one nominal interval before the new snapshot. */
static void test_rest_gaps(void)
{
    static const struct { float vel; double gap; int idle; } K[] = {
        { 0, 300, 1 }, { 0, 151, 1 }, { 0, 149, 0 }, { 0.04f, 300, 1 }, { 0.06f, 300, 0 } };
    for (int k = 0; k < 5; k++) {
        interp_t b; walk(&b, 20, 50);
        snap_t stop = mk(50, 0.75f, 0, 0, 0, K[k].vel, 0, 0);
        interp_push(&b, &CFG, &stop);
        double avg = b.avg_gap_ms, jit = b.jitter_ms, t = 50 + K[k].gap;
        snap_t s = mk(t, 1.5f, 0, 0, 15, 0, 0, 0);
        interp_push(&b, &CFG, &s);
        CHECK((b.avg_gap_ms == avg && b.jitter_ms == jit) == K[k].idle, "case %d: estimate %.1f/%.1f -> %.1f/%.1f", k, avg, jit,
              b.avg_gap_ms, b.jitter_ms);
        interp_out_t o;
        interp_sample(&b, &CFG, t - 51 + interp_delay(&b, &CFG), &o);
        CHECK((fabsf(o.pos[0] - 0.75f) < 1e-3f) == K[k].idle, "case %d: at %.3f 51 ms before the start", k, o.pos[0]);
        interp_sample(&b, &CFG, t - 25 + interp_delay(&b, &CFG), &o);
        if (K[k].idle) CHECK(fabsf(o.pos[0] - 1.125f) < 1e-3f, "case %d: at %.3f half way into the start", k, o.pos[0]);
    }
}

/* Stopped while turning, then off again in a new direction: that was a stand, not a turn on the spot. */
static void test_stop_in_a_turn(void)
{
    interp_t b; walk(&b, 20, 50);
    snap_t stop = mk(50, 0.75f, 0, 0, 0, 0, 0, 2000), go = mk(300, 1.5f, 0, 0, 15, 0, 0, 5000);
    interp_push(&b, &CFG, &stop);
    double wanted = interp_delay(&b, &CFG);
    interp_push(&b, &CFG, &go);
    CHECK(interp_delay(&b, &CFG) == wanted, "delay %.1f -> %.1f", wanted, interp_delay(&b, &CFG));
    interp_out_t o;
    interp_sample(&b, &CFG, 240 + interp_delay(&b, &CFG), &o);
    CHECK(fabsf(o.pos[0] - 0.75f) < 1e-4f && o.heading == 2000, "slid to %.3f, heading %u", o.pos[0], o.heading);
}

/* Everything along z: a faller is moving, a drop of 21 is a teleport, the path goes down, the extrapolation stays; the heading
 * is shown in every mode. */
static void test_vertical_and_heading(void)
{
    interp_t b; interp_reset(&b);
    interp_out_t o;
    snap_t s0 = mk(0, 0, 0, 0, 0, 0, -10, 700), s1 = mk(200, 0, 0, -2, 0, 0, -10, 900);
    interp_push(&b, &CFG, &s0);
    interp_sample(&b, &CFG, 0, &o);
    CHECK(o.mode == 3 && o.heading == 700, "single: mode %d heading %u", o.mode, o.heading);
    interp_push(&b, &CFG, &s1);                          /* 200 ms, wants the maximum: 1.5 x 200 */
    interp_sample(&b, &CFG, 1e4, &o);
    CHECK(o.heading == 900 && o.pos[2] == -2, "held: heading %u z %.2f", o.heading, o.pos[2]);
    interp_reset(&b);
    interp_push(&b, &CFG, &s0); interp_push(&b, &CFG, &s1);
    interp_sample(&b, &CFG, 100 + interp_delay(&b, &CFG), &o);
    CHECK(o.mode == 0 && fabsf(o.pos[2] + 1) < 1e-3f && o.heading == 800, "half way: mode %d z %.2f heading %u", o.mode, o.pos[2], o.heading);
    snap_t far = mk(250, 0, 0, -23, 0, 0, 0, 0);
    interp_push(&b, &CFG, &far);
    CHECK(b.count == 1, "a drop of 21 is no teleport: %d", b.count);
}

/* A full ring at an idle gap takes two snapshots and drops the two oldest. */
static void test_full_ring(void)
{
    interp_t b; walk(&b, 40, 50);
    snap_t stop = mk(50, 0, 0, 0, 0, 0, 0, 0), go = mk(1050, 0.75f, 0, 0, 15, 0, 0, 0);
    interp_push(&b, &CFG, &stop); interp_push(&b, &CFG, &go);
    CHECK(b.count == INTERP_SLOTS, "count %d", b.count);
    for (int i = 1; i < b.count; i++)
        CHECK(b.s[(b.head + i) % INTERP_SLOTS].t_ms > b.s[(b.head + i - 1) % INTERP_SLOTS].t_ms, "slot %d out of order", i);
    CHECK(b.s[b.head].t_ms == -28 * 50, "oldest %.0f", b.s[b.head].t_ms);
}

/* Turning on the spot: a gap in the turn is loss (even turn); the rest after it and the start of it are not. */
static void test_turn_on_the_spot(void)
{
    static const struct { uint16_t before, last, next; int idle; } K[] = {
        { 1000, 2000, 6000, 0 }, { 1000, 2000, 2000, 1 }, { 2000, 2000, 6000, 1 } };
    for (int k = 0; k < 3; k++) {
        interp_t b; interp_reset(&b);
        for (int i = 0; i < 5; i++) {
            snap_t s = mk(i * 50, 0, 0, 0, 0, 0, 0, i < 4 ? K[k].before : K[k].last);
            interp_push(&b, &CFG, &s);
        }
        double avg = b.avg_gap_ms;
        snap_t s = mk(400, 0, 0, 0, 0, 0, 0, K[k].next);
        interp_push(&b, &CFG, &s);
        CHECK((b.avg_gap_ms == avg) == K[k].idle, "turn case %d: avg gap %.1f -> %.1f", k, avg, b.avg_gap_ms);
        interp_out_t o;
        interp_sample(&b, &CFG, 300 + interp_delay(&b, &CFG), &o);
        CHECK(o.heading == (K[k].idle ? K[k].last : 4000), "turn case %d: heading %u half way", k, o.heading);
    }
    /* the very first snapshot has none before it: taken as standing */
    interp_t b; interp_reset(&b);
    snap_t s0 = mk(0, 0, 0, 0, 0, 0, 0, 1000), s1 = mk(300, 0, 0, 0, 0, 0, 0, 3000);
    interp_push(&b, &CFG, &s0); interp_push(&b, &CFG, &s1);
    CHECK(b.avg_gap_ms == 0, "first gap measured: %.1f", b.avg_gap_ms);
}

/* Boarding a lift or a teleport starts a new path at the new place; the link's estimate stays. */
static void test_new_path_keeps_the_estimate(void)
{
    for (int k = 0; k < 3; k++) {
        interp_t b; walk(&b, 20, 120);
        double before = interp_delay(&b, &CFG);
        b.delay_ms = 100; b.sampled_ms = 0;
        snap_t s = mk(50, k == 2 ? 19.9f : k ? 20.1f : 0.5f, 0, 0, 15, 0, 0, 0);
        s.relobj = k ? 0 : 77;
        interp_push(&b, &CFG, &s);
        if (k == 2) { CHECK(b.count == 21, "19.9 units: taken as a teleport"); continue; }
        CHECK(b.count == 1, "case %d: %d snapshots kept", k, b.count);
        CHECK(interp_delay(&b, &CFG) == before && before > 170, "case %d: delay %.1f -> %.1f", k, before, interp_delay(&b, &CFG));
        interp_out_t o;
        interp_sample(&b, &CFG, 60, &o);
        CHECK(o.delay_ms == 106, "case %d: delay in use %.1f", k, o.delay_ms);   /* it stays too: no step back in time */
        CHECK(o.mode == 3 && o.pos[0] == s.pos[0] && o.relobj == s.relobj, "case %d: mode %d x %.2f relobj %d", k, o.mode, o.pos[0],
              o.relobj);
    }
}

/* The delay follows the link at 10 % of the elapsed time, both ways, and gets there. */
static void test_delay_slew(void)
{
    interp_t b; walk(&b, 40, 50);
    interp_out_t o;
    interp_sample(&b, &CFG, 0, &o);
    CHECK(fabs(o.delay_ms - 75) < 0.5, "first delay %.1f", o.delay_ms);
    b.jitter_ms = 50;                                    /* wants 175 */
    interp_sample(&b, &CFG, 100, &o);
    CHECK(fabs(o.delay_ms - 85) < 0.5, "100 ms later %.1f", o.delay_ms);
    interp_sample(&b, &CFG, 100, &o);
    CHECK(fabs(o.delay_ms - 85) < 0.5, "same frame %.1f", o.delay_ms);
    interp_sample(&b, &CFG, 2100, &o);
    CHECK(fabs(o.delay_ms - 175) < 0.5, "2 s later %.1f", o.delay_ms);
    b.jitter_ms = 0;
    interp_sample(&b, &CFG, 2200, &o);
    CHECK(fabs(o.delay_ms - 165) < 0.5, "down, 100 ms later %.1f", o.delay_ms);
}

/* The clamps, exactly: 20 ms gaps want 30 ms, 290 ms gaps 435. */
static void test_delay_clamps(void)
{
    interp_t b; walk(&b, 20, 20);
    CHECK(interp_delay(&b, &CFG) == 60, "lower clamp: %.1f", interp_delay(&b, &CFG));
    walk(&b, 20, 290);
    CHECK(interp_delay(&b, &CFG) == 300, "upper clamp: %.1f", interp_delay(&b, &CFG));
}

/* Two heartbeats in one frame: the newest counts, as one snapshot. */
static void test_same_frame(void)
{
    interp_t b; walk(&b, 5, 50);
    double avg = b.avg_gap_ms;
    snap_t s = mk(0, 0.6f, 0, 0, 15, 0, 0, 0);
    interp_push(&b, &CFG, &s);
    interp_out_t o;
    interp_sample(&b, &CFG, interp_delay(&b, &CFG), &o);
    CHECK(b.count == 5 && b.avg_gap_ms == avg && o.pos[0] == 0.6f, "count %d, avg %.1f, x %.3f", b.count, b.avg_gap_ms, o.pos[0]);
    s.vel[0] = 0;                                        /* and its velocity: a stop in the same frame */
    interp_push(&b, &CFG, &s);
    interp_sample(&b, &CFG, 1000, &o);
    CHECK(o.pos[0] == 0.6f, "a stop in the same frame ran on to %.3f", o.pos[0]);
}

static float at_speed(const interp_out_t *o) { return sqrtf(o->vel[0] * o->vel[0] + o->vel[1] * o->vel[1] + o->vel[2] * o->vel[2]); }

/* Two snapshots 50 ms apart, then a sample `ex` ms past the newest one. */
static interp_out_t extrap(snap_t a, snap_t n, double ex)
{
    interp_t b; interp_reset(&b);
    interp_push(&b, &CFG, &a);
    interp_push(&b, &CFG, &n);
    interp_out_t o;
    CHECK(interp_sample(&b, &CFG, n.t_ms + interp_delay(&b, &CFG) + ex, &o), "no sample");
    return o;
}

/* A player sliding along a wall reports a velocity into it: the guess follows the way they went, not the velocity. */
static void test_extrapolation_follows_the_path(void)
{
    /* the wall is at x = 0; real heartbeats of a walker: velocity (-9.9, 4.8), x constant */
    interp_out_t o = extrap(mk(0, 0, 0, 0, -9.9f, 4.8f, 0, 0), mk(50, 0, 0.24f, 0, -9.9f, 4.8f, 0, 0), 60);
    CHECK(o.mode == 1, "wall: mode %d", o.mode);
    CHECK(fabsf(o.pos[0]) < 1e-4f, "extrapolated %.3f into the wall", o.pos[0]);
    CHECK(fabsf(o.pos[1] - (0.24f + 4.8f * 0.06f)) < 1e-3f, "along the wall: y %.3f", o.pos[1]);
    CHECK(fabsf(o.vel[0]) < 1e-4f && fabsf(o.vel[1] - 4.8f) < 1e-3f, "wall: velocity %.2f %.2f", o.vel[0], o.vel[1]);
    CHECK(!o.reported, "a guess must not count as reported");
    /* held past the limit: the same 100 ms along the wall */
    o = extrap(mk(0, 0, 0, 0, -9.9f, 4.8f, 0, 0), mk(50, 0, 0.24f, 0, -9.9f, 4.8f, 0, 0), 400);
    CHECK(o.mode == 2 && fabsf(o.pos[0]) < 1e-4f && fabsf(o.pos[1] - 0.72f) < 1e-3f, "held: mode %d %.3f %.3f", o.mode, o.pos[0], o.pos[1]);
    CHECK(at_speed(&o) == 0 && !o.reported, "held: speed %.2f reported %d", at_speed(&o), o.reported);
    /* pushing against a wall without moving, and turning back: no guess, so the player is where they said */
    o = extrap(mk(0, 0, 0, 0, -9.9f, 0, 0, 0), mk(50, 0, 0.005f, 0, -9.9f, 4.8f, 0, 0), 60);
    CHECK(o.mode == 1 && o.pos[0] == 0 && o.pos[1] == 0.005f && at_speed(&o) == 0 && o.reported, "pushing: %.3f %.3f", o.pos[0], o.pos[1]);
    o = extrap(mk(0, 0, 0, 0, 10, 0, 0, 0), mk(50, 0.5f, 0, 0, -10, 0, 0, 0), 60);
    CHECK(o.pos[0] == 0.5f && o.reported, "turned back: x %.3f reported %d", o.pos[0], o.reported);
    /* a slow crawl (1.4 u/s, 0.07 per heartbeat) still extrapolates */
    o = extrap(mk(0, 0, 0, 0, 1.4f, 0, 0, 0), mk(50, 0.07f, 0, 0, 1.4f, 0, 0, 0), 60);
    CHECK(fabsf(o.pos[0] - (0.07f + 1.4f * 0.06f)) < 1e-3f && !o.reported, "crawl: x %.3f reported %d", o.pos[0], o.reported);
    /* the velocity points off the step on one level axis: still along the whole step, (0.3, 0.4) x 3.4 / 0.25 */
    o = extrap(mk(0, 0, 0, 0, -2, 10, 0, 0), mk(50, 0.3f, 0.4f, 0, -2, 10, 0, 0), 60);
    CHECK(fabsf(o.vel[0] - 4.08f) < 1e-3f && fabsf(o.vel[1] - 5.44f) < 1e-3f, "along the step: %.3f %.3f", o.vel[0], o.vel[1]);
    /* jitter: two heartbeats 1 ms apart; the speed is the sender's, not step / gap */
    o = extrap(mk(0, 0, 0, 0, 8, 0, 0, 0), mk(1, 0.4f, 0, 0, 8, 0, 0, 0), 60);
    CHECK(fabsf(o.pos[0] - 0.88f) < 1e-3f, "1 ms apart: x %.3f", o.pos[0]);
    /* the shortest step that shows a direction */
    o = extrap(mk(0, 0, 0, 0, 8, 0, 0, 0), mk(50, 0.009f, 0, 0, 8, 0, 0, 0), 60);
    CHECK(o.pos[0] == 0.009f && o.reported, "step 0.009: x %.3f", o.pos[0]);
    o = extrap(mk(0, 0, 0, 0, 8, 0, 0, 0), mk(50, 0.012f, 0, 0, 8, 0, 0, 0), 60);
    CHECK(fabsf(o.pos[0] - 0.492f) < 1e-3f && !o.reported, "step 0.012: x %.3f", o.pos[0]);
    /* on a lift the same */
    snap_t l0 = mk(0, 0, 0, 0, 8, 0, 0, 0), l1 = mk(50, 0.4f, 0, 0, 8, 0, 0, 0);
    l0.relobj = l1.relobj = 7;
    o = extrap(l0, l1, 60);
    CHECK(o.relobj == 7 && fabsf(o.pos[0] - 0.88f) < 1e-3f, "on a lift: x %.3f", o.pos[0]);
    /* round a corner with a full ring: the step before the newest, wherever the ring's head is */
    interp_t r; interp_reset(&r);
    for (int i = 0; i < 40; i++) {
        snap_t w = mk(i * 50, 0.5f * (i < 39 ? i : 38), i < 39 ? 0 : 0.5f, 0, i < 39 ? 10 : 0, i < 39 ? 0 : 10, 0, 0);
        interp_push(&r, &CFG, &w);
    }
    interp_sample(&r, &CFG, 39 * 50 + 60 + interp_delay(&r, &CFG), &o);
    CHECK(r.count == INTERP_SLOTS && o.pos[0] == 19 && fabsf(o.pos[1] - 1.1f) < 1e-3f, "full ring: %.3f %.3f", o.pos[0], o.pos[1]);
    /* round a corner: the last step counts, not the one before it */
    interp_t b; interp_reset(&b);
    snap_t s[3] = { mk(0, 0, 0, 0, 10, 0, 0, 0), mk(50, 0.5f, 0, 0, 10, 0, 0, 0), mk(100, 0.5f, 0.5f, 0, 0, 10, 0, 0) };
    for (int i = 0; i < 3; i++) interp_push(&b, &CFG, &s[i]);
    interp_sample(&b, &CFG, 160 + interp_delay(&b, &CFG), &o);
    CHECK(o.mode == 1 && o.pos[0] == 0.5f && fabsf(o.pos[1] - 1.1f) < 1e-3f, "corner: %.3f %.3f", o.pos[0], o.pos[1]);
}

/* The floor under a falling player is unknown: they stay where they last were; a rise, a slope and stairs go on. */
static void test_no_extrapolation_while_falling(void)
{
    interp_out_t o = extrap(mk(0, 0, 0, 10, 8, 0, -10.4f, 0), mk(50, 0.4f, 0, 9.4f, 8, 0, -12, 0), 60);
    CHECK(o.mode == 1 && o.pos[0] == 0.4f && o.pos[2] == 9.4f && at_speed(&o) == 0 && o.reported, "fell on: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(mk(0, 0, 0, 10, 8, 0, 10, 0), mk(50, 0.4f, 0, 10.5f, 8, 0, 10, 0), 60);
    CHECK(fabsf(o.pos[0] - 0.88f) < 1e-3f && fabsf(o.pos[2] - 11.1f) < 1e-3f && !o.reported, "rise: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(mk(0, 0, 0, 10, 0, 0, 5, 0), mk(50, 0, 0, 10.25f, 0, 0, 5, 0), 60);
    CHECK(fabsf(o.pos[2] - 10.55f) < 1e-3f && !o.reported, "straight up a ladder: z %.3f reported %d", o.pos[2], o.reported);
    /* landed: on at full speed along the floor, not further down; walked off an edge: the fall has begun */
    o = extrap(mk(0, 0, 0, 10, 8, 0, -12, 0), mk(50, 0.4f, 0, 9.4f, 8, 0, 0, 0), 60);
    CHECK(fabsf(o.pos[0] - 0.88f) < 1e-3f && o.pos[2] == 9.4f, "landed: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(mk(0, 0, 0, 10, 8, 0, 0, 0), mk(50, 0.4f, 0, 9.96f, 8, 0, -4.1f, 0), 60);
    CHECK(o.pos[0] == 0.4f && o.pos[2] == 9.96f, "off an edge: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(mk(0, 0, 0, 10, 11, 0, -2.75f, 0), mk(50, 0.55f, 0, 9.8625f, 11, 0, -2.75f, 0), 60);
    CHECK(fabsf(o.pos[0] - 1.21f) < 1e-3f && fabsf(o.pos[2] - 9.6975f) < 1e-3f, "run down a 1:4 slope: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(mk(0, 0, 0, 10, 0, 0, -3.9f, 0), mk(50, 0, 0, 9.805f, 0, 0, -3.9f, 0), 60);
    CHECK(fabsf(o.pos[2] - 9.571f) < 1e-3f, "down a ladder: %.3f", o.pos[2]);
    /* past the top of a jump: the step still goes up, the velocity doesn't */
    o = extrap(mk(0, 0, 0, 10, 8, 0, 1, 0), mk(50, 0.4f, 0, 10.02f, 8, 0, -0.6f, 0), 60);
    CHECK(o.pos[2] == 10.02f && fabsf(o.pos[0] - 0.88f) < 1e-3f, "jump top: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(mk(0, 0, 0, 10, 8, 0, -1.5f, 0), mk(50, 0.4f, 0, 9.925f, 8, 0, -1.5f, 0), 60);
    CHECK(o.pos[0] > 0.85f && o.pos[2] < 9.85f, "slope: %.3f %.3f", o.pos[0], o.pos[2]);
}

/* reported = a place the sender was at: what the avatar may be put at although its body doesn't fit there. */
static void test_reported(void)
{
    interp_t b; interp_reset(&b);
    interp_out_t o;
    snap_t s = mk(1000, 1, 2, 3, 5, 0, 0, 0);
    interp_push(&b, &CFG, &s);
    CHECK(interp_sample(&b, &CFG, 1000, &o) && o.mode == 3 && o.reported, "single: mode %d reported %d", o.mode, o.reported);
    s = mk(1050, 1.25f, 2, 3, 5, 0, 0, 0);
    interp_push(&b, &CFG, &s);
    interp_sample(&b, &CFG, 1000, &o);
    CHECK(o.mode == 3 && o.reported && o.pos[0] == 1, "before the first: mode %d reported %d", o.mode, o.reported);
    interp_sample(&b, &CFG, 1025 + interp_delay(&b, &CFG), &o);
    CHECK(o.mode == 0 && o.reported, "between two: mode %d reported %d", o.mode, o.reported);
    /* at rest the last place stays a reported one, however long ago */
    s = mk(1100, 1.4f, 2, 3, 0, 0, 0, 0);
    interp_push(&b, &CFG, &s);
    interp_sample(&b, &CFG, 1150 + interp_delay(&b, &CFG), &o);
    CHECK(o.mode == 1 && o.reported && o.pos[0] == 1.4f, "at rest: mode %d reported %d", o.mode, o.reported);
    interp_sample(&b, &CFG, 9000, &o);
    CHECK(o.mode == 2 && o.reported && o.pos[0] == 1.4f, "long at rest: mode %d reported %d", o.mode, o.reported);
}

static void test_place_refused(void)
{
    CHECK(place_refused(1, 0, 0.016f), "one frame of a crawl must be placed");
    CHECK(!place_refused(1, 0, 0.005f), "the warp worked");
    CHECK(!place_refused(0, 0, 5.0f), "a guess must not be placed");
    CHECK(!place_refused(1, 7, 5.0f), "on a lift the target is relative");
}

int main(void)
{
    test_extrapolation_follows_the_path();
    test_no_extrapolation_while_falling();
    test_reported();
    test_place_refused();
    test_loss_does_not_freeze();
    test_moving_gap();
    test_rest_gaps();
    test_turn_on_the_spot();
    test_stop_in_a_turn();
    test_vertical_and_heading();
    test_full_ring();
    test_new_path_keeps_the_estimate();
    test_delay_slew();
    test_delay_clamps();
    test_same_frame();
    test_steady_walk();
    test_idle_then_move();
    test_teleport_snaps();
    test_heading_wrap();
    test_extrapolation_cap();
    test_delay_bounds();
    printf(fails ? "%d FAILED\n" : "ALL OK\n", fails);
    return fails != 0;
}
