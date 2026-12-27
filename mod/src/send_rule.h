/* send_fix's decision: whether to send the local player's heartbeat now although stock said no.
 * Pure C, no Windows or engine dependencies, unit-tested on the host (tests/test_send.c).
 *
 * Stock's send decision (0x554fe0) fills the whole heartbeat before it decides, on every path but one (no physics
 * model: the caller checks that). On moving terrain (a lift, a platform: relobj != 0, flag 0x400) it writes the
 * position relative to that object (0x5532a0) and, in one of its two velocity branches, the velocity minus the object's
 * (0x553260; Observed in game: 0 on a lift after the heartbeat when it starts), so a rider standing on a moving lift
 * has a constant position and no velocity in the heartbeat. Only the lift's own motion shows that the
 * rider moves in the world: lift_speed() measures it from the object's world position.
 *
 * Coming to rest (refine item 7): the final "stopped" heartbeat (velocity 0 after a moving one) is the only news that
 * the player stopped; stock then stays silent for as long as the player rests (its predictor, run on our own last sent
 * state, has nothing to correct; there is no keep-alive). Stock sends that heartbeat guaranteed, and so does a forced send
 * since refine item 7b (send_guarantee() below); until then a lost one left the avatar resting off its place (recv_fix:
 * extrapolated up to 100 ms, then held), facing the last sent heading. After any activity (moved, moving, turned, lift)
 * ends, the rest state is sent again SEND_REST_REPEATS times, SEND_REST_REPEAT_MS apart. Stops no longer need that; it
 * still covers what nothing guarantees: a position that changes while the velocity is 0 (a teleport, a slide on a lift),
 * lost for good only with probability p^5 (p the loss rate). The spacing keeps them out of recv_fix's jitter estimate: interp_push() treats a receive gap over 3x the
 * send interval (150 ms) after a snapshot at rest (and not in a turn) as idle and re-times it instead of averaging it in.
 *
 * Such a repeat must carry the position. The send (0x554d40 -> 0x554ac0, Observed in the disassembly at
 * 0x554af3..0x554b37) picks the smallest message that describes the change: when the flags are unchanged and both the
 * velocity and the position equal the last sent ones within 0.02 per axis (0x68e9c0, epsilon at 0x81a3b0), it sends
 * the facing only (0xab9e28), and the receiver fills position and velocity from what it holds. A repeat at rest (or a
 * player pushing against a wall: velocity unchanged, position unchanged) then repeats nothing of the position, and
 * one lost position heartbeat stays wrong. send_pos_omitted() is that test; fix_send.c then moves the last sent
 * position out of the match just for this send (0x5556a0 calls 0x554d40 right after the decide, which reads it only
 * there and then overwrites it with the new heartbeat). */
#pragma once
#include <math.h>
#include <stdint.h>

#define SEND_MOVED       0.02f   /* units the heartbeat position moved since the last one sent */
#define SEND_MOVING      0.05f   /* u/s: heartbeat velocity, now or in the last one sent (one final "stopped") */
#define SEND_LIFT_MOVING 0.05f   /* u/s: the moving terrain under the player */
#define SEND_REST_REPEATS   4     /* rest-state heartbeats after the activity ends */
#define SEND_REST_REPEAT_MS 300   /* their spacing (at least the send interval) */

enum { SEND_WHY_MOVED = 1, SEND_WHY_MOVING = 2, SEND_WHY_TURNED = 4, SEND_WHY_LIFT = 8, SEND_WHY_REST = 16 };

/* The rest-state repeats still owed; zeroed = none (no repeats before the player first moves). */
typedef struct {
    int left;
} send_rest_t;

static inline float send_len3(const float *v) { return sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); }

/* Why to force a send (SEND_WHY_* bits), 0 = leave it to stock. since_ms: sim time since the last send (stock's or
 * ours); pos/vel/heading: the heartbeat stock just filled; sent_*: the last one sent; relobj: hb+0x22; lift_speed:
 * lift_speed() of that object. Positions are relative to relobj when it is not 0. rest: this player's repeats owed,
 * updated here (call it on every decide stock said no to, and send whenever it returns non-zero). */
static inline int send_force_why(uint32_t since_ms, uint32_t interval_ms, const float pos[3], const float vel[3],
                                 uint16_t heading, const float sent_pos[3], const float sent_vel[3],
                                 uint16_t sent_heading, int32_t relobj, float lift_speed, send_rest_t *rest)
{
    float d[3] = { pos[0] - sent_pos[0], pos[1] - sent_pos[1], pos[2] - sent_pos[2] };
    int why = 0;
    if (send_len3(d) > SEND_MOVED) why |= SEND_WHY_MOVED;
    if (send_len3(vel) > SEND_MOVING || send_len3(sent_vel) > SEND_MOVING) why |= SEND_WHY_MOVING;
    if (heading != sent_heading) why |= SEND_WHY_TURNED;
    if (relobj && lift_speed > SEND_LIFT_MOVING) why |= SEND_WHY_LIFT;
    if (why) {
        rest->left = SEND_REST_REPEATS;   /* repeat the state once the activity ends */
        return since_ms >= interval_ms ? why : 0;
    }
    uint32_t gap = interval_ms > SEND_REST_REPEAT_MS ? interval_ms : SEND_REST_REPEAT_MS;
    if (rest->left > 0 && since_ms >= gap) {
        rest->left--;
        return SEND_WHY_REST;
    }
    return 0;
}

/* Whether the engine would send this heartbeat without its position (facing only): position and velocity equal the
 * last sent ones within SEND_SAME_EPS on every axis (0x68e9c0 tests |a - b| <= eps per axis). The flags are not
 * checked: when they changed, the engine already sends a larger message. */
#define SEND_SAME_EPS 0.02f   /* 0x81a3b0 */
static inline int send_same_axes(const float *a, const float *b)
{
    return fabsf(a[0] - b[0]) <= SEND_SAME_EPS && fabsf(a[1] - b[1]) <= SEND_SAME_EPS
        && fabsf(a[2] - b[2]) <= SEND_SAME_EPS;
}
static inline int send_pos_omitted(const float pos[3], const float vel[3], const float sent_pos[3],
                                   const float sent_vel[3])
{
    return send_same_axes(vel, sent_vel) && send_same_axes(pos, sent_pos);
}

/* Make a forced send carry its position: if the engine would send the facing only, move the last sent position (in
 * the ghost, lg+0x10) 1 unit off on x, out of the 0.02 match; 0x554d40 overwrites it with this heartbeat right after.
 * Returns 1 if it did. */
static inline int send_keep_pos(const float pos[3], const float vel[3], float sent_pos[3], const float sent_vel[3])
{
    if (!send_pos_omitted(pos, vel, sent_pos, sent_vel)) return 0;
    sent_pos[0] = pos[0] + 1.0f;
    return 1;
}

/* The heartbeat flags for a forced send: `flags` (hb+0x1e, as stock's decide left them), with bit 0 added where stock
 * would have sent this news itself. Bit 0 makes the send guaranteed (0x554dfb) and lets the receiver take its mode and
 * relobj even when it arrives after a newer one (0x553a42). In three cases stock sets it only after the player's 100 ms
 * minimum interval (0x55542e), so a send forced at 50 ms takes the news first, and the last sent state then no longer
 * differs (the others, such as a mode change, come before the interval check: stock says yes and nothing is forced):
 *   - the moving terrain under the player changed (flag 4, 0x555442);
 *   - a stop: the velocity is exactly 0 and the last sent one is not (0x55544a..0x55546a; the sign of a 0 is ignored);
 *   - a turn on the spot ended: the turn rate is 0 and the last sent one is not. (Stock: two frames without turning,
 *     lg+0xb4 <= -2, while the last sent rate is not 0; it then zeroes the rate, 0x55547b..0x5554a9. The rate is the
 *     average over the last 8 frames (0x554eb0), so a forced send within them still carries one, and stock's own
 *     guaranteed heartbeat follows 100 ms later, unless another send is forced before it, as on a moving lift: the first
 *     one with rate 0 leaves stock nothing to send.)
 * A turn that ends while the player moves stays unguaranteed on purpose: the next send, 50 ms later, repeats it, and a lost
 * guaranteed heartbeat holds up all the ones behind it for a round trip. Flag 2: the rate field holds no turn rate. */
#define SEND_HB_GUARANTEED     0x1
#define SEND_HB_NO_TURN_RATE   0x2
#define SEND_HB_RELOBJ_CHANGED 0x4
/* The turn rate a heartbeat reports: 0 if its field holds none. */
static inline int16_t send_turn_rate(uint16_t flags, int16_t angvel) { return flags & SEND_HB_NO_TURN_RATE ? 0 : angvel; }
static inline int send_is_zero3(const float *v) { return v[0] == 0 && v[1] == 0 && v[2] == 0; }
static inline uint16_t send_guarantee(uint16_t flags, const float vel[3], const float sent_vel[3], int16_t angvel,
                                      int16_t sent_angvel)
{
    int standing = send_is_zero3(vel);
    if ((flags & SEND_HB_RELOBJ_CHANGED) || (standing && !send_is_zero3(sent_vel))
        || (standing && !(flags & SEND_HB_NO_TURN_RATE) && angvel == 0 && sent_angvel != 0))
        return flags | SEND_HB_GUARANTEED;
    return flags;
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
