# A turn that starts inside a batch of heartbeats is no longer held back (2026-12-27, refine item 5e)

DLL `e028019a9ddff3e4…`; the one before it, the twin, `ed0d714ae2557b08…`. Labels: Observed, Derived, Unknown. Netsim 150 ± 75 ms / 10 %, `link_fix` on, 72 s runs (regress's `fixed`), walker bot. Run folders are under `tools/qa/results/` (not in git).

## The defect
Found in `2026-12-27-heartbeats-that-arrived.md`: a stop and the first heartbeats of a turn arrive in one frame, recv_fix keeps the newest, and the next batch comes > 150 ms later. `stood()` (`interp.c`) compared headings of the last two snapshots,
took this for a finished stop, held the heading through the gap and then turned the whole way in ~50 ms.

## The rule now
After a snapshot at rest, a gap > 150 ms is a stand unless the next snapshot has a new heading and
- the resting one was turning: the heartbeat carries the sender's turn rate, and the receiver keeps it (Observed: the same as sent in all but 11 of 2084 heartbeats, those with |rate| < 128, 3°/s, whose message has no such field and gives 0); or
- the seqs say that a heartbeat was sent at least every 75 ms (1.5 send intervals) across the gap: a player who turns or walks sends every ~50 ms, one who stands every 300 ms, then none. Not on moving terrain, where a standing player sends every 50 ms too.

On 39 stored netsim runs of that day (1068 gaps after a snapshot at rest) the turn rate alone changes the verdict in 15 places, all of them turns going on (rates −1475 to −6139), and in none of the 971 stands without a turn after them.

## In game (Observed)
Bar for the five runs, set before them: `facing_err_max` < 12, no place held back.

| Runs | turns that began in a batch | held back | facing_err_max |
|---|---|---|---|
| **`e028019a`, five runs** | 7 | **0** | 7.4, 7.5, 8.9, 9.5, 9.7 |
| `e028019a`, regress's run | 1 | 0 | 9.3 |
| two trial builds of the rule, five runs each | 7 | 0 | 6.9–8.3, once 11.1 |
| twin `ed0d714a`, four runs, same day | 3 | **3** | 5.6, 6.9, **23.4, 28.4** (two FAIL regress's bar, < 15) |

- The other bars passed in all 16 runs with the new rule. `regress.sh` on `e028019a`: ALL PASS.
- **The same heartbeats through both versions** (offline replay, the engine's turn modelled; it reproduces the recorded maximum within 0.6° in these runs): 19.8 → 5.6, 13.2 → 10.0, the three others 7.2–9.3 → 8.0–9.2. Positions: unchanged.
- **The 11.1°** is another effect, older than this item: a gap of 446 ms from a walk into a turn is crossed evenly, so the turn starts early. Regress's bar therefore stays at 15.

## Mouse players (simulated only)
The bot turns at one speed and never pauses between turns. A simulated sender (60 fps, invented movements, two seeds of 1.1 h) showed that the turn rate alone does worse than the old rule when one swipe has ended and the next begins in the same gap; that is what the seqs are for.
Headings compared over the whole gap, which overstates what is seen (Derived):

| 150 ± 75 / 10 %, per hour, two seeds | before | turn rate only | turn rate and seqs |
|---|---|---|---|
| steady turns of 132°/s: errors > 20° | 86, 82 | 32, 32 | 5, 2 |
| swipes of 60–500°/s: errors > 40° | 91, 106 | 98, 118 | 32, 35 |

At 60 ± 30 / 2 % such errors are rare with all three (0–1 per hour before, 0 now).

## Limits
- No human turned in these tests, and the rule for moving terrain was only unit tested and simulated: a run with turns on the test mission's lifts gave the same picture with both rules (Observed, replay).
- A sender at ~25 fps sends every 80 ms, so the seqs miss some of its turns (simulated; not worse than before).
- A stand followed by a turn inside one gap is still shown as an even turn if the seqs are dense enough.
