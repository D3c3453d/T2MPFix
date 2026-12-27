/* Snapshot interpolation for remote avatars. Pure C, no Windows or engine dependencies,
 * so it is unit-tested on the host (tests/test_interp.c). */
#pragma once
#include <stdint.h>

#define INTERP_SLOTS 32

typedef struct {
    double   t_ms;        /* local receive time */
    float    pos[3];      /* relative to relobj */
    float    vel[3];
    uint16_t heading;
    int32_t  relobj;
    uint8_t  mode;        /* the heartbeat's: 0 stand, 1 crouch, 2 swim, 3 ladder/rope, 6 jump, 7 dead, 10 mantling */
    uint16_t seq;         /* the heartbeat's: a step of more than 1 = some are missing (or came in the same frame) */
    int16_t  turn;        /* the heartbeat's turn rate over the sender's last 8 frames; 0 = not turning (or slower than 3 deg/s) */
} snap_t;

typedef struct {
    snap_t   s[INTERP_SLOTS];
    int      head, count;     /* ring: s[(head + i) % SLOTS], oldest first */
    double   avg_gap_ms;      /* smoothed interval between snapshots */
    double   jitter_ms;       /* smoothed |gap - avg_gap| */
    double   delay_ms;        /* render delay aimed at by the last sample (0: none yet) and when that was */
    double   sampled_ms;
    double   shown_ms;        /* the time on the path from which the avatar goes on: the last sample's (in a hold: where the guess ended) */
} interp_t;

typedef struct {
    double delay_min_ms;      /* lower bound of render delay */
    double delay_max_ms;      /* upper bound */
    double nominal_gap_ms;    /* expected send interval while moving */
    double max_extrap_ms;     /* extrapolate at most this far past the newest snapshot */
    float  snap_dist;         /* a jump larger than this is a teleport: don't interpolate across it */
} interp_cfg_t;

typedef struct {
    float    pos[3];
    float    vel[3];
    uint16_t heading;
    int32_t  relobj;
    double   delay_ms;        /* now - the time on the path shown: the render delay, more while catching up (in a hold: the render delay) */
    int      mode;            /* 0 interp, 1 past the newest (moving on or not), 2 held, 3 single snapshot */
    int      reported;        /* pos is a snapshot or on the line between two (in a mantle: up, then over); 0 = a guess (past the newest, or a flight in a gap) */
} interp_out_t;

/* The engine's warp refuses a place where the avatar's body doesn't fit. Put it there anyway? The avatar's one sphere stays
 * at standing height when the player crouches, so it fits in no crawlspace: yes if the sender was there. A guess may
 * be inside a wall: no. On a lift (relobj) pos is relative: no. `miss` = how far the avatar is from pos after the warp. */
#define PLACE_MISS 0.01f   /* a warp that worked leaves 0; a crawl moves 0.014 per frame at 100 fps */
static inline int place_refused(int reported, int32_t relobj, float miss)
{
    return reported && relobj == 0 && miss > PLACE_MISS;
}

void interp_reset(interp_t *b);
/* Add a snapshot received at t_ms. Starts a new path on relobj change or teleport (the link's estimates stay). */
void interp_push(interp_t *b, const interp_cfg_t *c, const snap_t *s);
/* State to display at local time now_ms (never earlier than in the last call). Returns 0 if the buffer is empty. After a hold,
 * and where heartbeats are missing, the avatar runs after the player at 30 u/s (faster in a long fall) instead of hopping all the
 * way; a snap, or a guess that was wrong, can still make a step, and a landing or an edge one of up to 0.1 (flight_z). */
int  interp_sample(interp_t *b, const interp_cfg_t *c, double now_ms, interp_out_t *o);
/* The delay the link needs now; interp_sample approaches it at 10 % of the elapsed time. */
double interp_delay(const interp_t *b, const interp_cfg_t *c);
