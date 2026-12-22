#include "interp.h"
#include <math.h>
#include <string.h>

static snap_t *at(interp_t *b, int i) { return &b->s[(b->head + i) % INTERP_SLOTS]; }
static const snap_t *cat(const interp_t *b, int i) { return &b->s[(b->head + i) % INTERP_SLOTS]; }

void interp_reset(interp_t *b) { memset(b, 0, sizeof *b); }

static float dist3(const float *a, const float *b)
{
    float dx = a[0] - b[0], dy = a[1] - b[1], dz = a[2] - b[2];
    return sqrtf(dx * dx + dy * dy + dz * dz);
}

#define REST_SPEED 0.05f   /* u/s: slower is standing (send_rule.h's threshold) */
#define DELAY_SLEW 0.1     /* the delay changes by at most this share of the elapsed time */
#define FALL_SPEED 4.0f    /* u/s down: faster is a fall (a run down a 1:4 slope: 2.8) */
#define STEP_MIN 0.01f     /* two snapshots closer than this show no direction */
#define GRAVITY 32.0f      /* u/s^2 (measured: jumps and walks off an edge alike) */
#define MODE_JUMP 6
#define TOP_MISS 0.1f      /* a flight whose top or end is this little under a height reached it (rounding, a small step) */
#define BEND_MAX 1.25f     /* a flight that ends further above its other end was cut short: a ceiling, a wall (recorded jumps
                            * with a turn in the air: up to 1.19) */
#define SLOWING 1.25       /* on the ground a guess would stop after this many max_extrap_ms: 60 ms of way in 100 ms (the default), so
                            * that it stays within 0.5 of the arc of a runner (11 u/s) who has just jumped (13.4 u/s up) */

static int moving(const snap_t *s)
{
    const float zero[3] = { 0, 0, 0 };
    return dist3(s->vel, zero) >= REST_SPEED;
}

/* Did the player stand still between `last` and the next snapshot `s`? Not if `last` moves, nor in the middle of a
 * turn on the spot: at rest in `last` and the one before it, with a new heading in `last` and again in `s`. */
static int stood(const interp_t *b, const snap_t *last, const snap_t *s)
{
    if (moving(last)) return 0;
    if (s->heading == last->heading || b->count < 2) return 1;
    const snap_t *prev = cat(b, b->count - 2);
    return moving(prev) || prev->heading == last->heading;
}

void interp_push(interp_t *b, const interp_cfg_t *c, const snap_t *s)
{
    if (b->count > 0) {
        snap_t *last = at(b, b->count - 1);
        if (s->relobj != last->relobj || dist3(s->pos, last->pos) > c->snap_dist) {
            b->head = b->count = 0;                /* teleport, respawn, platform change: a new path on the same link */
        } else if (s->t_ms <= last->t_ms) {
            *last = *s;                            /* same frame: keep the newest */
            return;
        } else {
            double gap = s->t_ms - last->t_ms;
            /* After an idle gap, the old snapshot is where the player stood until they started
             * moving again, not a point on a slow straight line from it. Re-time it so the
             * avatar starts moving about one nominal interval before the new snapshot. Says nothing about the link.
             * A long gap while moving is loss or jitter: the path goes straight across it, and the delay grows. */
            if (gap > 3 * c->nominal_gap_ms && stood(b, last, s)) {
                snap_t hold = *last;
                hold.t_ms = s->t_ms - c->nominal_gap_ms;
                if (b->count == INTERP_SLOTS) { b->head = (b->head + 1) % INTERP_SLOTS; b->count--; }
                *at(b, b->count++) = hold;
            } else {
                if (gap > c->delay_max_ms) gap = c->delay_max_ms;   /* no delay covers more */
                if (b->avg_gap_ms == 0) b->avg_gap_ms = gap;
                double dev = fabs(gap - b->avg_gap_ms);
                b->avg_gap_ms += (gap - b->avg_gap_ms) * 0.1;
                b->jitter_ms += (dev - b->jitter_ms) * 0.1;
            }
        }
    }
    if (b->count == INTERP_SLOTS) { b->head = (b->head + 1) % INTERP_SLOTS; b->count--; }
    *at(b, b->count++) = *s;
}

double interp_delay(const interp_t *b, const interp_cfg_t *c)
{
    double gap = b->avg_gap_ms > 0 ? b->avg_gap_ms : c->nominal_gap_ms;
    double d = gap * 1.5 + b->jitter_ms * 2.0;
    if (d < c->delay_min_ms) d = c->delay_min_ms;
    if (d > c->delay_max_ms) d = c->delay_max_ms;
    return d;
}

static uint16_t lerp_heading(uint16_t a, uint16_t b, float t)
{
    int16_t d = (int16_t)(uint16_t)(b - a);        /* shortest arc */
    return (uint16_t)(a + (int)lrintf(d * t));
}

/* The delay to use now: interp_delay(), approached slowly, so that the displayed time never jumps or runs backwards. */
static double slewed_delay(interp_t *b, const interp_cfg_t *c, double now_ms)
{
    double d = interp_delay(b, c);
    if (b->delay_ms > 0) {
        double step = (now_ms - b->sampled_ms) * DELAY_SLEW;
        if (d > b->delay_ms + step) d = b->delay_ms + step;
        if (d < b->delay_ms - step) d = b->delay_ms - step;
    }
    b->delay_ms = d;
    b->sampled_ms = now_ms;
    return d;
}

/* In the air: jumping, or walking or crouching off an edge (the mode stays 0 or 1). Swimming, climbing and mantling
 * are neither in the air nor on the ground: gravity doesn't move them. */
static int airborne(const snap_t *s) { return s->mode == MODE_JUMP || (s->mode <= 1 && s->vel[2] < -FALL_SPEED); }
static int grounded(const snap_t *s) { return s->mode <= 1 && !airborne(s); }

/* Height `s` seconds into a flight that leaves z0 at `up` u/s, where the player is at z1 after `d` seconds. If the flight came down
 * to z1 before that, they have stood on z1 since. If it ends near z1 (TOP_MISS under to BEND_MAX above), it is bent to z1. If it doesn't fit
 * (still below z1, or cut short), nobody knows: straight. Time may run backwards (up = -velocity). */
static float flight_z(float z0, float up, float z1, float s, float d)
{
    float z = z0 + up * s - GRAVITY / 2 * s * s, end = z0 + up * d - GRAVITY / 2 * d * d;
    float over = z0 + up * up / (2 * GRAVITY) - z1;      /* the top of the flight above z1 */
    if (over > -TOP_MISS) {
        float land = (up + sqrtf(2 * GRAVITY * fmaxf(over, 0))) / GRAVITY;
        if (land >= 0 && land <= d) return s < land ? z : z1;
    }
    if (end >= z1 - TOP_MISS && end - z1 <= BEND_MAX) return z + (z1 - end) * s / d;
    return z0 + (z1 - z0) * s / d;
}

/* The height at share t of the way from a to n. A gap that hides a part of a jump or a fall isn't crossed straight: the
 * airborne snapshot's velocity and gravity say how the player probably got there. The time in the air comes from the
 * snapshots (jitter shifts their receive times): the change of the climb, or the way at the level velocity. */
static float height(const interp_cfg_t *c, const snap_t *a, const snap_t *n, float t)
{
    float line = a->pos[2] + (n->pos[2] - a->pos[2]) * t, gap = (float)((n->t_ms - a->t_ms) / 1000.0), d = gap;
    int a_air = airborne(a), n_air = airborne(n);
    if (n->t_ms - a->t_ms <= 2 * c->nominal_gap_ms) return line;
    if (a_air && n_air) {
        d = (a->vel[2] - n->vel[2]) / GRAVITY;           /* not above 0: another jump. Far over the gap: a ceiling */
        return d > 0 && d <= 2 * gap ? flight_z(a->pos[2], a->vel[2], n->pos[2], t * d, d) : line;
    }
    if (!(a_air && grounded(n)) && !(n_air && grounded(a))) return line;
    const float *v = a_air ? a->vel : n->vel;
    float way = hypotf(n->pos[0] - a->pos[0], n->pos[1] - a->pos[1]), speed = hypotf(v[0], v[1]);
    if (speed > 1 && way > STEP_MIN) d = fminf(way / speed, 2 * gap);
    return a_air ? flight_z(a->pos[2], v[2], n->pos[2], t * d, d) : flight_z(n->pos[2], -v[2], a->pos[2], (1 - t) * d, d);
}

/* The velocity to go on with past `last`: the part of its velocity along the step from `prev`. The heartbeat's
 * velocity is what the player's legs push, not where they go: along a wall it points into the wall. The step's height counts only if
 * the velocity still goes that way (not after a landing), and not in the air (air_guess() does the height). No step, a turn
 * back or a body that falls in another mode: 0, the player stays where they last were. */
static void extrap_vel(const snap_t *prev, const snap_t *last, float v[3])
{
    float d[3], dd = 0, dv = 0;
    for (int k = 0; k < 3; k++) {
        d[k] = last->pos[k] - prev->pos[k];
        if (k == 2 && (d[k] * last->vel[k] <= 0 || airborne(last))) d[k] = 0;
        dd += d[k] * d[k];
        dv += d[k] * last->vel[k];
    }
    int go = dd > STEP_MIN * STEP_MIN && dv > 0 && (airborne(last) || last->vel[2] >= -FALL_SPEED);
    for (int k = 0; k < 3; k++) v[k] = go ? d[k] * dv / dd : 0;
}

/* Where a player in the air is `s` seconds past the newest snapshot: on their flight, but not below the ground it began
 * on. `v` = the level velocity in, the velocity then out. With no such ground below them (off an edge, off a ladder) a fall
 * may end at any moment: they stay, or near the top of a jump go on level. */
static void air_guess(const interp_t *b, const snap_t *last, float s, float v[3], float pos[3])
{
    float floor = last->pos[2];
    int i = b->count - 2;
    while (i > 0 && airborne(cat(b, i))) i--;
    if (grounded(cat(b, i))) floor = fminf(floor, cat(b, i)->pos[2]);
    if (last->vel[2] < -FALL_SPEED && floor == last->pos[2]) { v[0] = v[1] = v[2] = 0; return; }
    for (int k = 0; k < 2; k++) pos[k] += v[k] * s;
    pos[2] += last->vel[2] * s - GRAVITY / 2 * s * s;
    v[2] = last->vel[2] - GRAVITY * s;
    if (pos[2] <= floor) { pos[2] = floor; v[2] = 0; }
}

int interp_sample(interp_t *b, const interp_cfg_t *c, double now_ms, interp_out_t *o)
{
    if (b->count == 0) return 0;
    double delay = slewed_delay(b, c, now_ms);
    double rt = now_ms - delay;
    const snap_t *first = cat(b, 0), *last = cat(b, b->count - 1);
    o->delay_ms = delay;
    o->relobj = last->relobj;
    o->reported = 1;

    if (b->count == 1 || rt <= first->t_ms) {
        const snap_t *s = b->count == 1 ? last : first;
        memcpy(o->pos, s->pos, sizeof o->pos);
        memcpy(o->vel, s->vel, sizeof o->vel);
        o->heading = s->heading;
        o->mode = 3;
        return 1;
    }
    if (rt >= last->t_ms) {
        double ex = rt - last->t_ms;
        o->mode = 1;
        if (ex > c->max_extrap_ms) { ex = c->max_extrap_ms; o->mode = 2; }
        float v[3];
        extrap_vel(cat(b, b->count - 2), last, v);
        memcpy(o->pos, last->pos, sizeof o->pos);
        if (airborne(last)) {
            air_guess(b, last, (float)(ex / 1000.0), v, o->pos);
        } else {
            /* Slow down: a silence this long mostly hides a stop, a jump or a crouch (sent guaranteed, so it
             * comes a round trip late and holds up all behind it), not a player who runs on. */
            float left = c->max_extrap_ms > 0 ? (float)(1 - ex / (SLOWING * c->max_extrap_ms)) : 0;
            for (int k = 0; k < 3; k++) {
                o->pos[k] += v[k] * (float)(ex / 1000.0) * (1 + left) / 2;
                v[k] *= left;
            }
        }
        for (int k = 0; k < 3; k++) {
            o->vel[k] = o->mode == 2 ? 0.0f : v[k];
            if (o->pos[k] != last->pos[k]) o->reported = 0;
        }
        o->heading = last->heading;
        return 1;
    }
    for (int i = b->count - 2; i >= 0; i--) {
        const snap_t *a = cat(b, i), *n = cat(b, i + 1);
        if (a->t_ms <= rt) {
            float t = (float)((rt - a->t_ms) / (n->t_ms - a->t_ms));
            for (int k = 0; k < 3; k++) {
                o->pos[k] = a->pos[k] + (n->pos[k] - a->pos[k]) * t;
                o->vel[k] = a->vel[k] + (n->vel[k] - a->vel[k]) * t;
            }
            float z = height(c, a, n, t);
            if (fabsf(z - o->pos[2]) > PLACE_MISS) o->reported = 0;   /* a guess too: never placed into a ceiling */
            o->pos[2] = z;
            o->heading = lerp_heading(a->heading, n->heading, t);
            o->mode = 0;
            return 1;
        }
    }
    return 0; /* unreachable: rt is between first and last */
}
