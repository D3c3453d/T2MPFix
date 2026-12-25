# A nearly vertical jump no longer drops back when a guess ends (2026-12-23, follow-up to refine item 9c)

Build `982db3a1f9d27d1a…`; before and twin: `a847b8520288ccd5…`. Two instances on one idle PC, the host's view of client1. Evidence labels: Observed, Derived, Unknown.

## The defect and the rule
When a snapshot arrives while the avatar stands on a guess, `guess_on_path()` finds the point of the new stretch nearest to it; in the air it looks at the level part only. In a jump on the spot the guess has climbed while its level
way is about 0, so a snapshot 0.02 units to the side put the avatar back to the start of the flight. Now `interp_push()` compares two times after such a guess, that of the level part and the guess's own, and takes the one whose place is
nearer to where the avatar stands.

## Real jumps over simulated links (Observed, offline)
The heartbeats of two in-game runs of the bot `jumper` (on the spot, with a small step or drift, while turning; 122 jumps each) sent through 40 random links each (delay and jitter, order kept, guaranteed ones repeated), 100 fps.
"Beyond" = the avatar's step in a frame less 30 units/s × the frame time.

| Link | jumps | worst step beyond: before item 9c / `a847b852` / `982db3a1` | runs whose worst step got worse / better by > 0.05 (`a847b852` → `982db3a1`) |
|---|---|---|---|
| 60±30/2 % | 9760 | 0.60 / 0.38 / 0.38 | 0 / 0 of 80 |
| 150±75/10 % | 9760 | 2.24 / 1.26 / 1.11 | 0 / 4 of 80 |
| 150±75/20 % | 9760 | 2.28 / 1.80 / **1.23** | 0 / 22 of 80 |

It is rare: at 150±75/20 % 86 frames differ in 80 runs of 3 minutes.

## In game (Observed)
- `NETSIM=150,75,20,7 BOT=jumper run_ab.sh 180 fixed` on both builds: the drop didn't occur in either run, so they don't show the cure; worst step beyond the bound 0.68 (`a847b852`), 0.57 (`982db3a1`). Replayed with the build that ran, every
  frame is within 0.006 of the game; with the other build one frame in each run is about 0.1 off. (`analyze.py`'s fitted offset is wrong for this bot, 0.06 instead of 1.41, so its path_dev means nothing here; at rest the avatar is 1.41 above
  the player, as it should be.)
- The outages of item 9c, same commands and bars (hop ≤ 1.5, no jump > 3, back on the path within 1.4 s), seeds 1 and 7: all met.

| Link | hop | back on the path, ms | path_dev max | off the path > 1, frames | stops off |
|---|---|---|---|---|---|
| burst 4000:400:80 | 0.37, 0.52 | 0, 121 | 1.57, 0.88 | 3, 0 | 0, 0 |
| stall 8000:500:2000 | 0.55, 0.57 | 321, 397 | 2.38, 4.80 | 43, 122 | 0, 0 |
| blackout 25000:5000 | 0.59, 0.57 | 673, 700 | 16.1, 16.3 | 996, 992 | 3, 3 |

- `regress.sh`: **ALL PASS** (`20261223_221144…` to `_222658`). Fixed path_dev max 0.057 localhost, 0.066 at 60±30/2 %, 0.064 at 150±75/10 %; lag p95 113 / 241 / 432 ms; largest step 0.37 / 0.62 / 0.55. No crash dump, every quit normal, 0
  placement fallbacks.
- 112 stored runs of the walker and the stopper (2026-12-15 to 23) replayed with both builds: 3 differ at all, in 3–8 frames. In one the defect had happened in game: `20261223_144533…` (`a847b852`, burst, seed 1), the falling half of a jump against a wall with 0.09 units
  of level way across the gap; the avatar went down 1.04 in one frame. The same heartbeats with `982db3a1`: that run's largest step is 0.53.

## Tests and review
`test_jump_that_drifts` fails on the old code (back down by 0.72 in one frame) and `test_guess_or_level` kills the mutants the first one missed. An independent review (60,000 paired random runs) found no blocking bug. Slightly larger
steps in 1 of 2500 runs of repeated jumps (+0.16) and in 28 of 2500 jumps that turn hard in the air (at most +0.23); a second simulation found up to +0.9 at 30 fps (rare), none more than 0.1 worse than before item 9c; no longer freeze, no permanent lag, the avatar never ahead of its delay.

## Limits
The stall above ~300 fps and the hop in a vertical fall (`2026-12-23-catch-up-after-an-outage.md`, Limits) are not touched (fixed on 2026-12-25: `2026-12-25-catch-up-leftovers.md`).
