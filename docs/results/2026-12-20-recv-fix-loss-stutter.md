# recv_fix no longer stutters on loss and jitter (2026-12-20, refine item 5b)

DLL `d342b7b61482e529…` against `d218d0338f2ce774…` (the DLL before it). Run folders are under `tools/qa/results/` (not in git).
Evidence labels: Observed (seen in a run or a test), Derived, Unknown.

## What was wrong (Observed)
`interp_push()` took every receive gap over 150 ms (3 × the send interval) for the end of a stand, also while the player walked. It held the old
snapshot until 50 ms before the new one, so the avatar stood still and then covered the whole gap in 50 ms. These gaps also never reached
the gap and jitter estimate, so the delay didn't grow to cover them. A new path (lift, teleport) cleared the estimate, and the delay could
change by any amount from one frame to the next: the displayed time jumped, also backwards.

## The change (`mod/src/interp.c`)
- Only a gap after a snapshot **at rest** is a stand: |velocity| < 0.05 and not in the middle of a turn on the spot (at rest in the last two
  snapshots, with a new heading in the last and again in the new one).
- Any other gap is crossed in a straight line and counts for the estimate, at most as `delay_max_ms` (300).
- A relobj change or a teleport starts a new path but keeps the estimate and the delay in use.
- The delay approaches the wanted one by at most 10 % of the elapsed time, so the displayed time never runs backwards.

## Walker, 70 s, `run_ab.sh 70 fixed` (Observed)
Each cell lists its runs. "Before" is `d218d033`, "after" `d342b7b6` (the third value at 60 and at 150/10 % is the regress run).

| | 60±30/2 % before | after | 150±75/10 % before | after | 150±75/20 % before | after |
|---|---|---|---|---|---|---|
| frozen moving frames, % | 1.18, 1.12 | 0.00, 0.12, 0.16 | 14.10, 13.65 | 0.34, 0.20, 0.43 | 20.26, 18.48 | 0.16, 0.55 |
| longest freeze, ms | 33, 22 | 11, 11, 0 | 126, 133 | 21, 42, 90 | 153, 132 | 21, 45 |
| speed error p95, u/s | 2.35, 2.49 | 2.55, 2.64, 2.61 | 5.91, 5.88 | 4.85, 4.69, 4.73 | 7.45, 7.10 | 4.62, 4.59 |
| lag p50, ms | 209, 210 | 207, 209, 208 | 345, 346 | 365, 363, 364 | 352, 348 | 383, 378 |
| lag p95, ms | 242, 244 | 241, 241, 239 | 419, 420 | 434, 430, 437 | 482, 457 | 459, 451 |
| extrapolated / held moving frames | 1/0, 1/0 | 1/0, 2/0, 4/0 | 58/1, 50/22 | 11/0, 17/2, 25/9 | 162/18, 158/23 | 39/2, 30/7 |
| path_dev max | 0.083, 0.091 | 0.129, 0.096, 0.054 | 0.282, 0.727 | 0.222, 0.482, 0.698 | 0.922, 0.872 | 0.486, 0.334 |
| path length ratio | 1.012, 1.013 | 1.003, 1.003, 1.002 | 1.054, 1.057 | 1.007, 1.008, 1.011 | 1.129, 1.117 | 1.017, 1.010 |

The price is 18 to 30 ms more lag (p50) at 150±75 ms; nothing on localhost (105 ms) or at 60±30 ms. What is left of the speed error is the jitter of the
receive times, which recv_fix uses as the snapshots' times (Derived).

## Offline replay
The heartbeats a receiver got (H rows) put through `interp.c` at its frames (R rows) reproduce the recorded targets of the old DLL within 0.0013 units. So the
constants were compared on the same streams (two runs each at 60, 150/10 % and 150/20 %) before building:
- Wider delays (2 × the mean gap, or 3 × the jitter) took the frozen share from at most 0.64 % to at most 0.28 %, for about 40 ms more lag: not worth it.
- A delay that changes by 5, 10, 20 or 50 % of the elapsed time makes little difference. 10 % was chosen: the playing speed is off by at most a tenth.

## Lifts (`ZONES=E,PT fm_remote.sh fixed`, no netsim, one run, Observed)
`tm_E_1`, `tm_E_2`, `tm_PT_0`: every frame steered by recv_fix, path_dev_rel max 0.001, 5 moving frames not interpolated. The same windows on older DLLs,
analyzed by the same analyze.py: 6 (`d87924d3`), 5 (`1a7a42b2`), 26 and 8 (`d218d033`).

## Known costs and limits
- **A gap longer than the delay + 100 ms** (a guaranteed heartbeat that is sent again holds up the ones behind it for 410–530 ms) still ends in a hold and a hop
  forward. Replayed, the largest step in one frame is 1.54 units (old code 1.48 on the same streams). In a simulated 500 ms gap on a link
  that was clean until then it is 4.6 units (the old code: 1.5 per frame for 5 frames).
- **Boarding or leaving a lift while walking** on a bad link: the avatar shows the new place at once and waits there for the delay, which no longer restarts
  at 75 ms. Simulated at 150±75 ms: 122 → 183 ms without loss, 139 → 218 ms at 20 %. Localhost: 90 ms, unchanged.
- **One 400 ms hitch** on a clean link keeps the delay above 100 ms for 1.8 s (simulated; before: no change).

## Bars (`tools/qa/bars.py`)
The frozen share, held and extrapolated moving frames are bars under netsim now, at 150±75/10 % the speed error too, and the longest freeze there is
< 500 ms (was 600). All nine stored runs per setting on older DLLs fail the new bars, the two on `d218d033` on nothing else (the mutation twin); every run of
`d342b7b6` passes. path_dev max (1.5) and the off-path frames (40) stay wide: they come from the extrapolation and the placement fallback, which didn't change.

## Regress, tests
- `regress.sh` on `d342b7b6…` (`20261220_171051…` to `…171715…` are its fixed runs): **ALL PASS**, 7 runs, 14 normal quits.
- `mod/tests/test_interp.c`: a walker over 150±75 ms with 0 to 30 % loss, moving gaps, rests, turns, a stop in a turn, new paths, the delay's clamps and rate, vertical motion,
  a full ring. The old code fails it; 42 of 42 hand-written mutants are killed. An independent review found the stop in a turn (fixed before the runs).
