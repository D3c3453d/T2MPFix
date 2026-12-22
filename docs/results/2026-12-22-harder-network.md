# Bursts, stalls, blackouts, unequal links and lifts under loss (2026-12-22, refine item 9b)

QA only: the netsim learns outages, the four fixes are those of `11d483b7…`. Runs on build `b68f9a9a1556f443…`; the final DLL is `f4b3c4ec5fc46713…` (review fixes: same
schedule for every setting used here, 400,000 frames compared offline). Run folders are under `tools/qa/results/` (not in git). Two instances on one PC, the host's view of
client1 walking, unless said. Evidence labels: Observed, Derived, Unknown.

**Background load:** leftover test processes used 4 of the PC's 32 cores from 19:00 and 13 from 19:17 on (Observed: start times), so during every run below except the first burst pair (seed 1), and
during the first regress. That regress's localhost lag was 5–9 ms higher than without the load (last section). The matrix wasn't repeated; hops of 10 units and more don't come from that (Derived).

## What the netsim can do now (`mod/src/netsim.h`)
`NETSIM=delay,jitter,loss[,seed][/burst=GOOD:BAD:LOSS][/stall=EVERY:MIN:MAX][/blackout=EVERY:LENGTH][@<lane>=<link>]…` (ms, %). All count from the first message, so that
stock and fixed runs with one seed meet the same outages. They hit the whole receiving link, on top of the base delay, jitter and loss.
- **burst**: Gilbert-Elliott loss in time (not per message): good and bad spells of exponential length with these means, LOSS % in a bad one.
- **stall**: every EVERY ms nothing is delivered for MIN..MAX ms, then everything at once; nothing is lost.
- **blackout**: every EVERY ms all that is sent for LENGTH ms is lost. A guaranteed message is repeated every round trip until one passes.
- **@host=**, **@client1=**: that lane's own link. Each lane impairs what it receives, so `@host=` is the way from the clients to the host.
- No duplicates (the engine drops them). Order is kept per ghost, not per sender: in these two-player sessions the sender's other ghosts send 37 to 79 messages a run (Observed), so the
  difference can't show here.
- Telemetry: N rows (an outage begins, is over); `analyze.py`'s `outages`: the avatar's largest step and the time until it is back on its path.

**The real transport** (Microsoft's [MC-DPL8R], [Retry Timer](https://learn.microsoft.com/en-us/openspecs/windows_protocols/mc-dpl8r/e405cf91-2da4-46c8-8326-4ead570d16c8)): a lost message is first repeated after 2.5 round trips
+ 100 ms, then with growing pauses up to 5 s; after 10 tries the connection counts as lost. So a session should survive 5 s (Derived; the netsim sits above the transport and can't show it), and
a repeat can come later than the netsim's one round trip.

## Results (Observed)
120 s for the outages, 70 s for the others. "Hop" = the avatar's largest step from an outage's start to 6 s after it (or to the next one).

| Link | mode | path_dev p95 / max | jumps > 3 | hop | freeze max, ms | frozen moving % | stops off / worst |
|---|---|---|---|---|---|---|---|
| 60±30/2 % + burst 4000:400:80 | stock | 7.05 / 17.29 | 3 | 0.15 | 1760 | 9.2 | 13 / 4.6 |
| | fixed, seed 1, 7 | 0.00 / 0.45, 0.52 | 1, 1 | **3.5, 5.9** | 1122, 556 | 3.1, 2.9 | 0 / 0.02 |
| 60±30/2 % + stall 8000:500:2000 | stock | 5.46 / 14.64 | 4 | 12.2 | 2158 | 12.0 | 13 / 4.9 |
| | fixed, seed 1, 7 | 0.01 / 2.87, 5.27 | 5, 4 | **10.6, 12.1** | 1561, 1782 | 12.1, 14.4 | 0 / 0.02 |
| 60±30/2 % + blackout 25000:5000 | stock | 9.76 / 29.76 | 4 | 29.7 | 1972 | 11.1 | 14 / 27.0 |
| | fixed, seed 1, 7 | 3.90, 3.96 / 16.4 | 4, 4 | **15.5, 14.2** | 3004, 2994 | 14.1, 14.3 | 2 / 7.9 |
| 20±10/0 %, to the host 150±75/10 %: host's view | stock | 6.45 / 15.58 | 2 | – | 2169 | 8.6 | 7 / 0.54 |
| | fixed | 0.01 / **0.09** | 0 | – | 13 | 0.1 | 0 / 0.01 |
| the same, client1's view of the host walking | stock | 6.76 / 7.93 | 1 | – | 1891 | 8.4 | 7 / 0.52 |
| | fixed | 0.00 / **0.06** | 0 | – | 0 | 0.0 | 0 / 0.01 |
| 150±75/10 %, `NET_REORDER=1` (stress, not the transport) | stock | 6.20 / 15.01 | 2 | – | 2125 | 11.9 | 7 / 0.55 |
| | fixed | 0.01 / **0.12** | 0 | – | 22 | 0.8 | 0 / 0.01 |

Time from an outage's end until the avatar is back within 1 unit of the path of the last 600 ms (it includes the link's delay): fixed at most 78 ms (bursts), 123 ms (stalls), 336 ms (blackouts);
stock up to 2.0 s, 4.5 s, 2.2 s, and in 7 of 16 bursts and 3 of 8 stalls not before the next one.

Lifts and platform (`ZONES=E,PT fm_remote.sh`), path_dev_rel max:

| Link | mode | E1 | E2 | platform |
|---|---|---|---|---|
| 150±75/10 % | stock | 5.50 | 7.63 | 1.17 |
| | fixed | **0.00** | **0.00** | **0.00** |
| 60±30/2 % + burst 4000:400:80 | stock | 5.40 | 7.22 | 0.88 |
| | fixed | **0.00** | **0.00** | **0.00** |

In every run: each impaired lane's log has its `netsim:` line and "netsim delayed" > 0, no guaranteed heartbeat undelivered, no avatar missing, no crash dump, every quit normal.

## Findings
1. **After an outage the fixed avatar hops** (Observed). It holds for the outage and then covers in one frame nearly all the way the player went meanwhile (that way minus 1 to 2 units: 6.2 →
   4.7, 12.3 → 10.6, 14.5 → 12.1). Every outage over about 400 ms in which the player runs does it. After a burst that is worse to look at than stock, which sends too rarely to notice most
   bursts and glides; stock pays with seconds beside the path. Cure: let the displayed time catch up at a bounded rate (refine item 9c).
2. **The hop goes straight** (Derived from the code; path_dev max 2.9 and 5.3 at stalls Observed): what a stall held back arrives in one frame, and recv_fix sees only the newest heartbeat of a frame,
   so the way in between, corners included, is lost although it was received.
3. **The sender's class survives** (Observed): no fixed run went back to stock steering, with stalls up to 1981 ms while moving and blackouts of 5 s. The sequence numbers run on during an outage of the
   link; only a sender whose own game stalls for ≥ 1.75 s while moving is taken for slow.
4. **Unequal links don't affect each other**: each view has the numbers of its own direction. One mover per run; both moving at once wasn't tried.
5. A stop inside a blackout is shown after it (two stops "off", 7.9 units): nothing can arrive.
6. **Lifts under loss are as exact as without it.**
7. Unknown: whether the real transport also holds back later messages behind a lost one that was *not* guaranteed. The specification has the sender announce such a loss only after its retry timer. If the
   receiver waits for that, real gaps are longer than the netsim's.

## Tests and regress
- `test_netsim.c`: spell lengths and loss of the bursts, the same bursts for sparse and dense traffic and after a pause of half an hour, retransmissions through bursts and blackouts,
  stalls (all at once, in arrival order), the random sequence of item 9a without outages. `test_lanes.py`: the grammar, per-lane links, the log line. `test_analyze.py`: `outages`.
- An independent review in two rounds found an endless loop for blackouts closer together than a round trip, bursts missing after long pauses and three errors in the outage metrics: fixed
  before the final build. Of 188 mutants 10 are equivalent; the others are killed (the last 10 by tests added after the second round, rerun here).
- `regress.sh` on `f4b3c4ec…`, under the background load: **ALL PASS** (`20261222_194705…` on; fixed path_dev max 0.069 localhost, 0.098 at 60±30/2 %, 0.103 at 150±75/10 %). A 45 s run of that DLL with all three outages
  and a clean way back (`20261222_200439`): 11 bursts, 6 stalls, 2 blackouts, the same as the build before it.
- `regress.sh` again on an idle PC (`20261222_221300…` on): **one bar FAILED**, all others pass: `fixed_net150` `moving_extrapolated` 45, bar ≤ 40 (seven runs since item 5b: 9–25). Fixed path_dev
  max 0.085 / 0.098 / 0.158; localhost lag p50 / p95 105 / 114 ms (110 / 123 under the load), speed error p95 0.53 (0.74). Not the code (Observed): `interp.c` of items 5b, 5ca, 5cb and now, replayed on
  this run's heartbeats, all give 45. The run had 12 heartbeat gaps that outlast the buffer while the player moves (the others 5–8), two of them long enough for the full 9 frames (the others 0–1).
  The bar was set from four runs, so it could fail a healthy build.
- That bar is replaced by two per heartbeat gap: `extrap_gap_max` ≤ 11 (guessed frames in one gap) and `extrap_short_gap` ≤ 2 (those in gaps under 180 ms, which the buffer should cover). On the
  stored runs at 150±75/10 %: the 8 since item 5b have 3–9 and 0–1 and pass both (the 45 too), the 13 before it 6–10 and 3–10 and all fail the second. The last run's heartbeats replayed: `interp.c`
  from before item 5b 10 and 7 (fails the second), guessing for 200 ms instead of 100: 13 and 1 (fails the first). The maximum per gap alone wouldn't see the stutter of item 5b.
