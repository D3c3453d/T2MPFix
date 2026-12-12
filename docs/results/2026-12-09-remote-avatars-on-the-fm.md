## Remote avatars on the test FM, stock vs all fixes (2026-12-09, `817cbee6…`)

`tools/qa/fm_remote.sh <mode>…`: host = mover (testmap.py `--marks`: each target's steps, one analyze.py window per
target from 300 ms after its `place`, or from the moment a ride's player is on the platform, to the next batch),
client1 = observer, one game run per mode, zones D, SF, LR, W, E, PT; `fm_table.py` prints the table. Runs (results in
`tools/qa/results/`): stock and fixed twice (`20261209_130135_fm_stock`, `130752_fm_fixed`, `132423_fm_{stock,fixed}`),
steer_only and recv_only once with zones E and PT only (`131348_*`). Every local target PASSED in every run (29/29,
5/5); no crash dump; ghost picked by heartbeat seq, offset [0, 0, 1.41] in every run (no sink/float warning).

| target (mark) | stock p95/max (run 1; 2) | fixed p95/max (run 1; 2) | frames >1 off stock; fixed | jumps s; f | freeze max ms s; f | rest_err max s; f | S/s s; f (on relobj) | steer_only; recv_only p95/max |
|---|---|---|---|---|---|---|---|---|
| D walk north through the tight doorway (`tm_D_3`) | 3.23/4.07; 3.25/4.11 | 0.00/0.00; 0.00/0.00 | 262, 260; 0, 0 | 0, 0; 0, 0 | 23, 23; 0, 0 | 0.74, 0.76; 0.00, 0.00 | 1.0; 14.9 | – |
| D walk north through the loose doorway (`tm_D_4`) | 3.18/4.07; 3.20/4.05 | 0.00/0.00; 0.00/0.00 | 262, 261; 0, 0 | 0, 0; 0, 0 | 22, 23; 0, 0 | 0.74, 0.71; 0.00, 0.00 | 0.9; 14.9 | – |
| D walk into the closed door (`tm_D_5`) | 0.11/0.11; 0.10/0.10 | 0.00/0.00; 0.00/0.00 | 0, 0; 0, 0 | 0, 0; 0, 0 | 573, 574; 0, 0 | 0.11, 0.10; 0.00, 0.00 | 0.9; 11.4 | – |
| D frob the door, walk through (`tm_D_6`) | 4.78/6.21; 4.79/6.24 | 0.00/0.00; 0.00/0.00 | 672, 672; 0, 0 | 0, 0; 0, 0 | 22, 54; 0, 0 | 3.17, 3.17; 0.04, 0.04 | 0.6; 10.6 | – |
| SF walk up the stairs (`tm_SF_1`) | 5.54/6.83; 5.54/6.85 | 0.03/0.16; 0.02/0.16 | 533, 531; 0, 0 | 1, 1; 0, 0 | 23, 23; 0, 11 | 0.30, 0.30; 0.03, 0.03 | 0.8; 14.5 | – |
| LR jump onto the ladder, look up, climb, step onto the ledge (`tm_LR_1`) | 8.89/8.92; 8.90/8.91 | 0.00/1.47; 0.00/1.50 | 1171, 1186; 28, 29 | 0, 0; 0, 0 | 66, 86; 0, 0 | 1.56, 1.44; 0.04, 0.05 | 1.5; 15.2 | – |
| LR jump onto the rope, look up, climb, let go (`tm_LR_4`) | 3.66/3.97; 3.77/4.13 | 0.03/0.56; 0.04/0.54 | 510, 535; 0, 0 | 0, 0; 0, 0 | 12, 37; 0, 0 | 1.59, 1.82; 0.04, 0.04 | 3.0; 13.3 | – |
| W run off the edge into the pool (`tm_W_2`) | 4.09/4.87; 4.02/4.78 | 0.01/0.14; 0.00/0.15 | 263, 261; 0, 0 | 0, 0; 0, 0 | 22, 22; 0, 0 | 1.65, 1.66; 0.00, 0.00 | 1.1; 5.4 | – |
| W swim east up the steps and out (jump held) (`tm_W_3`) | 4.30/4.30; 4.30/4.31 | 0.01/0.17; 0.00/0.16 | 709, 713; 0, 0 | 0, 0; 0, 0 | 66, 67; 0, 0 | 4.67, 4.60; 0.01, 0.00 | 0.6; 14.1 | – |
| E ride E1 (retries until on it) (`tm_E_1`) | 4.87/4.87; 4.82/4.82 | 5.58/5.58; 4.50/4.50 | 840, 968; 1529, 727 | 0, 0; 0, 0 | 10, 0; 23, 12 | 4.92, 4.86; 5.62, 4.54 | 0.3 (0.3); 0.3 (0.3) | 11.04/11.04; 10.98/10.98 |
| E on E2 at the bottom, frob the up button (`tm_E_2`) | 0.40/1.48; 0.20/0.84 | 3.95/4.22; 0.29/1.12 | 18, 0; 815, 6 | 0, 0; 0, 0 | 21, 21; 11, 0 | 0.22, 0.20; 3.95, 0.20 | 0.2 (0.2); 0.2 (0.2) | 7.83/7.83; 7.55/7.55 |
| PT ride the platform (retries until on it) (`tm_PT_0`) | 1.01/1.07; 0.00/0.00 | 1.37/1.40; 0.27/0.29 | 104, 0; 1369, 0 | 0, 0; 0, 0 | 75, 9; 44, 43 | 1.64, 0.49; 1.31, 0.89 | 0.1 (0.1); 0.1 (0.1) | 0.00/0.01; 0.02/0.17 |
| PT walk onto the teleport pad (`tm_PT_1`) | 1.47/2.20; 0.79/1.12 | 1.40/2.26; 1.06/1.70 | 72, 9; 56, 34 | 1, 1; 1, 1 | 33, 33; 21, 22 | 0.46, 0.34; 0.35, 0.37 | 1.1; 3.5 | 0.64/1.05; 0.55/1.02 |
| SF above the floor beside the balcony (12 drop) (`tm_SF_4`) | 0.04/0.07; 0.04/0.07 | 0.02/0.03; 0.02/0.03 | 0, 0; 0, 0 | 0, 0; 0, 0 | 279, 218; 90, 89 | 0.20, 0.18; 0.09, 0.09 | 1.0; 2.2 | – |
| SF above the floor beside the tower (30 drop, heavy damage) (`tm_SF_6`) | 0.04/0.09; 0.05/0.12 | 0.00/0.00; 0.00/0.00 | 0, 0; 0, 0 | 0, 0; 0, 0 | 239, 299; 0, 0 | 0.24, 0.33; 0.00, 0.00 | 1.1; 2.3 | – |

Standing targets (19 of 29 per run) are left out: the sender doesn't move, path_dev 0. Columns: analyze.py's
docstring; "S/s (on relobj)" is the sender's heartbeat rate in the window and, in brackets, while its heartbeats carry
the relobj flag 0x400.

Observed:
- **Flat ground, stairs, ladder, rope, pool, drops: all fixes beat stock by one to three orders of magnitude, and both
  runs of each mode agree within a few percent.** Stock: path_dev p95 3.2–8.9 on walks and climbs (the ladder 8.9, the
  stairs 5.5, 260–1190 frames more than 1 off per window), and the avatar comes to rest off target: 3.17 after the door
  walk, 4.6–4.7 after climbing out of the pool, 1.4–1.8 after the ladder and rope. All fixes: p95 ≤ 0.04, max ≤ 0.17
  (rope 0.54–0.56; ladder 1.47–1.50, see below), rest error ≤ 0.05, no freeze. Heartbeats: stock 0.6–3.0/s, fixed
  9.5–15.3/s (5.4/s while the sender swims).
- **Moving terrain: the relobj frames are as derived** (coverage report B.1/B.2): on E1, E2 and the platform every S row
  of the rider and every H row of the observer carry 0x400 (flags 0x418/0x1419); their positions are small and constant
  (rider − lift: x 0, y 0, z 3.43–3.57 on the lifts, x 1.72–1.80 on the platform; H adds the AvatarZOffset 1.41);
  R.target stays at that relative value (x 0, y 0, z 4.56–5.25) while R.after follows the lift in world coordinates. 0x4 (relobj
  changed) never fell inside a window (it is sent while boarding, before the window opens).
- **send_fix is off on moving terrain (F1 confirmed):** with all fixes the rider sends 0.1–0.3 heartbeats/s while on
  E1, E2 or the platform, the same rate as stock, against 10–15/s on the ground. recv_fix then steers stock (fixed
  frames 0 in every lift window). Fixed in refine item 4 (`ee19faa3…`): ~18/s while the lift moves, see
  "send_fix on moving terrain".
- **The moving terrain is out of phase between the machines.** The avatar on the platform follows the rider's track
  exactly (mean error 0.08–0.18 after a time shift) but 0.85–2.0 s late, in every mode (best shift per run: stock 1.9 s
  and 1.2 s, fixed 2.0 s and 1.55 s, steer_only and recv_only 0.85 s). The sim time agrees within 18 ms between the two
  machines at the same moment. So path_dev on the platform (0.00–1.37) measures that phase gap against the 1.5 s path
  window, not the fixes. E2 (started by a frob) in the good runs is the rider's track shifted 0.5–0.55 s (mean error
  0.07–0.09).
- **Vertical lifts: the avatar overshoots.** E2: path_dev 0.20–0.40 in both stock runs and fixed run 2 (the avatar
  rises 24.9–25.5 against the rider's 24.0 and ends at the rider's height), but 3.95 in fixed run 1 and 7.55–7.83 in
  steer_only and recv_only: there the avatar rises 29.0 / 31.4 / 31.4 and hangs still 3.2 / 7.6 / 7.8 above the rider
  at the top (AvatarZOffset removed). E1 (cycling by itself): **the avatar swings 11.8 units against the rider's 8.0 in
  all six runs**; only its base height differs per run (at the window's end 0.6–2.2 above the rider in stock and fixed,
  8.4–9.6 in steer_only and recv_only); path_dev 4.5–5.6 and ~11; no time shift fits its track (mean error 2.1–9.5).
- **The teleport trap moves every player**: in all six runs client1 (standing at the spawn) was moved to the pad's
  destination 1–9 ms after the host walked onto the pad. Path_dev of the snap ~1–1.5 in every mode, one jump.
- Ladder with all fixes: the 28–29 frames over 1 come from 0.6 s of stock steering (fixed 0) right after the `place`:
  the place resets the interpolation ring, and the sender must show 18 snapshots in 1.5 s again before recv_fix
  interpolates; the avatar overshot up to 1.5 in that time. The same reset explains fixed 0 in the teleport window.
  *Corrected by refine item 5: the ring reset is not the cause. The old classification flipped a sender to slow at the
  first moving heartbeat after a stand of more than 1.5 s (fewer than 5 snapshots in the last 1.5 s), here 4.4 s of
  standing after the place (`20261209_132423_fm_fixed`: last send 82688, the walk's first 87116, stock from 87186 to
  88010). See "Sender classification by seq rate".*

Derived:
- On moving terrain the receiver draws the avatar at the received lift-relative position plus its *own* lift's
  position (`0x553340`), so with the lifts out of phase the avatar is where the rider would be on the receiver's lift.
  That part of path_dev is not an avatar error, and it varies per run (0.85–2.0 s here). Lift cells can't be compared
  between modes until telemetry records the lift's position on both machines (refine plan item 3b).
  *Corrected by item 3b (next section): the platforms are 325–450 ms apart; the rest of that shift is the avatar
  trailing its target by ~1.04. The vertical lifts are in phase; their overshoot is the avatar drifting off its target
  on the receiver, not the heartbeat velocity.*
  **Correction (2026-12-12):** later runs put the platforms 325–625 ms apart (see the correction in "Lift telemetry").
- Candidates for the vertical overshoot (none settled): the heartbeat velocity on a lift is world velocity in one of the
  engine's branches (not reduced by the lift's), so the steering adds the lift's speed on top of the lift carrying the
  avatar; or the receiver's own lift pushes the avatar up and nothing pulls it down (standing, mode 0, gets no steering
  velocity below the 12-unit warp; the avatar at E2's top hung still for 3 s).

Unknown: why the moving terrain's phase differs per run (each machine starts its own lifts when it loads the mission?);
whether the overshoot depends on the mode at all (E2 was fine in fixed run 2 and bad in fixed run 1); why E1's
displayed swing is exactly 11.8 (1.47×) in every run.

Analyzer changes made for these windows (`analyze.py`, tests `o`–`q` in test_analyze.py):
- A true-path step longer than 3 units between two L rows (a QA place, a teleport) breaks the path: path_dev and lag_ms
  no longer match the avatar onto the line between its ends (a resting avatar read lag = the time since the place,
  1440–1455 ms on every standing target).
- lag_ms skips frames where the truth has not moved from the matched point + 100 ms until now: an avatar resting just
  short of where the player stopped read a "lag" growing with the time since the stop (800–1400 ms on the ladder, door
  and pool targets). Stored regress runs: all fixes on localhost unchanged; at 60±30/2 % and 150±75/10 % ≤ 5 ms and
  1–3 % fewer lag frames; stock p95 1411 → 1265, send_fix only 1391 → 1208, recv_fix only 1219 → 852 (their old p95
  held such rest frames). path_dev, freeze, jumps and the rest unchanged on all of them.

