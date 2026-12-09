/* Host-side tests for send_rule.h (send_fix's decision): gcc -O1 -I../src test_send.c -lm && ./a.out */
#include "send_rule.h"
#include <stdio.h>

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static const float zero[3] = { 0, 0, 0 };

/* A sender standing still at P with heading 1000, last sent the same state 50 ms ago (the interval). */
static const float P[3] = { 10, 20, 3 };

static int why(uint32_t since, const float *pos, const float *vel, uint16_t hd, const float *svel, int32_t rel,
               float lift)
{
    return send_force_why(since, 50, pos, vel, hd, P, svel, 1000, rel, lift);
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
    CHECK(send_force_why(99, 100, m1, zero, 1000, P, zero, 1000, 0, 0) == 0
          && send_force_why(100, 100, m1, zero, 1000, P, zero, 1000, 0, 0) == SEND_WHY_MOVED, "interval 100");
    CHECK(send_force_why(0, 0, m1, zero, 1000, P, zero, 1000, 0, 0) == SEND_WHY_MOVED, "interval 0: every frame");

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
    CHECK(send_force_why(50, 50, pt, zero, 0, zero, zero, 0, 0, 0) == 0, "moved exactly 0.02 is not a move");
    CHECK(send_force_why(50, 50, zero, vt, 0, zero, zero, 0, 0, 0) == 0, "velocity exactly 0.05 is standing");
    CHECK(send_force_why(50, 50, zero, zero, 0, zero, zero, 0, 27, SEND_LIFT_MOVING) == 0,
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

    printf(fails ? "send: %d FAILED\n" : "send: all passed\n", fails);
    return fails != 0;
}
