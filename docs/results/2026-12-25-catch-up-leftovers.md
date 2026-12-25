# The catch-up no longer stalls at a landing above ~300 fps nor hops in a vertical fall (2026-12-25, refine item 9d)

Build `51f8f805fa26269a…`; before: `982db3a1f9d27d1a…`. Evidence labels: Observed, Derived, Unknown. "Beyond" = the avatar's step in a frame less what the bound allows (30 units/s, or the player's own speed if higher).
**Neither defect was ever seen in game**: the cure rests on unit tests and simulation, the game runs only show that nothing got worse.

## The two rules (`mod/src/interp.c`)
- `catch_up()`: the height of a flight across a gap (`flight_z()`) can step by up to 0.1 at a landing, or at an edge walked off. A frame shorter than 0.1 / 30 s (above ~300 fps) has less reach than that, so the avatar never got across. Now, if
  it can't move at all for such a step, it crosses it whole.
- `interp_push()`: a snapshot that arrives while the avatar stands on a guess in the air is compared with three times instead of two: the level part's, the guess's own and that of the snapshot before the guess (in a fall off an edge the avatar had stayed there).
  The one whose place is nearest to the avatar wins.

## Unit tests (Observed)
Five new ones in `mod/tests/test_interp.c`: 474 checks fail on the old code (jump onto a ledge 2.90 up at 320, 500 and 1000 fps: the avatar stands for 1.4 s; walking off an edge at 1000 fps: it stays up there while the player stands 3 below; falls of 18 with lost heartbeats: 3.2 beyond), none on the new.
`test_nearest_of_three` and `test_step_waits_for_the_edge` also pass on the old code: they guard the new rules against mutants. 23 mutants of the changed lines: 14 killed, 9 equivalent or harmless.

## Simulated players, random losses (Observed, offline)
300 random runs per kind and frame rate, one heartbeat per frame at most, loss 0–35 %, outages of 150–850 ms, jitter 0–75 ms; old → new:

| | 100 fps | 1000 fps |
|---|---|---|
| vertical falls (to 36 units): largest step beyond, mean / worst | 0.78 / 3.87 → 0.27 / 1.45 | 0.82 / 3.98 → 0.15 / 2.37 |
| nearly vertical falls: the same | 0.60 / 3.60 → 0.30 / 1.93 | 0.56 / 3.72 → 0.16 / 1.24 |
| runs, turns, jumps: the same | 0.48 / 3.33 → 0.25 / 1.40 | 0.46 / 3.44 → 0.17 / 1.66 |
| ledges: longest stand while the path goes on | 40 → 40 ms | 4144 → 33 ms |

**The price:** where the avatar hopped it now runs, so it is behind for longer. Longest time off its place in vertical falls at 100 fps: mean 160 → 183 ms, more than 20 ms longer in 60 of 300 runs, shorter in none; the worst cases take about 0.5 s more. That is item 9c's rule (run, don't
hop), now for falls too; how it looks in game is Unknown. The largest step grew in a few ledge runs at 500 and 1000 fps (6 of 600 here, at most +0.28; another set of seeds had one 0.17 → 1.37), where the old code stood still or was far behind.

## The same heartbeats, old and new code (Observed, offline)
151 stored fixed runs replayed (24 older ones have another telemetry format, 2 no telemetry): 147 identical in every frame, among them all of the walker and the stopper. The other four: two runs of the jumper (largest step beyond the player's own 0.90 → 0.84, 1.04 → 0.90), two of the
test FM with overtaking messages (one frame each, largest step there 0.62 → 0.32 and 0.64 → 0.32).

## In game (Observed)
- The outages of item 9c, same commands and bars (`NETSIM=60,30,2,<seed>/… run_ab.sh 120 fixed`; hop ≤ 1.5, no jump > 3, back on the path within 1.4 s), seeds 1 and 7: all met. Every quit normal, no crash dump, every frame steered by recv_fix, 0 placement fallbacks.

| Link | hop | back on the path, ms | path_dev max | off the path > 1, frames | stops off |
|---|---|---|---|---|---|
| burst 4000:400:80 | 0.40, 0.48 | 0, 112 | 0.98, 0.86 | 0, 0 | 0, 0 |
| stall 8000:500:2000 | 0.57, 0.43 | 325, 355 | 2.36, 4.80 | 41, 124 | 0, 0 |
| blackout 25000:5000 | 0.56, 0.57 | 736, 727 | 16.2, 16.6 | 991, 1014 | 3, 3 |

- The heartbeats of these six runs and of the six fixed ones of both regresses replayed with the old code: identical in every frame. The new rules never came into play in game.
- `regress.sh`: **first run one FAIL** (`20261225_200210…` to `_201725`): the stock control, on the fitted offset alone (z 1.17 against 1.41, bar ± 0.15; most stock-steered runs 1.35–1.36). recv_fix is off there, so none of this code ran; the same warning (z 1.16) had failed a
  stock-steered run on 2026-12-22. Why the stock avatar sits low in some runs is Unknown. The whole suite again, same DLL: **ALL PASS** (`20261225_202202…` to `_203716`).
- Both regresses, fixed: path_dev max 0.086, 0.107 localhost / 0.079, 0.093 at 60±30/2 % / 0.150, 0.189 at 150±75/10 %; lag p95 113–115 / 239 / 433–435 ms; largest step 0.22–0.24 / 0.48–0.62 / 0.44–0.58; worst rest 0.050; 0 placement fallbacks.

## Limits
- Steps of up to ~1.5–2 units beyond the bound at 100 fps (2.4 at 1000) remain in random falls with loss, where the guess was wrong or the gap hides a take-off (simulated).
- Above 100 fps nothing was measured in game (the test lanes are capped at 100, NewDark's default).
