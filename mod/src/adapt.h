/* How many copies link_fix sends to one player: all of them, unless they fill the line themselves (pure: no engine or Windows calls, unit
 * tested in tests/test_adapt.c).
 *
 * Copies save a player on a line that loses packets, also one that other traffic fills. On a line that is slow by itself they are what fills
 * it: the packets wait longer, then get dropped (docs/results/2026-12-27-congested-link.md). Neither the round trip nor the losses tell the two
 * apart, so this tries it out, from what DirectPlay reports about the player, a few times a second:
 *  - the round trip stays well above its usual value for seconds, or DirectPlay keeps repeating packets although they had copies: no copies for now;
 *  - packets get lost without them, once the line has settled and unless it is jammed: they are needed, all back. Should the line get much worse
 *    with them, none again, and longer until the next such try;
 *  - else up by one after two minutes, then the next. If the line is full again: none, and the wait for the next try is twice as long:
 *    without losses the copies are only a precaution, not worth a slower line.
 * A wrong guess costs a good line the pauses of the packets it loses in the next seconds; then the copies are back. */
#pragma once
#include <string.h>

#define AD_EVERY      250       /* ms between two looks */
#define AD_AVERAGE    8         /* looks: the average follows with 1/8 of the difference */
#define AD_MARGIN     10        /* the average "well above" the usual one: by so many ms ... */
#define AD_NOISE      3         /* ... + so many times the round trip's change from look to look around its average ... */
#define AD_SHARE      0.05      /* ... + this share of the usual one ... */
#define AD_FAR        100       /* ... + AD_FAR_SHARE of what the usual one has above so many ms: over a long way it wanders more, and losses raise it */
#define AD_FAR_SHARE  0.2
#define AD_AT_ONCE    30        /* one look alone far above it: the same with this margin ... */
#define AD_NOISE_1    6         /* ... and so many times the change */
#define AD_USUAL      60000     /* the usual round trip: the least average of the last one to two times this long */
#define AD_NOISE_FOR  100       /* looks: how fast the change is learned (1/100), while the round trip isn't above its bounds */
#define AD_NOISE_0    2         /* ms, until it is known */
#define AD_REPEATS    3         /* so many repeats ... */
#define AD_REPEATS_IN 2000      /* ... in so many ms ... */
#define AD_REPEATS_T  10000     /* ... while they are "needed": in this many. Seen at most two where copies help, up to eight where they fill the line */
#define AD_APART      500       /* ... that aren't one short outage's: the first and the last so far apart: too many for a line with copies */
#define AD_LASTS      3000      /* so long at a stretch above its bounds: the line is full. A delay spike is shorter, and one repeated packet's (seen: 300 -> 590 ms) */
#define AD_BLIND      1000      /* no look for so long (the game loads): what was repeated meanwhile had no copies */
#define AD_SETTLE     10000     /* after the copies stopped: what they left behind is through */
#define AD_NEED       2         /* so many repeats ... */
#define AD_NEED_FULL  4         /* ... (so many if the line looks full: that alone makes for a repeat now and then, and losses alone raise the round trip) ... */
#define AD_NEED_IN    20000     /* ... in so many ms, without copies: they are needed */
#define AD_JAM        2         /* ... but not while the average is above so many times what it was before the stop ... */
#define AD_JAM_BY     400       /* ... + so many ms: then the packets wait in a jam and are repeated for that. Seen where copies helped: at most 508 ms, on
                                 * lines of 110 to 350; where they came back into their own jam: mostly 650 to 1200 ms, on lines of 85 to 130 */
#define AD_TRUST      20000     /* the first time "needed" holds, whatever the round trip; then twice as long each time, ... */
#define AD_TRUST_MAX  80000     /* ... but not so long that the usual round trip is forgotten */
#define AD_WORSE      1.4       /* ... unless it is this many times what it was, + AD_WORSE_BY ms, or there are too many repeats, both after AD_STEP */
#define AD_WORSE_BY   60
#define AD_BAR        120000    /* "needed" made it worse -> not again for so long; then twice as long each time */
#define AD_BAR_MAX    960000
#define AD_WAIT       120000    /* a full line -> the first try upwards; then twice as long each time, until all copies have held for AD_PROVEN */
#define AD_WAIT_MAX   960000
#define AD_PROVEN     120000
#define AD_STEP       4000      /* from one copy to the next */

#define AD_TIMES      8
typedef struct {
    int copies;
    double since, looked;       /* the first look, 0: none yet; the last one */
    double clear, jammed;       /* the usual round trip before the copies were stopped; the last look at a jam since */
    double least[2], turned;    /* the least average round trip since `turned` and in the AD_USUAL before it */
    double mean, noise, fine;   /* fine: the last look at which the round trip was within its bounds */
    double stopped, next, wait, tried;              /* no copies since; the next step up; the wait before it; the last step up */
    int learned;                                    /* the usual round trip was taken anew since `stopped` */
    double trust, trust_for, was, bar, bar_for;     /* "needed" holds until, for how long, the round trip then; not again before, for how long */
    unsigned repeats;
    double repeat[AD_TIMES];    /* the times of the newest ones, newest first */
} adapt_t;

static inline int ad_repeats(const adapt_t *a, double after)
{
    int n = 0;
    while (n < AD_TIMES && a->repeat[n] > after) n++;
    return n;
}

static inline int ad_too_many(const adapt_t *a, double after)
{
    int n = ad_repeats(a, after);
    return n >= AD_REPEATS && a->repeat[0] - a->repeat[n - 1] >= AD_APART;
}

static inline double ad_usual(const adapt_t *a) { return a->least[0] < a->least[1] ? a->least[0] : a->least[1]; }
static inline double ad_far(double usual) { return usual * (1 + AD_SHARE) + (usual > AD_FAR ? (usual - AD_FAR) * AD_FAR_SHARE : 0); }
static inline double ad_most(const adapt_t *a) { return ad_far(ad_usual(a)) + AD_MARGIN + AD_NOISE * a->noise; }          /* for the average */
static inline double ad_most_1(const adapt_t *a) { return ad_far(ad_usual(a)) + AD_AT_ONCE + AD_NOISE_1 * a->noise; }     /* for one look */

static inline double ad_later(double a, double b) { return a > b ? a : b; }

/* Without copies the packets wait far longer than before the stop. If that lasts for AD_WAIT, the way may just be longer now. */
static inline int ad_jam(const adapt_t *a, double now)
{
    return !a->copies && a->mean > a->clear * AD_JAM + AD_JAM_BY && now - a->stopped < AD_WAIT;
}

static inline double ad_twice(double *ms, double most)
{
    double now = *ms;
    *ms = now * 2 < most ? now * 2 : most;
    return now;
}

static inline int ad_stop(adapt_t *a, double now)
{
    if (!a->clear || ad_usual(a) < a->clear) a->clear = ad_usual(a);
    a->copies = 0;
    a->trust = 0;
    a->stopped = now;
    a->learned = 0;
    a->next = now + ad_twice(&a->wait, AD_WAIT_MAX);
    return 0;
}

/* A look at now (> 0): rtt = the round trip in ms (0: not known), repeats = packets repeated or given up so far. -> copies, 0..most. */
static inline int ad_look(adapt_t *a, double now, double rtt, unsigned repeats, int most)
{
    if (rtt <= 0) rtt = a->since ? a->mean : 0;
    if (rtt <= 0) return most;
    if (!a->since) {
        *a = (adapt_t){ .copies = most, .since = now, .looked = now, .least = { rtt, rtt }, .turned = now, .mean = rtt, .noise = AD_NOISE_0, .tried = -1e18,
                        .wait = AD_WAIT, .trust_for = AD_TRUST, .bar_for = AD_BAR, .repeats = repeats };
        for (int i = 0; i < AD_TIMES; i++) a->repeat[i] = -1e18;
    }
    if (a->copies > most) a->copies = most;
    if (now - a->looked > AD_BLIND || (int)(repeats - a->repeats) < 0) a->repeats = repeats;
    if (now - a->looked > AD_BLIND) a->fine = now;
    a->looked = now;
    for (int left = AD_TIMES; a->repeats != repeats && left--; a->repeats++) {
        memmove(a->repeat + 1, a->repeat, (AD_TIMES - 1) * sizeof a->repeat[0]);
        a->repeat[0] = now;
    }
    a->repeats = repeats;

    double off = rtt - a->mean;
    a->mean += off / AD_AVERAGE;
    if (now - a->turned >= AD_USUAL) { a->least[1] = a->least[0]; a->least[0] = a->mean; a->turned = now; }
    if (a->mean < a->least[0]) a->least[0] = a->mean;
    int slow = a->mean > ad_most(a) || rtt > ad_most_1(a);
    if (!slow) a->noise += ((off < 0 ? -off : off) - a->noise) / AD_NOISE_FOR;
    if (!slow || rtt <= ad_most(a)) a->fine = now;      /* the average of a spike lasts longer than the spike */

    if (!a->copies) {
        if (now >= a->stopped + AD_SETTLE) {
            if (!a->learned) { a->least[0] = a->least[1] = a->mean; a->turned = now; a->learned = 1; slow = 0; }     /* what the line is like without copies */
            double from = a->stopped + AD_SETTLE - 1000;
            if (now - AD_NEED_IN > from) from = now - AD_NEED_IN;
            if (ad_jam(a, now)) a->jammed = now;
            if (from < a->jammed) from = a->jammed;         /* the jam's own repeats */
            if (now >= a->bar && ad_repeats(a, from) >= (slow ? AD_NEED_FULL : AD_NEED)) {
                a->copies = most;
                a->was = rtt;
                a->least[0] = a->least[1] = a->mean;        /* what the line is like now, still without copies: the way may have changed */
                a->turned = now;
                a->tried = now;
                a->trust = now + ad_twice(&a->trust_for, AD_TRUST_MAX);
                return a->copies;
            }
        }
    } else if (now < a->trust) {
        if (rtt <= a->was * AD_WORSE + AD_WORSE_BY || now <= a->tried + AD_STEP - AD_LASTS) a->fine = now;
        if (now - a->fine >= AD_LASTS || ad_too_many(a, ad_later(a->tried + AD_STEP, now - AD_REPEATS_T))) {
            a->bar = now + ad_twice(&a->bar_for, AD_BAR_MAX);
            return ad_stop(a, now);
        }
        if (now + 2 * AD_EVERY >= a->trust) a->bar_for = AD_BAR;        /* it held */
        return a->copies;
    } else if (now - a->fine >= AD_LASTS || ad_too_many(a, ad_later(a->tried, now - AD_REPEATS_IN))) {
        if (a->copies == most && now - a->tried >= AD_PROVEN) { a->wait = AD_WAIT; a->clear = 0; }
        return ad_stop(a, now);
    }
    if (a->copies < most && now >= a->next && !slow) {
        a->copies++;
        a->tried = now;
        a->next = now + AD_STEP;
    }
    return a->copies;
}
