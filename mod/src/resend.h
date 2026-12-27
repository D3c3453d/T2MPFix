/* link_fix's rule: which of DirectPlay's packets go out again, when, and how many bytes that may cost (pure: no engine or
 * Windows calls, unit tested in tests/test_resend.c).
 *
 * DirectPlay stops a sender for ~200 ms + 6 x the one-way delay at every packet that gets lost, and delivers nothing behind it
 * meanwhile (docs/results/2026-12-27-real-transport-under-loss.md). An exact copy sent a little later closes the gap before anyone
 * waits: a receiver drops what it already has, as it must for any duplicate a network makes, so the other side needs no mod. */
#pragma once
#include <stdint.h>
#include <string.h>

#define RS_SLOTS      256
#define RS_BYTES      600       /* a larger packet isn't copied: those are downloads (a player joins); in a mission nearly all are < 300 (Observed) */
#define RS_ADDR       28        /* sockaddr_in6 */
#define RS_MAX_COPIES 3
#define RS_RATE       160       /* bytes per ms for all copies together: a moving player's to 7 others need ~30 (Observed: 4.3 kB/s each) ... */
#define RS_LATE       100       /* a copy this many ms overdue is dropped: the game stood still, and what it repeats is long past */
#define RS_BURST      24000     /* ... and no more than this at once */

typedef struct { double due; uintptr_t sock; int len, addr_len; uint8_t addr[RS_ADDR], data[RS_BYTES]; } rs_packet_t;
typedef struct {
    rs_packet_t p[RS_SLOTS];    /* p[0..n-1], in no order */
    int n;
    double budget, filled;      /* bytes left, and when that was so */
    unsigned copied, over_budget, full, late;
} rs_queue_t;

/* DirectPlay's data packets ([MC-DPL8R] 2.2). Not its connect, disconnect and enumeration packets, nor its acknowledgements: the receiver
 * acknowledges every copy of a data packet too (Observed), so those are repeated already. */
static inline int rs_wanted(const uint8_t *b, int len)
{
    return len >= 4 && len <= RS_BYTES && (b[0] & 0x81) == 1;       /* PACKET_COMMAND_DATA, no control packet */
}

/* Copy i (1..) leaves so many ms after its packet: gap_ms, then 2 x gap_ms after that one, and so on: losses come in bursts, and a later
 * copy outlasts a longer one. */
static inline double rs_after(int i, double gap_ms) { return i * (i + 1) / 2 * gap_ms; }

static inline void rs_drop_late(rs_queue_t *q, double now)
{
    for (int i = q->n; i-- > 0;)
        if (q->p[i].due < now - RS_LATE) { q->p[i] = q->p[--q->n]; q->late++; }
}

/* "10.0.0.7" (UTF-16, as DirectPlay names an address) -> 1 and its bytes in network order; 0: something else, a name for example. */
static inline int rs_ipv4(const uint16_t *s, uint8_t out[4])
{
    for (int i = 0; i < 4; i++, s++) {
        int v = 0, digits = 0;
        for (; *s >= '0' && *s <= '9' && digits < 3; s++, digits++) v = v * 10 + (*s - '0');
        if (!digits || v > 255 || *s != (i < 3 ? '.' : 0)) return 0;
        out[i] = (uint8_t)v;
    }
    return 1;
}

/* A packet goes out at now: plan its copies. */
static inline void rs_sent(rs_queue_t *q, double now, uintptr_t sock, const uint8_t *b, int len, const void *addr, int addr_len,
                           int copies, double gap_ms)
{
    if (!rs_wanted(b, len) || addr_len <= 0 || addr_len > RS_ADDR) return;
    if (!q->filled) q->budget = RS_BURST;
    else if (now > q->filled) q->budget += (now - q->filled) * RS_RATE;
    if (q->budget > RS_BURST) q->budget = RS_BURST;
    if (now > q->filled) q->filled = now;
    for (int i = 1; i <= copies && i <= RS_MAX_COPIES; i++) {
        if (q->budget < len) { q->over_budget++; return; }
        if (q->n == RS_SLOTS) rs_drop_late(q, now);
        if (q->n == RS_SLOTS) { q->full++; return; }
        rs_packet_t *p = &q->p[q->n++];
        p->due = now + rs_after(i, gap_ms);
        p->sock = sock;
        p->len = len;
        p->addr_len = addr_len;
        memcpy(p->addr, addr, addr_len);
        memcpy(p->data, b, len);
        q->budget -= len;
    }
}

/* The next copy that is due at now, the longest waiting first -> 1 and *out. Those more than RS_LATE overdue are dropped. */
static inline int rs_next(rs_queue_t *q, double now, rs_packet_t *out)
{
    int best = -1;
    rs_drop_late(q, now);
    for (int i = 0; i < q->n; i++)
        if (q->p[i].due <= now && (best < 0 || q->p[i].due < q->p[best].due)) best = i;
    if (best < 0) return 0;
    *out = q->p[best];
    q->p[best] = q->p[--q->n];
    q->copied++;
    return 1;
}
