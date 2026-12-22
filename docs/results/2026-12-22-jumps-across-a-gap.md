# recv_fix keeps to the arc of a jump when heartbeats are lost (2026-12-22, refine item 5cb)

DLL `11d483b72fd60d64…` against `494c8be598d26cb1…` (the DLL before it). Run folders are under `tools/qa/results/` (not in git).
Evidence labels: Observed (seen in a run or a test), Derived, Unknown.

## What was wrong (Observed)
A lost take-off, landing or stop is sent again one round trip later and holds up all behind it: a gap of 300 to 990 ms. In such a gap
- the avatar crossed a jump in a **straight line** between the two snapshots, up to 1.42 off the arc;
- before that it went on **along the floor at full speed** for 100 ms while the player had already jumped, up to 0.70 off.

## The change (`mod/src/interp.c`)
- **Across a gap > 100 ms** with an airborne snapshot at one end or both, the height follows gravity (32 u/s², measured on jumps and on walks off an
  edge) from that snapshot's velocity. Airborne = mode 6, or a fall faster than 4 u/s in mode 0 or 1 (walking off an edge keeps mode 0). A
  flight that doesn't fit both ends (a ceiling, a wall, a climb, another jump in between) is crossed straight as before. An arc is a guess: if the
  engine refuses the place, the avatar isn't put there.
- **Past the newest snapshot in the air** it goes on along the flight for at most 100 ms, not below the ground the jump began on. No such ground
  (off an edge, off a ladder): it stays, as before.
- **Past the newest snapshot on the ground** it slows down: 60 ms of way in 100 ms instead of 100. Then it holds, as before.

## Walker, 70 s, `NETSIM=150,75,20,7 run_ab.sh 70 fixed` (Observed)
Every run's heartbeats also went through the old and the new `interp.c` offline, at the recorded frames: the same gaps for both. (The replay gives the
recorded maxima of the old DLL's runs: 0.63, 1.31, 0.44.)

| Run | DLL | path_dev max in game | replayed old → new | frozen moving frames in game, % | replayed old → new | longest gap, ms |
|---|---|---|---|---|---|---|
| `20261222_171710` | `11d483b7` | **0.124** | 0.32 → 0.12 | 0.12 | 0.08 → 0.12 | 300 |
| `20261222_171917` | `11d483b7` | **0.420** | 1.32 → 0.42 | 2.02 | 2.41 → 2.21 | 646 |
| `20261222_172126` | `11d483b7` | **0.198** | 0.38 → 0.20 | 0.87 | 1.06 → 0.68 | 393 |
| `20261220_180416`, `…180624`, `…180833` | `494c8be5` | 0.630, 1.311, 0.439 | | 0.48, 1.57, 0.92 | | 472, 657, 405 |

- **path_dev max < 0.5: met in all three**, no frame > 1 off, no placement. Six more runs on two builds during the work (`b5168574`, `6f33d9b0`):
  0.156 to 0.344.
- **Frozen frames:** 2.02 % in one run is over the old DLL's 0.48 to 1.57 %. That run's gaps were worse: on the same heartbeats the old code has 2.41 %.
  Over 17 replayed runs at 20 % loss the mean fell from 1.04 to 0.87 %, over 13 at 10 % from 0.30 to 0.29 % (single runs −0.56 to +0.20 points).
- Full speed instead of slowing down would freeze a little less (mean 0.68 against 0.73 % over 11 runs) but leaves 0.63 off at a take-off.

## Worse than before (Observed)
- **The catch-up step after a long hold is bigger**: the avatar waited on the floor and then appears on the arc. Over the 17 runs the largest step beyond
  the player's own went from 2.65 to 3.68 (at 10 % loss 1.19 to 1.74). In 4 of the 9 runs of this day (gaps of 646 to 990 ms) one step was over 3 units (3.46 to 3.76), which `jumps_gt3`
  counts; the older DLLs' runs had none (2.75 at most). At 10 % loss: none in the runs so far. Catching up at a bounded rate is refine item 9b.
- A player who simply runs on through a gap is shown further behind at its end (simulated, 10 % loss with extra bursts removed: mean error 0.56 → 0.66).

## Test mission, drops and mantles (`ZONES=SF,M fm_remote.sh fixed`, localhost, Observed)
| path_dev max | drops (tm_SF_1) | ledge 3 | 4.5 | 6 | 8 |
|---|---|---|---|---|---|
| `494c8be5`, `20261222_173036` | 0.160 | 0.87 | 0.99 | 1.63 | 2.40 |
| `11d483b7`, `20261222_172523` | 0.168 | 0.83 | 0.91 | 1.53 | 2.23 |

Not worse. Replaying the new DLL's run through both versions gives the same output in every frame: without a gap > 100 ms nothing changes. **Correction:** the 4.5
ledge was listed as clean (≤ 0.04); it spikes like the others with either DLL, depending on the run. One run at 150±75 ms/20 % (`20261222_171202`, build `6f33d9b0`): 
guessed frames at most 0.07 off, replayed with the old code 0.24.

## Bars, regress, tests
- `fixed_net150`: path_dev max back to < 0.5 (was 1.5), frames > 1 off the path back to 0 (was ≤ 20). The mutation twin: of the three stored `494c8be5` runs above,
  two fail path_dev max and one also the off-path frames.
- `regress.sh` on `11d483b7…`: **first run one FAIL** (`20261222_173405…` to `…174900`): recv_only on the fitted offset alone, z 1.16 against 1.41 (bar ± 0.15; before always 1.35
  or 1.36). That scenario is stock steering (recv_fix steered 0 frames, classified nobody fast): the avatar was stuck about 0.25 low for some seconds, which moved
  the median; at rest it was the same as in older runs. **The whole regress again: ALL PASS** (`20261222_175156…` to `…180653`), recv_only's z 1.35. Fixed at 150±75/10 %: path_dev max
  0.055 and 0.105, frozen 0.47 and 0.24 %, no step over 3, one of them with a gap of 661 ms.
- `mod/tests/test_interp.c`: 74 of 74 hand-written mutants of the new code killed. An independent review in two rounds found, before the final build, steps of up to 2 units
  where a flight didn't fit its ends, and rises that fell back to the straight line by rounding.

## Limits
- Gravity is a constant: a mission with changed gravity gets a wrong arc between two right ends (Derived).
- A jump under a ceiling: when the flight doesn't fit it is crossed straight; when it nearly fits, the arc may pass above the ceiling by a little (simulated ≤ 0.06).
- A whole jump between two snapshots on the ground can't be seen and is crossed straight (Derived; not met in these runs).
- The velocity handed to the engine across a gap is still the straight blend of both ends; no effect known, as the engine warps every frame (Unknown).
