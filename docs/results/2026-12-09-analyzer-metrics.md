## Analyzer metrics beyond path_dev (2026-12-09, stored runs re-analysed, no game run)

path_dev cannot see an avatar that freezes and then catches up along its path, nor a constant sink or float (the
free 3-axis offset absorbs it). `tools/qa/analyze.py` now also reports (definitions in its docstring; unit tests in
`test_analyze.py` include both blind cases): `lag_ms` (along-path lag), `freeze_max_ms`/`freezes_gt200` (avatar
still while the lag-shifted truth moves ≥2 u/s), `step_*`, `speed_err` (|avatar speed − true speed| over 100 ms),
`rest_err` (≥1 s after the sender stops, against the nominal AvatarZOffset), an `offset_warning` outside the band
of stored runs (|xy| ≤ 0.4, z within 0.15 of 1.41), relobj counts from heartbeat flags 0x400/0x4, heartbeat
matching (seen ratio, one-way delay, the most moving time without a received heartbeat), per-mark `windows` and
`--window`. It picks the receiver's ghost by matching received heartbeats to sent ones (seq, x/y, z) instead of the
closest track, and says when that is ambiguous (players standing at one spawn send the same seq and x/y). The old
metrics are unchanged on every stored run except the one where the old picker chose the wrong ghost.

Stored runs (sender client1, receiver host; regress run of 2026-12-09, build `817cbee6…`):

| Run | path_dev p95/max | lag_ms p50/p95 | freeze max ms (runs ≥200) | speed_err p50/p95 u/s | rest_err p95/max | heartbeats seen / delay p50 ms |
|---|---|---|---|---|---|---|
| stock | 6.67/8.67 | 120/1411 | 2358 (1) | 0.91/4.13 | 0.66/0.89 | 1.00 / 17 |
| all fixes, localhost | 0.003/0.132 | 105/113 | 0 (0) | 0.11/0.77 | 0.015/0.044 | 1.00 / 17 |
| all fixes, 60±30 ms 2 % | 0.004/0.087 | 211/246 | 43 (0) | 0.69/2.57 | 0.031/0.102 | 0.94 / 82 |
| all fixes, 150±75 ms 10 % | 0.007/0.123 | 329/418 | 134 (0) | 1.33/5.57 | 0.043/0.635 | 0.69 / 159 |
| send_fix only | 5.99/7.80 | 60/1391 | 2051 (4) | 0.90/5.36 | 0.50/0.56 | 1.00 / 17 |
| recv_fix only | 2.39/3.02 | 76/1219 | 1686 (1) | 1.16/4.08 | 0.33/0.36 | 1.00 / 18 |
| steer_fix only | 2.42/3.10 | 76/1191 | 1700 (1) | 1.18/3.96 | 0.34/0.41 | 1.00 / 18 |
| mixed | 2.48/3.03 | 70/1239 | 1687 (1) | 1.13/4.16 | 0.31/0.34 | 1.00 / 17 |

**Correction (2026-12-12):** lag_ms came from that morning's analyzer, which still counted an avatar resting just short of the stop
as lag. Today's analyze.py on the same runs (`20261209_055109…060855`) gives lag_ms p50/p95: stock 108/1265, all fixes
105/113, 60±30 ms 2 % 210/241, 150±75 ms 10 % 329/417, send_fix only 43/1208, recv_fix only 66/852, steer_fix only
69/842, mixed 63/785. path_dev is unchanged.

The 2026-11-26 regress run gives the same picture (stock freeze 1233 and 2667 ms; all fixes 0–4 ms, 17 and 117 ms
under 60/2 and 150/10; rest_err max 0.03–0.05, 0.14, 0.29).

- Observed: stock's longest freeze (2.36 s, from the `run` mark into `jump`) is the avatar standing at one spot
  (75.08, 92.76) while the sender runs ~9 units on; path_dev stays 0.06 for most of it and only reaches ~4 at the end.
- Observed: with all fixes at 150±75 ms / 10 % the speed error is p95 5.6 u/s (p95 4.75 on frames whose true speed is
  steady), against 0.77 on localhost: jitter shows up as speed changes along the path. No current bar sees it.
- Observed: at 150±75 ms / 10 % the receiver logged 0.69 of the sent heartbeats (0.94 at 60±30 / 2 %). Derived:
  more than the 10 % loss, because two heartbeats delivered in one frame log one H row; Unknown whether stock's seq check drops
  reordered ones (`0x5539d0`, not verified here).
- Observed: rest_err max 0.635 at 150±75 / 10 % (0.10 at 60/2, 0.044 on localhost). Derived: a lost "stopped" heartbeat (item 7).
  Corrected (refine item 7, Observed): that rest is the bot running into a wall, not a lost heartbeat. Pushing a wall
  keeps velocity and position unchanged, so the engine sends facing-only messages and the receiver fills their
  position from its own state; netsim does that at arrival, from a state older than the queued heartbeats. See "The
  avatar comes to rest correctly".
- Observed: the 5-player v0.2 run `np_p5` (2026-10-28), client1 → client3: the old picker chose the host's ghost
  (path_dev max 30.2, offset 12, −20). The right ghost (1004) got 0.12 of client1's heartbeats, none after 7.2 s, and
  client1 then moved 20 s without one arriving; its avatar stood still (freeze runs up to 4.3 s, rest_err 34). Cause
  Unknown.
- Observed (np_p5): every receiver's R rows have one gap of ~1.2 s (5 instances on one PC); with all fixes a moving
  sender went at most 0.15–0.42 s without a received heartbeat; client1 → host rest_err max 2.1. Not looked into.
- Stock: a moving sender goes up to 2 s without sending (the predictor is right on a straight line).

