/* QA network impairment: when a delayed heartbeat message is due and which one comes next (pure: no engine calls, unit
 * tested in tests/test_netsim.c). main.c hooks the engine's six heartbeat message handlers, hands a copy of each message
 * to net_send() as it arrives and runs the stock handler on it when it is due, in the ghost frame.
 *
 * It models the game's transport, DirectPlay 8, as measured on real packets through a lossy relay
 * (docs/results/2026-12-27-real-transport-under-loss.md, and -netsim-models-the-link.md for this model against it). One link per sending player:
 *  - what the player sends leaves in packets, at most NET_WINDOW of them unacknowledged, counted from the oldest one; with the
 *    window full, messages wait at the sender and share the next packets. Every NET_PROBE_EVERY_MS, and after a repaired
 *    loss, the window is one larger for NET_PROBE_FOR (the real one changes between 2 and 5 by a rule we don't know; this gives the
 *    measured share of the time);
 *  - loss hits packets and acknowledgements. A lost packet's unguaranteed messages are gone. Its guaranteed ones are sent
 *    again after 2.5 measured round trips + NET_RETRY_MS; if it had none, the receiver gets the word that it won't come,
 *    NET_GIVE_UP_MS later still, and answers that late. Until then all that is behind it waits at the receiver, and fills the window;
 *  - everything is delivered in the order it was sent, whichever ghost it is for;
 *  - with link_fix on (fix_link.c; copies, copy_ms, pause_max_ms) each packet crosses 1 + copies times, and so do the acknowledgements
 *    (the receiver acknowledges each copy that arrives), and the pauses between repeats stay short. The netsim takes its own game's link_fix for the senders' too (lanes.py setup sees to it).
 * It sees only heartbeats: the game's other messages, which share the real packets and window, are left out.
 * "reorder" is a stress mode that the game's transport doesn't have, labelled in the log: no link, each message on its own; loss
 * costs a guaranteed one a round trip (net_schedule()).
 * Each machine impairs what it receives; the acknowledgements cross the same link the other way (same delay and loss).
 *
 * On top of that, outages of the whole receiving link (every sender's messages; refine item 9b), timed from the first
 * message, so that stock and fixed runs with one seed meet the same ones:
 *  - burst: two-state loss (Gilbert-Elliott, in time, not per message: a rare sender meets as many bursts as a busy
 *    one). Good and bad spells last exponentially distributed times; in a bad one the loss is burst_loss_pct;
 *  - blackout: every blackout_every_ms nothing sent for blackout_ms gets through, either way. The sender tries again after growing pauses
 *    (net_pause()), so the link is back up to 5 s after the blackout. (That the session survives isn't tested: the impairment sits above the
 *    transport);
 *  - lone: one new packet of each player is lost every lone_ms (tools/win/relay.ps1 has the same setting, but for all players together);
 *  - stall: every stall_every_ms nothing is delivered for stall_min_ms..stall_max_ms, then everything at once, nothing lost. */
#pragma once
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "resend.h"

/* The messages, by handler: NET_FULL 0x552620, NET_NORM and NET_TERSE 0x552630, the rest one handler each. */
enum { NET_FULL, NET_NORM, NET_TERSE, NET_MINI, NET_OBJ, NET_ROT, NET_AI, NET_KINDS };
#define NET_DATA    0x22        /* the largest payload: a whole heartbeat */
#define NET_QUEUE   1024        /* 8 players' heartbeats for several seconds */
#define NET_RETRIES 10          /* retransmissions at most, so that 100 % loss still ends; after them only a blackout stops a packet */
#define NET_REPEATS 20000       /* all together: a repeat can meet one blackout after the other (2 x delay > the time between them) */
#define NET_BURSTS  256         /* bursts planned ahead: far past the last retransmission */

/* The link. Observed through the relay: the window, the times, the pauses. Fitted to it: NET_PROBE_*, NET_RTT_SHARE, NET_PACKET_BYTES.
 * NET_LATE_ANSWER_MS and NET_OWN_MS hold for a receiver who stands (the bots' observer): one who walks answers sooner. */
#define NET_WINDOW          2       /* packets unacknowledged at most */
#define NET_PROBE_EVERY_MS  13500   /* after so long (seen: 12-20 s), and after a repaired loss, ... */
#define NET_PROBE_FOR       15      /* ... the window is one larger for so many acknowledged packets */
#define NET_ANSWER_MS       11      /* a packet arrives -> its acknowledgement leaves */
#define NET_LATE_ANSWER_MS  107     /* the same for the word that a packet won't come (sooner if another packet arrives) */
#define NET_OWN_MS          250     /* a lost acknowledgement goes with the receiver's next own packet (one per ~500 ms) */
#define NET_RETRY_MS        122     /* on top of 2.5 round trips */
#define NET_GIVE_UP_MS      45      /* on top of that */
#define NET_PAUSE_MAX_MS    5000    /* stock's; link_fix's: pause_max_ms */
#define NET_RTT_SHARE       8       /* a new round trip counts for 1/8 */
#define NET_PACKET_BYTES    1250    /* seen: often 16 messages in ~560 bytes, then up to 3 packets at once; at most 30 in 1280 */
#define NET_MSG_BYTES       6       /* a message on top of its payload */
#define NET_UNKNOWN         -1      /* a message whose sender the engine doesn't say (some at a mission's start) */
#define NET_LINKS           8       /* the other 7 players, and "unknown" */
#define NET_PACKETS         8       /* more than the window ever is */
#define NET_ANSWERS         16      /* acknowledgements on their way */
#define NET_LOSSES          16      /* the newest lost packets, for the telemetry */
enum { NET_BURST = 1, NET_STALL = 2, NET_BLACKOUT = 4 };     /* net_outage() */

typedef struct {
    int delay_ms, jitter_ms, loss_pct, seed, reorder;
    int burst_good_ms, burst_bad_ms, burst_loss_pct;    /* the spells' mean lengths */
    int stall_every_ms, stall_min_ms, stall_max_ms;     /* start to start; the longest is shorter than that (lanes.py) */
    int blackout_every_ms, blackout_ms;
    int lone_ms;
    int copies, copy_ms, pause_max_ms;  /* link_fix; 0: off */
} net_cfg_t;

typedef struct {
    double arrived, due;            /* due: HUGE_VAL while it isn't known */
    int sender;                     /* the player (any number that tells them apart) */
    int obj, seq, relobj, kind, has_extra;
    int link, packed, lost;         /* packed: it left the sender, in packet "packet"; lost: to be taken out, not delivered */
    uint32_t packet;
    uint8_t data[NET_DATA];
    int16_t extra[2];
} net_msg_t;

/* A packet that is not acknowledged yet. Times are HUGE_VAL for "never". */
typedef struct {
    double sent, arrives, retry, pause;     /* retry: when the sender tries again; pause: its first one's length */
    int tries, keeps;                       /* repeats so far; it holds a guaranteed message */
    int here;                               /* the receiver has it */
} net_packet_t;

/* One player's messages to us. Packet numbers count from 0; packet i is p[i % NET_PACKETS]. */
typedef struct {
    int used, sender;
    double last_use;
    uint32_t oldest, sent;                  /* the sender: first unacknowledged packet, next new one */
    uint32_t next;                          /* the receiver: the first packet it lacks */
    int wide, acks;                         /* the window is one larger; packets acknowledged since then */
    double narrow_since;
    double rtt;                             /* the sender's measured round trip */
    double answer;                          /* when the receiver's next acknowledgement leaves */
    double last_there, last_back;           /* the newest arrival each way: no packet overtakes another */
    double next_lone;
    net_packet_t p[NET_PACKETS];
    struct { double at; uint32_t next, here; } a[NET_ANSWERS];      /* here: bit i = has packet next + i too */
    int answers;
} net_link_t;

typedef struct { double at; int sender; uint32_t packet; } net_loss_t;

typedef struct {
    net_msg_t m[NET_QUEUE];     /* m[0..n-1] in arrival order */
    net_loss_t loss[NET_LOSSES];    /* lost packet number k of all (packets_lost counts them) at k % NET_LOSSES */
    int n;
    uint32_t rng;
    int started;                /* the first message came, at t0 */
    double t0;
    struct { double start, end; } burst[NET_BURSTS];    /* burst[0..bursts-1]: planned and not over */
    int bursts;
    double burst_end;           /* of the last one planned */
    uint32_t burst_rng;         /* its own, so that the bursts don't depend on the traffic */
    net_link_t link[NET_LINKS];
    int links, last;            /* links begun; the one used last */
    unsigned packets, packets_lost, resent;     /* new packets, those lost the first time, repeats (or words that one won't come) */
} net_queue_t;

static inline int net_burst_on(const net_cfg_t *c) { return c->burst_good_ms > 0 && c->burst_bad_ms > 0 && c->burst_loss_pct > 0; }
static inline int net_stall_on(const net_cfg_t *c) { return c->stall_every_ms > 0 && c->stall_max_ms > 0 && c->stall_max_ms >= c->stall_min_ms; }
static inline int net_blackout_on(const net_cfg_t *c) { return c->blackout_every_ms > 0 && c->blackout_ms > 0; }
static inline int net_on(const net_cfg_t *c)
{
    return c->delay_ms || c->jitter_ms || c->loss_pct || c->lone_ms > 0 || net_burst_on(c) || net_stall_on(c) || net_blackout_on(c);
}

/* The settings as the log shows them (lanes.py log_problems compares them with the ini). */
static inline void net_describe(const net_cfg_t *c, char *s, size_t size)
{
    int n = snprintf(s, size, "delay %d ms, jitter +-%d ms, loss %d%%, seed %d, %s", c->delay_ms, c->jitter_ms, c->loss_pct,
                     c->seed, c->reorder ? "REORDERED (stress)" : "in order");
    if (net_burst_on(c)) n += snprintf(s + n, size - n, ", burst %d/%d ms %d%%", c->burst_good_ms, c->burst_bad_ms, c->burst_loss_pct);
    if (net_stall_on(c)) n += snprintf(s + n, size - n, ", stall every %d ms %d..%d ms", c->stall_every_ms, c->stall_min_ms, c->stall_max_ms);
    if (net_blackout_on(c)) n += snprintf(s + n, size - n, ", blackout every %d ms %d ms", c->blackout_every_ms, c->blackout_ms);
    if (c->lone_ms > 0) snprintf(s + n, size - n, ", one lost every %d ms", c->lone_ms);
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

/* Is t in a burst? Asked for the present and for later retransmissions, never for a time before the last net_forget_bursts(). */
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

/* +- jitter_ms */
static inline double net_jitter(net_queue_t *q, const net_cfg_t *c)
{
    return c->jitter_ms ? (double)(net_rand(q) % (2u * (uint32_t)c->jitter_ms + 1)) - c->jitter_ms : 0;
}

/* The stress mode: when a message that arrives now is due: 1 and *due (never before now), or 0 = lost. *retries = the
 * retransmissions its delay includes. */
static inline int net_schedule(net_queue_t *q, const net_cfg_t *c, double now, int guaranteed, double *due, int *retries)
{
    net_start(q, c, now);
    net_forget_bursts(q, c, now);
    double sent = now, jitter, trip = 2.0 * c->delay_ms, end;
    int lost = net_lost(q, c, sent), tries = 0;
    jitter = net_jitter(q, c);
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
    *due = d;
    return 1;
}

/* The slot for a new message, at the end; NULL when the queue is full. */
static inline net_msg_t *net_push(net_queue_t *q) { return q->n < NET_QUEUE ? &q->m[q->n++] : NULL; }

/* ---------- the link ---------- */

/* The pause before try k + 1 of a packet whose first one was "first" long. Observed: 1, 1, 2, 3 times, then 5 s; with DirectPlay's
 * dwMaxSendRetryInterval (max) lower than that, never more than it, but for the first one's length. */
static inline double net_pause(double first, int k, double max)
{
    static const int times[] = { 1, 1, 2, 3 };
    double p = k < 4 ? first * times[k] : NET_PAUSE_MAX_MS;
    return fmin(p, fmin(fmax(max, first), NET_PAUSE_MAX_MS));
}

/* A packet or an acknowledgement leaves at t, and link_fix's copies of it after it. -> when the first of them that isn't lost arrives; HUGE_VAL
 * if all are. *last: the newest arrival of what left before; nothing overtakes that, nor a copy its packet. *first: in: LONE = lost unless it is lost anyway, SAFE = never lost; out:
 * whether the packet itself was LOST, by its luck or as the LONE one. */
enum { NET_LUCK, NET_LOST, NET_LONE, NET_SAFE };
static inline double net_cross(net_queue_t *q, const net_cfg_t *c, double t, double *last, int *first)
{
    for (int i = 0; i <= c->copies; i++) {
        double leaves = t + rs_after(i, c->copy_ms);
        int lost = net_lost(q, c, leaves);
        if (i == 0) {
            if (lost && *first != NET_SAFE) *first = NET_LOST;
            else if (*first != NET_LONE) *first = NET_LUCK;
            lost = *first != NET_LUCK;
        }
        if (lost) continue;
        double a = fmax(*last, leaves + fmax(0, c->delay_ms + net_jitter(q, c)));
        if (i == 0) *last = a;
        return a;
    }
    return HUGE_VAL;
}

/* The sender puts packet i on the link at t, for the first time or again. */
static inline void net_fly(net_queue_t *q, const net_cfg_t *c, net_link_t *l, uint32_t i, double t)
{
    net_packet_t *p = &l->p[i % NET_PACKETS];
    int first = !p->tries && c->lone_ms > 0 && t >= l->next_lone ? NET_LONE
              : p->tries > NET_RETRIES && net_blackout_end(q, c, t) <= 0 ? NET_SAFE : NET_LUCK;
    double a = net_cross(q, c, t, &l->last_there, &first), end;
    if (first == NET_LONE) l->next_lone = t + c->lone_ms;
    if (first != NET_LUCK && !p->tries) q->loss[q->packets_lost++ % NET_LOSSES] = (net_loss_t){ t, l->sender, i };
    if (a < HUGE_VAL) {
        if ((end = net_stall_end(q, c, a)) > 0) a = end;
        if (a < p->arrives) p->arrives = a;
    } else if (!p->tries) {
        for (int k = 0; k < q->n; k++) {
            net_msg_t *m = &q->m[k];
            if (&q->link[m->link] != l || !m->packed || m->packet != i || net_guaranteed(m->kind)) continue;
            m->lost = 1;
            m->due = t;
        }
    }
    if (!p->tries) p->pause = 2.5 * l->rtt + NET_RETRY_MS;
    p->retry = t + net_pause(p->pause, p->tries, c->pause_max_ms > 0 ? c->pause_max_ms : NET_PAUSE_MAX_MS) + (p->tries || p->keeps ? 0 : NET_GIVE_UP_MS);
}

/* The sender fills new packets with what waits, as far as its window goes. */
static inline void net_fill(net_queue_t *q, const net_cfg_t *c, net_link_t *l, double t)
{
    for (int k = 0; l->sent - l->oldest < (uint32_t)(NET_WINDOW + l->wide);) {
        net_packet_t *p = &l->p[l->sent % NET_PACKETS];
        int bytes = 0;
        *p = (net_packet_t){ .sent = t, .arrives = HUGE_VAL };
        for (; k < q->n; k++) {
            net_msg_t *m = &q->m[k];
            if (&q->link[m->link] != l || m->packed) continue;
            if ((bytes += net_payload(m->kind) + NET_MSG_BYTES) > NET_PACKET_BYTES) break;
            m->packed = 1;
            m->packet = l->sent;
            p->keeps |= net_guaranteed(m->kind);
        }
        if (!bytes) return;
        q->packets++;
        net_fly(q, c, l, l->sent++, t);
    }
}

/* Packet i arrives, or the word that it won't come: it and what waited behind it is handed over. */
static inline void net_land(net_queue_t *q, net_link_t *l, uint32_t i, double t)
{
    net_packet_t *p = &l->p[i % NET_PACKETS];
    double answer = t + (p->tries && !p->keeps ? NET_LATE_ANSWER_MS : NET_ANSWER_MS);
    p->arrives = HUGE_VAL;
    p->here = 1;
    for (; l->next != l->sent && l->p[l->next % NET_PACKETS].here; l->next++)
        for (int k = 0; k < q->n; k++) {
            net_msg_t *m = &q->m[k];
            if (&q->link[m->link] == l && m->packed && m->packet == l->next && !m->lost) m->due = t;
        }
    if (answer < l->answer) l->answer = answer;
}

/* The receiver's acknowledgement leaves. */
static inline void net_answer(net_queue_t *q, const net_cfg_t *c, net_link_t *l, double t)
{
    int late = l->oldest != l->sent && l->p[l->oldest % NET_PACKETS].tries > NET_RETRIES;     /* 100 % loss: goes on all the same */
    int first = late ? NET_SAFE : NET_LUCK;
    double back = l->answers < NET_ANSWERS ? net_cross(q, c, t, &l->last_back, &first) : HUGE_VAL;
    if (back == HUGE_VAL) { l->answer = t + NET_OWN_MS; return; }
    l->answer = HUGE_VAL;
    while (l->answers && l->a[l->answers - 1].at > back) l->answers--;     /* an older one's late copy says nothing new */
    l->a[l->answers].at = back;
    l->a[l->answers].next = l->next;
    l->a[l->answers].here = 0;
    for (uint32_t i = l->next; i != l->sent; i++)
        if (l->p[i % NET_PACKETS].here) l->a[l->answers].here |= 1u << (i - l->next);
    l->answers++;
}

/* It reaches the sender. */
static inline void net_acknowledged(net_queue_t *q, const net_cfg_t *c, net_link_t *l, double t)
{
    uint32_t next = l->a[0].next, here = l->a[0].here;
    memmove(&l->a[0], &l->a[1], (size_t)--l->answers * sizeof l->a[0]);
    if (next != l->oldest) {        /* never an older one: they keep their order */
        const net_packet_t *p = &l->p[(next - 1) % NET_PACKETS];
        if (!p->tries) l->rtt += (t - p->sent - l->rtt) / NET_RTT_SHARE;
        int repaired = 0;
        for (uint32_t i = l->oldest; i != next; i++) repaired |= l->p[i % NET_PACKETS].tries;
        l->acks += (int)(next - l->oldest);
        if (repaired || (!l->wide && t - l->narrow_since >= NET_PROBE_EVERY_MS)) {
            l->wide = 1;
            l->acks = 0;
        } else if (l->wide && l->acks >= NET_PROBE_FOR) {
            l->wide = 0;
            l->narrow_since = t;
        }
        l->oldest = next;
    }
    for (uint32_t i = 0; i < NET_PACKETS; i++)
        if (here >> i & 1) l->p[(next + i) % NET_PACKETS].retry = HUGE_VAL;
    net_fill(q, c, l, t);
}

/* Everything that happens on the links up to now, in the order it happens. */
static inline void net_run(net_queue_t *q, const net_cfg_t *c, double now)
{
    for (;;) {
        enum { NONE, LAND, ANSWER, ACKNOWLEDGED, RETRY } what = NONE;
        double t = now;
        net_link_t *l = NULL;
        uint32_t which = 0;
#define NET_EARLIEST(at, w, i) if ((at) < t || (!what && (at) <= t)) { t = (at); what = (w); l = k; which = (i); }
        for (net_link_t *k = q->link; k < q->link + NET_LINKS; k++) {
            if (!k->used) continue;
            for (uint32_t i = k->oldest; i != k->sent; i++) {
                NET_EARLIEST(k->p[i % NET_PACKETS].arrives, LAND, i)
                NET_EARLIEST(k->p[i % NET_PACKETS].retry, RETRY, i)
            }
            NET_EARLIEST(k->answer, ANSWER, 0)
            if (k->answers) NET_EARLIEST(k->a[0].at, ACKNOWLEDGED, 0)
        }
#undef NET_EARLIEST
        switch (what) {
        case LAND: net_land(q, l, which, t); break;
        case ANSWER: net_answer(q, c, l, t); break;
        case ACKNOWLEDGED: net_acknowledged(q, c, l, t); break;
        case RETRY:
            q->resent++;
            l->p[which % NET_PACKETS].tries++;
            net_fly(q, c, l, which, t);
            break;
        case NONE: return;
        }
    }
}

/* The link for a message of obj from a sender: the one that holds something of obj (its order must hold), else the sender's own, for an
 * unknown one the one used last, else a new one in place of the one that is unused for the longest time and has nothing on its way (every
 * join is a new sender). If all are busy, the first one is shared. */
static inline int net_link(net_queue_t *q, const net_cfg_t *c, int sender, int obj, double now)
{
    int best = -1;
    for (int k = 0; k < q->n; k++)
        if (q->m[k].obj == obj) return q->m[k].link;
    if (sender == NET_UNKNOWN && q->links) return q->last;
    for (int i = 0; i < NET_LINKS; i++) {
        net_link_t *l = &q->link[i];
        if (l->used && l->sender == sender) return i;
        if (l->used && l->oldest != l->sent) continue;
        int pending = 0;
        for (int k = 0; k < q->n && l->used; k++) pending |= q->m[k].link == i;
        if (!pending && (best < 0 || (l->used ? l->last_use : -1) < (q->link[best].used ? q->link[best].last_use : -1))) best = i;
    }
    if (best < 0) return 0;
    q->links++;
    q->link[best] = (net_link_t){ .used = 1, .sender = sender, .last_use = now, .narrow_since = now, .rtt = 2.0 * c->delay_ms + NET_ANSWER_MS, .answer = HUGE_VAL };
    return best;
}

/* A message arrives now: into the queue and on its link. -> its slot; NULL when the queue is full. It may be lost at once (lost, due now). */
static inline net_msg_t *net_send(net_queue_t *q, const net_cfg_t *c, double now, const net_msg_t *in)
{
    int link = 0, retries;
    if (q->n == NET_QUEUE) return NULL;
    net_start(q, c, now);
    net_run(q, c, now);
    if (!c->reorder) link = net_link(q, c, in->sender, in->obj, now);
    net_msg_t *m = net_push(q);
    *m = *in;
    m->link = link;
    q->link[link].last_use = now;
    q->last = link;
    m->packed = m->lost = 0;
    m->due = HUGE_VAL;
    if (!c->reorder) {
        net_fill(q, c, &q->link[link], now);
    } else if (net_schedule(q, c, now, net_guaranteed(m->kind), &m->due, &retries)) {
        q->resent += (unsigned)retries;
    } else {
        m->lost = 1;
        m->due = now;
    }
    return m;
}

/* The message to take next, to deliver it or, if it is lost, to drop it: the earliest due one (the earlier arrival on a tie) if it is
 * due by now, else -1. After net_run(now). */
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
