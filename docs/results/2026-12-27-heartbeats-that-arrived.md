# The heartbeats that arrived, and a turn hidden in a batch (2026-12-27, refine item 3ca)

DLL `ed0d714ae2557b08…` unless a row says otherwise (no DLL change). Labels: Observed, Derived, Unknown. The two runs of 04:11 and 04:13 used a trial build of `link_fix`, `10e19912…`. Run folders are under `tools/qa/results/` (not in git).

## The metric
`heartbeats_per_s` counts the frames in which a heartbeat arrived: several in one packet count once. With `link_fix` nearly all arrive in batches, so it fell while nothing was lost.
`net_delivered_per_s` (netsim runs only) counts the D rows `delivered` per second, each heartbeat once. It is now regress's bar in both scenarios with loss, **≥ 15.5**, set before the runs; `heartbeats_per_s` is
report-only there and stays the bar on localhost, which has no D rows.

| Runs (Observed, 72 s, 16.5–16.6 sent per s) | delivered/s | heartbeats_per_s |
|---|---|---|
| 60 ± 30 ms / 2 %, `link_fix` (5 runs) | 16.56–16.61 | 12.5–13.4 |
| 150 ± 75 ms / 10 %, `link_fix` (5 runs) | 16.55–16.69 | 5.4–6.2 |
| `LINK=0`, 60 ± 30 / 2 % | 16.12 | 10.4 |
| `LINK=0`, 150 ± 75 / 10 % | 15.14 | 2.4 |
| the netsim before item 9eb, 10 % (lost for good) | 14.90 | 11.6 |

**What the bar can't do:** it is no test of `link_fix`. Without it most heartbeats arrive too, only late: 14.7–15.8 at 10 % loss, 16.1–16.2 at 2 %. The `LINK=0` twins still FAIL, on 10 other bars at 2 % and
18 others at 10 % (freeze, lag, gaps, path; the stored twins of the same DLL, judged again). In a short window a released backlog can show more than was sent.

## Checks
- `testmap.sh`: ALL PASS (its first run with `link_fix`).
- `regress.sh`, two whole runs: **the first FAILED one bar**, `facing_err_max` 19.8° (bar < 15) at 150 ± 75 / 10 %; the second ALL PASS (7.2°). The new bar passed in both (16.58–16.63).
- analyze.py before and after the change on 40 stored runs: identical but for the new key.

## The failed bar: a turn that starts inside a batch (a defect of recv_fix; fixed in refine item 5e: `2026-12-27-turn-hidden-in-a-batch.md`)
The walker stops and starts to turn; both arrive in one batch, and recv_fix keeps only the newest heartbeat of a frame: a player at rest, already turned a little, after one who walked. If the next batch comes more than 150 ms
later, `stood()` (`interp.c`) takes this for a finished stop, so the gap is retimed as a stand: the heading waits and then turns the whole way in ~50 ms (the drawn one follows at the engine's own turn speed).
Observed in the five `link_fix` runs at 150 ± 75 / 10 %, five such places, each with the target heading within 1.5° of the old one through the hold and at the new one after it:

| Run | gap, hidden turn | facing_err_max |
|---|---|---|
| `20261227_041352` (`10e19912…`) | 329 ms, 29°; 311 ms, 36° | 13.2 |
| `20261227_044818` | 221 ms, 7° | 8.0 |
| `20261227_092716` | none | 9.3 |
| `20261227_105933` | 296 ms, 43° | **19.8** |
| `20261227_111633` | 235 ms, 29° | 7.2 |

Position is not affected (the player stands). How much a player notices: Unknown.
