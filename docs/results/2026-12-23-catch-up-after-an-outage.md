# After an outage the avatar runs after its player instead of hopping (2026-12-23, refine item 9c)

Build `a847b8520288ccd5…`; before and twin: `f4b3c4ec5fc46713…`. Two instances on one idle PC, the host's view of client1 walking. Run folders are under `tools/qa/results/` (not in git).
Evidence labels: Observed, Derived, Unknown.

## The rule (`mod/src/interp.c`)
- The path has its own clock now (`shown_ms`): normally now − delay. After a hold, and where heartbeats are missing (a hole in the sequence numbers), the avatar goes on along the path
  at most at **30 units/s** (`CATCH_UP`; a player runs at 11), or at the speed the player had there if that is higher (a long fall), until it is back at now − delay.
  That takes the way missed / 19 (= 30 − 11) seconds: 12 units 0.6 s (Derived).
- If the place where it should be is within one frame's reach, it goes there at once: a player who came back to where the avatar stands costs no catch-up.
- A snapshot that arrives while the avatar stands on a guess: it goes on from the point of the new stretch nearest to where it stands.
- As before: more than `snap_dist` (20 units) apart, or another lift or platform, starts a new path at once (after an outage as well). A short teleport with no heartbeat missing is crossed
  within its interval.

## In game (Observed)
60±30 ms/2 % plus the outage, 120 s, `NETSIM=… run_ab.sh 120 fixed`, seeds 1 and 7. The bars were set before measuring: hop ≤ 1.5, no jump over 3, back on the path within 1.4 s. "Hop" = the largest step from
an outage's start to 6 s after it.

| Link | build | hop | jumps > 3 | back on the path, ms | path_dev max | off the path > 1, frames | frozen moving % | stops off |
|---|---|---|---|---|---|---|---|---|
| burst 4000:400:80 | before | **3.49, 5.54** | 1, 1 | 0, 87 | 0.12, 0.52 | 0, 0 | 3.4, 2.9 | 0, 0 |
| | now | **1.04, 0.49** | 0, 0 | 0, 124 | 0.24, 0.86 | 0, 0 | 2.8, 3.2 | 0, 0 |
| stall 8000:500:2000 | before | **10.18, 12.70** | 5, 4 | 110, 108 | 2.24, 5.12 | 12, 59 | 11.8, 14.6 | 0, 0 |
| | now | **0.55, 0.44** | 0, 0 | 332, 387 | 2.53, 5.38 | 41, 128 | 11.8, 14.4 | 0, 0 |
| blackout 25000:5000 | before | **14.87, 17.44** | 5, 3 | 310, 178 | 16.2, 16.6 | 930, 910 | 14.0, 14.1 | 2, 2 |
| | now | **0.58, 0.58** | 0, 0 | 709, 713 | 16.5, 16.5 | 1020, 987 | 14.3, 14.2 | 3, 3 |

Every quit normal, no crash dump, every frame steered by recv_fix. Two earlier builds of the same day had hops of 0.69–1.15 (`4071f310…`, three runs) and 0.60–0.82 (`5b6d22a0…`, six runs).

**The price** (by design): the avatar is on its way for some tenths of a second where it used to be there at once, so more frames count as off the path; one more stop per blackout run is
judged off, probably while the avatar is still running (Derived). The speed error (p95) rises with the run to catch up: stalls 4.61, 4.92 → 5.44, 8.95, blackouts 4.60, 4.60 → 6.81, 7.42 (bursts 3.17, 3.14 → 3.21, 3.33). The way across a gap is still a straight line: what a stall held back arrives in one frame, and only the newest heartbeat of a frame is read.

## The same heartbeats, old and new code (Observed, offline)
37 stored runs replayed through both versions:
- Localhost: identical in every frame.
- 60±30/2 %, 150±75/10 %, 150±75/20 % (27 runs): path_dev, error at the lagged time and frozen share the same to 0.01 or better (one run's frozen share 0.53 → 0.45 %). Largest step at 10 %: 0.57–1.38 → 0.49–0.79; at 20 %: 0.61–3.76 → 0.43–1.13. The steps of 3.5–3.8
  after a gap of two round trips with a take-off in it (6 of the 17 runs at 20 %) are gone.
- Outages (9 runs): 2.5–17.4 → 0.54–0.83.

## Regress
`regress.sh` on `a847b852…`: **ALL PASS** (`20261223_150719…` to `_152223`). Fixed path_dev max 0.085 localhost, 0.097 at 60±30/2 %, 0.261 at 150±75/10 %; lag p95 113 / 241 / 435 ms; worst rest 0.046; largest step 0.28 / 0.54 / 0.64.
The 0.261 is a guess in one of that run's gaps, not the new code: the old code replayed on the same heartbeats gives the same 0.261 (and a step of 1.19).

## Tests and review
- `mod/tests/test_interp.c`: bounded steps at 200, 100 and 30 fps for outages of 0.5–1.7 s, the time to catch up, a corner, a stand before the outage, a late heartbeat before the first new one, a fall faster than
  30 units/s, more than `snap_dist`, short teleports, two heartbeats 1–3 ms apart, sequence number wrap.
- An independent review in three rounds found six defects in earlier versions, all fixed before the final build: the search for the next place stopped too early (the avatar froze, then hopped); four around guesses (a hop when a hole
  shows up late, from a run and from a stand; jumps and turns put at the wrong place; a delay that didn't come back); a shown time past the present. Its simulation, 500 random runs of 40 s at 30/60/100 fps: largest step beyond the bound
  18.1 → 1.29, none stuck, longest catch-up 1.07 s. Two harder sets of 100 runs, a player who stops or turns back every 0.1–0.2 s: 2.02 and 1.89.
- Mutants of the final round: 41, of which 38 are killed and 3 equivalent.

## Limits
- The straight line across a gap is now seen for up to about 0.6 s instead of one frame, also where it cuts a corner the player ran round (Derived; the engine refused no place on it in these runs: 0 placement fallbacks in the stall and blackout runs).
- Up to ~1.3 units in one step (~2.0 for a player who changes direction all the time) remain where a guess went the wrong way or a take-off is hidden in the gap (simulated, beyond the bound). In game the largest whole steps were 0.71 with the walker, but for the 1.04 of the next point, and 1.04 with the jumper at 150±75/20 % (`20261223_214342…`; `982db3a1…` makes the same step on those heartbeats).
- A nearly vertical jump: if the next snapshot comes during a guess in the air and lies a little to the side (0.02 units are enough), the avatar can drop back towards the start of the jump, by up to 0.77 units in one frame
  (simulated in a later review), or down along a fall: the hop of 1.04 in the table above (burst, seed 1) is this defect, on the falling half of a jump against a wall (Observed). Fixed the same evening in `982db3a1…`: `2026-12-23-jump-on-the-spot.md`.
- A vertical or nearly vertical fall (less than 0.01 units of level way across the gap) with heartbeats lost at its end can still end in a hop: up to 3.2 units beyond the bound for a drop of 18 (simulated; 13.7 before for losses up to 0.6 s; still 1.6 at a level speed of 0.1 units/s, 0.04 at 0.5). Since `51f8f805…` it goes on from where it stood: `2026-12-25-catch-up-leftovers.md`.
- At more than ~300 fps the avatar can stand still (1.4–1.9 s while the player runs on, longer if more heartbeats are lost; if they stop meanwhile, possibly until shortly after they move again) and then usually hops, by up to 6.4 units beyond the bound, where a flight's height jumps by up to 0.1 at its landing: that is more than a frame's reach at 30 units/s (simulated: at 320, 500 and 1000 fps, not at 100, 200 and 290; NewDark's default
  `framerate_cap` is 100). Fixed in `51f8f805…`, the same page.
- The velocity handed to the engine is the player's, not the catch-up speed; the effect on the walking animation is Unknown.
- Turning on the spot isn't bounded: after an outage the heading is there at once (Derived).

## For the harness
WSL 3.0.5 starts Windows programs with the PreferSystem32 image-load policy when the shell has no `WSL_INTEROP` (an SSH session): the game then loads Windows' own `dinput.dll` and runs without the mod (Observed: module list,
`Get-ProcessMitigation`). `lanes.py launch` now starts the games through an open WSL session's socket without that policy, and starts nothing if there is none. A game started from Explorer isn't affected.
