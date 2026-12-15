/* QA network impairment: when a delayed heartbeat message is due and which one comes next (pure: no engine calls, unit
 * tested in tests/test_netsim.c). main.c hooks the engine's six heartbeat message handlers, queues a copy of each
 * message here as it arrives and runs the stock handler on it when it is due, in the ghost frame.
 *
 * It models the game's transport, DirectPlay 8 (docs/NOTES.md):
 *  - a message the sender asked to be guaranteed (GhostFullHB, GhostNormHB) is never lost. A "loss" costs one round
 *    trip, 2 x the one-way delay, as a retransmission would, and can hit the retransmission too;
 *  - the five "NonG" messages are lost with the configured probability;
 *  - both send masks lack NONSEQUENTIAL, so a ghost's messages are delivered in the order they were sent: one that is
 *    held up holds up the later ones of the same ghost (DirectPlay's order is per sender, so there it would hold up that
 *    sender's other ghosts too). "reorder" switches that off: a stress mode that the game's
 *    transport does not show (as far as its documentation says), labelled in the log.
 * Each machine impairs what it receives, so each direction gets the configured one-way delay. */
#pragma once
#include <stdint.h>
#include <string.h>

/* The messages, by handler: NET_FULL 0x552620, NET_NORM and NET_TERSE 0x552630, the rest one handler each. */
enum { NET_FULL, NET_NORM, NET_TERSE, NET_MINI, NET_OBJ, NET_ROT, NET_AI, NET_KINDS };
#define NET_DATA    0x22        /* the largest payload: a whole heartbeat */
#define NET_QUEUE   1024        /* 8 players' heartbeats for several seconds */
#define NET_RETRIES 10          /* retransmissions at most, so that 100 % loss still ends */

typedef struct { int delay_ms, jitter_ms, loss_pct, seed, reorder; } net_cfg_t;

typedef struct {
    double arrived, due;
    int obj, seq, relobj, kind, has_extra;
    uint8_t data[NET_DATA];
    int16_t extra[2];
} net_msg_t;

typedef struct { net_msg_t m[NET_QUEUE]; int n; uint32_t rng; } net_queue_t;   /* m[0..n-1] in arrival order */

static inline int net_on(const net_cfg_t *c) { return c->delay_ms || c->jitter_ms || c->loss_pct; }

/* Bytes of the message each handler reads. */
static inline int net_payload(int kind)
{
    static const int size[NET_KINDS] = { 0x22, 0x22, 0x22, 0x18, 0x18, 6, 0x14 };
    return size[kind];
}

/* 0x552630 serves two messages: the sender picks the guaranteed GhostNormHB exactly when flag bit 0 is set (0x554dfb). */
static inline int net_norm_kind(uint16_t flags) { return flags & 1 ? NET_NORM : NET_TERSE; }
static inline int net_guaranteed(int kind) { return kind == NET_FULL || kind == NET_NORM; }

static inline const char *net_kind_name(int kind)
{
    static const char *const name[NET_KINDS] = { "full", "norm", "terse", "mini", "obj", "rot", "ai" };
    return name[kind];
}

/* xorshift32; the seed is scrambled (murmur3's finalizer) so that neighbouring seeds give unrelated runs. */
static inline uint32_t net_seed_state(int seed)
{
    uint32_t h = (uint32_t)seed + 0x9e3779b9u;
    h = (h ^ (h >> 16)) * 0x85ebca6bu;
    h = (h ^ (h >> 13)) * 0xc2b2ae35u;
    h ^= h >> 16;
    return h ? h : 1;
}

static inline uint32_t net_rand(net_queue_t *q)
{
    q->rng ^= q->rng << 13;
    q->rng ^= q->rng >> 17;
    q->rng ^= q->rng << 5;
    return q->rng;
}

/* When a message for obj that arrives now is due: 1 and *due (never before now), or 0 = lost. *retries = the
 * retransmissions its delay includes. */
static inline int net_schedule(net_queue_t *q, const net_cfg_t *c, double now, int obj, int guaranteed, double *due,
                               int *retries)
{
    int lost = (int)(net_rand(q) % 100) < c->loss_pct;
    double d = now + c->delay_ms;
    if (c->jitter_ms) d += (double)(net_rand(q) % (2u * (uint32_t)c->jitter_ms + 1)) - c->jitter_ms;
    *retries = 0;
    if (lost && !guaranteed) return 0;
    while (lost && *retries < NET_RETRIES) {
        ++*retries;
        d += 2.0 * c->delay_ms;
        lost = (int)(net_rand(q) % 100) < c->loss_pct;
    }
    if (d < now) d = now;
    /* in order: not before this ghost's pending ones (those already delivered are ahead of it) */
    for (int i = 0; i < q->n && !c->reorder; i++)
        if (q->m[i].obj == obj && q->m[i].due > d) d = q->m[i].due;
    *due = d;
    return 1;
}

/* The slot for a new message, at the end; NULL when the queue is full. */
static inline net_msg_t *net_push(net_queue_t *q) { return q->n < NET_QUEUE ? &q->m[q->n++] : NULL; }

/* The message to deliver next: the earliest due one (the earlier arrival on a tie) if it is due by now, else -1. */
static inline int net_next(const net_queue_t *q, double now)
{
    int best = -1;
    for (int i = 0; i < q->n; i++)
        if (q->m[i].due <= now && (best < 0 || q->m[i].due < q->m[best].due)) best = i;
    return best;
}

/* Remove message i into *out; the others keep their arrival order. */
static inline void net_take(net_queue_t *q, int i, net_msg_t *out)
{
    *out = q->m[i];
    memmove(&q->m[i], &q->m[i + 1], (size_t)(q->n - i - 1) * sizeof q->m[0]);
    q->n--;
}

/* The first pending message of obj, or -1. */
static inline int net_find(const net_queue_t *q, int obj)
{
    for (int i = 0; i < q->n; i++)
        if (q->m[i].obj == obj) return i;
    return -1;
}
