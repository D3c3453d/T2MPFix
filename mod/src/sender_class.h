/* recv_fix's sender classification: does a remote player's heartbeat stream come from send_fix (dense enough to
 * interpolate) or from stock (sparse: interpolating it would cut corners)? Pure C, no Windows or engine
 * dependencies, unit-tested on the host (tests/test_class.c).
 *
 * The evidence is the sender's own counter, not how many heartbeats arrive. The sender adds 1 to its seq on every
 * send (0x554d40 `inc word [ebx+0x64]`; 1269 of 1269 steps were 1 in a stored run) and the receiver keeps the newest
 * one (RG_SEQ, 0x5539d0 stores only a newer seq), so the seq advance between two heartbeats counts the sends between
 * them, the lost ones included. The old rule counted received snapshots: loss, two heartbeats in one receiver frame
 * and the sender's frame rate all pulled it under its bar (11.6 received/s at 150±75 ms / 10 % against 12/s), and it
 * judged only while the newest heartbeat said |vel| >= 1, which never happens for a rider standing on a moving lift
 * (the velocity is relative to the lift).
 *
 * Fast: over the current run of heartbeats (no receive gap over SC_RUN_GAP_MS, at most SC_WINDOW_MS back) the seq
 * advanced at least SC_FAST_MIN_SENDS, at >= SC_FAST_HZ even with SC_MARGIN_MS added to the time (the receive times
 * at both ends carry network jitter and a receiver frame). Stock's regular minimum player interval is 100 ms (table
 * 0x889f1c, `ja` at 0x55543c: no send before last + 100), so about 10/s while something changes every frame; mode
 * changes and some state flags send before or past that check (bursts, gaps of 2.5-11 ms in stored runs). The stored
 * stock runs reached 7 seq steps in 1 s and never this rule. A stock player who turns all the time and jumps every
 * ~0.6-0.7 s would pass it (simulated; the old rule too): then the slow rule below catches them within ~1.5-2.5 s once
 * they walk straight. send_fix sends every 50 ms rounded up to whole frames:
 * 20/s at 60 fps (16–20 measured), 16.7/s at 33 fps, 12.5/s at 25 fps, 11/s at 22 fps (too close to stock's 10/s:
 * not recognised with this margin). Motion doesn't matter here: a dense stream proves the sender, standing on a lift
 * or turning on the spot included.
 *
 * Slow: over the last SC_SLOW_WINDOW_MS, the intervals between two consecutive seqs (nothing lost between them) that
 * start at a heartbeat saying |vel| >= 1 add up to >= SC_SLOW_MIN_MS at <= SC_SLOW_HZ sends/s. Stock walking straight
 * sends ~1.3/s. A send_fix sender that moves sends again within its interval (the next step or the one "stopped"
 * heartbeat), so its consecutive gaps are 50-90 ms plus jitter. Intervals that start at rest don't count (send_fix
 * sends nothing while the player stands), nor do gaps with a lost seq: when the "stopped" heartbeat is lost, the
 * next one received may come seconds later, after a stand.
 *
 * Neither: keep the current class. A seq that goes back, or jumps forward faster than any sender can send, is a new
 * ghost on the sender (rejoin, another player with this object id): history and class start over. */
#pragma once
#include <stdint.h>

#define SC_SLOTS          64
#define SC_WINDOW_MS      2000.0   /* fast: the newest stretch of heartbeats considered */
#define SC_RUN_GAP_MS     500.0    /* fast: a longer receive gap ends a run (idle sender, or a blackout) */
#define SC_FAST_MIN_SENDS 8        /* fast: seq advance needed (~0.45 s at 18/s) */
#define SC_FAST_HZ        11.0
#define SC_MARGIN_MS      100.0
#define SC_SLOW_WINDOW_MS 2000.0
#define SC_SLOW_MIN_MS    1000.0   /* slow: time moving needed */
#define SC_SLOW_HZ        3.0
#define SC_MAX_HZ         100.0    /* a faster seq jump is a new ghost */
#define SC_MAX_JUMP_MIN   64

/* the ring must hold either window (both end now) at 20 heartbeats/s */
_Static_assert(SC_SLOTS * 50 >= (int)SC_WINDOW_MS && SC_SLOTS * 50 >= (int)SC_SLOW_WINDOW_MS, "ring too small");

enum { SC_NONE = 0, SC_TO_FAST = 1, SC_TO_SLOW = 2, SC_RESET = 3 };

typedef struct {
    double   t_ms;     /* local receive time */
    uint16_t seq;
    uint8_t  moving;   /* the heartbeat's |vel| >= 1 */
} sc_entry_t;

typedef struct {
    sc_entry_t e[SC_SLOTS];   /* ring: e[(head + i) % SC_SLOTS], oldest first */
    int        head, count;
    int        fast;
    double     rate_hz;       /* the rate behind the last decision (for the log) */
    double     span_ms;       /* the time it was measured over */
} sender_class_t;

static inline const sc_entry_t *sc_at(const sender_class_t *c, int i)
{
    return &c->e[(c->head + i) % SC_SLOTS];
}

/* Seq advance from a to b: seq is a u16 that wraps. */
static inline unsigned sc_dseq(uint16_t a, uint16_t b) { return (uint16_t)(b - a); }

/* A new heartbeat (seq = RG_SEQ after it) received at local time t_ms. Returns SC_TO_FAST / SC_TO_SLOW when the
 * class flips, SC_RESET when a new ghost was detected and the class was fast (it is now 0), else SC_NONE. */
static inline int sc_update(sender_class_t *c, double t_ms, uint16_t seq, int moving)
{
    int was_fast = c->fast;
    if (c->count > 0) {
        const sc_entry_t *last = sc_at(c, c->count - 1);
        unsigned d = sc_dseq(last->seq, seq);
        double dt = t_ms - last->t_ms;
        if (d == 0) return SC_NONE;                          /* no newer seq (an older full heartbeat applied) */
        if (d >= 0x8000 || (d > SC_MAX_JUMP_MIN && d > (dt > 0 ? dt : 0) * SC_MAX_HZ / 1000.0)) {
            c->head = c->count = 0;                          /* seq went back or jumped: a new ghost */
            c->fast = 0;
        }
    }
    if (c->count == SC_SLOTS) { c->head = (c->head + 1) % SC_SLOTS; c->count--; }
    sc_entry_t *n = &c->e[(c->head + c->count++) % SC_SLOTS];
    n->t_ms = t_ms;
    n->seq = seq;
    n->moving = moving ? 1 : 0;
    if (was_fast && !c->fast) return SC_RESET;

    /* fast: the newest run */
    int first = c->count - 1;
    while (first > 0) {
        const sc_entry_t *a = sc_at(c, first - 1), *b = sc_at(c, first);
        if (b->t_ms - a->t_ms > SC_RUN_GAP_MS || t_ms - a->t_ms > SC_WINDOW_MS) break;
        first--;
    }
    unsigned sends = sc_dseq(sc_at(c, first)->seq, seq);
    double span = t_ms - sc_at(c, first)->t_ms;
    if (!c->fast && sends >= SC_FAST_MIN_SENDS && sends * 1000.0 >= SC_FAST_HZ * (span + SC_MARGIN_MS)) {
        c->fast = 1;
        c->rate_hz = sends * 1000.0 / (span > 0 ? span : 1);
        c->span_ms = span;
        return SC_TO_FAST;
    }

    /* slow: time moving between consecutive seqs, and how many such gaps */
    if (c->fast) {
        double moving_ms = 0;
        unsigned moving_sends = 0;
        for (int i = c->count - 1; i > 0; i--) {
            const sc_entry_t *a = sc_at(c, i - 1), *b = sc_at(c, i);
            if (t_ms - b->t_ms > SC_SLOW_WINDOW_MS) break;
            if (!a->moving || sc_dseq(a->seq, b->seq) != 1) continue;
            moving_ms += b->t_ms - a->t_ms;
            moving_sends++;
        }
        if (moving_ms >= SC_SLOW_MIN_MS && moving_sends * 1000.0 <= SC_SLOW_HZ * moving_ms) {
            c->fast = 0;
            c->rate_hz = moving_sends * 1000.0 / moving_ms;
            c->span_ms = moving_ms;
            return SC_TO_SLOW;
        }
    }
    return SC_NONE;
}
