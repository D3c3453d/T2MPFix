## send_fix on moving terrain (2026-12-09, `ee19faa3…`, refine item 4)

Before: `force()` in `fix_send.c` forced a send only if `memcmp(hb.pos, model_pos) == 0`. On moving terrain the decide
(`0x554fe0`) rewrites hb.pos relative to the lift (`0x5550ea mov edi,ebx; call 0x5532a0`), so the guard failed and a
rider sent at the stock rate (0.1–0.3/s, item 3).

Disassembly (Observed, `0x554fe0..0x55569c`, checked again for this item): the only `return 0` before the heartbeat
is filled are the three jumps at `0x555000/0x555013/0x55501b` (no physics model; the other two test `model+0x180` and
`model+0x10c` for NULL, which a real model can't hit). Every later `return 0` (`0x55543c` minimum interval,
`0x5555de`, `0x55568e`) comes after pos (`0x5550c8`), relobj (`0x5550d9..0x5550ec`), velocity, heading
(`0x5552d1`, players take `0x5552bb`), flags and mode are written. So `model_pos(obj) != NULL` (the same `0x516c90`
call) is exactly "the heartbeat is filled"; the memcmp only added "not on moving terrain".

Change (`fix_send.c`, new `send_rule.h`, tests `mod/tests/test_send.c`): the guard is `!model_pos(obj)` only, and the
decision is a pure function `send_force_why()`: after `send_interval_ms`, force if the heartbeat position moved > 0.02,
its velocity (now or last sent) > 0.05, the heading changed, or (new) the player stands on moving terrain that moves
> 0.05 u/s. That last one is needed because on a lift the position is relative and the velocity has the lift's
subtracted (`0x553260`): a rider standing on a moving lift looks still in the heartbeat. `lift_speed()` measures the
lift from its world position (position table, as the steer's `0x553340` adds it) between successive decides. Off
moving terrain the rule is the old one. The log's exit line counts forced sends, those on moving terrain, and those
forced only by the lift's motion. analyze.py: `lift_moving_s` and `sends_lift_moving_per_s` (the sender's send rate
while its own lift moves; the rate over the whole relobj time is diluted by the lift's waits), fm_table column
"S/s while the lift moves".

Runs (`ZONES=E,PT tools/qa/fm_remote.sh fixed`, host rides, client1 watches; all local targets PASS, no crash dump):
new DLL twice (`tools/qa/results/20261209_152624_fm_fixed`, `152951_fm_fixed`); mutation twin with the previous DLL
`bcb83888…` (`153309_fm_fixed`) plus item 3b's two fixed runs with it (`140145`, `140829`, re-analysed with the new
analyze.py); table `results/20261209_item4_fm_table.md`.

| lift | DLL | S/s while the lift moves (s) | fixed frames | aim_err_rel p95/max | aim_err_rel max on fixed frames; on stock frames | stock steering until |
|---|---|---|---|---|---|---|
| E1 (27) | `ee19faa3` | 18.0 (14.9); 17.9 (13.8) | 1625; 960 | 9.10/10.07; 9.93/9.93 | 0.001, 10.07; 0.001, 9.93 | 4.0 s; 10.2 s |
| E1 | `bcb83888` | 0.2; 0.1; 0.1 | 0 | 11.09; 11.10; 10.57 (max) | –, 11.09 | the whole ride |
| E2 (30) | `ee19faa3` | 17.8 (7.9); 18.0 (7.9) | 972; 1085 | 0.00/0.00; 0.00/0.00 | 0.001, 2.08; 0.001, 1.94 | 0 s (fast from E1) |
| E2 | `bcb83888` | 0.1; 0.1; 0.1 | 0 | 7.83; 7.63; 7.73 (max) | –, 7.83 | the whole ride |
| PT platform (35) | `ee19faa3` | 18.1 (20.0); 18.0 (20.1) | 1382; 1400 | 1.03/1.05; 1.03/1.04 | 0.001, 1.05; 0.001, 1.04 | 6.2 s; 5.9 s |
| PT platform | `bcb83888` | 0.1; 0.0; 0.0 | 423 (twin) | 0.63/0.93; 1.03/1.15; 1.04/1.05 | – | – |

("aim_err_rel on fixed/stock frames": the receiver's R rows in the window split by R.fixed, |after − relpos −
target|; computed with awk on `client1_tel.csv`, not an analyze.py metric.)

Observed:
- **send_fix now sends ~18/s while a lift moves** under a standing rider (was 0.0–0.2/s; `ee19faa3` 17.8–18.1 in both
  runs, the twin 0.1–0.2). Over the whole window the rate is 12.3–17.3/s (the lifts wait at their ends).
- **Once recv_fix interpolates, the avatar stays on its own lift**: aim_err_rel ≤ 0.001 on every fixed frame of every
  lift in both runs. The 0.91 u/s drift and the platform trail of ~1.04 (item 3b) are gone on those frames; E2's
  overshoot is gone in both runs (aim_err_rel max 0.00, the twin 7.83).
- **What is left is the time before the receiver interpolates.** recv_fix only interpolates a sender classified fast
  (≥ 18 snapshots in 1.5 s), and `classify_sender` only judges while the newest heartbeat's velocity is ≥ 1. On a lift
  that velocity is relative (≈ 0), except the one heartbeat when the lift starts (item 3b: vz 3.0 on E1). In these
  E-first runs the host hadn't walked before E1, so the receiver kept stock steering for 4.0 s / 10.2 s on E1 and
  6.2 s / 5.9 s on the platform (the avatar drifts or trails as before), then interpolated. E2 came after E1 and was
  interpolated from its first frame. The window's p95/max still show those stock frames (E1 9.1–9.9).
- Lift desync unchanged (E1 0.13–0.18 p50, platform 450–525 ms): not affected by the send rate.

Derived: the sender half is done; the receiver's classification is what still leaves a rider on stock steering for
seconds (item 5, classification by seq rate, would see the ~18/s at once).
*Done in refine item 5 (next section): every lift frame interpolated from the start of each window.*

`regress.sh` with `ee19faa3…` (`tools/qa/results/20261209_153608…155237`): **ALL PASS** on the first run, no crash
dump: stock p95 7.53 max 13.72; all fixes max 0.133 (0.101 at 60±30/2 %, 0.187 at 150±75/10 %), 16.4 heartbeats/s;
send_fix only 8.20; recv_fix only 8.60 (the stack-leftover branch, as with `bcb83888…`); steer_fix only 3.64; mixed
3.21. Off moving terrain the rule is the old one, and the rates match (16.4/s localhost, 11.5/s at 10 % loss).
Unit tests: `mod/tests/test_send.c` (relobj 0 and ≠ 0, moved/moving/turned, the interval, exact thresholds, the lift
tracker: first sample, pause, change of lift, leaving it, sim time going back); test_analyze case `s` (rate while the
lift moves, a waiting lift, windows, off the lift, slow/short motion, two lifts). An independent review
confirmed the disassembly claim; 26 of 27 C mutants and 12 of 15 Python mutants die.

