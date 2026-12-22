# recv_fix places avatars where the sender was, and no longer guesses into walls (2026-12-20, refine item 5ca)

DLL `494c8be598d26cb1…` against `d342b7b61482e529…` (the DLL before it). Run folders are under `tools/qa/results/` (not in git).
Evidence labels: Observed (seen in a run or a test), Derived, Unknown.

## What was wrong (Observed)
- **Crawlspace:** the engine refused the warp on every frame under the 5-high ceiling, and recv_fix placed the avatar only once it was > 0.5 off: it stood
  still and hopped. Why the warp refuses (a diagnostic build that logged both bodies): the player has two spheres (r 1.2) and three points, and its
  head sphere drops from +1.80 to about -0.24 when it crouches. The avatar has **one sphere (r 1.2, at +0.97) and one foot point**, and they are the same
  crouched and standing. With the AvatarZOffset its sphere spans z 4.18 to 6.58 above the floor: it fits in no crawlspace.
- **Walls:** on extrapolated and held frames recv_fix went on along the heartbeat's velocity. That is what the player's legs push: along a wall it
  points into the wall. The warp refused, and the placement put the avatar there anyway. In the walker runs every refused frame was such a guess, none
  an interpolated one.

## The change (`mod/src/interp.c`, `interp.h`, `fix_recv.c`)
- Past the newest snapshot the avatar goes on along the **last step** (from the snapshot before), at the velocity's share in that direction. The step's
  height counts only if the velocity still goes that way. No step (< 0.01), a turn back, or a fall faster than 4 u/s: it stays at the last place.
- A refused frame is placed whenever the avatar is > 0.01 off **and the sender reported the target** (a snapshot, or the line between two), in world
  coordinates (relobj 0). A guess is never placed.

## Crawlspace, `ZONES=C fm_remote.sh fixed`, window `tm_C_2` (Observed)
| | `d342b7b6` | `494c8be5` |
|---|---|---|
| steps ≥ 0.3 in one frame | 13 (0.50 to 0.52) | 0 |
| frames left > 0.001 off the target | 437 of 742 | 1 of 735 (0.007 off) |
| frozen moving frames | 100 % | 0 % |
| worst rest | 0.000 (by luck of the last hop; 0.42 on `d87924d3`) | 0.001; 0.005 in the all-zones run |
| frames placed | 14 | 455 (453 in the all-zones run) |

## Walker, 70 s, `run_ab.sh 70 fixed`, 150±75 ms (Observed)
| | /20 % `d342b7b6` | /20 % `494c8be5` | /10 % `d342b7b6` | /10 % `494c8be5` |
|---|---|---|---|---|
| path_dev max outside the jump windows | 0.486, 0.202, 0.163 | 0.163, 0.158, 0.233 | 0.190, 0.193, 0.698 | 0.055 |
| path_dev max | 0.486, 0.334, 1.272 | 0.630, 1.311, 0.439 | 0.222, 0.482, 0.698 | 0.281 |
| placed frames | 0, 0, 1 | 0, 0, 0 | 0, 0, 1 | 0 |
| frozen moving frames, % | 0.16, 0.55, 1.39 | 0.48, 1.57, 0.92 | 0.34, 0.20, 0.43 | 0.04 |
| longest heartbeat gap while moving, ms | 340, 351, 687 | 472, 657, 405 | | 243 |

**Not reached: path_dev max < 0.5 at 20 % loss.** Every frame over 0.5 that is left belongs to a jump inside a heartbeat gap: the straight line between two
snapshots cuts the jump's arc (0.63, 1.31), or the avatar goes on along the floor for 100 ms while the sender has taken off (0.63). Neither is the
placement or a wall. Fixed since: refine item 5cb (`2026-12-22-jumps-across-a-gap.md`).

## Offline replay
The heartbeats received in 13 stored runs (150±75 ms, 10 to 25 % loss) put through `interp.c` at the recorded frames. Largest path_dev on
extrapolated and held frames: 1.04 with the old code; 0.28 with the new, except 0.56 in the run with the 687 ms gap. Along the last step alone, without
the rule for falls, one landing went 0.81 into the floor. Price of that rule: 0.1 to 0.4 points more frozen frames in runs with a gap during a fall.

## Known costs and limits
- A gap during a fall: the avatar hangs at the last place, then catches up (before: it went on, at times into the floor).
- In a crawlspace it waits while a guess is refused: simulated up to 70 ms at 10 % loss, 160 ms at 20 % (the old rule: about 500 ms).
- The straight line across a long gap counts as reported: if the sender ran round a corner in it, the avatar passes through the corner (Derived; before, the
  same from 0.5 off).
- Fast descents on ladders, in water and on steep slopes in a gap: Unknown. A crouched rider under a low ceiling on a lift isn't placed (relobj ≠ 0).

## All FM zones (`ZONES=D,SF,LR,W,E,PT,C,M`, `20261220_183503_fm_fixed`, Observed)
51 of 51 targets pass on the host. Remote avatar: path_dev max ≤ 0.17 on doorways, stairs, drops, ladder, rope and pool; path_dev_rel ≤ 0.001 on the lifts;
avatar_missing_ms 0. Mantles unchanged (ledges 3 / 6 / 8: 0.81 / 1.59 / 2.40, no placement). The run's path_dev max (9.29) is the glide after a QA teleport, not a
placement; 6 frames were placed inside such glides, with steps of up to 3.9.

## Bars, regress, tests
- New metric `path_dev_max_no_jump` (path_dev max outside the windows marked "jump"), < 0.5 at 150±75 ms/10 %; `moving_fallback` must be 0 under netsim too. The stored
  `d342b7b6` run with a wall placement (`20261220_171715…`) fails these two and no other bar (the mutation twin). Of 10 older runs at 10 % loss on this netsim, 6 were over 0.5.
- path_dev max (< 1.5) and the off-path frames (now ≤ 20, was 40) stay wide for jumps until item 5cb.
- `regress.sh` on `494c8be5…` (its fixed runs: `20261220_181803…` to `…182428…`): **ALL PASS**, 7 runs, 14 normal quits.
- `mod/tests/test_interp.c`: 42 of 42 hand-written mutants killed. `fix_recv.c`'s wiring has no host test; the crawlspace run shows it. A review and a surviving
  mutant each found the same bug before the runs: after a landing the guess went into the floor.
