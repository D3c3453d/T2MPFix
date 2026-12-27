/* Host-side tests for interp.c: gcc -O1 -I../src test_interp.c ../src/interp.c -lm && ./a.out */
#include "interp.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static const interp_cfg_t CFG = { 60, 300, 50, 100, 20.0f };

static snap_t mk(double t, float x, float y, float z, float vx, float vy, float vz, uint16_t h)
{
    snap_t s = { t, { x, y, z }, { vx, vy, vz }, h, 0, 0, 0 };
    return s;
}

static snap_t with_mode(snap_t s, int mode) { s.mode = (uint8_t)mode; return s; }

#define SLOW60 0.0456f   /* 60 ms past the newest snapshot on the ground = 45.6 ms of way: slowing by 1 / 125 ms, */
#define LEFT60 0.52f     /* to 0.52 of the speed */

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
    CHECK(fabsf(o.pos[0] - (3.0f + 0.9f)) < 1e-3f, "held at %.3f, want 3.9", o.pos[0]);   /* 60 ms of way in 100 ms of slowing down */
    CHECK(o.vel[0] == 0, "held avatar still has velocity");
    static const struct { double ex; int mode; float x, v; } K[] = { { 50, 1, 3.6f, 9 }, { 99, 1, 3.89694f, 3.12f }, { 101, 2, 3.9f, 0 } };
    for (int k = 0; k < 3; k++) {
        interp_reset(&b);
        for (int i = 0; i < 5; i++) { snap_t s = mk(i * 50, (float)(i * 0.75), 0, 0, 15, 0, 0, 0); interp_push(&b, &CFG, &s); }
        interp_sample(&b, &CFG, 200 + interp_delay(&b, &CFG) + K[k].ex, &o);
        CHECK(o.mode == K[k].mode && fabsf(o.pos[0] - K[k].x) < 1e-4f && fabsf(o.vel[0] - K[k].v) < 1e-3f, "%.0f ms past the newest: mode %d x %.3f v %.1f",
              K[k].ex, o.mode, o.pos[0], o.vel[0]);
    }
}

/* max_extrap_ms = 0 in the ini: no guess at all, on the ground or in the air. */
static void test_no_extrapolation(void)
{
    const interp_cfg_t c = { 60, 300, 50, 0, 20.0f };
    for (int mode = 0; mode <= 6; mode += 6) {
        interp_t b; interp_reset(&b);
        for (int i = 0; i < 3; i++) {
            snap_t s = mk(i * 50, i * 0.4f, 0, 5, 8, 0, 0, 0);
            s.mode = (uint8_t)mode;
            interp_push(&b, &c, &s);
        }
        interp_out_t o;
        interp_sample(&b, &c, 130 + interp_delay(&b, &c), &o);
        CHECK(o.mode == 2 && o.pos[0] == 0.8f && o.pos[2] == 5 && o.reported, "mode %d: %d x %.3f z %.3f", mode, o.mode, o.pos[0], o.pos[2]);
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
 * and goes back by no more than a guess was wrong. */
static void test_loss_does_not_freeze(void)
{
    for (int loss = 0; loss <= 30; loss += 10) {
        interp_t b; interp_reset(&b);
        srand(7 + loss);
        double at_ms[400], arrived = 0, last_x = 0, back = 0, sum = 0;
        int frozen = 0, frames = 0, n = 0;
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
            if (now > 500) back = fmax(back, last_x - o.pos[0]);
            if (now > 2000) { frames++; sum += o.delay_ms; frozen += o.pos[0] - last_x < 0.2 * 0.15; }
            last_x = o.pos[0];
        }
        CHECK(frozen * 100 < frames * 2, "%d %% loss: %d of %d moving frames frozen", loss, frozen, frames);
        CHECK(back < 0.25, "%d %% loss: the avatar went back by %.3f", loss, back);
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

/* Stopped while turning, then off again in a new direction, or the same though the rate still shows the turn: that was a stand,
 * not a turn on the spot. */
static void test_stop_in_a_turn(void)
{
    for (int k = 0; k < 2; k++) {
        interp_t b; walk(&b, 20, 50);
        snap_t stop = mk(50, 0.75f, 0, 0, 0, 0, 0, 2000), go = mk(300, 1.5f, 0, 0, 15, 0, 0, k ? 2000 : 5000);
        stop.turn = k ? 6000 : 0;
        go.seq = 1;
        interp_push(&b, &CFG, &stop);
        double wanted = interp_delay(&b, &CFG);
        interp_push(&b, &CFG, &go);
        CHECK(interp_delay(&b, &CFG) == wanted, "case %d: delay %.1f -> %.1f", k, wanted, interp_delay(&b, &CFG));
        interp_out_t o;
        interp_sample(&b, &CFG, 240 + interp_delay(&b, &CFG), &o);
        CHECK(fabsf(o.pos[0] - 0.75f) < 1e-4f && o.heading == 2000, "case %d: slid to %.3f, heading %u", k, o.pos[0], o.heading);
    }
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

/* Turning on the spot: a gap in the turn is loss (even turn); the rest after it and the start of it are not. Nor is a turn that was
 * over (rate 0), though its last heartbeats came in one frame: the next turn must not start early and creep through the stand. But if
 * so many heartbeats are missing in the gap (200 ms) that the player must have been turning for nearly all of it, it was no stand. */
static void test_turn_on_the_spot(void)
{
    static const struct { uint16_t before, last, next; int16_t turn; int seqs, idle; } K[] = {
        { 1000, 2000, 6000, 6000, 1, 0 }, { 1000, 2000, 2000, 6000, 1, 1 }, { 2000, 2000, 6000, 0, 1, 1 }, { 1000, 2000, 6000, 0, 1, 1 },
        { 2000, 2000, 6000, 1, 1, 0 }, { 6000, 5000, 3000, -6000, 1, 0 }, { 6000, 5000, 3000, -1, 1, 0 }, { 2000, 2000, 6000, 256, 1, 0 },
        { 2000, 2000, 6000, 0, 2, 1 }, { 2000, 2000, 6000, 0, 3, 0 }, { 1000, 2000, 6000, 0, 4, 0 }, { 1000, 2000, 2000, 0, 4, 1 } };
    for (int k = 0; k < 12; k++) {
        interp_t b; interp_reset(&b);
        for (int i = 0; i < 5; i++) {
            snap_t s = mk(i * 50, 0, 0, 0, 0, 0, 0, i < 4 ? K[k].before : K[k].last);
            s.turn = i < 4 ? 0 : K[k].turn;
            s.seq = (uint16_t)(65531 + i);
            interp_push(&b, &CFG, &s);
        }
        double avg = b.avg_gap_ms;
        snap_t s = mk(400, 0, 0, 0, 0, 0, 0, K[k].next);
        s.seq = (uint16_t)(65535 + K[k].seqs);
        interp_push(&b, &CFG, &s);
        CHECK((b.avg_gap_ms == avg) == K[k].idle, "turn case %d: avg gap %.1f -> %.1f", k, avg, b.avg_gap_ms);
        interp_out_t o;
        interp_sample(&b, &CFG, 300 + interp_delay(&b, &CFG), &o);
        CHECK(o.heading == (K[k].idle ? K[k].last : (K[k].last + K[k].next) / 2), "turn case %d: heading %u half way", k, o.heading);
    }
    /* the edges: a heartbeat every 75 ms (1.5 nominal gaps) is still turning, a hair more isn't, nor on a lift, where a player who stands
     * sends as often; the least new heading is one; a turn into a walk; a stand that ends in a turn; a long outage; a seq that restarts */
    static const struct { double gap; uint16_t next; int16_t turn, then; int seqs; float vel; int lift, idle; double nominal; } E[] = {
        { 225, 6000, 0, 0, 3, 0, 0, 0, 50 }, { 226, 6000, 0, 0, 3, 0, 0, 1, 50 }, { 200, 2001, 6000, 0, 1, 0, 0, 0, 50 },
        { 200, 6000, 6000, 0, 1, 11, 0, 0, 50 }, { 150, 2000, 0, 0, 1, 0, 0, 0, 50 }, { 300, 6000, 0, 6000, 1, 0, 0, 1, 50 },
        { 400, 6000, 0, 0, 8, 11, 0, 0, 50 }, { 15000, 6000, 0, 0, 300, 0, 0, 0, 50 }, { 400, 6000, 0, 6000, 8, 0, 77, 1, 50 },
        { 400, 6000, 6000, 6000, 8, 0, 77, 0, 50 }, { 10000, 6000, 0, 6000, -4960, 0, 0, 1, 50 }, { 600, 6000, 0, 0, 5, 0, 0, 0, 100 },
        { 300, 6000, 0, 6000, 6, 0, 0, 0, 50 } };
    for (int k = 0; k < 13; k++) {
        interp_t b; walk(&b, 20, 50);
        interp_cfg_t cfg = CFG;
        cfg.nominal_gap_ms = E[k].nominal;
        snap_t last = mk(50, 0, 0, 0, 0, 0, 0, 2000), s = mk(50 + E[k].gap, 0, 0, 0, E[k].vel, 0, 0, E[k].next);
        last.turn = E[k].turn; s.turn = E[k].then; last.seq = 5000; s.seq = (uint16_t)(5000 + E[k].seqs);
        last.relobj = s.relobj = E[k].lift;
        interp_push(&b, &cfg, &last);
        double avg = b.avg_gap_ms;
        interp_push(&b, &cfg, &s);
        CHECK((b.avg_gap_ms == avg) == E[k].idle, "edge %d: avg gap %.1f -> %.1f", k, avg, b.avg_gap_ms);
    }
    /* the very first snapshot, not turning: taken as standing */
    interp_t b; interp_reset(&b);
    snap_t s0 = mk(0, 0, 0, 0, 0, 0, 0, 1000), s1 = mk(300, 0, 0, 0, 0, 0, 0, 3000);
    interp_push(&b, &CFG, &s0); interp_push(&b, &CFG, &s1);
    CHECK(b.avg_gap_ms == 0, "first gap measured: %.1f", b.avg_gap_ms);
}

/* A walker stops and turns; the stop came in the same frame as the turn's first heartbeats, so the ring has only the newest: at rest,
 * already turned (refine item 5e; recorded: 296 ms, 43 degrees each). The turn goes on through the gap, evenly, and the gap counts for
 * the delay. The avatar doesn't leave its place. The rate alone says so here (the seqs, 6 on in the recorded one, would too); with rate 0
 * it was a stop: test_stop_in_a_turn. */
static void test_turn_hidden_in_a_batch(void)
{
    static const int16_t RATE[] = { -6000, -1475, 6000 };
    for (int k = 0; k < 3; k++) {
        int dir = RATE[k] < 0 ? -1 : 1;
        interp_t b; walk(&b, 20, 50);
        snap_t last = mk(200, 0.75f, 0, 0, 0, 0, 0, (uint16_t)(dir * 7900)), s = mk(500, 0.75f, 0, 0, 0, 0, 0, (uint16_t)(dir * 15900));
        last.seq = 5; last.turn = RATE[k];
        s.seq = 6; s.turn = (int16_t)(dir * 6000);
        interp_push(&b, &CFG, &last);
        double avg = b.avg_gap_ms;
        interp_push(&b, &CFG, &s);
        CHECK(b.avg_gap_ms > avg, "rate %d: the gap doesn't count: %.1f -> %.1f", RATE[k], avg, b.avg_gap_ms);
        for (int q = 1; q < 4; q++) {
            interp_out_t o;
            interp_sample(&b, &CFG, 200 + 75 * q + interp_delay(&b, &CFG), &o);
            CHECK(o.heading == (uint16_t)(dir * (7900 + 2000 * q)), "rate %d, %d/4 of the gap: heading %u", RATE[k], q, o.heading);
            CHECK(fabsf(o.pos[0] - 0.75f) < 1e-4f, "rate %d: slid to %.3f", RATE[k], o.pos[0]);
        }
    }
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
    CHECK(fabsf(o.pos[1] - (0.24f + 4.8f * SLOW60)) < 1e-3f, "along the wall: y %.3f", o.pos[1]);
    CHECK(fabsf(o.vel[0]) < 1e-4f && fabsf(o.vel[1] - 4.8f * LEFT60) < 1e-3f, "wall: velocity %.2f %.2f", o.vel[0], o.vel[1]);
    CHECK(!o.reported, "a guess must not count as reported");
    /* held past the limit: slowed down over 100 ms along the wall */
    o = extrap(mk(0, 0, 0, 0, -9.9f, 4.8f, 0, 0), mk(50, 0, 0.24f, 0, -9.9f, 4.8f, 0, 0), 400);
    CHECK(o.mode == 2 && fabsf(o.pos[0]) < 1e-4f && fabsf(o.pos[1] - 0.528f) < 1e-3f, "held: mode %d %.3f %.3f", o.mode, o.pos[0], o.pos[1]);
    CHECK(at_speed(&o) == 0 && !o.reported, "held: speed %.2f reported %d", at_speed(&o), o.reported);
    /* pushing against a wall without moving, and turning back: no guess, so the player is where they said */
    o = extrap(mk(0, 0, 0, 0, -9.9f, 0, 0, 0), mk(50, 0, 0.005f, 0, -9.9f, 4.8f, 0, 0), 60);
    CHECK(o.mode == 1 && o.pos[0] == 0 && o.pos[1] == 0.005f && at_speed(&o) == 0 && o.reported, "pushing: %.3f %.3f", o.pos[0], o.pos[1]);
    o = extrap(mk(0, 0, 0, 0, 10, 0, 0, 0), mk(50, 0.5f, 0, 0, -10, 0, 0, 0), 60);
    CHECK(o.pos[0] == 0.5f && o.reported, "turned back: x %.3f reported %d", o.pos[0], o.reported);
    /* a slow crawl (1.4 u/s, 0.07 per heartbeat) still extrapolates */
    o = extrap(mk(0, 0, 0, 0, 1.4f, 0, 0, 0), mk(50, 0.07f, 0, 0, 1.4f, 0, 0, 0), 60);
    CHECK(fabsf(o.pos[0] - (0.07f + 1.4f * SLOW60)) < 1e-3f && !o.reported, "crawl: x %.3f reported %d", o.pos[0], o.reported);
    /* the velocity points off the step on one level axis: still along the whole step, (0.3, 0.4) x 3.4 / 0.25, slowed to 0.52 */
    o = extrap(mk(0, 0, 0, 0, -2, 10, 0, 0), mk(50, 0.3f, 0.4f, 0, -2, 10, 0, 0), 60);
    CHECK(fabsf(o.vel[0] - 4.08f * LEFT60) < 1e-3f && fabsf(o.vel[1] - 5.44f * LEFT60) < 1e-3f, "along the step: %.3f %.3f", o.vel[0], o.vel[1]);
    /* jitter: two heartbeats 1 ms apart; the speed is the sender's, not step / gap */
    o = extrap(mk(0, 0, 0, 0, 8, 0, 0, 0), mk(1, 0.4f, 0, 0, 8, 0, 0, 0), 60);
    CHECK(fabsf(o.pos[0] - (0.4f + 8 * SLOW60)) < 1e-3f, "1 ms apart: x %.3f", o.pos[0]);
    /* the shortest step that shows a direction */
    o = extrap(mk(0, 0, 0, 0, 8, 0, 0, 0), mk(50, 0.009f, 0, 0, 8, 0, 0, 0), 60);
    CHECK(o.pos[0] == 0.009f && o.reported, "step 0.009: x %.3f", o.pos[0]);
    o = extrap(mk(0, 0, 0, 0, 8, 0, 0, 0), mk(50, 0.012f, 0, 0, 8, 0, 0, 0), 60);
    CHECK(fabsf(o.pos[0] - (0.012f + 8 * SLOW60)) < 1e-3f && !o.reported, "step 0.012: x %.3f", o.pos[0]);
    /* on a lift the same */
    snap_t l0 = mk(0, 0, 0, 0, 8, 0, 0, 0), l1 = mk(50, 0.4f, 0, 0, 8, 0, 0, 0);
    l0.relobj = l1.relobj = 7;
    o = extrap(l0, l1, 60);
    CHECK(o.relobj == 7 && fabsf(o.pos[0] - (0.4f + 8 * SLOW60)) < 1e-3f, "on a lift: x %.3f", o.pos[0]);
    /* round a corner with a full ring: the step before the newest, wherever the ring's head is */
    interp_t r; interp_reset(&r);
    for (int i = 0; i < 40; i++) {
        snap_t w = mk(i * 50, 0.5f * (i < 39 ? i : 38), i < 39 ? 0 : 0.5f, 0, i < 39 ? 10 : 0, i < 39 ? 0 : 10, 0, 0);
        interp_push(&r, &CFG, &w);
    }
    interp_sample(&r, &CFG, 39 * 50 + 60 + interp_delay(&r, &CFG), &o);
    CHECK(r.count == INTERP_SLOTS && o.pos[0] == 19 && fabsf(o.pos[1] - (0.5f + 10 * SLOW60)) < 1e-3f, "full ring: %.3f %.3f", o.pos[0], o.pos[1]);
    /* round a corner: the last step counts, not the one before it */
    interp_t b; interp_reset(&b);
    snap_t s[3] = { mk(0, 0, 0, 0, 10, 0, 0, 0), mk(50, 0.5f, 0, 0, 10, 0, 0, 0), mk(100, 0.5f, 0.5f, 0, 0, 10, 0, 0) };
    for (int i = 0; i < 3; i++) interp_push(&b, &CFG, &s[i]);
    interp_sample(&b, &CFG, 160 + interp_delay(&b, &CFG), &o);
    CHECK(o.mode == 1 && o.pos[0] == 0.5f && fabsf(o.pos[1] - (0.5f + 10 * SLOW60)) < 1e-3f, "corner: %.3f %.3f", o.pos[0], o.pos[1]);
}

/* A fall off an edge ends nobody knows where: they stay where they last were; stairs, slopes and ladders go on, slowing down. */
static void test_extrapolation_up_and_down(void)
{
    interp_out_t o = extrap(mk(0, 0, 0, 10, 8, 0, -10.4f, 0), mk(50, 0.4f, 0, 9.4f, 8, 0, -12, 0), 60);
    CHECK(o.mode == 1 && o.pos[0] == 0.4f && o.pos[2] == 9.4f && at_speed(&o) == 0 && o.reported, "fell on: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(mk(0, 0, 0, 10, 8, 0, 10, 0), mk(50, 0.4f, 0, 10.5f, 8, 0, 10, 0), 60);
    CHECK(fabsf(o.pos[0] - (0.4f + 8 * SLOW60)) < 1e-3f && fabsf(o.pos[2] - (10.5f + 10 * SLOW60)) < 1e-3f && !o.reported, "rise: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(with_mode(mk(0, 0, 0, 10, 0, 0, 5, 0), 3), with_mode(mk(50, 0, 0, 10.25f, 0, 0, 5, 0), 3), 60);
    CHECK(fabsf(o.pos[2] - (10.25f + 5 * SLOW60)) < 1e-3f && !o.reported, "straight up a ladder: z %.3f reported %d", o.pos[2], o.reported);
    /* landed: on along the floor, not further down; walked off an edge: the fall has begun */
    o = extrap(mk(0, 0, 0, 10, 8, 0, -12, 0), mk(50, 0.4f, 0, 9.4f, 8, 0, 0, 0), 60);
    CHECK(fabsf(o.pos[0] - (0.4f + 8 * SLOW60)) < 1e-3f && o.pos[2] == 9.4f, "landed: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(mk(0, 0, 0, 10, 8, 0, 0, 0), mk(50, 0.4f, 0, 9.96f, 8, 0, -4.1f, 0), 60);
    CHECK(o.pos[0] == 0.4f && o.pos[2] == 9.96f, "off an edge: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(mk(0, 0, 0, 10, 11, 0, -2.75f, 0), mk(50, 0.55f, 0, 9.8625f, 11, 0, -2.75f, 0), 60);
    CHECK(fabsf(o.pos[0] - (0.55f + 11 * SLOW60)) < 1e-3f && fabsf(o.pos[2] - (9.8625f - 2.75f * SLOW60)) < 1e-3f, "run down a 1:4 slope: %.3f %.3f",
          o.pos[0], o.pos[2]);
    o = extrap(mk(0, 0, 0, 10, 8, 0, -3.5f, 0), mk(50, 0.4f, 0, 9.83f, 8, 0, -3.5f, 0), 60);
    CHECK(o.pos[0] > 0.7f && !o.reported, "steep slope: x %.3f", o.pos[0]);
    o = extrap(with_mode(mk(0, 0, 0, 10, 0, 0, -3.9f, 0), 3), with_mode(mk(50, 0, 0, 9.805f, 0, 0, -3.9f, 0), 3), 60);
    CHECK(fabsf(o.pos[2] - (9.805f - 3.9f * SLOW60)) < 1e-3f, "down a ladder: %.3f", o.pos[2]);
    o = extrap(with_mode(mk(0, 0, 0, 10, 0, 0, -12, 0), 7), with_mode(mk(50, 0, 0, 9.4f, 0, 0, -12, 0), 7), 60);
    CHECK(o.pos[2] == 9.4f && o.reported, "a falling body: %.3f", o.pos[2]);
    /* the step still goes up, the velocity doesn't: level */
    o = extrap(mk(0, 0, 0, 10, 8, 0, 1, 0), mk(50, 0.4f, 0, 10.02f, 8, 0, -0.6f, 0), 60);
    CHECK(o.pos[2] == 10.02f && fabsf(o.pos[0] - (0.4f + 8 * SLOW60)) < 1e-3f, "top of a rise: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(mk(0, 0, 0, 10, 8, 0, -1.5f, 0), mk(50, 0.4f, 0, 9.925f, 8, 0, -1.5f, 0), 60);
    CHECK(fabsf(o.pos[0] - (0.4f + 8 * SLOW60)) < 1e-3f && fabsf(o.pos[2] - (9.925f - 1.5f * SLOW60)) < 1e-3f, "slope: %.3f %.3f", o.pos[0], o.pos[2]);
}

/* A real jump (13.4 u/s up, gravity 32): in the air for 0.8375 s, top 2.806 at 0.41875 s. Here it leaves the ground (z 0) at
 * x = 0 at 8 u/s along x: where the player is at time s (they run on the ground before and after). */
#define UP 13.4f
static float jump_z(float s) { float z = UP * s - 16 * s * s; return s > 0 && z > 0 ? z : 0; }
static snap_t jump(double t_ms, float s, float vx)
{
    int air = s > 0 && UP * s - 16 * s * s > 0;
    return with_mode(mk(t_ms, vx * s, 0, jump_z(s), vx, 0, air ? UP - 32 * s : 0, 0), air ? 6 : 0);
}

/* The sample at share t of the way between two snapshots. */
static interp_out_t between(snap_t a, snap_t n, double t)
{
    interp_t b; interp_reset(&b);
    interp_push(&b, &CFG, &a);
    interp_push(&b, &CFG, &n);
    interp_out_t o;
    CHECK(interp_sample(&b, &CFG, a.t_ms + (n.t_ms - a.t_ms) * t + interp_delay(&b, &CFG), &o) && o.mode == 0, "t %.2f: mode %d", t, o.mode);
    return o;
}

/* A gap that hides a part of a jump: the avatar keeps to the arc, whatever the receive times say about the gap. */
static void test_jump_inside_a_gap(void)
{
    static const float J[][2] = { { -0.2f, 0.3f }, { -0.2f, 0.7f }, { 0.3f, 1.1f }, { 0.6f, 1.0f }, { 0.1f, 0.7f }, { 0.5f, 0.8f }, { 0.1f, 0.3f } };
    for (unsigned k = 0; k < sizeof J / sizeof *J; k++)
        for (int jitter = -90; jitter <= 90; jitter += 45) {
            float s0 = J[k][0], s1 = J[k][1];
            snap_t a = jump(1000, s0, 8), n = jump(1000 + (s1 - s0) * 1000 + jitter, s1, 8);
            for (double t = 0.02; t < 1; t += 0.02) {
                interp_out_t o = between(a, n, t);
                CHECK(fabsf(o.pos[2] - jump_z(o.pos[0] / 8)) < 0.01f, "jump %.1f..%.1f %+d ms: z %.3f at x %.3f, want %.3f", s0, s1, jitter,
                      o.pos[2], o.pos[0], jump_z(o.pos[0] / 8));
                float off = fabsf(o.pos[2] - (a.pos[2] + (n.pos[2] - a.pos[2]) * (float)t));
                CHECK(o.reported == (off <= 0.01f) || fabsf(off - 0.01f) < 1e-3f, "%.3f off the line: reported %d", off, o.reported);
                /* the same jump along a diagonal */
                snap_t da = a, dn = n;
                da.pos[1] = da.pos[0] *= 0.6f; dn.pos[1] = dn.pos[0] *= 0.6f; da.vel[1] = da.vel[0] *= 0.6f; dn.vel[1] = dn.vel[0] *= 0.6f;
                interp_out_t q = between(da, dn, t);
                CHECK(fabsf(q.pos[2] - o.pos[2]) < 0.002f, "diagonal: z %.3f, along x %.3f", q.pos[2], o.pos[2]);
            }
        }
    /* straight up: no way, so the time in the air is the gap's */
    snap_t a = jump(1000, 0.2f, 0), n = jump(1500, 0.7f, 0), g = jump(1900, 1.1f, 0), g0 = jump(600, -0.2f, 0);
    for (double t = 0.02; t < 1; t += 0.02) {
        interp_out_t o = between(a, g, t);
        CHECK(fabsf(o.pos[2] - jump_z(0.2f + 0.9f * (float)t)) < 0.01f, "straight up, landing: t %.2f z %.3f", t, o.pos[2]);
        o = between(g0, n, t);                          /* g0 stands: the ring retimes it to 50 ms before n */
        CHECK(o.pos[2] == 0 || t > 0.9, "a stand before a jump: t %.2f z %.3f", t, o.pos[2]);
    }
}

/* Jumps and falls whose two ends aren't level. */
static void test_flight_between_heights(void)
{
    /* onto a crate, z 2: down on it at 0.643 s, not through its side at the way up nor below its top after that */
    float land = (UP + sqrtf(UP * UP - 128)) / 32;
    snap_t a = jump(1000, 0.3f, 8), n = mk(1500, 6.4f, 0, 2, 8, 0, 0, 0);
    for (double t = 0.02; t < 1; t += 0.02) {
        interp_out_t o = between(a, n, t);
        float s = o.pos[0] / 8, want = s < land ? jump_z(s) : 2;
        CHECK(fabsf(o.pos[2] - want) < 0.01f, "onto a crate: z %.3f at %.3f s, want %.3f", o.pos[2], s, want);
    }
    /* up a wall no jump reaches: no step at either end */
    a = jump(1000, 0.05f, 8); n = mk(1500, 4.4f, 0, 6, 8, 0, 0, 0);
    float last = a.pos[2];
    for (double t = 0.01; t < 1; t += 0.01) {
        interp_out_t o = between(a, n, t);
        CHECK(fabsf(o.pos[2] - last) < 0.2f, "up a wall: from %.3f to %.3f", last, o.pos[2]);
        last = o.pos[2];
    }
    CHECK(fabsf(last - 6) < 0.2f, "up a wall: ends at %.3f", last);
    /* off an edge at x = 1.6, 0.2 s after a: the mode stays 0 (or 1, crouched) */
    for (int mode = 0; mode <= 1; mode++) {
        a = with_mode(mk(1000, 0, 0, 10, 8, 0, 0, 0), mode);
        n = with_mode(mk(1600, 4.8f, 0, 10 - 2.56f, 8, 0, -12.8f, 0), mode);
        for (double t = 0.02; t < 1; t += 0.02) {
            interp_out_t o = between(a, n, t);
            float s = o.pos[0] / 8 - 0.2f, want = s > 0 ? 10 - 16 * s * s : 10;
            CHECK(fabsf(o.pos[2] - want) < 0.02f, "off an edge, mode %d: z %.3f at x %.3f, want %.3f", mode, o.pos[2], o.pos[0], want);
        }
    }
}

/* Flights that don't fit their two ends: no step at either end, and never far above both. */
static void test_flights_that_do_not_fit(void)
{
    static const struct { const char *what; snap_t a, n; float top; } K[] = {
        { "off an edge against a wall", { 1000, { 0, 0, 10 }, { 8, 0, 0 }, 0, 0, 0 }, { 1500, { 0.4f, 0, 7.44f }, { 8, 0, -12.8f }, 0, 0, 0 }, 0.01f },
        { "two jumps, the second from higher up", { 1000, { 0, 0, 0.2f }, { 8, 0, 13 }, 0, 0, 6 }, { 1600, { 4, 0, 2.5f }, { 8, 0, 12 }, 0, 0, 6 }, 0.01f },
        { "a step down, then a jump", { 1000, { 0, 0, 4 }, { 8, 0, 0 }, 0, 0, 0 }, { 1500, { 4, 0, 3 }, { 8, 0, 10 }, 0, 0, 6 }, 0.01f },
        { "falling, then up a step", { 1000, { 0, 0, 3 }, { 8, 0, -10 }, 0, 0, 0 }, { 1500, { 4, 0, 4 }, { 8, 0, 0 }, 0, 0, 0 }, 0.01f },
        { "at a crate and up on it", { 1000, { 0, 0, 0.63f }, { 8, 0, 11.8f }, 0, 0, 6 }, { 1500, { 0.5f, 0, 2 }, { 0, 0, 0 }, 0, 0, 0 }, 0.01f },
        { "a jump, then a climb", { 1000, { 0, 0, 0.63f }, { 8, 0, 11.8f }, 0, 0, 6 }, { 1600, { 8, 0, 4 }, { 8, 0, 0 }, 0, 0, 0 }, 0.01f },
        { "a low ceiling", { 1000, { 0, 0, 0.63f }, { 8, 0, 11.8f }, 0, 0, 6 }, { 1250, { 2, 0, 0.3f }, { 8, 0, -6.7f }, 0, 0, 6 }, 0.01f },
        { "stopped short by a wall", { 1000, { 0, 0, 0.63f }, { 8, 0, 11.8f }, 0, 0, 6 }, { 1500, { 1.6f, 0, 0 }, { 0, 0, 0 }, 0, 0, 0 }, 0.01f },
        { "a landing, the way a little short", { 1000, { 0, 0, 1.18f }, { 8, 0, 10.2f }, 0, 0, 6 }, { 1500, { 5.6f, 0, 0 }, { 8, 0, 0 }, 0, 0, 0 }, 2.0f },
        { "a jump at a wall, no way", { 1000, { 0, 0, 1.18f }, { 8, 0, 10.2f }, 0, 0, 6 }, { 1800, { 0, 0, 0 }, { 8, 0, 0 }, 0, 0, 0 }, 2.0f } };
    for (unsigned k = 0; k < sizeof K / sizeof *K; k++) {
        float hi = fmaxf(K[k].a.pos[2], K[k].n.pos[2]) + K[k].top, last = K[k].a.pos[2];
        for (double t = 0.002; t < 1; t += 0.002) {
            interp_out_t o = between(K[k].a, K[k].n, t);
            CHECK(fabsf(o.pos[2] - last) < 0.06f && o.pos[2] < hi, "%s: t %.3f z %.3f after %.3f", K[k].what, t, o.pos[2], last);
            CHECK(K[k].top > 1 || o.reported, "%s: straight, but a guess at t %.3f", K[k].what, t);
            last = o.pos[2];
        }
        CHECK(fabsf(K[k].n.pos[2] - last) < 0.06f, "%s: ends at %.3f, want %.3f", K[k].what, last, K[k].n.pos[2]);
    }
    /* the top 0.05 under the edge (rounding): still a flight; 0.2 under: straight */
    interp_out_t o = between(mk(1000, 0, 0, 10, 8, 0, 0, 0), mk(1600, 4.8f, 0, 9.95f - 2.56f, 8, 0, -12.8f, 0), 0.6);
    CHECK(fabsf(o.pos[2] - 9.54f) < 0.01f && !o.reported, "0.05 short of the edge: %.3f", o.pos[2]);
    o = between(mk(1000, 0, 0, 10, 8, 0, 0, 0), mk(1600, 4.8f, 0, 9.8f - 2.56f, 8, 0, -12.8f, 0), 0.6);
    CHECK(fabsf(o.pos[2] - (10 - 0.6f * 2.76f)) < 1e-3f && o.reported, "0.2 short of the edge: %.3f", o.pos[2]);
    for (double t = 0.002, last = 10; t < 1; t += 0.002) {
        o = between(mk(1000, 0, 0, 10, 8, 0, 0, 0), mk(1600, 4.8f, 0, 9.95f - 2.56f, 8, 0, -12.8f, 0), t);
        CHECK(fabs(o.pos[2] - last) < 0.07, "0.05 short of the edge: from %.3f to %.3f", last, o.pos[2]);
        last = o.pos[2];
    }
    /* both ends on the way up, the heights 0.01 off: still the flight */
    for (int k = -1; k <= 1; k++) {
        snap_t up = jump(1300, 0.35f, 8);
        up.pos[2] += 0.01f * k;
        o = between(jump(1000, 0.05f, 8), up, 0.5);
        CHECK(fabsf(o.pos[2] - jump_z(0.2f)) < 0.02f, "on the way up, %+d: z %.3f, want %.3f", k, o.pos[2], jump_z(0.2f));
    }
    /* ends 1.2 above the next snapshot: bent; 1.3: straight */
    for (int k = 0; k < 2; k++) {
        float z = jump_z(0.6f) - (k ? 1.3f : 1.2f);
        o = between(jump(1000, 0.2f, 8), mk(1400, 4.8f, 0, z, 8, 0, 0, 0), 0.5);
        float want = k ? (jump_z(0.2f) + z) / 2 : jump_z(0.4f) - 0.6f;
        CHECK(fabsf(o.pos[2] - want) < 0.01f && o.reported == k, "ends %.1f above: z %.3f, want %.3f", k ? 1.3 : 1.2, o.pos[2], want);
    }
}

/* What crosses a gap straight: short gaps, other modes, another jump in between; and the limits of the time in the air. */
static void test_straight_gaps(void)
{
    interp_out_t o = between(jump(1000, 0.1f, 8), jump(1100, 0.29f, 8), 0.5);
    CHECK(fabsf(o.pos[2] - (jump_z(0.1f) + jump_z(0.29f)) / 2) < 1e-4f && o.reported, "100 ms: z %.3f", o.pos[2]);
    o = between(jump(1000, 0.1f, 8), jump(1101, 0.29f, 8), 0.5);
    CHECK(fabsf(o.pos[2] - jump_z(0.195f)) < 0.01f && !o.reported, "101 ms: z %.3f", o.pos[2]);
    static const int M[] = { 2, 3, 7, 10 };              /* swimming, climbing, dead, mantling */
    for (int k = 0; k < 4; k++) {
        snap_t a = jump(1000, 0.1f, 8), n = jump(1600, 0.7f, 8);
        float mid = (a.pos[2] + n.pos[2]) / 2;           /* the flight: 2.8 */
        o = between(a, with_mode(n, M[k]), 0.5);
        CHECK(fabsf(o.pos[2] - mid) < 1e-4f, "from the air into mode %d: z %.3f", M[k], o.pos[2]);
        o = between(with_mode(a, M[k]), n, 0.5);
        CHECK(fabsf(o.pos[2] - mid) < 1e-4f, "mode %d into the air: z %.3f", M[k], o.pos[2]);
    }
    /* a run down a slope is no fall */
    o = between(mk(1000, 0, 0, 10, 11, 0, -2.75f, 0), mk(1400, 4.4f, 0, 8.9f, 11, 0, -2.75f, 0), 0.5);
    CHECK(fabsf(o.pos[2] - 9.45f) < 1e-3f, "down a slope: z %.3f", o.pos[2]);
    /* in the air at both ends for more than twice the gap: a ceiling took the climb */
    for (int k = 0; k < 2; k++) {
        o = between(with_mode(mk(1000, 0, 0, 1, 8, 0, 12, 0), 6), with_mode(mk(k ? 1240 : 1260, 2, 0, 1, 8, 0, -4, 0), 6), 0.5);
        CHECK(fabsf(o.pos[2] - 1) < 1e-4f, "ceiling %d: z %.3f", k, o.pos[2]);
    }
    o = between(jump(1000, 0.2f, 8), jump(1150, 0.45f, 8), 0.5);
    CHECK(fabsf(o.pos[2] - jump_z(0.325f)) < 0.01f, "0.25 s of flight in 0.15 s: z %.3f", o.pos[2]);
    o = between(jump(1000, 0.2f, 8), jump(1120, 0.45f, 8), 0.5);
    CHECK(fabsf(o.pos[2] - (jump_z(0.2f) + jump_z(0.45f)) / 2) < 1e-4f, "0.25 s of flight in 0.12 s: z %.3f", o.pos[2]);
    /* falling, then rising: landed and jumped again */
    o = between(jump(1000, 0.7f, 8), jump(1500, 0.2f, 8), 0.5);
    CHECK(fabsf(o.pos[2] - (jump_z(0.7f) + jump_z(0.2f)) / 2) < 1e-4f, "another jump: z %.3f", o.pos[2]);
    /* 8 units run, then a jump at 1.2 u/s: the way would take 6.7 s, twice the gap at most: at 0.8 of it 0.2 s before n */
    snap_t n = jump(1500, 0.3f, 1.2f);
    n.pos[0] = 8;
    o = between(mk(1000, 0, 0, 0, 8, 0, 0, 0), n, 0.8);
    CHECK(fabsf(o.pos[2] - jump_z(0.1f)) < 0.01f, "slow in the air: z %.3f, want %.3f", o.pos[2], jump_z(0.1f));
    /* under 1 u/s the way says nothing: the gap's own time, 0.1 s before n */
    n = jump(1500, 0.3f, 0.9f);
    n.pos[0] = 8;
    o = between(mk(1000, 0, 0, 0, 8, 0, 0, 0), n, 0.8);
    CHECK(fabsf(o.pos[2] - jump_z(0.2f)) < 0.01f, "barely moving in the air: z %.3f, want %.3f", o.pos[2], jump_z(0.2f));
}

/* Past the newest snapshot in the air: on along the flight at full speed, down to the ground they left at most. */
static void test_extrapolation_in_the_air(void)
{
    interp_out_t o = extrap(jump(0, 0, 8), jump(50, 0.05f, 8), 60);
    CHECK(o.mode == 1 && fabsf(o.pos[0] - 0.88f) < 1e-3f && fabsf(o.pos[2] - jump_z(0.11f)) < 1e-3f && !o.reported, "rise: %.3f %.3f", o.pos[0], o.pos[2]);
    CHECK(fabsf(o.vel[0] - 8) < 1e-3f && fabsf(o.vel[2] - (UP - 32 * 0.11f)) < 1e-3f, "rise: velocity %.2f %.2f", o.vel[0], o.vel[2]);
    o = extrap(jump(0, 0, 8), jump(50, 0.05f, 8), 400);
    CHECK(o.mode == 2 && fabsf(o.pos[2] - jump_z(0.15f)) < 1e-3f && at_speed(&o) == 0 && !o.reported, "held: mode %d z %.3f", o.mode, o.pos[2]);
    /* straight up, and up along a wall at x = 0 */
    o = extrap(jump(0, 0, 0), jump(50, 0.05f, 0), 60);
    CHECK(o.pos[0] == 0 && fabsf(o.pos[2] - jump_z(0.11f)) < 1e-3f && !o.reported, "straight up: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(with_mode(mk(0, 0, 0, 1, -9.9f, 4.8f, 10, 0), 6), with_mode(mk(50, 0, 0.24f, 1.46f, -9.9f, 4.8f, 8.4f, 0), 6), 60);
    CHECK(fabsf(o.pos[0]) < 1e-4f && fabsf(o.pos[1] - 0.528f) < 1e-3f, "jump along a wall: %.3f %.3f", o.pos[0], o.pos[1]);
    /* the fall of a jump whose start is known: stops at the height of that ground and goes on along it */
    interp_t b; interp_reset(&b);
    snap_t s[] = { mk(0, -3, 0, -5, 8, 0, 0, 0), jump(50, 0, 8), jump(700, 0.65f, 8), jump(800, 0.75f, 8) };
    s[0].pos[2] = -5;                                    /* older ground, lower: doesn't count */
    for (int i = 0; i < 4; i++) interp_push(&b, &CFG, &s[i]);
    interp_sample(&b, &CFG, 850 + interp_delay(&b, &CFG), &o);
    CHECK(o.mode == 1 && fabsf(o.pos[2] - jump_z(0.8f)) < 2e-3f && fabsf(o.pos[0] - 6.4f) < 2e-3f && o.vel[2] < -12, "falling: %.3f %.3f", o.pos[0], o.pos[2]);
    interp_reset(&b);
    for (int i = 0; i < 4; i++) interp_push(&b, &CFG, &s[i]);
    interp_sample(&b, &CFG, 895 + interp_delay(&b, &CFG), &o);
    CHECK(o.mode == 1 && o.pos[2] == 0 && o.vel[2] == 0 && fabsf(o.pos[0] - 6.76f) < 2e-3f && !o.reported, "at the ground: %.3f %.3f vz %.1f", o.pos[0], o.pos[2],
          o.vel[2]);
    /* a ring of two; walking off a small edge, the mode changes in the fall */
    o = extrap(jump(0, 0, 8), with_mode(mk(50, 0.4f, 0, 0.5f, 8, 0, -10, 0), 6), 60);
    CHECK(o.pos[2] == 0 && fabsf(o.pos[0] - 0.88f) < 1e-3f, "ring of two: %.3f %.3f", o.pos[0], o.pos[2]);
    snap_t w[] = { mk(0, 0, 0, 0, 8, 0, 0, 0), mk(50, 0.4f, 0, 0.3f, 8, 0, -5, 0), with_mode(mk(100, 0.8f, 0, 0.5f, 8, 0, -10, 0), 6) };
    interp_reset(&b);
    for (int i = 0; i < 3; i++) interp_push(&b, &CFG, &w[i]);
    interp_sample(&b, &CFG, 160 + interp_delay(&b, &CFG), &o);
    CHECK(o.pos[2] == 0, "a fall isn't ground: %.3f", o.pos[2]);
    o = extrap(mk(0, 0, 0, 0, 8, 0, -5, 0), with_mode(mk(50, 0.4f, 0, 0.5f, 8, 0, -10, 0), 6), 60);
    CHECK(o.pos[2] == 0.5f, "nor is one at the start: %.3f", o.pos[2]);
    /* ground, a ladder, a jump off it: that ground is too far down to count */
    w[1] = with_mode(mk(50, 0, 0, 5, 0, 0, 5, 0), 3); w[2] = with_mode(mk(100, 0.4f, 0, 5.2f, 8, 0, -12, 0), 6);
    interp_reset(&b);
    for (int i = 0; i < 3; i++) interp_push(&b, &CFG, &w[i]);
    interp_sample(&b, &CFG, 160 + interp_delay(&b, &CFG), &o);
    CHECK(o.pos[2] == 5.2f && o.pos[0] == 0.4f, "off a ladder: %.3f %.3f", o.pos[0], o.pos[2]);
    /* below that ground already (jumped off an edge), or no ground known: stay */
    o = extrap(jump(0, 0, 8), with_mode(mk(50, 0.4f, 0, -1, 8, 0, -15, 0), 6), 60);
    CHECK(o.pos[0] == 0.4f && o.pos[2] == -1 && at_speed(&o) == 0 && o.reported, "below the start: %.3f %.3f", o.pos[0], o.pos[2]);
    o = extrap(jump(0, 0.6f, 8), jump(50, 0.65f, 8), 60);
    CHECK(o.pos[2] == jump_z(0.65f) && at_speed(&o) == 0 && o.reported, "ground unknown: %.3f %.3f", o.pos[0], o.pos[2]);
    /* near the top with no ground known: level, not down */
    o = extrap(jump(0, 0.4f, 8), jump(50, 0.45f, 8), 60);
    CHECK(o.pos[2] == jump_z(0.45f) && fabsf(o.pos[0] - 4.08f) < 1e-3f && !o.reported, "top: %.3f %.3f", o.pos[0], o.pos[2]);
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

/* A runner at 11 u/s sends every 50 ms, x = way; nothing arrives between `cut` and cut + gap (what was sent then is lost). `at` gives the
 * player's place at a time. Sampled every `dt` ms from 0 to `end`; the callback state is in the out arrays. */
typedef struct { double t; interp_out_t o; } shown_t;
static int run_outage(void (*at_)(double, snap_t *), double cut, double gap, double dt, double end, shown_t *out)
{
    interp_t b; interp_reset(&b);
    int n = 0;
    double next = 0;
    for (double now = 0; now < end; now += dt) {
        for (; next <= now; next += 50)
            if (next < cut || next >= cut + gap) { snap_t s; at_(next, &s); s.t_ms = now; s.seq = (uint16_t)(65500 + next / 50); interp_push(&b, &CFG, &s); }
        out[n].t = now;
        if (interp_sample(&b, &CFG, now, &out[n].o)) n++;
    }
    return n;
}
static void runner(double t, snap_t *s) { *s = mk(t, (float)(t * 0.011), 0, 0, 11, 0, 0, 0); }

#define CATCH_UP 30.0f       /* u/s: interp.c's bound on a catching-up avatar */
#define FRAME_MISS 0.1f      /* receive times are whole frames: the way in the gap looks a little faster or slower */

/* After an outage the avatar runs after the player at CATCH_UP, whatever the outage's length and the frame rate, and gets there. */
static void test_catch_up_is_bounded(void)
{
    static const double gaps[] = { 500, 1000, 1700 }, dts[] = { 5, 10, 33 };
    static shown_t f[4000];
    for (int g = 0; g < 3; g++) for (int k = 0; k < 3; k++) {
        double back = 2000 + gaps[g];
        int n = run_outage(runner, 2000, gaps[g], dts[k], 7000, f), over = 0;
        float bound = (float)(CATCH_UP * dts[k] / 1000), most = 0;
        double caught = 0;
        for (int i = 1; i < n; i++) {
            float step = f[i].o.pos[0] - f[i - 1].o.pos[0];
            if (step > most) most = step;
            over += step > bound + 0.01f;
            CHECK(step > -0.01f, "gap %.0f dt %.0f: back by %.3f at %.0f", gaps[g], dts[k], -step, f[i].t);
            if (f[i].t > back && f[i].t * 0.011 - f[i].o.pos[0] > 0.301 * 11) caught = f[i].t - back;
        }
        CHECK(most <= bound + FRAME_MISS && over <= 1, "gap %.0f dt %.0f: largest step %.2f, %d over %.2f", gaps[g], dts[k], most, over, bound);
        double want = gaps[g] * 11 / (CATCH_UP - 11);        /* the way missed at the speed gained */
        CHECK(caught < want + dts[k] && (gaps[g] < 1000 || caught > want / 2), "gap %.0f dt %.0f: caught up after %.0f ms, want %.0f", gaps[g], dts[k], caught, want);
    }
}

/* Round a corner after the outage: the avatar stays on the path while it catches up. */
static void corner(double t, snap_t *s)
{
    double w = t * 0.011, c = 3100 * 0.011;
    *s = w < c ? mk(t, (float)w, 0, 0, 11, 0, 0, 0) : mk(t, (float)c, (float)(w - c), 0, 0, 11, 0, 0);
}
static void test_catch_up_follows_the_path(void)
{
    static shown_t f[1000];
    int n = run_outage(corner, 2000, 1000, 10, 6000, f), n_corner = 0;
    for (int i = 0; i < n; i++) {
        float x = f[i].o.pos[0], y = f[i].o.pos[1], off = fminf(fabsf(y), fabsf(x - 34.1f));
        CHECK(off < 0.01f, "%.2f off the path at %.0f: %.2f %.2f", off, f[i].t, x, y);
        n_corner += f[i].t < 3600 && y > 0.1f;
    }
    CHECK(n_corner > 5, "the corner wasn't in the catch-up");
}

/* Back where the avatar stands: nothing to cover, so no lag is left either. */
static void there_and_back(double t, snap_t *s)
{
    if (t < 2000 || t >= 4000) *s = mk(t, 22 + (t < 2000 ? (float)((t - 2000) * 0.011) : (float)((t - 4000) * 0.011)), 0, 0, 11, 0, 0, 0);
    else *s = mk(t, 0, 0, 0, 0, 0, 0, 0);
}
static void test_no_way_no_catch_up(void)
{
    static shown_t f[1000];
    int n = run_outage(there_and_back, 2000, 2000, 10, 6000, f);
    for (int i = 0; i < n; i++)
        if (f[i].t >= 4020) CHECK(f[i].o.delay_ms <= CFG.delay_max_ms, "%.0f ms behind at %.0f", f[i].o.delay_ms, f[i].t);
}

/* A player faster than CATCH_UP (a long fall): the avatar never falls further behind. */
static void faller(double t, snap_t *s) { *s = mk(t, 0, 0, (float)(-t * 0.040), 0, 0, -40, 0); s->mode = 6; }
static void test_catch_up_keeps_pace(void)
{
    static shown_t f[1000];
    int n = run_outage(faller, 2000, 450, 10, 4000, f);
    double lag = 0;
    for (int i = 1; i < n; i++) {
        if (f[i].t < 2500) { lag = f[i].o.delay_ms; continue; }
        CHECK(f[i].o.delay_ms <= lag + 15, "%.0f ms behind at %.0f, %.0f at first", f[i].o.delay_ms, f[i].t, lag);
    }
}

/* More than snap_dist away after the outage: there at once, no run through the map. */
static void test_catch_up_or_snap(void)
{
    static shown_t f[1000];
    int n = run_outage(runner, 2000, 1900, 10, 6000, f);
    float most = 0;
    for (int i = 1; i < n; i++) most = fmaxf(most, f[i].o.pos[0] - f[i - 1].o.pos[0]);
    CHECK(most > 20, "largest step %.2f", most);
}

/* A short teleport between two regular snapshots is no catch-up: crossed in the one interval, as ever. */
static void hopper(double t, snap_t *s) { *s = mk(t, t < 2000 ? 0 : 15, 0, 0, 0, 0, 0, 0); }
/* Standing when the outage began, 8 units further when it ends: heartbeats are missing, so that was no stand but a way to run. */
static void stander(double t, snap_t *s) { *s = t < 2100 ? mk(t, 0, 0, 0, 0, 0, 0, 0) : mk(t, (float)((t - 2100) * 0.011), 0, 0, 11, 0, 0, 0); }
static void test_catch_up_from_a_stand(void)
{
    static shown_t f[1000];
    int n = run_outage(stander, 2000, 850, 10, 6000, f);
    float most = 0;
    for (int i = 1; i < n; i++) most = fmaxf(most, f[i].o.pos[0] - f[i - 1].o.pos[0]);
    CHECK(most <= 0.31f, "largest step %.2f", most);
    CHECK(f[n - 1].o.delay_ms < 301, "never caught up: %.0f ms behind", f[n - 1].o.delay_ms);
}

/* The same place change with nothing missing: a teleport after a stand, crossed in one interval, as ever; and a missing rest repeat
 * before a normal start doesn't make the avatar slide through the stand. */
static void test_stand_with_the_seq(void)
{
    static const struct { int seq; float x; } K[] = { { 1, 8 }, { 2, 0.5f }, { 2, 1.5f } };
    for (int k = 0; k < 3; k++) {
        interp_t b; interp_reset(&b);
        interp_out_t o;
        for (int i = 0; i < 5; i++) { snap_t s = mk(i * 50, 0, 0, 0, 0, 0, 0, 0); s.seq = (uint16_t)(65531 + i); interp_push(&b, &CFG, &s); }
        snap_t s = mk(2200, K[k].x, 0, 0, 11, 0, 0, 0);
        s.seq = (uint16_t)(65535 + K[k].seq);
        interp_push(&b, &CFG, &s);
        interp_sample(&b, &CFG, 2149 + interp_delay(&b, &CFG), &o);
        CHECK(o.pos[0] == 0, "case %d: at %.2f 51 ms before the start", k, o.pos[0]);
        interp_reset(&b);
    }
}

/* The first heartbeat after a blackout is a repeated one from inside it (it is guaranteed), the next comes 10 ms later from
 * `far` units further: run that way too, whether the avatar is still catching up or not (`near` = the way before the first). */
static void test_late_then_new(void)
{
    static const float K[][2] = { { 10, 7.7f }, { 3, 7.7f }, { 0.5f, 7.7f }, { 10, 3 }, { 3, 15 } };   /* near, far */
    for (int k = 0; k < 5; k++) {
        interp_t b; walk(&b, 40, 50);
        interp_out_t o;
        float last = 0, most = 0, end = K[k][0] + K[k][1];
        for (double now = 0; now < 6000; now += 10) {
            snap_t s = mk(now, K[k][0], 0, 0, 11, 0, 0, 0);
            s.seq = 60;
            if (now == 3000) interp_push(&b, &CFG, &s);
            if (now >= 3010 && (int)(now - 3010) % 50 == 0) {
                s.pos[0] = end + (float)((now - 3010) * 0.011);
                s.seq = (uint16_t)(100 + (now - 3010) / 50);
                interp_push(&b, &CFG, &s);
            }
            interp_sample(&b, &CFG, now, &o);
            if (now > 3000) most = fmaxf(most, o.pos[0] - last);
            CHECK(now < 3000 || o.pos[0] > last - 0.6f, "case %d: back from %.2f to %.2f at %.0f", k, last, o.pos[0], now);
            last = o.pos[0];
        }
        CHECK(most < 0.75f, "case %d: largest step %.2f", k, most);
        CHECK(o.delay_ms <= 300, "case %d: never caught up: %.0f ms behind", k, o.delay_ms);
    }
}

static void test_no_outage_no_bound(void)
{
    static shown_t f[1000];
    int n = run_outage(hopper, 9e9, 0, 10, 3000, f), between = 0;
    for (int i = 0; i < n; i++) between += f[i].o.pos[0] > 0 && f[i].o.pos[0] < 15;
    CHECK(between <= 5, "%d frames under way", between);
}

/* ---- the bound where heartbeats are missing, and only there (cases of the review of refine item 9c) ---- */
/* n heartbeats at x = 0 (every 50 ms, or 20/80 in turn), then h[] = {t, x, seq step}, then one every 50 ms at that place. Frames: 10 ms, dt from 2500 on. */
typedef struct { const char *what; int n, uneven, seq0; float v; double dt, h[3][3], late; float lo, hi; } case_t;
static double T0;   /* added to every time */
static void play(const case_t *k)
{
    interp_t b; interp_reset(&b);
    interp_out_t o = { 0 };
    float x = 0, last = 0, most = 0;
    double next = 0, lag = 0;
    int i = 0, j = 0, seq = k->seq0;
    for (double now = 0; now < 5000; now += now < 2500 && k->dt != 5 ? 10 + T0 / 1e9 : k->dt) {
        if (i >= k->n && j < 3 && k->h[j][0]) next = k->h[j][0];
        if (now >= next) {
            if (i >= k->n && j < 3 && k->h[j][0]) { x = (float)k->h[j][1]; seq += (int)k->h[j++][2] - 1; }
            snap_t s = { T0 + now, { x, 0, 0 }, { k->v, 0, 0 }, 0, 0, 0, (uint16_t)seq++ };
            interp_push(&b, &CFG, &s);
            next = now + (k->uneven && i < k->n - 6 ? i % 2 ? 20 : 80 : 50);
            i++;
        }
        interp_sample(&b, &CFG, T0 + now, &o);
        most = fmaxf(most, fabsf(o.pos[0] - last));
        last = o.pos[0];
        if (k->late && now >= k->late) lag = fmax(lag, o.delay_ms - b.delay_ms);
    }
    if (most < k->lo || most > k->hi || lag > 1e-3) CHECK(0, "%s: largest step %.2f (%.2f..%.2f), lag %.1f", k->what, most, k->lo, k->hi, lag);
}
/* Two snapshots 3 ms apart (a short frame), 18 units between them, heartbeats missing: the avatar must not stand still. */
static void test_two_in_a_short_frame(void)
{
    interp_t b; interp_reset(&b);
    interp_out_t o;
    double caught = 0;
    for (double now = 0; now < 6000; now += now == 3000 ? 3 : now == 3003 ? 7 : 10) {
        int k = now == 3003 ? 1 : (int)now % 50 == 0 && (now < 2000 || now >= 3000) ? 0 : -1;
        if (k >= 0) {
            snap_t s = { now, { now < 2000 ? 0 : now == 3000 ? 1 : 19, 0, 0 }, { 0, 0, 0 }, 0, 0, 0, (uint16_t)(now / 50 + (now > 3000) * 20 + k) };
            interp_push(&b, &CFG, &s);
        }
        interp_sample(&b, &CFG, now, &o);
        if (o.pos[0] < 18.99f) caught = now;
    }
    CHECK(caught < 3900, "there only at %.0f", caught);
}
static void test_missing_cases(void)
{
    static const case_t K[] = {
        { "one missing", 40, 0, 0, 0, 10, { { 2000, 8, 2 } }, 0, 0.2f, 0.31f },
        { "a ring of two", 1, 0, 0, 0, 10, { { 50, 8, 5 } }, 0, 0.2f, 0.31f },
        { "a hole over the seq wrap", 40, 0, 65495, 0, 10, { { 2000, 8, 6 } }, 0, 0.2f, 0.31f },
        { "the seq starts again", 40, 0, 1000, 0, 10, { { 2000, 8, 1 - 1039 } }, 0, 0.2f, 0.31f },
        { "a hole that began before the last sample", 40, 0, 0, 0, 10, { { 2040, 10, 3 } }, 0, 0.2f, 0.9f },
        { "an old hole, then a teleport", 39, 0, 0, 0, 10, { { 1950, 0, 2 }, { 2000, 0, 1 }, { 2050, 8, 1 } }, 0, 1.2f, 9 },
        { "the same, sampled at the snapshot's time", 39, 0, 0, 0, 5, { { 1950, 0, 2 }, { 2000, 8, 1 } }, 0, 0.7f, 9 },
        { "a teleport, then a hole", 40, 0, 0, 0, 10, { { 2000, 8, 1 }, { 2020, 8, 2 } }, 0, 1.2f, 9 },
        { "a teleport while the delay shrinks", 40, 1, 0, 0, 10, { { 2000, 8, 1 } }, 0, 1.2f, 9 },
        { "the same, times that round", 40, 1, 0, 0, 10, { { 2000, 8, 1 } }, 2000, 1.2f, 9 },
        { "there and back in the hole", 40, 0, 0, 11, 10, { { 3000, 10, 10 }, { 3050, 5, 1 } }, 3250, 0, 1.3f },
        { "a stand with a hole, the start 1 ms ago", 40, 0, 0, 0, 13, { { 2851, 8, 10 } }, 0, 0.2f, 0.4f },
        { "a teleport after a stand", 40, 0, 0, 0, 10, { { 2200, 8, 1 } }, 0, 1.2f, 9 },
        { "late, nothing missing", 40, 0, 0, 11, 10, { { 2140, 8, 1 } }, 0, 0.2f, 4.55f } };
    for (unsigned i = 0; i < sizeof K / sizeof *K; i++) {
        T0 = 0;
        if (!strstr(K[i].what, "round")) play(&K[i]);
        else for (int r = 0; r < 20; r++) { T0 = 9316614.981 + r * 7.313; play(&K[i]); }
    }
}

/* The first heartbeat after an outage is an old one, the next comes `late` ms later from where the player is: the avatar may be
 * past the first by then, on a guess. It goes on from where it stands (back by 0.15: the guess had gone 0.11 past the old one). */
static void test_late_hole(void)
{
    for (int late = 20; late <= 250; late += 10) {
        interp_t b; interp_reset(&b);
        interp_out_t o;
        float last = 0, most = 0, back = 0;
        double next = 0;
        for (double t = 0; t < 5000; t += 10) {
            double sent = t < 2000 ? t : t == 3000 ? 2000 : t - 60;
            if (t >= next && (t < 2000 || t >= 3000)) {
                snap_t s = mk(t, (float)(sent * 0.011), 0, 0, 11, 0, 0, 0);
                s.seq = (uint16_t)(sent / 50);
                interp_push(&b, &CFG, &s);
                next = t == 3000 ? 3000 + late : t + 50;
            }
            interp_sample(&b, &CFG, t, &o);
            if (t > 100) { most = fmaxf(most, o.pos[0] - last); back = fmaxf(back, last - o.pos[0]); }
            last = o.pos[0];
        }
        CHECK(most < 0.35f && back < 0.16f, "next after %d ms: largest step %.2f, back %.2f", late, most, back);
    }
}

/* A teleport (a new path) arrives while the avatar stands on a guess: the new path starts with the link's delay, not ahead of it. */
static void test_new_path_during_a_guess(void)
{
    interp_t b; walk(&b, 20, 50);
    interp_out_t o;
    for (double now = 0; now <= 165; now += 5) interp_sample(&b, &CFG, now, &o);       /* past the newest by now - 75 */
    CHECK(o.mode == 1, "not on a guess: mode %d", o.mode);
    snap_t s = mk(168, 100, 0, 0, 15, 0, 0, 0); s.relobj = 5;
    b.s[(b.head + b.count - 1) % INTERP_SLOTS].t_ms = 100;                             /* the newest came late */
    b.shown_ms = 195;
    interp_push(&b, &CFG, &s);
    for (double now = 170; now < 400; now += 5) {
        interp_sample(&b, &CFG, now, &o);
        CHECK(o.delay_ms > 59, "only %.0f ms behind at %.0f", o.delay_ms, now);
    }
}

/* ---- a snapshot arrives while the avatar stands on a guess (cases of the second review of refine item 9c) ---- */
static interp_t gb;
static interp_out_t go;
static void hb(double t, float x, float z, float vx, float vz, int mode, int seq)
{
    snap_t s = { t, { x, 0, z }, { vx, 0, vz }, 0, 0, (uint8_t)mode, (uint16_t)seq };
    interp_push(&gb, &CFG, &s);
}
/* 40 heartbeats until 1950 along x or z, sampled every 10 ms until `until` */
static void lead(float vx, float vz, int mode, double until)
{
    interp_reset(&gb);
    for (int t = 0; t <= until; t += 10) {
        if (t % 50 == 0 && t < 2000) hb(t, vx * t / 1000, vz * t / 1000, vx, vz, mode, t / 50);
        interp_sample(&gb, &CFG, t, &go);
    }
}
/* a snapshot during a guess: the avatar is on the new stretch where it stood */
static void test_place_kept(void)
{
    lead(11, 0, 0, 2080);                                       /* 55 ms past the newest */
    float x = go.pos[0], x0 = 11 * 1.95f;
    hb(2085, x0 + 2, 0, 11, 0, 0, 42);
    CHECK(fabs(gb.shown_ms - (1950 + 135 * (x - x0) / 2)) < 0.05, "shown %.2f, want %.2f", gb.shown_ms, 1950 + 135 * (x - x0) / 2);
    lead(11, 0, 0, 2080);                                       /* a guess too far for the time wanted (2005): from there */
    hb(2085, x0 + 1, 0, 11, 0, 0, 42);
    CHECK(gb.shown_ms == 2005, "shown %.2f, want 2005", gb.shown_ms);
}
/* the same for a swimmer straight up: the way isn't level */
static void test_place_kept_up(void)
{
    lead(0, 5, 2, 2080);
    float z = go.pos[2], z0 = 5 * 1.95f;
    hb(2085, 0, z0 + 1, 0, 5, 2, 42);
    CHECK(fabs(gb.shown_ms - (1950 + 135 * (z - z0))) < 0.05, "shown %.2f, want %.2f", gb.shown_ms, 1950 + 135 * (z - z0));
}
/* a stand, then a teleport 100 ms later with nothing missing: crossed in its interval */
static void test_teleport_from_a_stand(void)
{
    lead(0, 0, 0, 2040);
    hb(2050, 8, 0, 0, 0, 0, 40);
    double there = 0;
    for (int t = 2050; t < 3000; t += 10) { interp_sample(&gb, &CFG, t, &go); if (go.pos[0] < 7.99f) there = t; }
    CHECK(there <= 2050 + 80, "there only at %.0f", there);
}
/* 19 units in 1 ms after 2 s of silence: still moving */
static void test_very_steep(void)
{
    lead(0, 0, 0, 4000);
    hb(4000, 1, 0, 11, 0, 0, 60);
    interp_sample(&gb, &CFG, 4000, &go);
    hb(4001, 19, 0, 0, 0, 0, 90);
    double there = 0;
    for (int t = 4001; t < 9000; t += 10) { interp_sample(&gb, &CFG, t, &go); if (go.pos[0] < 18.99f) there = t; }
    CHECK(there < 4900, "there only at %.0f", there);
}
/* the search doesn't look past the wanted time (the path comes back to the avatar later) */
static void test_not_past_the_wanted_time(void)
{
    interp_reset(&gb);
    hb(1000, 0, 0, 0, 0, 0, 1); hb(1014, 12, 0, 0, 0, 0, 5); hb(1028, 0, 0, 0, 0, 0, 6); hb(1100, 0, 0, 0, 0, 0, 7);
    gb.delay_ms = 75; gb.sampled_ms = 1075; gb.shown_ms = 1000;
    interp_sample(&gb, &CFG, 1085, &go);
    CHECK(gb.shown_ms <= 1010.01, "shown %.2f, wanted 1010", gb.shown_ms);
}
/* A: a jump on the spot, 8 heartbeats from its fall on lost: no hop to the ground */
static void test_jump_on_the_spot(void)
{
    interp_reset(&gb);
    float last = 0, most = 0;
    for (int t = 0; t < 4000; t += 10) {
        float s = (t - 1370) / 1000.0f; int air = s > 0 && s < 0.8375f;
        if (t % 50 == 0 && !(t >= 2000 && t < 2400)) hb(t, 0, air ? 13.4f * s - 16 * s * s : 0, 0, air ? 13.4f - 32 * s : 0, air ? 6 : 0, t / 50);
        interp_sample(&gb, &CFG, t, &go);
        most = fmaxf(most, fabsf(go.pos[2] - last)); last = go.pos[2];
    }
    CHECK(most < 0.35f, "largest step %.2f", most);
}
/* B: standing, a repeated heartbeat after the outage, the next 120 ms later 10 units on */
static void test_late_hole_from_a_stand(void)
{
    lead(0, 0, 0, 2990);
    float last = 0, most = 0;
    for (int t = 3000; t < 5000; t += 10) {
        if (t == 3000) hb(t, 0, 0, 0, 0, 0, 40);
        if (t >= 3120 && t % 50 == 20) hb(t, 10 + (t - 3120) * 0.011f, 0, 11, 0, 0, 60 + t / 50);
        interp_sample(&gb, &CFG, t, &go);
        most = fmaxf(most, go.pos[0] - last); last = go.pos[0];
    }
    CHECK(most < 0.31f, "largest step %.2f", most);
}
/* C: a player slower than their velocity says, two heartbeats lost: back at the delay within 2 s; and never ahead of now */
static void test_comes_back_to_the_delay(void)
{
    interp_reset(&gb);
    double ahead = 0, least = 1e9;
    for (int t = 0; t < 9000; t += 10) {
        if (t % 50 == 0 && t != 3000 && t != 3050) hb(t, t * 0.001f, 0, 11, 0, 0, t / 50);
        interp_sample(&gb, &CFG, t, &go);
        if (t > 3000 && go.delay_ms < gb.delay_ms - 1) ahead = t;
        if (go.delay_ms < least) least = go.delay_ms;
    }
    CHECK(ahead < 5000, "still ahead at %.0f", ahead);
    CHECK(least > -1e-3, "%.1f ms ahead of now", -least);
}

/* 40 heartbeats until 1950 at 11 u/s along x (or y), the last two in the air if `air`; sampled every 10 ms until `until` (delay 75) */
static void lead_xy(int along_y, int air, int until)
{
    interp_reset(&gb);
    for (int t = 0; t <= until; t += 10) {
        if (t % 50 == 0 && t < 2000) {
            int up = air && t >= 1900;
            snap_t s = { t, { 0, 0, up ? (t - 1900) * 0.012f : 0 }, { 0, 0, up ? 12 : 0 }, 0, 0, (uint8_t)(up ? 6 : 0), (uint16_t)(t / 50) };
            s.pos[along_y] = 0.011f * t; s.vel[along_y] = 11;
            interp_push(&gb, &CFG, &s);
        }
        interp_sample(&gb, &CFG, t, &go);
    }
}
/* the next snapshot at t, `way` further along; returns the time from which the avatar goes on */
static double next_xy(int along_y, double t, float way, int seq)
{
    snap_t s = { t, { 0, 0, 0 }, { 0, 0, 0 }, 0, 0, 0, (uint16_t)seq };
    s.pos[along_y] = 0.011f * 1950 + way;
    interp_push(&gb, &CFG, &s);
    return gb.shown_ms;
}
static void test_guess_on_path(void)
{
    static const float BACK[] = { -1, -0.05f };
    for (int i = 0; i < 2; i++) {                       /* the player turned back: from the last snapshot, not from before it nor from the guess */
        lead_xy(0, 0, 2080);
        double t = next_xy(0, 2085, BACK[i], 42);
        CHECK(t == 1950, "back by %.2f: from %.2f, want 1950", -BACK[i], t);
    }
    lead_xy(0, 0, 2030);                                   /* a guess of 5 ms, nothing missing: from its place too */
    double g = go.pos[0] - 0.011f * 1950, t = next_xy(0, 2035, 2, 40);
    CHECK(g > 0.03 && fabs(t - (1950 + 85 * g / 2)) < 0.05, "short guess %.3f: from %.2f, want %.2f", g, t, 1950 + 85 * g / 2);
    lead_xy(1, 1, 2080);                                   /* a jump along y */
    g = go.pos[1] - 0.011f * 1950; t = next_xy(1, 2085, 3, 42);
    CHECK(g > 0.3 && fabs(t - (1950 + 135 * g / 3)) < 0.05, "jump along y: from %.2f, want %.2f", t, 1950 + 135 * g / 3);
}

/* a jump on the spot that drifts 0.02 level, heartbeats from 2100 to 2200 late or lost: the avatar doesn't drop back to the start */
static void test_jump_that_drifts(void)
{
    for (int lost = 0; lost < 2; lost++) {
        interp_reset(&gb);
        float last = 0, most = 0;
        for (int t = 0; t < 4000; t += 10) {
            float s = (t - 2000) / 1000.0f; int air = s >= 0 && s < 0.8375f;
            if (t % 50 == 0 && !(t > 2050 && t < 2250))
                hb(t, t > 2050 ? 0.02f : 0, air ? 13.4f * s - 16 * s * s : 0, 0, air ? 13.4f - 32 * s : 0, air ? 6 : 0, t > 2050 && !lost ? t / 50 - 3 : t / 50);
            interp_sample(&gb, &CFG, t, &go);
            most = fmaxf(most, last - go.pos[2]); last = go.pos[2];
        }
        CHECK(most < 0.31f, "%s: back down by %.2f in one frame", lost ? "lost" : "late", most);
    }
}
/* which time after a guess in the air: the guess's own or that of its level part, whichever leaves the avatar nearer (cases of the review) */
static void test_guess_or_level(void)
{
    interp_reset(&gb);                                          /* a fall in mode 0, known ground below: the guess's own */
    for (int t = 0; t <= 2080; t += 10) {
        int air = t >= 1900;
        if (t % 50 == 0 && t < 2000) hb(t, 0, air ? 5 - (t - 1900) * 0.006f : 0, 0, air ? -6 : 0, 0, t / 50);
        interp_sample(&gb, &CFG, t, &go);
    }
    hb(2085, 0.02f, 3.6f, 0, -10.3f, 0, 42);
    CHECK(gb.shown_ms == 2005, "a fall in mode 0: from %.2f, want 2005", gb.shown_ms);
    lead_xy(0, 1, 2080);                                        /* a running jump: the level way counts too */
    double g = go.pos[0] - 0.011f * 1950;
    hb(2085, 0.011f * 1950 + 3, 2, 11, 7.7f, 6, 42);
    CHECK(fabs(gb.shown_ms - (1950 + 135 * g / 3)) < 0.05, "a running jump: from %.2f, want %.2f", gb.shown_ms, 1950 + 135 * g / 3);
    lead(4, 0, 0, 2080);                                        /* from the ground into a jump: not a guess in the air */
    hb(2085, 4 * 2.085f, 0.9f, 4, 11, 6, 42);
    CHECK(gb.shown_ms < 1970, "from the ground: from %.2f, want under 1970", gb.shown_ms);
}

/* ---- item 9d ---- */
/* a jump at 11 u/s from 2000 onto a ledge 'up' above (it is reached at the top of the flight, 2.806, or on the way down); heartbeats lost from 50 to 400 ms after
 * take-off. stop > 0: the player stands from then on and sends 4 more. Longest time the avatar stands still, off the newest snapshot, though the path goes on */
static float ledge_most, ledge_off;
static double lost0 = 2000;
static double ledge_stall(double fps, float up, double stop, double t0)
{
    double dt = 1000 / fps, still = 0, most = 0, next = 0; int seq = 0, rest = 0;
    float over = 13.4f * 13.4f / 64 - up, land = 2000 + 1000 * (13.4f + sqrtf(64 * fmaxf(over, 0))) / 32, prev[3] = { 0, 0, 0 };
    interp_reset(&gb); ledge_most = 0;
    for (double t = 0; t < 6000; t += dt) {
        for (; next <= t; next += 50) {
            double w = stop > 0 && next > stop ? stop : next, s = (next - 2000) / 1000; int air = next >= 2000 && next < land, run = w == next;
            seq++;
            if (!run && ++rest > 4) continue;
            if (next > lost0 && next <= 2400) continue;
            snap_t h = { t0 + t, { (float)(w * 0.011), 0, air ? (float)(13.4 * s - 16 * s * s) : next < land ? 0 : up }, { run ? 11 : 0, 0, air ? (float)(13.4 - 32 * s) : 0 },
                         0, 0, (uint8_t)(air ? 6 : 0), (uint16_t)seq };
            interp_push(&gb, &CFG, &h);
        }
        interp_sample(&gb, &CFG, t0 + t, &go);
        const snap_t *nw = &gb.s[(gb.head + gb.count - 1) % INTERP_SLOTS];
        float dx = go.pos[0] - prev[0], dz = go.pos[2] - prev[2], step = sqrtf(dx * dx + dz * dz);
        ledge_off = hypotf(go.pos[0] - nw->pos[0], go.pos[2] - nw->pos[2]);
        if (t > 500 && step < 1e-4f && gb.shown_ms < nw->t_ms - 1 && ledge_off > 0.05f) still += dt; else still = 0;
        if (still > most) most = still;
        if (t > 2000) ledge_most = fmaxf(ledge_most, step - (float)(30 * dt / 1000));
        memcpy(prev, go.pos, sizeof prev);
    }
    return most;
}
static void test_step_at_a_landing(void)
{
    static const double FPS[] = { 100, 320, 500, 1000 };
    for (int i = 0; i < 4; i++) for (int far = 0; far < 2; far++) {
        double t0 = far ? 2.6e9 : 0, still = ledge_stall(FPS[i], 2.90f, 0, t0);        /* also a month after the PC's start */
        CHECK(still < 20, "%.0f fps: the avatar stands for %.0f ms", FPS[i], still);
        CHECK(ledge_most < 0.11f, "%.0f fps: a step %.3f over the bound", FPS[i], ledge_most);
        still = ledge_stall(FPS[i], 2.90f, 2600, t0);                                 /* the player stops on the ledge: the avatar gets there */
        CHECK(still < 20 && ledge_off < 0.01f, "%.0f fps, a stop: stands for %.0f ms, ends %.2f off", FPS[i], still, ledge_off);
    }
}
/* a landing's step that fits in a frame's reach (up to 300 fps) isn't added to the frame's own way: it is crossed from the edge */
static void test_step_waits_for_the_edge(void)
{
    static const double FPS[] = { 144, 250 };
    for (int i = 0; i < 2; i++) for (int up = 282; up <= 290; up++) for (int k = 0; k < 8; k++) {
        ledge_stall(FPS[i], (float)up / 100, 0, k * 0.7);
        CHECK(ledge_most < 0.005f, "%.0f fps, ledge %.2f: a step %.3f over the bound", FPS[i], up / 100.0, ledge_most);
    }
}
/* the same step where a player walks off an edge: the heartbeats from 1950 to 2250 are lost, and the flight back from the next one ends 0.05 under
 * the edge. They land 3 below at 2433 and stand there: the avatar gets there too */
static void test_step_at_an_edge(void)
{
    static const double FPS[] = { 100, 320, 500, 1000 };
    for (int i = 0; i < 4; i++) {
        double dt = 1000 / FPS[i], next = 0; float prev[3] = { 0, 0, 0 }, most = 0;
        interp_reset(&gb);
        for (double t = 0; t < 4000; t += dt) {
            for (; next <= t; next += 50) {
                double s = (next - 2000) / 1000; int air = next > 2000 && next < 2433;
                if ((next > 1900 && next < 2300) || next > 2650) continue;
                hb(t, (float)(fmin(next, 2433) * 0.004), next <= 2000 ? 0 : air ? (float)(-16 * s * s - 0.05) : -3, next < 2433 ? 4 : 0, air ? (float)(-32 * s) : 0, 0, (int)(next / 50));
            }
            interp_sample(&gb, &CFG, t, &go);
            float dx = go.pos[0] - prev[0], dz = go.pos[2] - prev[2];
            if (t > 0) most = fmaxf(most, sqrtf(dx * dx + dz * dz) - (float)(30 * dt / 1000));
            memcpy(prev, go.pos, sizeof prev);
        }
        CHECK(fabsf(go.pos[2] + 3) < 0.01f && most < 0.11f, "%.0f fps: ends at %.2f, want -3; a step %.2f over the bound", FPS[i], go.pos[2], most);
    }
}
/* a drop of 18 with level speed vx, heartbeats lost from 'cut' for 'gap' ms: largest step beyond 30 u/s or the fall's own speed */
static float fall_step(float vx, double cut, double gap, double dt)
{
    float prev[3] = { 0, 0, 0 }, most = 0; double land = 2000 + 1000 * sqrt(18 / 16.0), next = 0;
    interp_reset(&gb);
    for (double t = 0; t < 5000; t += dt) {
        for (; next <= t; next += 50) {
            double s = (next - 2000) / 1000; int air = s >= 0 && next < land;
            if (next >= cut && next < cut + gap) continue;
            hb(t, vx * (float)next / 1000, s < 0 ? 0 : air ? (float)(-16 * s * s) : -18, vx, air ? (float)(-32 * s) : 0, 0, (int)(next / 50));
        }
        interp_sample(&gb, &CFG, t, &go);
        float dx = go.pos[0] - prev[0], dz = go.pos[2] - prev[2];
        if (t > 0) most = fmaxf(most, sqrtf(dx * dx + dz * dz) - (float)(34 * dt / 1000));
        memcpy(prev, go.pos, sizeof prev);
    }
    return most;
}
static void test_vertical_fall(void)
{
    static const double DT[] = { 1, 5, 10, 33 };
    for (int i = 0; i < 4; i++) for (int cut = 2150; cut <= 3000; cut += 50) for (int gap = 100; gap <= 700; gap += 100) {
        float m = fall_step(0, cut, gap, DT[i]);
        CHECK(m < (DT[i] > 10 ? 0.5f : 0.15f), "vertical, lost %d + %d, dt %.0f: a step %.2f over the bound", cut, gap, DT[i], m);
    }
}

/* of the three candidate times the nearest wins, not the last one compared (kills "level = kept" dropped) */
static void test_nearest_of_three(void)
{
    interp_reset(&gb);
    for (int t = 1500; t <= 2350; t += 10) {
        int air = t >= 1900;
        if (t % 50 == 0 && t < 2000) hb(t, t * 0.001f, air ? (t - 1900) * 0.013f : 0, 1, air ? 13 : 0, air ? 6 : 0, t / 50);
        interp_sample(&gb, &CFG, t, &go);
    }
    hb(2355, 1.95f + 0.09f, 3.3f, 1, 0, 0, 47);
    CHECK(gb.shown_ms == 2050, "from %.2f, want the guess's own 2050", gb.shown_ms);
}

/* ---- item 3cb ---- */
/* A mantle as recorded (ledge 6.0, y as x here): the engine moves the player 3.4 up (and 0.39 on), 1.8 up and one frame later 2.39 on,
 * each in one frame; a heartbeat goes out every 55 ms, with the push of the legs as its velocity. */
static snap_t climber(double t, float x, float z, int mode) { return with_mode(mk(t, x, 0, z, 5.5f, 0, 0, 0), mode); }
static float line_dist(float x, float z, float x0, float z0, float x1, float z1)
{
    float dx = x1 - x0, dz = z1 - z0, u = ((x - x0) * dx + (z - z0) * dz) / (dx * dx + dz * dz);
    u = fminf(fmaxf(u, 0), 1);
    return hypotf(x - x0 - dx * u, z - z0 - dz * u);
}
static void test_mantle(void)
{
    static const float P[][2] = { { 2.29f, 3 }, { 2.29f, 3 }, { 2.68f, 6.41f }, { 2.68f, 6.41f }, { 5.07f, 8.22f }, { 5.07f, 8.22f }, { 5.07f, 9.01f } };
    interp_t b; interp_reset(&b);
    interp_out_t o;
    float off = 0, step = 0, was[2] = { 2.29f, 3 };
    int i = 0, corner = 0;
    for (double now = 0; now < 500; now += 1) {
        if (i < 7 && now == i * 55) { snap_t s = climber(now, P[i][0], P[i][1], 10); s.seq = (uint16_t)i++; interp_push(&b, &CFG, &s); }
        interp_sample(&b, &CFG, now, &o);
        float x = o.pos[0], z = o.pos[2], d = line_dist(x, z, 2.29f, 3, 2.68f, 6.41f);
        d = fminf(d, line_dist(x, z, 2.68f, 6.41f, 2.68f, 8.22f));
        d = fminf(d, line_dist(x, z, 2.68f, 8.22f, 5.07f, 8.22f));
        d = fminf(d, line_dist(x, z, 5.07f, 8.22f, 5.07f, 9.01f));
        off = fmaxf(off, d);
        step = fmaxf(step, hypotf(x - was[0], z - was[1]));
        corner += hypotf(x - 2.68f, z - 8.22f) < 0.1f;
        was[0] = x; was[1] = z;
    }
    CHECK(off < 0.01f, "a mantle %.3f off the player's way", off);
    CHECK(corner > 0 && step < 0.09f, "a mantle's corner %d, step %.3f per ms", corner, step);   /* 4.2 in 55 ms, evenly */
    CHECK(o.pos[0] == 5.07f && o.pos[2] == 9.01f, "a mantle ends at %.2f %.2f", o.pos[0], o.pos[2]);
}

/* The middle of the stretch from (0, 0, 0) to (x, y, z), 50 ms, modes ma and mn; pushed so that nothing else decides */
static interp_out_t stretch(float x, float y, float z, int ma, int mn, float t)
{
    interp_t b; interp_reset(&b);
    interp_out_t o;
    snap_t a = with_mode(mk(1000, 0, 0, 0, 5.5f, 0, 0, 0), ma), n = with_mode(mk(1050, x, y, z, 5.5f, 0, 0, 0), mn);
    interp_push(&b, &CFG, &a);
    interp_push(&b, &CFG, &n);
    interp_sample(&b, &CFG, 1000 + 50 * t + interp_delay(&b, &CFG), &o);
    return o;
}
static void test_mantle_or_straight(void)
{
#define AT(o, x, y, z) (fabsf((o).pos[0] - (x)) < 0.01f && fabsf((o).pos[1] - (y)) < 0.01f && fabsf((o).pos[2] - (z)) < 0.01f)
    interp_out_t o;
    o = stretch(1.2f, 1.6f, 2, 10, 10, 0.25f); CHECK(AT(o, 0, 0, 1), "mantle, up: %.2f %.2f %.2f", o.pos[0], o.pos[1], o.pos[2]);
    o = stretch(1.2f, 1.6f, 2, 10, 10, 0.75f); CHECK(AT(o, 0.6f, 0.8f, 2), "mantle, over: %.2f %.2f %.2f", o.pos[0], o.pos[1], o.pos[2]);
    CHECK(o.mode == 0 && o.reported, "a mantle's way: mode %d reported %d", o.mode, o.reported);
    o = stretch(1.2f, 1.6f, 2, 10, 0, 0.25f); CHECK(AT(o, 0, 0, 1), "the mantle's end is hidden: %.2f %.2f %.2f", o.pos[0], o.pos[1], o.pos[2]);
    CHECK(o.vel[0] == 5.5f, "a mantle's velocity %.2f", o.vel[0]);
    o = stretch(1.2f, 1.6f, 1, 10, 10, 0.25f); CHECK(AT(o, 0, 0, 0.75f), "mantle, 1 up and 2 over: %.2f %.2f %.2f", o.pos[0], o.pos[1], o.pos[2]);
    o = stretch(1.2f, 1.6f, 2, 10, 6, 0.25f); CHECK(AT(o, 0.3f, 0.4f, 0.5f), "a jump off the ledge: %.2f %.2f %.2f", o.pos[0], o.pos[1], o.pos[2]);
    /* straight: another mode, a mantle that begins, one that drops off, the drift at the wall while going up */
    static const int M[] = { 0, 1, 2, 3, 6, 7, 9, 14 };
    for (int i = 0; i < 8; i++) {
        o = stretch(1.2f, 1.6f, 2, M[i], 10, 0.25f);
        CHECK(AT(o, 0.3f, 0.4f, 0.5f), "from mode %d: %.2f %.2f %.2f", M[i], o.pos[0], o.pos[1], o.pos[2]);
    }
    o = stretch(1.2f, 1.6f, -2, 10, 10, 0.25f); CHECK(AT(o, 0.3f, 0.4f, -0.5f), "down: %.2f %.2f %.2f", o.pos[0], o.pos[1], o.pos[2]);
    o = stretch(0.6f, 0.79f, 2, 10, 10, 0.25f); CHECK(AT(o, 0.15f, 0.1975f, 0.5f), "0.992 level: %.2f %.2f %.2f", o.pos[0], o.pos[1], o.pos[2]);
    o = stretch(0.6f, 0.81f, 2, 10, 10, 0.25f); CHECK(o.pos[0] == 0 && o.pos[1] == 0 && o.pos[2] > 0.6f, "1.008 level: %.2f %.2f %.2f", o.pos[0], o.pos[1], o.pos[2]);
    /* heartbeats missing in between, on a lift: the same */
    interp_t b; interp_reset(&b);
    snap_t a = climber(1000, 0, 0, 10), n = climber(1050, 2, 2, 10);
    a.relobj = n.relobj = 5; n.seq = 2;
    interp_push(&b, &CFG, &a);
    interp_push(&b, &CFG, &n);
    interp_sample(&b, &CFG, 1012.5 + interp_delay(&b, &CFG), &o);
    CHECK(AT(o, 0, 0, 1) && o.relobj == 5, "a hole on a lift: %.2f %.2f %.2f", o.pos[0], o.pos[1], o.pos[2]);
}

int main(void)
{
    test_mantle();
    test_mantle_or_straight();
    test_nearest_of_three();
    test_step_at_a_landing();
    test_step_waits_for_the_edge();
    test_step_at_an_edge();
    test_vertical_fall();
    test_jump_that_drifts();
    test_guess_or_level();
    test_guess_on_path();
    test_place_kept();
    test_place_kept_up();
    test_teleport_from_a_stand();
    test_very_steep();
    test_not_past_the_wanted_time();
    test_jump_on_the_spot();
    test_late_hole_from_a_stand();
    test_comes_back_to_the_delay();
    test_new_path_during_a_guess();
    test_missing_cases();
    test_two_in_a_short_frame();
    test_late_hole();
    test_catch_up_is_bounded();
    test_catch_up_follows_the_path();
    test_no_way_no_catch_up();
    test_catch_up_keeps_pace();
    test_catch_up_or_snap();
    test_no_outage_no_bound();
    test_late_then_new();
    test_catch_up_from_a_stand();
    test_stand_with_the_seq();
    test_extrapolation_follows_the_path();
    test_extrapolation_up_and_down();
    test_jump_inside_a_gap();
    test_flight_between_heights();
    test_flights_that_do_not_fit();
    test_straight_gaps();
    test_extrapolation_in_the_air();
    test_no_extrapolation();
    test_reported();
    test_place_refused();
    test_loss_does_not_freeze();
    test_moving_gap();
    test_rest_gaps();
    test_turn_on_the_spot();
    test_turn_hidden_in_a_batch();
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
