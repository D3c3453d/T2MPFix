/* Host-side tests for adapt.h: how many copies link_fix sends, from the round trip and the repeats. */
#include "adapt.h"
#include <stdio.h>

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static adapt_t a;
static double now;
static unsigned repeats;
static void fresh(void) { memset(&a, 0, sizeof a); now = 5000; repeats = 7; }
static int look(double rtt, int more) { now += AD_EVERY; repeats += (unsigned)more; return ad_look(&a, now, rtt, repeats, 3); }
/* Look on for ms with this round trip and one repeat every `every` ms (0: none) -> copies at the end; *held: they never changed. */
static int held;
static int run(double ms, double rtt, double every)
{
    int n = a.since ? a.copies : 3, first = n;
    double end = now + ms, r = now + every;
    held = 1;
    while (now < end) {
        int more = every && now + AD_EVERY >= r;
        if (more) r += every;
        n = look(rtt, more);
        if (n != first) held = 0;
    }
    return n;
}
/* The line is full: looks until it is noticed, so many ms as that takes -> copies. */
static int full(double rtt) { for (int i = 0; i < AD_LASTS / AD_EVERY && a.copies; i++) look(rtt, 0); return a.copies; }
/* On a quiet line for so long, then full: 0 copies, stopped just now. */
static void stop(double quiet, double rtt) { fresh(); run(quiet, 70, 0); full(rtt); CHECK(a.copies == 0, "stopped: %d", a.copies); }

static void test_quiet_line(void)
{
    fresh();
    CHECK(run(300000, 70, 0) == 3 && held, "all copies on a good line");
    double most = ad_most_1(&a);
    CHECK(most > 103.4 && most < 103.6, "one look: 70 + 5 %% + 30 ms, no noise left: %g", most);
    CHECK(look(most - 0.1, 0) == 3 && a.fine == now && look(most + 5, 0) == 3 && a.fine < now, "just below, just above");
    fresh();
    run(300000, 70, 0);
    CHECK(run(60000, 83, 0) == 3, "on average: less than 5 %% + 10 ms more");
    fresh();
    run(300000, 70, 0);
    CHECK(run(3000, 95, 0) == 3 && run(4000, 95, 0) == 0, "25 ms more: not at once, but within 7 s");
    fresh();
    look(300, 0);
    CHECK(ad_most(&a) > 370.9 && ad_most(&a) < 371 && ad_most_1(&a) > 396.8 && ad_most_1(&a) < 396.9, "the margins grow with the distance: %g, %g", ad_most(&a), ad_most_1(&a));
    fresh();
    CHECK(run(60000, 70, 1500) == 3 && held, "a repeat now and then");
}

static void test_noise(void)
{
    fresh();
    for (int i = 0; i < 1200; i++) look(i & 1 ? 320 : 280, 0);
    CHECK(a.copies == 3 && a.noise > 15 && a.noise < 25, "a line whose round trip swings by 40 ms: %d, noise %g", a.copies, a.noise);
    CHECK(run(3000, 400, 0) == 3, "100 ms more is within its bounds");
    double noise = a.noise;
    CHECK(run(3000, 900, 0) == 0 && a.noise == noise, "a full line isn't noise: %g, %g", a.noise, noise);
}

static void test_repeats(void)
{
    fresh();
    run(10000, 70, 0);
    CHECK(look(70, 3) == 3 && look(70, 2) == 3 && run(10000, 70, 0) == 3, "one short outage: many repeats at once");
    CHECK(look(70, 1) == 3 && look(70, 0) == 3 && look(70, 1) == 3 && look(70, 1) == 0, "three within 750 ms");
    fresh();
    run(10000, 70, 0);
    look(70, 1); look(70, 1); run(1250, 70, 0);
    CHECK(look(70, 1) == 0, "three within 1750 ms");
    fresh();
    run(10000, 70, 0);
    look(70, 1); look(70, 1); run(1750, 70, 0);
    CHECK(look(70, 1) == 3, "within 2250 ms: no");
    fresh();
    run(10000, 70, 0);
    now += 15000;
    look(70, 5); run(500, 70, 0);
    CHECK(look(70, 1) == 3, "repeats while the game stood still had no copies");
    fresh();
    run(10000, 70, 0);
    now += AD_BLIND - AD_EVERY;
    look(70, 2); look(70, 0); look(70, 0);
    CHECK(look(70, 1) == 0, "a second without a look still counts");
}

static void test_slow_line(void)
{
    stop(10000, 148);
    CHECK(run(119750, 75, 0) == 0 && look(75, 0) == 1, "none for two minutes, then one");
    CHECK(run(3750, 75, 0) == 1 && look(75, 0) == 2, "two 4 s later");
    for (int i = 4; i <= 16; i *= 2) {
        CHECK(full(200) == 0, "that was one too many: none");
        CHECK(run(i * 60000 - 250, 75, 0) == 0 && look(75, 0) == 1, "the next try after %d minutes", i);
    }
    CHECK(full(200) == 0 && run(959750, 75, 0) == 0 && look(75, 0) == 1, "never more than 16");
    CHECK(run(8000, 75, 0) == 3 && run(117000, 75, 0) == 3 && a.wait == 960000, "all three fit now");
    CHECK(full(200) == 0 && run(119750, 75, 0) == 0 && look(75, 0) == 1, "and they did for two minutes: none, but two minutes again");
}

static void test_first_look(void)
{
    fresh();
    now = 1000;
    look(70, 0); full(400);
    CHECK(a.copies == 0 && a.next == now + AD_WAIT && a.wait == 2 * AD_WAIT, "full at once: %g", a.wait);
}

static void test_usual(void)
{
    stop(10000, 200);
    CHECK(run(9500, 200, 0) == 0 && ad_usual(&a) == 70, "still the old one: %g", ad_usual(&a));
    look(200, 0); look(200, 0);
    CHECK(ad_usual(&a) > 180, "a line that is slow without copies too: that is the usual round trip now");
    CHECK(run(109750, 200, 0) == 0 && look(200, 0) == 1, "so up it goes");
    fresh();
    run(61000, 200, 0);
    run(6000, 70, 0);
    CHECK(ad_usual(&a) < 80, "it falls with the average");
    fresh();
    run(50000, 70, 0); run(65000, 75, 0);
    CHECK(ad_usual(&a) == 70, "the minute before still counts");
    run(10000, 75, 0);
    CHECK(ad_usual(&a) > 74.9, "after two it doesn't");
}

static void test_needed(void)
{
    stop(10000, 300);
    CHECK(run(8750, 300, 500) == 0 && run(1000, 300, 0) == 0, "what gets lost before the line has settled doesn't count");
    CHECK(run(5250, 300, 0) == 0 && look(300, 1) == 0 && run(19250, 300, 0) == 0 && look(300, 1) == 3, "two within 20 s without copies: all back");
    CHECK(run(19500, 300, 0) == 3, "and they stay, whatever the round trip");
    double most = ad_most(&a);
    CHECK(run(3250, most + 100, 0) == 0, "for 20 s");
    CHECK(run(10500, 300, 500) == 3 && ad_usual(&a) > 280, "needed again, and the usual round trip is the one without copies: %g", ad_usual(&a));
    CHECK(run(39250, most + 100, 0) == 3 && run(4000, most + 100, 0) == 0, "for 40 s");
    stop(10000, 300);
    CHECK(run(100000, 90, 20250) == 0, "a repeat every 20 s is no need");
    stop(10000, 300);
    run(11000, 80, 0);
    CHECK(run(60000, 250, 6750) == 0, "three in 20 s on a line that looks full: neither");
    stop(10000, 300);
    run(11000, 80, 0);
    CHECK(run(19500, 250, 5000) == 0 && look(250, 1) == 3, "four are");
}

static void test_needed_was_wrong(void)
{
    stop(10000, 300);
    run(10500, 200, 500);
    CHECK(a.copies == 3 && a.was == 200, "back: %d", a.copies);
    while (now < a.tried + AD_STEP - AD_EVERY) look(900, 0);
    CHECK(a.copies == 3, "for 4 s the round trip may still show what was lost before");
    CHECK(run(2000, 340, 0) == 3, "somewhat worse: it holds");
    CHECK(run(2750, 341, 0) == 3 && look(341, 0) == 0, "much worse, for 3 s: none");
    CHECK(run(119500, 200, 500) == 0, "and no such try for two minutes");
    CHECK(run(500, 200, 500) == 3, "then again");
    run(4000, 200, 0); full(400);
    CHECK(run(239500, 200, 500) == 0 && run(500, 200, 500) == 3, "four");
    for (int i = 0; i < 3; i++) { run(4000, 200, 0); full(400); if (i < 2) run(480000 << i, 200, 500); }
    CHECK(a.bar == now + 960000 && a.bar_for == 960000, "never longer than 16 minutes: %g", a.bar_for);
    stop(10000, 300);
    run(10500, 200, 500);
    CHECK(run(4000, 200, 500) == 3 && run(500, 200, 500) == 3 && run(500, 200, 500) == 0, "copies that don't stop the losses, once they had 4 s: none");
}

static void test_odd_numbers(void)
{
    fresh();
    CHECK(ad_look(&a, 100, 0, 5, 3) == 3 && !a.since, "no round trip yet: nothing learned");
    run(10000, 90, 0);
    CHECK(look(0, 0) == 3 && ad_usual(&a) == 90, "none now: the usual one stays: %g", ad_usual(&a));
    look(90, 0);
    repeats -= 3;
    CHECK(look(90, 0) == 3 && ad_repeats(&a, 0) == 0, "a counter that goes back");
    fresh();
    ad_look(&a, 100, 70, 0xffffffffu, 3);
    ad_look(&a, 350, 70, 1, 3);
    CHECK(ad_repeats(&a, 0) == 2, "one that wraps: %d", ad_repeats(&a, 0));
    fresh();
    ad_look(&a, 100, 70, 0, 3);
    ad_look(&a, 350, 70, 4000, 3);
    CHECK(ad_repeats(&a, 0) == AD_TIMES && a.repeats == 4000, "thousands at once");
    fresh();
    CHECK(ad_look(&a, 100, 70, 0, 0) == 0 && ad_look(&a, 350, 70, 0, 0) == 0, "at most 0 copies: none");
    fresh();
    look(70, 0);
    CHECK(ad_look(&a, now + 250, 70, repeats, 1) == 1 && ad_look(&a, now + 500, 70, repeats, 3) == 2, "the most changes");
}

static void test_average_and_noise_speed(void)
{
    fresh();
    run(10000, 70, 0);
    look(110, 0);
    CHECK(a.mean == 75, "the average follows with 1/8: %g", a.mean);
    fresh();
    for (int i = 0; i < 101; i++) look(70, 0);
    CHECK(a.noise > 0.72 && a.noise < 0.74, "2 ms x 0.99^101: %g", a.noise);
}

static void test_apart(void)
{
    fresh();
    run(10000, 70, 0);
    look(70, 2); look(70, 0);
    CHECK(look(70, 1) == 0, "exactly 500 ms apart: no single outage");
}

static void test_blind_edges(void)
{
    fresh();
    run(10000, 70, 0);
    now += 1000;                                    /* 1250 ms without a look */
    look(70, 2); look(70, 0);
    CHECK(look(70, 1) == 3, "repeats of 1.25 s without a look don't count");
    fresh();
    run(10000, 70, 0);
    now += 750;                                     /* 1000 ms */
    look(70, 2); look(70, 0);
    CHECK(look(70, 1) == 0, "those of exactly 1 s do");
}

static void test_proven_edges(void)
{
    static const struct { double after, wait; } t[] = { { 10000, 480000 }, { 119750, 480000 }, { 120000, 240000 } };
    for (int i = 0; i < 3; i++) {
        stop(10000, 148);
        run(128000, 75, 0);
        CHECK(a.copies == 3 && a.tried == now, "three, just now: %d", a.copies);
        run(t[i].after - AD_LASTS, 75, 0); full(200);
        CHECK(a.wait == t[i].wait && !a.copies, "full %g ms after the last step: wait %g, %d copies", t[i].after, a.wait, a.copies);
    }
    stop(10000, 148);
    run(120000, 75, 0);
    a.next = now + 200000;
    run(130000, 75, 0); full(200);
    CHECK(a.copies == 0 && a.wait == 480000, "one copy held, all three didn't: %g", a.wait);
}

static void test_learned_at_every_stop(void)
{
    stop(10000, 200);
    run(128500, 200, 0);
    CHECK(a.copies == 3, "up again at 200 ms: %d", a.copies);
    run(15000, 200, 0); full(400);
    CHECK(a.copies == 0, "full again: %d", a.copies);
    run(11000, 300, 0);
    CHECK(ad_usual(&a) > 280, "the usual one is taken anew at each stop: %g", ad_usual(&a));
}

static void test_no_round_trip_while_stopped(void)
{
    stop(10000, 148);
    CHECK(look(0, 0) == 0, "no round trip now: still none");
}

static void test_turn(void)
{
    fresh();
    run(60000, 70, 0);
    look(30, 0);                                    /* the look at which the minute turns */
    CHECK(a.turned == now && ad_usual(&a) == 65, "one short look isn't the usual round trip: %g", ad_usual(&a));
    fresh();
    run(50000, 70, 0); full(200);
    run(10000, 100, 0);
    double usual = ad_usual(&a);
    run(94000, 108, 0);                             /* learned at 63 s: it holds until 123 + 60 s */
    CHECK(ad_usual(&a) < usual + 1, "the learned one holds a minute at least: %g -> %g", usual, ad_usual(&a));
}

static void test_learned_from_the_average(void)
{
    stop(10000, 200);
    run(9750, 100, 0); look(160, 0);
    CHECK(a.learned && ad_usual(&a) < 125, "one look at that moment isn't the line: %g", ad_usual(&a));
}

static void test_learned_late(void)
{
    stop(10000, 200);
    now += 121000;                                  /* the game loads right after the stop */
    CHECK(look(200, 0) == 1, "learned and tried in one look");
}

static void test_settle_edge(void)
{
    stop(10000, 300);
    run(8250, 300, 0); look(300, 1); run(1500, 300, 0);
    CHECK(look(300, 1) == 0, "one repeat 8.5 s after the stop, one after 10.25 s: the first was the old queue's");
}

static void test_back_to_none_is_a_stop(void)
{
    stop(10000, 148);
    run(120000, 75, 0); full(200);
    CHECK(a.copies == 0 && a.stopped == now, "one was too many: %d", a.copies);
    look(75, 1);
    CHECK(look(75, 1) == 0, "what that copy left behind has to settle first");
}

static void test_no_step_while_slow(void)
{
    stop(10000, 148);
    run(115000, 75, 0);
    CHECK(run(10000, 200, 0) == 0, "due, but the line is full: no step up");
    CHECK(run(6000, 75, 0) > 0, "once it isn't");
}

static void test_only_repeats_since_the_step(void)
{
    stop(10000, 148);
    a.bar = now + 200000;                           /* not "needed", whatever gets lost */
    run(119000, 75, 0); look(75, 1); look(75, 1); look(75, 0);
    CHECK(look(75, 1) == 1 && look(75, 0) == 1 && a.wait == 2 * AD_WAIT, "what was repeated without copies doesn't count against the first one: %d", a.copies);
    CHECK(look(75, 1) == 1 && look(75, 1) == 1 && look(75, 1) == 0, "three since do");
}

static void test_rare_repeats_while_needed(void)
{
    stop(10000, 300);
    run(10500, 200, 500);
    CHECK(a.copies == 3 && run(19000, 200, 5000) == 3, "a repeat every 5 s is what copies are for: %d", a.copies);
    stop(10000, 300);
    run(10500, 200, 500);
    CHECK(a.copies == 3 && run(4000, 200, 1000) == 3, "what is repeated in the first 4 s was lost before: %d", a.copies);
    CHECK(run(1000, 200, 1000) == 3 && run(3000, 200, 1000) == 0, "then one a second is too many: %d", a.copies);
    stop(10000, 300);
    run(10500, 200, 500);
    run(4000, 200, 0);
    CHECK(run(11000, 200, 3500) == 0, "three in 7 s too: %d", a.copies);
}

static void test_the_way_changed_while_there_were_none(void)
{
    stop(10000, 148);
    run(20000, 75, 0);
    for (int i = 0; i < 80 && !a.copies; i++) look(330, i % 6 == 5);
    CHECK(a.copies == 3 && ad_usual(&a) > 250, "needed on a longer way: that is its usual round trip now: %d, %g", a.copies, ad_usual(&a));
    CHECK(run(40000, 340, 0) == 3, "so they stay after the 20 s: %d", a.copies);
}

static void test_trust_grows_to_80_s(void)
{
    fresh();
    run(10000, 70, 0); look(300, 0);
    for (int i = 0; i < 6; i++) {
        a.copies = 0; a.stopped = now; a.bar = 0; a.next = now + 60000;
        while (!a.copies) look(200, 1);
    }
    CHECK(a.trust - now == 80000, "%g", a.trust - now);
    a.bar_for = 77;
    while (now < a.trust) look(200, 0);
    CHECK(a.bar_for == AD_BAR, "it held: the next wrong one starts at two minutes again: %g", a.bar_for);
}

static void test_a_long_way_may_wander_more(void)
{
    CHECK(ad_far(100) == 105 && ad_far(300) == 355, "%g, %g", ad_far(100), ad_far(300));
    fresh();
    run(60000, 294, 0);
    CHECK(run(10000, 355, 0) == 3, "losses raised it by a fifth: that's no full line: %d", a.copies);
}

static void test_not_before_three_seconds(void)
{
    fresh();
    run(60000, 300, 0);
    look(300, 1);
    CHECK(run(2750, 700, 0) == 3 && look(300, 0) == 3 && run(2750, 700, 0) == 3, "a delay spike, or one repeated packet");
    CHECK(look(700, 0) == 0, "three seconds at a stretch are neither");
    fresh();
    run(60000, 300, 0);
    now += 20000;
    CHECK(look(700, 0) == 3 && run(2750, 700, 0) == 3 && look(700, 0) == 0, "nor are three seconds in which nobody looked");
}

/* Found at 2 kB/s: the packets that waited behind the copies were repeated, and that looked like losses. */
static void test_repeats_in_a_jam_are_no_losses(void)
{
    stop(60000, 330);
    CHECK(run(100000, 1200, 5000) == 0 && held, "17 times the round trip before the stop: no copies");
    CHECK(run(15000, 100, 0) == 0 && held, "the jam is over: its repeats don't count");
    stop(60000, 330);
    run(60000, 1200, 5000);
    CHECK(run(30000, 100, 5000) == 3, "the jam is over and packets still get lost: back");
    stop(60000, 330);
    CHECK(run(30000, 500, 5000) == 3, "other traffic on a line of 70 ms: 500 ms, and they are needed");
}

static void test_jam_edge(void)
{
    double most = 2 * 70 + 400;
    stop(60000, 330);
    CHECK(a.clear > 69.9 && a.clear < 70.1, "before the stop: %g", a.clear);
    a.clear = 70;
    a.mean = most;
    CHECK(!ad_jam(&a, now), "just not a jam");
    a.mean = most + 0.1;
    CHECK(ad_jam(&a, now), "just a jam");
    CHECK(ad_jam(&a, a.stopped + AD_WAIT - 1) && !ad_jam(&a, a.stopped + AD_WAIT), "for 2 minutes");
    a.copies = 1;
    CHECK(!ad_jam(&a, now), "with copies it is the full line's business");
}

/* A way that is much longer from now on, with losses: no copies for 2 minutes, not for ever. */
static void test_a_jam_for_good(void)
{
    stop(60000, 330);
    CHECK(run(AD_WAIT - 2000, 700, 5000) == 0 && held, "a jam");
    CHECK(run(15000, 700, 5000) == 3, "no jam");
}

/* The round trip before a stop is remembered over a return that failed, not over one that held. */
static void test_what_is_clear(void)
{
    stop(60000, 330);
    CHECK(run(30000, 400, 5000) == 3, "needed at 400 ms");
    run(12000, 2000, 0);
    CHECK(a.copies == 0 && a.clear < 71, "it made things worse: still 70 ms, not 400: %d, %g", a.copies, a.clear);
    stop(60000, 330);
    run(30000, 400, 5000);
    CHECK(run(AD_PROVEN + 60000, 400, 0) == 3, "a new way of 400 ms, all copies held");
    full(2000);
    CHECK(a.copies == 0 && a.clear > 390 && a.clear < 410, "400 ms is what it is now: %g", a.clear);
    CHECK(run(60000, 1100, 5000) == 3, "so 1100 isn't a jam");
    stop(60000, 330);
    a.least[0] = a.least[1] = 50;
    a.copies = 3;
    ad_stop(&a, now);
    CHECK(a.clear == 50, "a shorter way counts at once: %g", a.clear);
    a.least[0] = 40; a.least[1] = 45;
    a.copies = 3;
    ad_stop(&a, now);
    CHECK(a.clear == 40, "the newer half minute too: %g", a.clear);
    /* full again before the copies have proven themselves: what was clear stays */
    stop(60000, 330);
    run(30000, 400, 5000);
    CHECK(run(40000, 400, 0) == 3 && now > a.trust && full(2000) == 0 && a.clear < 71, "needed for a while proves nothing: %d, %g", a.copies, a.clear);
    stop(60000, 330);
    a.learned = 1; a.least[0] = a.least[1] = a.mean = 400; a.noise = 2;
    a.copies = 3; a.tried = now; a.next = 1e18;
    CHECK(run(60000, 400, 0) == 3 && full(2000) == 0 && a.clear < 71, "not proven: %d, %g", a.copies, a.clear);
    stop(60000, 330);
    a.learned = 1; a.least[0] = a.least[1] = a.mean = 400; a.noise = 2;
    a.copies = 1; a.next = 1e18;
    CHECK(run(AD_PROVEN + 60000, 400, 0) == 1 && full(2000) == 0 && a.clear < 71, "one copy proves nothing: %d, %g", a.copies, a.clear);
}

int main(void)
{
    test_repeats_in_a_jam_are_no_losses();
    test_jam_edge();
    test_a_jam_for_good();
    test_what_is_clear();
    test_not_before_three_seconds();
    test_a_long_way_may_wander_more();
    test_average_and_noise_speed();
    test_apart();
    test_blind_edges();
    test_proven_edges();
    test_learned_at_every_stop();
    test_no_round_trip_while_stopped();
    test_turn();
    test_learned_from_the_average();
    test_learned_late();
    test_settle_edge();
    test_back_to_none_is_a_stop();
    test_no_step_while_slow();
    test_only_repeats_since_the_step();
    test_rare_repeats_while_needed();
    test_the_way_changed_while_there_were_none();
    test_trust_grows_to_80_s();
    test_quiet_line();
    test_noise();
    test_repeats();
    test_slow_line();
    test_first_look();
    test_usual();
    test_needed();
    test_needed_was_wrong();
    test_odd_numbers();
    if (!fails) printf("adapt: all tests pass\n");
    return fails != 0;
}
