/* send_fix's decision: whether to send the local player's heartbeat now although stock said no.
 * Pure C, no Windows or engine dependencies, unit-tested on the host (tests/test_send.c).
 *
 * Stock's send decision (0x554fe0) fills the whole heartbeat before it decides, on every path but one (no physics
 * model: the caller checks that). On moving terrain (a lift, a platform: relobj != 0, flag 0x400) it writes the
 * position relative to that object (0x5532a0) and, in one of its two velocity branches, the velocity minus the object's
 * (0x553260; Observed in game: 0 on a lift after the heartbeat when it starts), so a rider standing on a moving lift
 * has a constant position and no velocity in the heartbeat. Only the lift's own motion shows that the
 * rider moves in the world: lift_speed() measures it from the object's world position. */
#pragma once
#include <math.h>
#include <stdint.h>

#define SEND_MOVED       0.02f   /* units the heartbeat position moved since the last one sent */
#define SEND_MOVING      0.05f   /* u/s: heartbeat velocity, now or in the last one sent (one final "stopped") */
#define SEND_LIFT_MOVING 0.05f   /* u/s: the moving terrain under the player */

enum { SEND_WHY_MOVED = 1, SEND_WHY_MOVING = 2, SEND_WHY_TURNED = 4, SEND_WHY_LIFT = 8 };

static inline float send_len3(const float *v) { return sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); }

/* Why to force a send (SEND_WHY_* bits), 0 = leave it to stock. since_ms: sim time since the last send (stock's or
 * ours); pos/vel/heading: the heartbeat stock just filled; sent_*: the last one sent; relobj: hb+0x22; lift_speed:
 * lift_speed() of that object. Positions are relative to relobj when it is not 0. */
static inline int send_force_why(uint32_t since_ms, uint32_t interval_ms, const float pos[3], const float vel[3],
                                 uint16_t heading, const float sent_pos[3], const float sent_vel[3],
                                 uint16_t sent_heading, int32_t relobj, float lift_speed)
{
    if (since_ms < interval_ms) return 0;
    float d[3] = { pos[0] - sent_pos[0], pos[1] - sent_pos[1], pos[2] - sent_pos[2] };
    int why = 0;
    if (send_len3(d) > SEND_MOVED) why |= SEND_WHY_MOVED;
    if (send_len3(vel) > SEND_MOVING || send_len3(sent_vel) > SEND_MOVING) why |= SEND_WHY_MOVING;
    if (heading != sent_heading) why |= SEND_WHY_TURNED;
    if (relobj && lift_speed > SEND_LIFT_MOVING) why |= SEND_WHY_LIFT;
    return why;
}

typedef struct {
    int32_t  relobj;      /* 0: no sample */
    float    pos[3];      /* its world position at t_ms */
    uint32_t t_ms;        /* sim time */
    float    speed;       /* u/s, from the last two samples */
} lift_track_t;

/* The speed of the moving terrain `relobj` (0: none) whose world position is pos at sim time t_ms, from the previous
 * sample. 0 on the first sample of an object (also after leaving it or a step back in sim time); the last speed while
 * sim time stands still (two decides in one ms, a pause). */
static inline float lift_speed(lift_track_t *lt, int32_t relobj, const float pos[3], uint32_t t_ms)
{
    int32_t dt = (int32_t)(t_ms - lt->t_ms);
    if (!relobj || relobj != lt->relobj || dt < 0) {
        lt->relobj = relobj;
        lt->speed = 0;
    } else if (dt == 0) {
        return lt->speed;
    } else {
        float d[3] = { pos[0] - lt->pos[0], pos[1] - lt->pos[1], pos[2] - lt->pos[2] };
        lt->speed = send_len3(d) * 1000.0f / (float)dt;
    }
    lt->pos[0] = pos[0];
    lt->pos[1] = pos[1];
    lt->pos[2] = pos[2];
    lt->t_ms = t_ms;
    return lt->speed;
}
