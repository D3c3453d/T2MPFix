## Heading and mode telemetry (2026-12-09, `818c8ea1…`, refine item 6)

Telemetry columns appended (QA-only; the fixes are unchanged): L rows end with `heading,mode` (the local player's
facing[2] from the position table, u16, and hb+0x20 from the last send decision), R rows with
`heading,target_heading,mode` (the avatar's drawn facing[2] after the steer, the prediction's heading and mode).
- Observed in the disassembly (`0x5552bb`): for players the send decision copies Position+0x10..0x15 into hb+0x18, so
  the heartbeat heading (hb+0x1c) is facing[2]: the L heading is what the sender sends.
- Derived (`0x553c30`, constants `0x819fd8` 8.0, `0x81a7a8`/`0x81a7b0`; reviewer): the steer does not set the drawn
  heading, it turns it toward the prediction's at 8/s of the difference, clamped to 22.5–270°/s: a ~125 ms lag.
  Observed: the drawn heading chases its target over several frames (fixed: 27259 → 27005 → 26662 while the target
  goes 25802 → 24612), `facing_aim_err` max 15–27° while the bot turns.
- The pred mode equals the newest received heartbeat's mode on every R row (reviewer, both test runs). Whether the
  avatar's visible stance follows it is Unknown.

analyze.py (docstring): `facing_lag_ms` (fitted on the avatar's turning frames; the position lag if it never turns),
`facing_err`, `facing_rest_err` (sender neither moved nor turned for 1 s), `facing_aim_err`, all in degrees;
`mode_mismatch_*` (the avatar's mode none of the sender's in the path_dev window: a mode stuck > 1.5 s),
`mode_changes`/`mode_missed`/`mode_lag_ms` (per change of the sender's mode, shown within 1.5 s or missed),
`mode_true_s`/`mode_shown_s`. fm_table prints a heading and mode table. Old telemetry gives byte-identical output.

`regress.sh` with `818c8ea1…`: **ALL PASS** first run: stock p95 6.37 max 7.39; fixed 0.072 (0.117 at 60±30/2 %,
0.244 at 150±75/10 %), every frame interpolated; send_fix only 8.98; recv_fix only 7.68; steer_fix only 2.97; mixed
3.02. Heading and mode per run (the final analyzer over regress's folders; facing in degrees):

| run | position lag ms | facing lag ms | facing p95/max | at rest max | aim p95/max | mode changes, missed | mode lag p50/max ms | mismatch frames (max ms) |
|---|---|---|---|---|---|---|---|---|
| stock | 110 | 150 | 2.5/19.6 | 0.0 | 9.4/27.3 | 10, 0 | 16/20 | 0 |
| fixed | 105 | 225 | 1.4/4.9 | 0.0 | 7.7/15.4 | 10, 0 | 17/21 | 0 |
| fixed 60±30/2 % | 211 | 325 | 1.6/4.0 | 0.0 | 8.4/19.3 | 10, 0 | 89/105 | 922 (3805) |
| fixed 150±75/10 % | 329 | 450 | 2.6/8.3 | 0.0 | 9.3/25.1 | 11, 1 | 162/223 | 710 (3913) |
| send_fix only | 40 | 125 | 0.6/3.2 | 0.0 | 7.8/16.3 | 11, 0 | 18/25 | 0 |
| recv_fix only | 112 | 150 | 2.1/18.3 | 0.0 | 9.3/26.7 | 10, 0 | 19/36 | 0 |
| steer_fix only | 68 | 150 | 2.2/17.9 | 0.0 | 9.5/26.0 | 10, 0 | 15/20 | 0 |
| mixed | 61 | 150 | 2.4/18.2 | 0.0 | 9.8/27.2 | 10, 0 | 18/23 | 0 |

- Observed: the fixes cut the heading error while turning (max 18–20° → 4–5°), but the fixed avatar's heading lags
  more (225 ms against stock's 150: recv_fix's ~100 ms interpolation delay plus the engine's turn smoothing). The
  heading at rest is exact in every run. The avatar's mode follows the sender's 15–36 ms after it on localhost, i.e.
  under recv_fix about 90 ms before its position (recv_fix interpolates position, velocity and heading, not the mode).
- **Netsim corrupts the mode** (Observed, `193441_fixed_client1_net60-30-2`): from seq 144 on the receiver's
  heartbeats say mode 6 (jump) though the sender sent 0 (seq 143 arrives as 0, 144 as 6, 145 as 0, …, then 6 for
  seconds): the avatar showed jump 12.9 s against the sender's 2.5 s. Derived from the decompile: the Norm/Mini
  heartbeat handlers (`0x552650`, `0x5526f0`, `0x552780`, `0x552800`) start from a copy of the ghost's current info
  block (RG+0xc), overwrite only the fields their message carries (never the mode) and call `0x5539d0`; netsim hooks
  `0x5539d0`, so a heartbeat filled from the state at arrival is applied later, after older queued ones, and a stale
  jump mode refills every later heartbeat until a full one arrives. A netsim artifact (QA-only), not a fix regression;
  on a real network the same handlers mean a lost mode-change heartbeat leaves the old mode until the next full one
  (Derived, untested).
  **Correction (2026-12-12):** the four handlers are MiniHB (`0x552650`), ObjHB (`0x5526f0`), RotHB (`0x552780`) and AIHB
  (`0x552800`); NormHB goes through `0x552630` with its own mode. The real-network part is wrong (Derived, untested): a mode change goes
  out with flag bit 0 (`0x555320`–`0x555330`), as a guaranteed NormHB or FullHB (`0x554dd2`), so it is not lost, and
  a late bit-0 heartbeat is still applied for its mode if its seq beats the last bit-0 seq accepted (RG+0x62,
  `0x553a42`–`0x553a5a`). The stale mode needs netsim, which drops and reorders guaranteed messages too.
- On the test FM (`ZONES=LR,W,C fm_remote.sh stock fixed`, `20261209_195313_fm_{stock,fixed}`, table
  `20261209_195313_fm_table.md`): climb (3), swim (2), crouch (1) and jump (6) reach the avatar in both modes, 0
  missed, 0 mismatch frames, mode lag 12–22 ms; facing error ≤ 0.4° (the FM bots never turn). All local targets PASS.

