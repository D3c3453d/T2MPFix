# Regress bars that can fail (2026-12-13, `d87924d3…`, refine item 1b; QA only, no DLL change)

Until this item, regress.sh passed a run on path_dev max, jumps and heartbeat rates alone, and `analyze.py` cut its window at the
avatar's own first and last rows. So a vanished, late, sunk, frozen, shaking or never-turning avatar passed (Derived from the code;
the synthetic traces below confirm it for the new code only).

## What changed
- `analyze.py`: the window runs from 2 s after both games are in the mission to the end of either's telemetry (the receiver's own
  rows, not the avatar's). New metrics: `avatar_missing_ms` (R-row gaps over 100 ms, window edges included; `r_gap_max_ms` now
  counts the edges), `frozen_moving_pct` (per frame: lag-shifted truth at least 4 u/s, avatar under 20 % of it), `path_len_ratio`
  (avatar path / true path), `moving_*` (recv_fix's mode on frames where the truth moves), `path_dev_before_*` (R.before,
  report-only). `sender_travelled` no longer counts teleports.
- `tools/qa/bars.py`: the bars per scenario, each with its derivation; a missing metric FAILs; known defects print as report-only
  lines (frozen share and speed error under loss until item 5b, mode metrics under netsim until 9a, R.before until it is known
  which position the player sees). `regress.sh` calls it.
- `fm_table.py`: a run column, the worst stop, fallback frames, and the whole run's path_dev max and fallback frames on each run line.

## The 16 stored regress runs of 2026-12-10 re-analysed, and the regress run of 2026-12-13 (Observed)
All 16 stored runs pass the new bars offline; `regress.sh` in game on 2026-12-13: **ALL PASS**, 14/14 logs end with `process exit`,
no crash dump. After that run a review added a localhost bar on `frozen_moving_pct` (< 1 %) and made `bars.py` fail cleanly on a
malformed summary; the run's 8 summaries (`analyze.py` unchanged) and the 16 stored ones pass the final `bars.py` offline. Ranges over the three runs per scenario (two stored, one new):

| Scenario | path_len_ratio | frozen_moving_pct | avatar_missing_ms / r_gap_max_ms | path_dev max (R.after / R.before) | recv_fix modes while moving |
|---|---|---|---|---|---|
| fixed localhost | 1.000 | 0–0.04 | 0 / 30–36 | 0.049–0.074 / 0.131–0.164 | all interpolated |
| fixed 60±30/2 % | 1.014–1.016 | 1.21–1.37 | 0 / 33–37 | 0.116–0.166 / 0.122–0.167 | 4–8 extrapolated |
| fixed 150±75/10 % | 1.044–1.054 | 12.34–13.54 | 0 / 30–41 | 0.136–0.195 / 0.140–0.200 | 40–59 extrapolated, 0 held, 0 fallback |
| stock, send_only, recv_only, steer_only, mixed | 1.110–1.213 | 0.79–11.84 | 0 / 27–44 | 2.97–8.35 | not steered by recv_fix |

The new run's other values sit inside the bars and next to the 2026-12-10 baseline: fixed localhost lag p95 114 ms, freeze 3 ms,
facing max 4.4°, mode lag max 18 ms; at 150±75/10 % lag p95 408 ms, freeze 142 ms, facing max 9.7°, speed_err p95 5.63 (report-only).

## Broken traces (synthetic, `tools/qa/test_bars.py`)
Each fails the bars, on the bar meant to catch it: vanished after 6 s and appearing at 64 s (`avatar_missing_ms` ~62000–64000),
flickering 160 ms every 2 s (`avatar_missing_ms` 6120, no single gap over 200 ms), sunk 3 and sunk 0.5 (the offset warning), 1.4 s
late (`lag_ms_p95`), freezing 1.35 s every 4 s (`freeze_max_ms`), shaking 2.5 units per frame (`path_len_ratio` 26.6), heading
frozen (`facing_err_max` 180), recv_only with no heartbeats (hb/s 0), send_only 1000 units off (the offset warning, rest error).
Every bar also fails alone at its threshold. 80 mutants of analyze.py, bars.py and fm_table.py (the 12 the 2026-12-11 audit named, re-created, and
68 more aimed at the new code): all killed.

## Findings
- **mixed**: freeze max 20 ms and lag p95 519 ms on 2026-12-13, against 1688–1725 ms and 841–863 ms in both stored runs, with the same
  DLL and settings; steer_only (same steering) still froze 1806 ms. One run; the cause is Unknown (refine item 14).
- Every stock-steered run but one has a single warp of 13–15 units about 35 s into the window, at the same point of the walker's
  path (`jumps_gt3` = 1 in 14 of 15 runs; the time checked in 4 of them); the new mixed run has neither it nor the long freeze.
  Fixed runs have none.
- Under netsim the mode mismatch reached 1501 frames at 60±30/2 % (stored 241–465): netsim fills the mode at arrival until
  item 9a, so it stays report-only.
