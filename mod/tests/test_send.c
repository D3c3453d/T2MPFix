/* Host-side tests for send_rule.h (send_fix's decision): gcc -O1 -I../src test_send.c -lm && ./a.out */
#include "send_rule.h"
#include <stdio.h>
#include <string.h>

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static const float zero[3] = { 0, 0, 0 };

/* A sender standing still at P with heading 1000, last sent the same state 50 ms ago (the interval). */
static const float P[3] = { 10, 20, 3 };

/* The decisions of the rule before item 7: no rest repeats owed (a fresh send_rest_t). */
static int why(uint32_t since, const float *pos, const float *vel, uint16_t hd, const float *svel, int32_t rel,
               float lift)
{
    send_rest_t r = { 0 };
    return send_force_why(since, 50, pos, vel, hd, P, svel, 1000, rel, lift, &r);
}

static int why10(uint32_t since, uint32_t interval, const float *pos, const float *vel, uint16_t hd, const float *spos,
                 const float *svel, uint16_t shd, int32_t rel, float lift)
{
    send_rest_t r = { 0 };
    return send_force_why(since, interval, pos, vel, hd, spos, svel, shd, rel, lift, &r);
}

/* A sender at `fps`: walks along x at 3 u/s until stop_ms (velocity 0 from then on), then stands; turns (heading +40
 * per frame) during [turn_from, turn_to). Stock never sends. Returns the number of forced sends in [from, to) of sim
 * time and their times in at[] (up to 16). */
static int simulate(int fps, uint32_t stop_ms, uint32_t turn_from, uint32_t turn_to, uint32_t from, uint32_t to,
                    uint32_t *at)
{
    send_rest_t rest = { 0 };
    float spos[3] = { 0 }, svel[3] = { 0 };
    uint16_t shd = 0, hd = 0;
    uint32_t last = 0;
    int n = 0;
    for (int f = 0; f * 1000 / fps < 20000; f++) {
        uint32_t t = (uint32_t)(f * 1000 / fps);
        float x = 3.0f * (float)(t < stop_ms ? t : stop_ms) / 1000.0f;
        float pos[3] = { x, 0, 0 }, vel[3] = { t < stop_ms ? 3.0f : 0.0f, 0, 0 };
        if (t >= turn_from && t < turn_to) hd = (uint16_t)(hd + 40);
        if (send_force_why(t - last, 50, pos, vel, hd, spos, svel, shd, 0, 0, &rest)) {
            last = t;
            memcpy(spos, pos, sizeof spos);
            memcpy(svel, vel, sizeof svel);
            shd = hd;
            if (t >= from && t < to) {
                if (n < 16) at[n] = t;
                n++;
            }
        }
    }
    return n;
}

int main(void)
{
    /* Off moving terrain (relobj 0): the rule as it was before item 4. */
    CHECK(why(50, P, zero, 1000, zero, 0, 0) == 0, "standing still, nothing changed: stock decides");
    float m1[3] = { 10.03f, 20, 3 }, m2[3] = { 10.01f, 20, 3 }, mz[3] = { 10, 20, 3.021f };
    CHECK(why(50, m1, zero, 1000, zero, 0, 0) == SEND_WHY_MOVED, "moved 0.03");
    CHECK(why(50, m2, zero, 1000, zero, 0, 0) == 0, "moved 0.01 is not a move");
    CHECK(why(50, mz, zero, 1000, zero, 0, 0) == SEND_WHY_MOVED, "moved 0.021 up: every axis counts");
    float v1[3] = { 0, 0.06f, 0 }, v2[3] = { 0.04f, 0, 0 }, vz[3] = { 0, 0, -0.06f };
    CHECK(why(50, P, v1, 1000, zero, 0, 0) == SEND_WHY_MOVING, "velocity 0.06");
    CHECK(why(50, P, v2, 1000, zero, 0, 0) == 0, "velocity 0.04 is standing");
    CHECK(why(50, P, vz, 1000, zero, 0, 0) == SEND_WHY_MOVING, "falling 0.06");
    CHECK(why(50, P, zero, 1000, v1, 0, 0) == SEND_WHY_MOVING, "stopped, the last sent still moving: one final send");
    CHECK(why(50, P, zero, 1001, zero, 0, 0) == SEND_WHY_TURNED, "turned by one unit");
    CHECK(why(50, P, zero, 0, zero, 0, 0) == SEND_WHY_TURNED, "turned across 0");
    CHECK(why(50, m1, v1, 1001, zero, 0, 0) == (SEND_WHY_MOVED | SEND_WHY_MOVING | SEND_WHY_TURNED), "all three");

    /* The interval: no forced send until interval_ms have passed since the last send (stock's or ours). */
    CHECK(why(49, m1, v1, 1001, v1, 0, 0) == 0, "49 ms after the last send: wait");
    CHECK(why(0, m1, v1, 1001, v1, 0, 0) == 0, "same ms as the last send: wait");
    CHECK(why(50, m1, zero, 1000, zero, 0, 0) != 0, "exactly the interval: send");
    CHECK(why(60000, m1, zero, 1000, zero, 0, 0) != 0, "long after: send");
    CHECK(why10(99, 100, m1, zero, 1000, P, zero, 1000, 0, 0) == 0
          && why10(100, 100, m1, zero, 1000, P, zero, 1000, 0, 0) == SEND_WHY_MOVED, "interval 100");
    CHECK(why10(0, 0, m1, zero, 1000, P, zero, 1000, 0, 0) == SEND_WHY_MOVED, "interval 0: every frame");

    /* On moving terrain (relobj != 0): positions and velocity are relative to it, so a rider standing on a moving
     * lift looks still. The lift's own speed makes them move in the world. */
    CHECK(why(50, P, zero, 1000, zero, 27, 2.0f) == SEND_WHY_LIFT, "standing on a lift moving 2 u/s");
    CHECK(why(50, P, zero, 1000, zero, 27, 0.06f) == SEND_WHY_LIFT, "lift creeping 0.06 u/s");
    CHECK(why(50, P, zero, 1000, zero, 27, 0.04f) == 0, "lift at rest (0.04 u/s): stock decides");
    CHECK(why(50, P, zero, 1000, zero, 27, 0) == 0, "lift at rest: stock decides");
    CHECK(why(49, P, zero, 1000, zero, 27, 2.0f) == 0, "lift moving, interval not over: wait");
    CHECK(why(50, P, zero, 1000, zero, 0, 2.0f) == 0, "a lift speed without relobj is ignored");
    CHECK(why(50, m1, zero, 1000, zero, 27, 0) == SEND_WHY_MOVED, "walking on a lift at rest");
    CHECK(why(50, m1, v1, 1000, zero, 35, 2.1f) == (SEND_WHY_MOVED | SEND_WHY_MOVING | SEND_WHY_LIFT),
          "walking on a moving platform");
    CHECK(why(50, P, zero, 1001, zero, 35, 0) == SEND_WHY_TURNED, "turning on a lift at rest");
    /* Exactly at the thresholds: not a move, not moving (strict >, as the old force()). */
    const float pt[3] = { SEND_MOVED, 0, 0 }, vt[3] = { SEND_MOVING, 0, 0 };
    CHECK(why10(50, 50, pt, zero, 0, zero, zero, 0, 0, 0) == 0, "moved exactly 0.02 is not a move");
    CHECK(why10(50, 50, zero, vt, 0, zero, zero, 0, 0, 0) == 0, "velocity exactly 0.05 is standing");
    CHECK(why10(50, 50, zero, zero, 0, zero, zero, 0, 27, SEND_LIFT_MOVING) == 0,
          "lift exactly at the threshold");

    /* lift_speed(): the speed of the moving terrain from its world position at successive decides. */
    lift_track_t lt = { 0 };
    float a[3] = { 50, 0, 10 }, b[3] = { 50, 0, 10.2f }, c[3] = { 50.3f, 0.4f, 10.2f };
    CHECK(lift_speed(&lt, 27, a, 1000) == 0, "first sample of a lift: speed unknown, 0");
    float s = lift_speed(&lt, 27, b, 1100);
    CHECK(s > 1.99f && s < 2.01f, "0.2 up in 100 ms = 2 u/s (got %f)", s);
    s = lift_speed(&lt, 27, b, 1100);
    CHECK(s > 1.99f && s < 2.01f, "sim time stood still (pause, same ms): keep the last speed (got %f)", s);
    s = lift_speed(&lt, 27, c, 1200);
    CHECK(s > 4.99f && s < 5.01f, "0.3, 0.4 sideways in 100 ms = 5 u/s (got %f)", s);
    s = lift_speed(&lt, 27, c, 1216);
    CHECK(s == 0, "a frame later, still there: at rest (got %f)", s);
    CHECK(lift_speed(&lt, 30, b, 1232) == 0, "another lift: first sample again");
    s = lift_speed(&lt, 30, a, 1332);
    CHECK(s > 1.99f && s < 2.01f, "then its speed (got %f)", s);
    CHECK(lift_speed(&lt, 0, zero, 1348) == 0, "off the lift: 0");
    CHECK(lift_speed(&lt, 30, b, 1364) == 0, "back on the same lift: a new first sample (no speed across the gap)");
    CHECK(lift_speed(&lt, 30, a, 900) == 0, "sim time went back (mission reload): a new first sample");
    s = lift_speed(&lt, 30, b, 1000);
    CHECK(s > 1.99f && s < 2.01f, "and the speed after it (got %f)", s);
    s = lift_speed(&lt, 30, b, 1000 + 0xffffffffu);
    CHECK(s == 0, "sim time behind by one ms reads as went back, not 4e9 ms (got %f)", s);

    /* Coming to rest (item 7): after the activity ends, the rest state goes out SEND_REST_REPEATS more times,
     * SEND_REST_REPEAT_MS apart, then nothing (stock decides). */
    uint32_t at[16];
    int n = simulate(60, 2000, 99999, 99999, 2000, 20000, at);
    CHECK(SEND_REST_REPEATS == 4 && SEND_REST_REPEAT_MS == 300 && n == 5,
          "60 fps: the stopped heartbeat and 4 repeats (got %d)", n);
    CHECK(n >= 5 && at[0] < 2050 && at[1] - at[0] >= 300 && at[1] - at[0] < 317 && at[4] - at[3] >= 300
          && at[4] - at[3] < 317, "spaced 300 ms to the next frame (%u %u %u %u %u)", at[0], at[1], at[2], at[3], at[4]);
    n = simulate(25, 2000, 99999, 99999, 2000, 20000, at);
    CHECK(n == 1 + SEND_REST_REPEATS && at[4] - at[0] >= 4 * 300 && at[4] - at[0] <= 4 * 320,
          "25 fps: the same count, frame-rounded spacing (got %d, %u..%u)", n, at[0], at[4]);
    n = simulate(60, 2000, 99999, 99999, 0, 2000, at);
    CHECK(n > 30, "while walking: every interval (got %d)", n);
    n = simulate(60, 0, 99999, 99999, 0, 20000, at);
    CHECK(n == 0, "never moved: no repeats (got %d)", n);
    n = simulate(60, 0, 3000, 3300, 3300, 20000, at);
    CHECK((n == SEND_REST_REPEATS || n == 1 + SEND_REST_REPEATS) && at[n - 1] >= 3300 + 4 * 300,
          "a turn on the spot: repeats after it too (the final heading may go out at 3300; got %d)", n);
    CHECK(simulate(60, 0, 3000, 3300, 0, 3000, at) == 0, "standing before the turn: nothing (got %d)", n);
    /* the counter: activity resets it, each repeat uses one, none below 0 */
    send_rest_t r = { 0 };
    float v1x[3] = { 0, 0.06f, 0 };
    CHECK(send_force_why(10, 50, P, v1x, 1000, P, zero, 1000, 0, 0, &r) == 0 && r.left == SEND_REST_REPEATS,
          "moving inside the interval: no send yet, repeats owed");
    CHECK(send_force_why(299, 50, P, zero, 1000, P, zero, 1000, 0, 0, &r) == 0 && r.left == SEND_REST_REPEATS,
          "at rest 299 ms after the last send: wait");
    CHECK(send_force_why(300, 50, P, zero, 1000, P, zero, 1000, 0, 0, &r) == SEND_WHY_REST
          && r.left == SEND_REST_REPEATS - 1, "300 ms: a repeat");
    r.left = 1;
    CHECK(send_force_why(300, 50, P, zero, 1000, P, zero, 1000, 0, 0, &r) == SEND_WHY_REST && r.left == 0, "the last");
    CHECK(send_force_why(60000, 50, P, zero, 1000, P, zero, 1000, 0, 0, &r) == 0 && r.left == 0, "then none");
    CHECK(send_force_why(50, 50, P, zero, 1001, P, zero, 1000, 0, 0, &r) == SEND_WHY_TURNED
          && r.left == SEND_REST_REPEATS, "a turn owes them again");
    r.left = 2;
    CHECK(send_force_why(50, 50, P, zero, 1000, P, zero, 1000, 27, 2.0f, &r) == SEND_WHY_LIFT
          && r.left == SEND_REST_REPEATS, "a moving lift too");
    CHECK(send_force_why(499, 500, P, zero, 1000, P, zero, 1000, 0, 0, &r) == 0
          && send_force_why(500, 500, P, zero, 1000, P, zero, 1000, 0, 0, &r) == SEND_WHY_REST,
          "an interval over 300 ms spaces the repeats too");

    /* send_pos_omitted(): the engine's facing-only test (0x554ac0 with 0x68e9c0): position and velocity within 0.02
     * per axis of the last sent. */
    float pa[3] = { 10.019f, 19.981f, 3.0f }, pb[3] = { 10.021f, 20, 3 }, pc[3] = { 10, 20, 3.021f };
    float va[3] = { 5.48f, 0.43f, 0 }, vb[3] = { 5.48f, 0.43f, 0 }, vc[3] = { 5.48f, 0.451f, 0 };
    CHECK(send_pos_omitted(P, zero, P, zero), "at rest, nothing changed: facing only");
    CHECK(send_pos_omitted(pa, zero, P, zero), "0.019 off on x and y: the same");
    CHECK(!send_pos_omitted(pb, zero, P, zero) && !send_pos_omitted(pc, zero, P, zero), "0.021 off on x or z: moved");
    CHECK(send_pos_omitted(P, va, P, vb), "pushing against a wall (same velocity, same place): facing only");
    CHECK(!send_pos_omitted(P, va, P, vc), "velocity 0.021 off on y: not");
    CHECK(!send_pos_omitted(P, va, P, zero), "stopping: not");
    const float pe[3] = { SEND_SAME_EPS, 0, -SEND_SAME_EPS }, py[3] = { 0, SEND_SAME_EPS, 0 };
    CHECK(send_pos_omitted(pe, zero, zero, zero) && send_pos_omitted(zero, pe, zero, zero)
          && send_pos_omitted(py, zero, zero, zero) && send_pos_omitted(zero, py, zero, zero),
          "exactly 0.02 off is the same (<=, as 0x68e9c0)");
    /* send_keep_pos(): the bump fix_send.c applies to the ghost's last sent position on a forced send */
    float sp[3] = { 10, 20, 3 }, sv[3] = { 5.48f, 0.43f, 0 };
    CHECK(send_keep_pos(P, va, sp, sv) == 1 && sp[0] == P[0] + 1.0f && sp[1] == P[1] && sp[2] == P[2]
          && !send_pos_omitted(P, va, sp, sv), "facing only -> last sent x moved 1 off, now a position message");
    float sq[3] = { 10.5f, 20, 3 };
    CHECK(send_keep_pos(P, va, sq, sv) == 0 && sq[0] == 10.5f, "already a position message: untouched");
    CHECK(send_keep_pos(P, zero, sp, sv) == 0 && sp[0] == P[0] + 1.0f, "velocity changed: untouched");
    float bumped[3] = { P[0] + 1.0f, P[1], P[2] };
    CHECK(!send_pos_omitted(P, zero, bumped, zero), "with the last sent x moved by 1 (fix_send.c): not");

    /* send_guarantee(): flag bit 0 (guaranteed, accepted even if late) on a forced send where stock would have set it
     * after its 100 ms interval: a relobj change, a stop, the end of a turn on the spot (item 7b). */
    const float vs[3] = { 0, 0, 0.0004f }, vn[3] = { -0.0f, 0, -0.0f };
    for (int ax = 0; ax < 3; ax++) {
        float v[3] = { 0 };
        v[ax] = -0.3f;
        CHECK(send_guarantee(0x18, zero, v, 0, 0) == 0x19, "a stop (last sent moving on axis %d): bit 0, the rest kept", ax);
        CHECK(send_guarantee(0x18, v, v, 0, 0) == 0x18, "still moving on axis %d: no bit 0", ax);
    }
    CHECK(send_guarantee(0x18, zero, zero, 0, 0) == 0x18, "at rest, the last sent too (a rest repeat): no bit 0");
    CHECK(send_guarantee(0x18, v1, zero, 0, 0) == 0x18, "starting to move: no bit 0");
    CHECK(send_guarantee(0x18, vs, va, 0, 0) == 0x18, "slowed to 0.0004: not a stop yet (stock tests for exactly 0)");
    CHECK(send_guarantee(0x18, zero, vs, 0, 0) == 0x19, "and from 0.0004 to 0: the stop");
    CHECK(send_guarantee(0x18, vn, va, 0, 0) == 0x19, "-0.0 is 0 (stock masks the sign)");
    CHECK(send_guarantee(0x18, zero, vn, 0, 0) == 0x18, "-0.0 in the last sent is 0 too");
    CHECK(send_guarantee(0x41c, va, va, 0, 0) == 0x41d, "stepped onto a lift (flag 4) while walking: bit 0");
    CHECK(send_guarantee(0x1c, va, va, 0, 0) == 0x1d, "stepped off it: bit 0");
    CHECK(send_guarantee(0x418, va, va, 0, 0) == 0x418, "riding (flag 0x400, the same object): no bit 0");
    CHECK(send_guarantee(0x18, zero, zero, 0, -700) == 0x19, "standing, the turn rate went to 0: bit 0");
    CHECK(send_guarantee(0x18, zero, zero, 0, 1) == 0x19, "any last sent turn rate");
    CHECK(send_guarantee(0x18, zero, zero, 90, -700) == 0x18, "still turning: no bit 0");
    CHECK(send_guarantee(0x18, zero, zero, 90, 0) == 0x18, "a turn begins: no bit 0");
    CHECK(send_guarantee(0x1a, zero, zero, 0, -700) == 0x1a, "flag 2: the field is no turn rate");
    CHECK(send_guarantee(0x18, va, va, 0, -700) == 0x18, "a turn that ends while walking: the next send repeats it");
    CHECK(send_guarantee(0x19, va, va, 0, 0) == 0x19 && send_guarantee(0x19, zero, va, 0, 0) == 0x19, "bit 0 already set: kept");
    const float vd[3] = { 2.5f, -2.5f, 0 }, vt2[3] = { 0, 1e-6f, 0 };
    CHECK(send_guarantee(0x18, vd, va, 0, 0) == 0x18, "moving diagonally (the sum is 0): no stop");
    CHECK(send_guarantee(0x18, vt2, va, 0, 0) == 0x18, "1e-6 is not 0");
    CHECK(send_guarantee(0x18, zero, zero, -90, -700) == 0x18 && send_guarantee(0x18, zero, zero, 1, -700) == 0x18
          && send_guarantee(0x18, zero, zero, 256, -700) == 0x18, "any turn rate but 0 is still turning");
    CHECK(send_guarantee(0x08, zero, va, 0, 0) == 0x09, "only bit 0 is added");
    CHECK(send_turn_rate(0x18, -700) == -700 && send_turn_rate(0x19, 700) == 700 && send_turn_rate(0x1a, -700) == 0
          && send_turn_rate(0x1b, 700) == 0 && send_turn_rate(0x18, 100) == 100 && send_turn_rate(0x1c, -700) == -700
          && send_turn_rate(0x418, -700) == -700 && send_turn_rate(0xc018, -700) == -700, "the reported turn rate");
    CHECK(send_guarantee(0x1a, zero, va, 0, 0) == 0x1b && send_guarantee(0x18, zero, va, 90, 0) == 0x19,
          "a stop counts with flag 2 and while turning too");
    CHECK(send_guarantee(0x418, zero, va, 0, 0) == 0x419 && send_guarantee(0x418, zero, zero, 0, -700) == 0x419,
          "a stop and a turn's end on a lift too (velocity relative to it)");
    CHECK(send_guarantee(0x1e, va, va, 0, 0) == 0x1f, "a relobj change with flag 2 too");

    printf(fails ? "send: %d FAILED\n" : "send: all passed\n", fails);
    return fails != 0;
}
