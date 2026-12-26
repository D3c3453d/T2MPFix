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
 * Each machine impairs what it receives, so each direction gets the configured one-way delay.
 * TOO GENTLE, as measured on real packets (docs/results/2026-12-27-real-transport-under-loss.md): DirectPlay holds everything behind any
 * lost packet for ~200 ms + 6 x the one-way delay, and has only 2 to 5 packets on their way at a time. Refine item 9eb.
 *
 * On top of that, outages of the whole receiving link (every sender's messages; refine item 9b), timed from the first
 * message, so that stock and fixed runs with one seed meet the same ones:
 *  - burst: two-state loss (Gilbert-Elliott, in time, not per message: a rare sender meets as many bursts as a busy
 *    one). Good and bad spells last exponentially distributed times; in a bad one the loss is burst_loss_pct;
 *  - blackout: every blackout_every_ms nothing sent for blackout_ms gets through. The sender repeats a guaranteed message once per
 *    round trip until one passes, so what follows it waits up to a round trip more. (Ours: DirectPlay's own retry timer
 *    is Unknown; that the session survives is not tested either, since the impairment sits above the transport);
 *  - stall: every stall_every_ms nothing is delivered for stall_min_ms..stall_max_ms, then everything at once, nothing lost. */
#pragma once
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* The messages, by handler: NET_FULL 0x552620, NET_NORM and NET_TERSE 0x552630, the rest one handler each. */
enum { NET_FULL, NET_NORM, NET_TERSE, NET_MINI, NET_OBJ, NET_ROT, NET_AI, NET_KINDS };
#define NET_DATA    0x22        /* the largest payload: a whole heartbeat */
#define NET_QUEUE   1024        /* 8 players' heartbeats for several seconds */
#define NET_RETRIES 10          /* retransmissions at most, so that 100 % loss still ends (those a blackout costs aren't counted) */
#define NET_REPEATS 20000       /* all together: a repeat can meet one blackout after the other (2 x delay > the time between them) */
#define NET_BURSTS  256         /* bursts planned ahead: far past the last retransmission */
enum { NET_BURST = 1, NET_STALL = 2, NET_BLACKOUT = 4 };     /* net_outage() */

typedef struct {
    int delay_ms, jitter_ms, loss_pct, seed, reorder;
    int burst_good_ms, burst_bad_ms, burst_loss_pct;    /* the spells' mean lengths */
    int stall_every_ms, stall_min_ms, stall_max_ms;     /* start to start; the longest is shorter than that (lanes.py) */
    int blackout_every_ms, blackout_ms;
} net_cfg_t;

typedef struct {
    double arrived, due;
    int obj, seq, relobj, kind, has_extra;
    uint8_t data[NET_DATA];
    int16_t extra[2];
} net_msg_t;

typedef struct {
    net_msg_t m[NET_QUEUE];     /* m[0..n-1] in arrival order */
    int n;
    uint32_t rng;
    int started;                /* the first message came, at t0 */
    double t0;
    struct { double start, end; } burst[NET_BURSTS];    /* burst[0..bursts-1]: planned and not over */
    int bursts;
    double burst_end;           /* of the last one planned */
    uint32_t burst_rng;         /* its own, so that the bursts don't depend on the traffic */
} net_queue_t;

static inline int net_burst_on(const net_cfg_t *c) { return c->burst_good_ms > 0 && c->burst_bad_ms > 0 && c->burst_loss_pct > 0; }
static inline int net_stall_on(const net_cfg_t *c) { return c->stall_every_ms > 0 && c->stall_max_ms > 0 && c->stall_max_ms >= c->stall_min_ms; }
static inline int net_blackout_on(const net_cfg_t *c) { return c->blackout_every_ms > 0 && c->blackout_ms > 0; }
static inline int net_on(const net_cfg_t *c)
{
    return c->delay_ms || c->jitter_ms || c->loss_pct || net_burst_on(c) || net_stall_on(c) || net_blackout_on(c);
}

/* The settings as the log shows them (lanes.py log_problems compares them with the ini). */
static inline void net_describe(const net_cfg_t *c, char *s, size_t size)
{
    int n = snprintf(s, size, "delay %d ms, jitter +-%d ms, loss %d%%, seed %d, %s", c->delay_ms, c->jitter_ms, c->loss_pct,
                     c->seed, c->reorder ? "REORDERED (stress)" : "in order");
    if (net_burst_on(c)) n += snprintf(s + n, size - n, ", burst %d/%d ms %d%%", c->burst_good_ms, c->burst_bad_ms, c->burst_loss_pct);
    if (net_stall_on(c)) n += snprintf(s + n, size - n, ", stall every %d ms %d..%d ms", c->stall_every_ms, c->stall_min_ms, c->stall_max_ms);
    if (net_blackout_on(c)) snprintf(s + n, size - n, ", blackout every %d ms %d ms", c->blackout_every_ms, c->blackout_ms);
}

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

static inline uint32_t net_step(uint32_t *rng)
{
    *rng ^= *rng << 13;
    *rng ^= *rng >> 17;
    *rng ^= *rng << 5;
    return *rng;
}
static inline uint32_t net_rand(net_queue_t *q) { return net_step(&q->rng); }

/* The outages' clock starts with the first message. */
static inline void net_start(net_queue_t *q, const net_cfg_t *c, double now)
{
    if (q->started) return;
    q->started = 1;
    q->t0 = q->burst_end = now;
    q->burst_rng = net_seed_state(c->seed ^ 0x5bd1e995);
}

/* A good or bad spell, ms. */
static inline double net_spell(net_queue_t *q, int mean) { return -mean * log((net_step(&q->burst_rng) + 1.0) / 4294967296.0); }

/* Is t in a burst? Asked for the present and for later retransmissions, never for a time before the last net_schedule(). */
static inline int net_in_burst(net_queue_t *q, const net_cfg_t *c, double t)
{
    if (!q->started || !net_burst_on(c)) return 0;
    while (q->burst_end <= t && q->bursts < NET_BURSTS) {
        double start = q->burst_end + net_spell(q, c->burst_good_ms);
        q->burst_end = start + net_spell(q, c->burst_bad_ms);
        q->burst[q->bursts].start = start;
        q->burst[q->bursts++].end = q->burst_end;
    }
    for (int i = 0; i < q->bursts; i++)
        if (t >= q->burst[i].start && t < q->burst[i].end) return 1;
    return 0;
}

/* Forget the bursts that are over by now, and those of a long pause (more than NET_BURSTS of them) unseen. */
static inline void net_forget_bursts(net_queue_t *q, const net_cfg_t *c, double now)
{
    do {
        int over = 0;
        net_in_burst(q, c, now);
        while (over < q->bursts && q->burst[over].end <= now) over++;
        memmove(&q->burst[0], &q->burst[over], (size_t)(q->bursts - over) * sizeof q->burst[0]);
        q->bursts -= over;
    } while (q->started && net_burst_on(c) && q->burst_end <= now);
}

/* The end of the stall, or of the blackout, that t is in; 0 = in none. The first one starts one period after t0. */
static inline double net_stall_end(const net_queue_t *q, const net_cfg_t *c, double t)
{
    if (!q->started || !net_stall_on(c) || t < q->t0 + c->stall_every_ms) return 0;
    int k = (int)((t - q->t0) / c->stall_every_ms);
    uint32_t r = net_seed_state(c->seed ^ (int)net_seed_state(k));
    double end = q->t0 + (double)k * c->stall_every_ms + c->stall_min_ms + r % (uint32_t)(c->stall_max_ms - c->stall_min_ms + 1);
    return t < end ? end : 0;
}

static inline double net_blackout_end(const net_queue_t *q, const net_cfg_t *c, double t)
{
    if (!q->started || !net_blackout_on(c) || t < q->t0 + c->blackout_every_ms) return 0;
    double end = q->t0 + floor((t - q->t0) / c->blackout_every_ms) * c->blackout_every_ms + c->blackout_ms;
    return t < end ? end : 0;
}

/* The outages at t (NET_BURST | NET_STALL | NET_BLACKOUT). */
static inline int net_outage(net_queue_t *q, const net_cfg_t *c, double t)
{
    net_forget_bursts(q, c, t);
    return (net_in_burst(q, c, t) ? NET_BURST : 0) | (net_stall_end(q, c, t) > 0 ? NET_STALL : 0)
         | (net_blackout_end(q, c, t) > 0 ? NET_BLACKOUT : 0);
}

/* Is a message sent (or sent again) at t lost? */
static inline int net_lost(net_queue_t *q, const net_cfg_t *c, double t)
{
    int pct = net_in_burst(q, c, t) ? c->burst_loss_pct : c->loss_pct;
    int lost = (int)(net_rand(q) % 100) < pct;
    return lost || net_blackout_end(q, c, t) > 0;
}

/* When a message for obj that arrives now is due: 1 and *due (never before now), or 0 = lost. *retries = the
 * retransmissions its delay includes. */
static inline int net_schedule(net_queue_t *q, const net_cfg_t *c, double now, int obj, int guaranteed, double *due,
                               int *retries)
{
    net_start(q, c, now);
    net_forget_bursts(q, c, now);
    double sent = now, jitter = 0, trip = 2.0 * c->delay_ms, end;
    int lost = net_lost(q, c, sent), tries = 0;
    if (c->jitter_ms) jitter = (double)(net_rand(q) % (2u * (uint32_t)c->jitter_ms + 1)) - c->jitter_ms;
    *retries = 0;
    if (lost && !guaranteed) return 0;
    while (lost && *retries < NET_REPEATS) {
        if ((end = net_blackout_end(q, c, sent)) > 0) {
            for (; trip > 0 && sent < end && *retries < NET_REPEATS; sent += trip) ++*retries;
            if (sent < end) { sent = end; ++*retries; }     /* no delay: at once when the link is back */
        } else {
            if (tries++ == NET_RETRIES) break;
            ++*retries;
            sent += trip;
        }
        lost = net_lost(q, c, sent);
    }
    double d = sent + c->delay_ms + jitter;
    if (d < now) d = now;
    if ((end = net_stall_end(q, c, d)) > 0) d = end;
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
