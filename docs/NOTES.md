# Thief II: The Metal Age: co-op notes

Working notes, written as I go. Observations, derived facts, guesses and unknowns are kept apart.

## Game identity (rule 5)

| Field | Value |
|---|---|
| Store | Steam, app 211740, buildid 1970 |
| Stock exe | `thief2.exe` (OldDark 1.18 + ddfix), SHA-256 `f21cfc6d5fa73404637621e06cb20cade31a733508692fa8f7296a078dc74386` |
| Engine | Dark Engine (Looking Glass), patched by NewDark (unofficial, closed source) |
| MP exe targeted | NewDark 1.29 `Thief2MP.exe`, SHA-256 `e86b0645295e24f85747607c106beb9e94e4c21314f09156d4813c931d521fe0` (5,615,616 bytes) |
| MP exe 1.27 (reference) | SHA-256 `a22b3d0e6a254fe5247019bbd5a4d93bcfec234b51e67adf898825a442d45927`, PE timestamp 2019-06-15 |
| OS | Windows (32-bit PE, i386); tested from WSL2 on Windows |

## Downloads (pinned)

| File | SHA-256 | Source |
|---|---|---|
| `t2_v127.zip` (NewDark 1.27) | `33caca92a14acdb366211b464fbaa73113e028e9d024c9636e5a74890157ce26` | TTLG t=146448 mirror (MediaFire, via bit.ly/2KV5oDU) |
| `t2_v129.zip` (NewDark 1.29) | `c2de1addf3e61b81ec55de6b4df0154d42a174b0c2e9fce4cc3c768855183952` | Google Drive id pinned in T2Fix `fetchresources.sh`; MD5 `991b0ad2…` matches the TTLG t=153456 post |
| `T2Fix_1.29-2026-09-16.exe` | `4982266e7777683285dcf88311377257fe6be8880010458b3c6255bf2c78730f` | github.com/Xanfre/T2Fix releases (not needed in the end: Inno 6.4.3, innoextract master can't parse it) |

## Sources

- Video guide (WungusDasPungus, "How to Make Thief 2 Multiplayer Actually Work"): https://www.youtube.com/watch?v=aRiVJqx9cnQ
- NewDark 1.27: https://www.ttlg.com/forums/showthread.php?t=146448 ("added multiplayer beta (separate executable)")
- NewDark 1.29: https://www.ttlg.com/forums/showthread.php?t=153456
- T2Fix: https://www.ttlg.com/forums/showthread.php?t=149669, https://github.com/Xanfre/T2Fix
- Figgis, SS2/T2 MP improvements: https://www.systemshock.org/index.php?topic=12190.0
- Global server: https://github.com/sungaila/NewDarkGlobalServer
- Costume add-on: https://github.com/vfig/t2mpfun

## Observations

- The "Thief 2 Multiplayer" in the hub directory (2007 fan mod for OldDark 1.18) is a different project. Since NewDark 1.27
  (2019-06-15) the NewDark team ships its own MP beta as `mp.zip` → `Thief2MP.exe`. The video and T2Fix use that one.
- 1.28 and 1.29 release notes list MP fixes for server-list and readables crashes and centered name labels. Nothing about
  avatar/ghost movement (release_notes.txt in t2_v129.zip).
- `mp_release_notes.txt` in 1.29's `mp.zip`: a beta, "do not expect a fully working game"; some missions have
  completion conditions only the host player can perform; an alive player revives a dead one by frobbing them, and it's
  game over only when all players are dead; no built-in chat.
- The MP exe uses the original Looking Glass "ghost" system: RTTI `cGhostLocalHash`, `cGhostRemoteHash`; net message names
  `GhostFullHB`, `GhostNormHB`, `GhostMiniHB`, `GhostHBTerse`, `GhostRotHB`, `GhostObjHB`, `GhostAIHB`. The only config
  vars are `ghost_local_frame_rate`, `ghost_local_process_ms`, `ghost_spew`, so no knob for remote smoothing.
- Figgis (2023) lists as unsolved: "Sometimes a remote player can get stuck on geometry and then warp to the proper
  position after a while." This matches the owner's bug report.
- Figgis's player-cap byte "offset 0x2F440 in Thief2MP.exe": in the 1.27 exe from t2_v127.zip that file offset is a function
  prologue (`6a ff 68 …`), not `04`. Resolved: the constant is at file offset 0x2F4FF in 1.27 and 0x3813F in 1.29
  (`mov [edi+0x136], 4`, see "Player cap" below); the offset is wrong, the finding (cap N+1) is right. The Google
  Drive patched exe from the video description returns 404 (checked 2026-10-26).
- YouTube transcript points: 4th player joining kicks two others (Figgis's patch fixes it); server browser crash in T2Fix
  1.27 (fixed in 1.29 per notes); teleports in FMs break sessions; items picked up by a client can vanish.

## Derived (from the Ghidra 12.2 decompile of the 1.29 MP exe; addresses are preferred VAs, base 0x400000)

Ghost (network object movement) pipeline:

| Address | Role |
|---|---|
| `0x5516e0` | per-frame ghost tick (dt ms): each local ghost `0x5556a0`, then each remote ghost `0x554980` |
| `0x5556a0` | local ghost: run the receiver's predictor on our own state, ask `0x554fe0` whether to send, send with `0x554d40` |
| `0x554fe0` | send decision. Builds the heartbeat (pos from phys model +0x34), then sends only if the receiver's prediction is off by more than 4 units on an axis (`0x81a108` = 4.0 × per-ghost scale), velocity off by 20, heading off, mode change, or 30 s keep-alive. Minimum interval by ghost type table `0x889f1c` = {0, 500, 250, 100} ms; type 3 = player |
| `0x5539d0` | receive heartbeat (all message handlers `0x552620..0x552800` funnel here). Copies into the remote ghost's info block (+0x0c); adds the `AvatarZOffset` property to z |
| `0x553bd0` → `0x553520` | receiver prediction: gravity if not grounded, blend velocity, pos += vel·dt, then a raycast (`0x54a880`) that stops the prediction at walls |
| `0x553dc0` | steer the avatar toward the prediction: error d = pred − physics position. If \|d\|² > 144 (`0x81a9a0`) or flag 0x200000: warp via `0x5534c0` (which fails if the physics spheres don't fit there, `0x547220`). Else set a physics velocity d·2.0 (`0x819aa0`) or predicted velocity + d, so the avatar is moved by local physics, with collisions |
| `0x516c90` | object → physics model (`+0x34` position) |
| `0x41a940` | engine command line (EAX = string) |

Conclusion: the remote avatar is a locally simulated physics body chasing a coarse guess. It may be up to 12 units away
before the engine snaps it, collides with door frames and stairs that the real player passed, follows a gravity-and-raycast
prediction (sinks or floats until the next update), and the sender only corrects when the guess is 4+ units off. That
matches all reported symptoms. There is no config var for any of these thresholds.

UI and input facts (for test automation):
- The window procedure (`0x6999d0`) handles `WM_ACTIVATEAPP(FALSE)` by calling a pause method (vtable +0x5c), so an
  inactive window freezes the whole game loop (also what Figgis saw: saves stall until everyone alt-tabs back).
- Mouse events go to the Looking Glass mouse queue `0x689480` ({x, y, type, time, buttons}).
- `screen_dump` captures the 3D back buffer only, which is empty in menus.
- With the Windows session locked, D3D can't present and nothing can be tested live.

## Fix: T2MPFix (mod/, dinput.dll proxy)

Four independent fixes, one module each, each switched by its own `T2MPFix.ini` key (`mod/src/fixes.h`). A fix
that is off or whose signatures don't match hooks nothing; `T2MPFix.log` has one status line per fix and an
`active:` line. The core (`main.c`) owns the ghost hooks (`0x5516e0`, `0x554fe0`, `0x554d40`, `0x553dc0`) because QA
needs some of them with every fix off; the avatar fix plugs in through `ghost_send_force` and
`ghost_steer_pre`/`ghost_steer_post`, and each hook is installed only when a fix or QA needs it
(`ghost_hooks_needed`, unit tested). With all fixes and QA off nothing is hooked. The steer function `0x553dc0` is
hooked only for `recv_fix`: hooking it changes stock steering (fix 2), so telemetry reads the remote players by
walking the remote ghost hash `0x8c5a80` around the ghost frame instead. When the exe is the 1.29 MP one, the DLL pins
itself (`GetModuleHandleExW(…PIN…)`): the exe frees `dinput.dll` in an exit handler while the hooks still lead into
it (see "Normal quit and DLL lifetime").

1. Smooth remote players, two halves:
   - `send_fix` (`fix_send.c`): for the local player ghost, `0x554fe0` is forced to "send" every 50 ms while
     moving/turning (plus one "stopped" heartbeat). Measured 16.3 heartbeats/s while moving vs 1.3/s stock.
   - `recv_fix` (`fix_recv.c`), only for senders proven to run `send_fix` (≥ 12 heartbeats/s while moving, which
     stock can't reach): per remote player, buffer received states (receive time, pos, vel, heading) and show the
     state at now − delay (delay = 1.5 × mean gap + 2 × jitter, clamped 60..300 ms; no gravity in extrapolation,
     capped 100 ms). The interpolated state is written into the ghost's prediction block and flag 0x200000 makes the
     stock steer code warp there. If the warp refuses (body doesn't fit), `0x559c30` (ObjPosUpdate) places it
     anyway. Never needed in tests so far.
   - Alone: `send_fix` gives receivers ~16 heartbeats/s, but their stock steering still sticks on the same geometry
     (path_dev no better than stock); `recv_fix` does nothing until a sender runs `send_fix`. Both pinned by
     `regress.sh` (send_only, recv_only).
2. `steer_fix` (`fix_steer.c`): a 6-byte patch in the stock steering, see "Stock steering reads uninitialized
   stack" below.
3. `max_players` (`fix_players.c`): `SetMaxPlayers(N+1)` once the net manager exists (below).
4. `damage_fix` (`fix_damage.c`): the damage filter hook, see "Lava does no damage" below.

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

## Test results (2026-10-29, version 0.3, build `dinput.dll` `817cbee6…`)

Build: reproducible (two clean builds byte-identical). Against `070f9688…` (the 8-player tests below) the DLL source
differs only in the version string, comments and the QA-only `place` command (unused unless QA is on). Host tests: `make -C mod test` and `tools/qa/test_analyze.py` pass.

`tools/qa/regress.sh`, ALL PASS, exit 0 (mission 1, 70 s per scenario):

```
PASS stock localhost (control)    travelled  285.8  path_dev p95 7.052 max 14.870  off>1  4346  jumps 2  lag p50 3.03  hb/s 1.3  fixed 0/7119
PASS fixed localhost              travelled  286.1  path_dev p95 0.003 max 0.134  off>1     0  jumps 0  lag p50 0.30  hb/s 16.4  fixed 6802/7120
PASS fixed 60+-30ms 2% loss       travelled  285.2  path_dev p95 0.005 max 0.209  off>1     0  jumps 0  lag p50 0.61  hb/s 15.6  fixed 6780/7112
PASS fixed 150+-75ms 10% loss     travelled  285.2  path_dev p95 0.006 max 0.245  off>1     0  jumps 0  lag p50 0.98  hb/s 11.4  fixed 6710/7100
PASS send_fix only                travelled  287.0  path_dev p95 9.764 max 11.877  off>1  4154  jumps 2  lag p50 2.13  hb/s 16.4  fixed 0/7119
PASS recv_fix only                travelled  285.9  path_dev p95 2.676 max 3.658  off>1  2996  jumps 1  lag p50 1.13  hb/s 1.3  fixed 0/7122
PASS steer_fix only               travelled  286.7  path_dev p95 2.626 max 3.509  off>1  2981  jumps 1  lag p50 1.12  hb/s 1.3  fixed 0/7126
PASS mixed (mover without fix)    travelled  284.3  path_dev p95 2.578 max 3.424  off>1  2816  jumps 1  lag p50 1.09  hb/s 1.3  fixed 0/6891
ALL PASS
```

- Stock's max depends on a few snaps and varies between runs: 7.65 (2026-10-28), 17.66, 14.34 and 14.87 (2026-10-29); p95
  6.5–7.3. send_fix only stays no better than stock, usually a bit worse (p95 9.8 vs 7.1 here).
- Scorer self-check: the same scorer with an impossible bar prints FAIL and exits 1; a crash dump written during the
  run also fails it; with the real bars it exits 0.
- `MAXP=8 players.sh 4` PASS (twice): cap 4 -> 9, each lane sees exactly 3 remote players in every second of 60 s.
  `players.sh 3` PASS (cap 4 -> 4, each sees 2).
- **`max_players=N` does not keep an extra player out unless N = 8.** `players.sh 3 client3` FAIL, then by hand: with
  3 in the lobby (Host, Client1, Client2) and `max_players=3` (cap 4), Client3's join was accepted; the lobby then
  showed "Host, Client3" and Client1 got "Network Connection Lost!". The stock bug, one player later. At 8 the 9th is
  kept out by DirectPlay (below), which is why the shipped value is 8. Docs now say "keep 8".
- `players.sh 8 client8` FAIL on 2026-10-29 at 04:00 with 189 MB of RAM free after launching 9 instances (the passing
  run below had 1.2 GB): the host was back at the main menu when the lobby was checked. Its log was overwritten
  before I looked, so "never got into the lobby" vs "was dropped" is unknown. Not rerun: the PC had ~0.7 GB
  available with no game running. Rerun when ~5 GB are free.
- `lava.sh`: the first `lava.sh 1` FAILED because the timed walk stopped on the trough's rim (screenshot: player in
  front of the lava), not in it; reruns PASS. The walk missed in 4 of 10 attempts. The script now checks the
  player's last telemetry position (in the trough around (80, 29, -4.8), rim positions have z 1.5–3.0), retries up
  to 3 times and fails as a setup error. Without that check a `damage_fix=0` run on the rim would have been a hollow
  PASS. Then the walk was replaced by a QA command, `place x y z` (`obj_pos_update` on the local player, keeping its
  facing): `lava.sh` places the player at (80, 29, -4) and still checks the position. Build `817cbee6…`: `lava.sh 1`
  PASS (at 80.0 29.0 -5.6, damage applied 3 times, dies), `lava.sh 0` PASS (at 80.0 29.0 -3.9, standing in the lava
  at full health), first try each.
- Harness: `lanes.py kill` now stops only lane processes (no Thief2MP left after any run); suites refuse a locked
  session (`check_unlocked`, also checked with a process name that is running: exit 1 with the reason).

## Test results (2026-10-28, modules, build `dinput.dll` `04d806c9…`, mission 1)

`tools/qa/regress.sh`, ALL PASS (stock = steer function not hooked, i.e. the real game):

```
PASS stock localhost (control)    travelled  260.3  path_dev p95 6.481 max 7.652  off>1  3896  jumps 1  lag p50 3.04  hb/s 1.3  fixed 0/6519
PASS fixed localhost              travelled  260.1  path_dev p95 0.003 max 0.127  off>1     0  jumps 0  lag p50 0.30  hb/s 16.5  fixed 6209/6527
PASS fixed 60+-30ms 2% loss       travelled  259.8  path_dev p95 0.004 max 0.125  off>1     0  jumps 0  lag p50 0.62  hb/s 15.7  fixed 6182/6517
PASS fixed 150+-75ms 10% loss     travelled  257.8  path_dev p95 0.013 max 0.236  off>1     0  jumps 0  lag p50 0.98  hb/s 11.6  fixed 6093/6503
PASS send_fix only                travelled  259.8  path_dev p95 9.177 max 12.000  off>1  3482  jumps 2  lag p50 1.68  hb/s 16.5  fixed 0/6519
PASS recv_fix only                travelled  259.7  path_dev p95 2.401 max 3.060  off>1  2668  jumps 0  lag p50 1.02  hb/s 1.3  fixed 0/6529
PASS steer_fix only               travelled  257.1  path_dev p95 2.378 max 3.006  off>1  2702  jumps 1  lag p50 1.09  hb/s 1.4  fixed 0/6514
PASS mixed (mover without fix)    travelled  257.3  path_dev p95 2.438 max 3.124  off>1  2667  jumps 1  lag p50 1.08  hb/s 1.3  fixed 0/6396
```

- send_fix only = a T2MPFix player seen by a player without it: worse than stock (the stock steering's no-correction
  branch with more frequent heartbeats; 2 snaps at 12 units).
- recv_fix only: steer_fix off but the result matches it, because the uninitialized read happened to go the good way
  behind this build's `hk_steer`. Not something to rely on.
- Each fix alone, every other fix off:
  - `max_players=4`: 4 instances in mission 1 for 60+ s, the host sees 3 remote players every frame. Control with
    `max_players=0`: client1 "Network Connection Lost!" in the lobby, host and client3 stuck at "Waiting...".
  - `tools/qa/players.sh` (2026-10-29, `070f9688…`, every other fix off): `players.sh 5` and `players.sh 8 client8`
    PASS. The lobby lists 8; in mission 1 every lane sees exactly N-1 remote players in each second of 60 s; host log
    `cap field 4 -> 9`. The 9th (client8) stays on "Joining Game..." (no error shown), never gets in, nobody drops.
    About 480 MB of RAM per instance in the mission; 9 instances left 1.2 GB free of 15 GB.
  - Without the clamp (= the v0.2 DLL `148633d5…`), `max_players=9`, 9 instances: cap field 4 -> 10, yet the lobby
    stops at 8. The 9th sits on "Joining Game..." for 2+ minutes with no error (its loop still runs) while the 8 start
    the mission and each sees exactly 7 remote players for 60 s. DirectPlay's 8 is the real limit; the clamp only
    makes the log say so.
  - Shipped default `max_players=8` with a usual group: `MAXP=8 players.sh 4` PASS (cap 4 -> 9, each lane sees 3).
  - `damage_fix=1` (`tools/qa/lava.sh 1`): host alone on Soulforge walks into the lava; log shows damage from obj 1739
    (`Water Flow Group`) to the player, "Host has died". `damage_fix=0`: standing in the lava at full health.
  - Startup log for all on, each one off, and all off: each off fix logs "off in T2MPFix.ini" and installs nothing;
    with all off and QA off there is no hook and no patch.

## Test results (2026-10-26, NewDark 1.29 MP, Steam build 1970, 2 instances on one PC, mission 1)

The "stock" rows here were measured with the steer function hooked for telemetry, which changed stock steering (see
"Stock steering reads uninitialized stack"): they are closer to `steer_fix` than to the real game.

Harness: `tools/qa/run_ab.sh` (A/B: identical session and bot, only the ini differs), metric `tools/qa/analyze.py`.
One player runs `tools/qa/bots/walker.txt` (walk, run, jump, strafe, turn, crouch, back, circle; 30 s loop), the
other stands still; 65 s measured. path_dev = distance of the shown avatar from the true path (lag excluded).

| Run | path_dev p95 | path_dev max | frames >1 unit off path | lag p50 | heartbeats/s |
|---|---|---|---|---|---|
| stock, client moving, localhost | 2.371 | 3.031 | 2338 / 5926 | 0.982 | 1.3 |
| T2MPFix, client moving, localhost | 0.002 | 0.077 | 0 / 5926 | 0.314 | 16.3 |
| stock, host moving, localhost | 2.367 | 3.041 (lag max 14.3, 1 warp) | 2360 | 1.053 | 1.3 |
| T2MPFix, host moving, localhost | 0.002 | 0.066 | 0 | 0.307 | 16.3 |
| stock, 60±30 ms, 2% loss | 2.428 | 3.38 | 2171 | 1.054 | 1.3 |
| T2MPFix, 60±30 ms, 2% loss | 0.004 | 0.094 | 0 | 0.648 | 16.3 |
| stock, 150±75 ms, 10% loss | 2.651 | 7.13 | 2328 | 1.291 | 1.3 |
| T2MPFix, 150±75 ms, 10% loss | 0.011 | 0.249 | 0 | 1.059 | 16.3 |

Network impairment is applied in the DLL in front of the heartbeat receiver (QA only; doing it there is simpler than putting
the hub's UDP chaos relay in front of DirectPlay's ports). Visual check: screenshot of the host's view
shows the client's avatar on the ground at the telemetry position (tools/qa shots, not committed).

The game transport is DirectPlay: Windows offers to install DirectPlay on the game's first launch, and the exe has
`Could not initialize DirectPlay` (0x683f60), `DPlay initialization error: %s (0x%X)`, `DPlayException` and
`cCDPlayer` RTTI. The exe imports no sendto/recvfrom/bind; DirectPlay's own DLLs do the socket work.

- Player cap: `cNetManager` field +0x136 (default 4 written at `0x438d39`), `SetMaxPlayers` = vtable slot 40
  (`0x43a230`, stdcall). Stock lobby with 4 instances: Client3 joining kicked Client1 and Client2 (reproduced).
  With the cap set to 5: all 4 stay and play.
- Upper bound: the host's DirectPlay8 `DPN_APPLICATION_DESC` (built at `0x68424d`: dwSize 0x48, flags 0x40 NODPNSVR)
  has `dwMaxPlayers = 8` (`mov [ebp+0x28],8` at `0x684254`, the only such write; no SetApplicationDesc later), so
  DirectPlay refuses a 9th peer whatever the game cap is. `max_players` is clamped to 8. The join handler
  (`0x437c20`) sends the joiner the other players' ids in a fixed `int[8]`, fine up to 10. 5 and 8 tested live (below).

## Stock steering reads uninitialized stack (fixed by `steer_fix`)

Found when the module split moved code around in `hk_steer` and the *stock* control got worse (path_dev max 3.0 ->
7.5, lag p50 1.0 -> 3.0) with the same game. A/B with old and new DLLs split by side: only the receiver's DLL mattered.

`0x553dc0` (steer), moving player (`|pred vel|^2 > 1`), at `0x553f07`: `fld [esp+0x14]; fld [esp+0x10]; fld [esp+0x18]`,
`|.|^2` compared with 1.0, `jp 0x553fbd`. Those three floats are never written on this path (Ghidra: `local_24/20/1c`).
- `|garbage|^2 <= 1` -> `0x553fbd`: physics velocity = predicted velocity only. The avatar never closes the gap and
  trails until the 12-unit warp.
- otherwise: velocity = (pred - pos) + predicted velocity (pulls toward the prediction, time constant 1 s).
- The slots hold whatever the previous call at that stack depth left, so any hook in the call chain (our old
  `hk_steer`) changes the result. The old DLL happened to leave large values; the plain game doesn't.

Measured (host observes, client1 walks with stock sending, 70 s, mission 1):

| Receiver | path_dev p95 | max | lag p50 |
|---|---|---|---|
| real stock (steer not hooked, telemetry from the ghost hash) | 6.63 | 7.75 | 3.03 |
| stock behind the new `hk_steer` (no fix) | 6.49 | 7.52 | 3.06 |
| stock behind the old `hk_steer` (no fix), the "stock" of the earlier tables | 2.39 | 3.00 | 1.09 |
| patch: read `d = pred - pos` instead ("correct only when > 1 unit off") | 5.63 | 8.11 | 1.15 |
| patch: drop the branch (always correct), shipped as `steer_fix` | 2.37 | 3.04 | 1.09 |

So the earlier "stock" rows (path_dev max ~3) were stock plus our hook's lucky stack; real stock is ~7.7 here (later
runs: p95 6.5–7.3, max up to 17.7, set by a few snaps). The
`d` variant is the code's likely intent but is worse here, so `steer_fix` NOPs the `jp` at `0x553f35`
(`0f 8a 82 00 00 00` -> `66 0f 1f 44 00 00`), after checking 52 bytes from `0x553f07`.

## Lava does no damage in multiplayer (fixed by `damage_fix`)

Observed: Soulforge (mission 15, `miss16`): the lava trough next to the start does nothing in `Thief2MP.exe`, kills in
`thief2.exe`; the ladle (a physical object) hurts in both. Reproduced with all T2MPFix hooks off and `max_players=0`.

Traced with a throwaway logging build, step by step (each step logged on the live game):
- The lava is a water room whose cells carry flow group 2. Object 1739 (`Water Flow Group`, `FlowGroup` = 2) has
  stim sources FireStim and WaterStim. On a medium change the physics media callback (`0x486d00`) calls the flow
  propagator (`0xab9a70`, a `cPeriodicPropagator`), which links 1739 -> player and sends FireStim (intensity 14) now
  and every 1000 ms. This all works in MP.
- The player's receptrons: `M-GarrettDiffNormal` Amplify 0.8 (-> 11.2), then `FireDamaged` `damage` (effect 21,
  handler `0x596fc0`), which calls `IDamageModel::DamageObject` (`0x5a4da0`) with victim = player, culprit = 1739,
  amount 11-12.
- `DamageObject` runs the damage filters (`0x5963f0`, array at model+0x20). Filter `0x44bce0` (MP only, `__stdcall`
  (victim, culprit, msg, data)) zeroes the amount and returns 1, so `DamageObject` returns 1 ("status quo").
- Its logic: allow if not networking or if the victim is local-only; if the culprit is hosted here and the victim
  is a proxy, send the damage to the owner (`0x44c080`) and zero it locally; if the culprit is neither hosted here
  nor a proxy, zero it unless it has `LocalCopy` (the out value of that property query reuses an argument slot, so
  a missing property also blocks). Measured: player f1c 0 / f20 1 / f24 0, lava 1739 f1c 0 / f20 0 / f24 1
  (`IObjectNetworking` at `0xab83ac`, slots +0x1c proxy, +0x20 hosted here, +0x24 local only).
- Result: any damage whose culprit is a Local Only object is dropped on every machine. `dark_net.dml` makes
  `physical` objects Hosted, which is why the ladle works.

Fix: hook the filter; if the culprit is local-only and the victim is hosted here (not a proxy), return 0 (no
opinion) and let the damage through. Each machine applies it to the objects it owns (its own player; AI on the
host); proxies still go through the stock filter and stay blocked, so nothing is applied twice.
Verified: host and client each die within ~2 s in the Soulforge lava; the other player keeps full health.

## Test missions from text sources (spike, 2026-12-08)

Goal: one mission with every feature (doors, stairs, drops, ladder, rope, mantling, pool, elevators, platform,
teleport, crawlspace, lava, AI, items, mission end) at known coordinates, built with no hand clicking in DromEd.
Lane `dromed` = `EDITOR=1 tools/make_lane.sh dromed`, plus `DEFAULT.BND`, `KEYBIND.CFG`, `MENUS.CFG` and the old
`DROMED.CFG` from `EDITOR/DROMED.ZIP`, and `EDITOR/DARK.GAM` (the unstripped editor gamesys) as `DARK.GAM`.

Observed:
- **DromEd runs unattended**: `edit_script <file>` in `DromEd.cfg` runs that command file on start. A script that
  ends with `quit_game` exits by itself (a 12-command probe took ~1 s). `DromEd.log` doesn't capture console output,
  and `monolog <file>` wrote nothing.
  - `wr_export_obj` opens a modal dialog and blocks the script; `wr_dump <name>` writes `<name>.txt` and doesn't block.
  - `dump_cmds <file>` writes the command list; `dump_props_full` always writes `proplist.txt`.
  - `DromEd.exe <file.mis>` on the command line does not load the file; `load_file` in the script does.
- **Brush list format (BRLIST)**, learned by diffing DromEd's own saves:
  - Each record has a 76-byte header: `id i16, time i16, primal i32, base i16, media i8, flags i8, pos 3f,
    half-size 3f, angles 3×i16, cur_face i16, grid 4f, grid orient 3×i16, grid on u8, num_faces u8, 8 bytes`.
  - Terrain brushes follow the header with `num_faces` × 10-byte faces (`tex i16, rot, scale 16, x, y`); other
    brush types have no face data.
  - Sizes are half-extents: DromEd's GUI shows 2× the stored value.
  - `media`: 0 solid, 1 air, 2 water, 3–5 other terrain operations (flood, evaporate, …), −1 light, −2 area,
    −3 object, −4 flow (`base` = flow group), −5 room (`primal` = room object id, `base` = room index).
  - `TILIST` holds one constant 12-byte record per terrain face; `BRHEAD` holds the current and next brush id.
  - Records written by our generator load, portalize (checked with `wr_dump`) and build.
- **Textures**: `add_family core_1` (etc.) fills `TXLIST`: a 12-byte header, 16-byte family names, then 20-byte
  entries (`token[1]` = family index + 1, then the name). The entry index is the face texture id. With texture −1
  the walls render as nothing in the game. Family `water` has `lava128`.
- **Rooms**: `brush_select <id>` + `brush_to_room 0` turns an air brush into a room brush inside the script.
- **DML through `dbmod_load`**: `Create` must run in the `//@pre` phase, with `+Link` in a second file loaded
  afterwards. Otherwise the `Link` to the new object is silently dropped, and the player spawns at (0, 0, 0)
  and falls ("Mission Failed!").
- **FMs in Thief2MP**: `fm_path .\FMs` + `fm <name>` in `cam_mod.ini` load `FMs\<name>\miss1.mis` through the
  harness's normal "mission 1" clicks. A test FM with stock `MISS2.MIS` spawned at that mission's `Player Start`
  (−84.52, −95.52). No loadout screen came up.
- **End to end**: generated room + pillar, `Marker` "StartingPoint" (`VictoryCheck`, `PlayerFactory` → `Garrett`)
  at (0, −20, 3) → DromEd script (`portalize`, `dbmod_load`, `optimize`, `relight_level`, `rooms_compile`,
  `ai_build_path_database`, `save_mission`) → host lane FM. The player spawns at (0.000, −20.000, 3.000), standing,
  and the textured room renders (dim at `ambient 100 100 100`).
- Relation (link flavor) numbers are per file: the mission's `Relations` chunk, not the gamesys's. The editor
  `DARK.GAM` also carries stale concrete links (obj 2 → Garrett `PlayerFactory`).

Derived: the player's centre is placed at the start marker's z (3.0 above a floor at z 0 here).

Unknown at the spike: whether `missflag.str`/`goals.str` in the FM are honoured, and whether clients load the FM in
MP. Both were checked with the real test mission: see the next section.

## Test missions: build and results (2026-12-09)

The test FM `t2mpfix_test` is generated from `tools/testmap/spec.py` by `gen.py` (brushes, DML, DromEd build script,
`missflag.str`, `goals.str`, `zones.json`, `docs/TESTMAP.md`) and built by `tools/testmap/build.sh` in the `dromed` lane
(~20 s for both missions; `gen.py --check` then checks every spec object, link and script module in the saved missions,
and since 2026-12-09 brushes, positions, headings and key properties). The built `.mis` files stay in the workspace
(`local/testmap/`), never in this repo. Mission 1 holds one zone per feature (hub H, doors D, stairs and drops SF,
mantle M, crawlspace C, ladder and rope LR, pool W, lava V, lifts E, platform and teleport PT, AI A, items I, exit X);
mission 2 is one room with an exit. The coordinates and expectations are in [TESTMAP.md](TESTMAP.md).
`tools/qa/testmap.py` places the local player on each target through the QA channel and judges the telemetry `L` rows;
`tools/qa/testmap.sh` runs everything (offline tests, build check, mission 1 → 2 → campaign end, lava with `damage_fix`
0 and 1) and restores the host lane.
All runs below: Thief2MP 1.29, `dinput.dll` `817cbee6…`, stock mode (no avatar fixes), one Windows PC.

Observed, building with DromEd 1.29:
- **A bare DML `+Link a b "Rel"` line (no `{ }` block) swallows the next statement.** In our link file it ate the
  first `TPath` link and no later link was saved. The lifts then had no path, and `ai_build_path_database` asserted
  "Moving terrain … didn't generate any cells!" (`aipathdb.cpp` line 4090). Probes, one link per file: block then bare
  keeps both; bare then anything loses the second. With a block on every link (an empty `{` `}` when there is no
  data) all links land, `TPathNext` included. The spike's "a `Link` in the `@post` phase is silently dropped" may be
  the same bug (not rechecked).
- **An object named like an archetype is not created.** `Create Wood4x8 "door1"` makes nothing, silently: `Door1`
  is an archetype, and names compare without case. Also `key1` (`Key1`) and `servant`. Renamed (`tm_door`, `tm_key`,
  `tm_servant`), all are created, the door in a 4.2 × 8.2 doorway too.
- **Without `script_load convict` and `script_load gen` no script runs**: the `ScrModules` chunk was empty, so doors,
  buttons, triggers, the teleport and the exit did nothing (moving terrain still cycled). Every LG mission loads
  convict, 13 of 15 also gen. The build script loads both; DromEd saves them as `convict.osm`, `gen.osm`.
- `PhysRope` is stored as {Length, ?, Desired Length}: DML `"Desired Length"` fills the third dword and `"Length"`
  the first. With both 30 (the archetype's default) the rope hangs and climbs.
- DromEd asserts are modal (the build script times out), but `DromEd.log` records them (`: Assertion Failure: …`).
- Builds are not byte-reproducible: two builds have the same sizes and differ only in the `AIPATH`, `BRHEAD`,
  `CRET_SYSTEM`, `PHYS_SYSTEM` and `SCRIPTSTATE` chunks. Compare contents, not hashes.
- A DML `"Heading"` is hex: `4000` = 90°.

Observed in game (host lane, the full build; result JSONs in `tools/qa/results/testmap_20261209_*`):
- The player spawns at (0, −20, 3.002). Ambient 160 plus one light per room: every zone well lit.
- `testmap.sh`: **mission 1 58/58 targets, mission 2 2/2, lava 0 and 1 PASS.** Per zone:
  - doorways 2.9 and 3.9 wide: walked through; the door (frob = `use_item 1`, `use_item 0`) blocks when closed,
    opens, is walked through;
  - stairs rise 1 run 2 climbed (rise 2 stopped the player); drops of 12 and 30 land (30 takes most of the health);
  - mantles 2, 3, 4.5 with a 400 ms jump, 6 with a 1500 ms jump hold, 8 with a held jump; 10 never;
  - crawlspace 5 high: a standing player stops at the lintel (x −94.81 = lintel − radius), a crouched one gets in;
  - pool: placed in it, run off the edge into it (z −7.95), swim out up the steps with jump held;
  - ladder: jump on, then climb with the view pitched up (rose 18.02, onto the 18-high ledge); rope: jump on, climb
    with the view pitched up (peak 16.47), `jump` lets go;
  - lift E1 (cycles by itself): carried 8.0 while on it for 21 s; lift E2 (button): rose 24.0 after frobbing the
    button from the lift;
  - horizontal platform: carried 29.1 while on it for 21.7 s (z 3.96 throughout); teleport pad: arrived within 0.05
    of the destination;
  - lava: with `damage_fix=0` no damage lines and full health; with `damage_fix=1` three "local-only damage" lines
    (culprit = the lava flow object) and the player dies;
  - AI patrol, items, body: screenshots only.
- **Mission change**: the exit trigger completes the goal → debrief → Continue → mission 2 at its start, no briefing;
  mission 2's exit → debrief → Continue → the main menu. The FM's `missflag.str` (`miss_1`, `miss_2`:
  `no_briefing,no_loadout`, plus `end` on mission 2; no `miss_1_next`, mission 2 follows by default) is honoured. The
  debrief's goal line is empty (a checked box, no text), with LF and CRLF `goals.str` alike.
- After a mission ends the sim time freezes, but `L` rows keep coming (on the debrief, even in the main menu);
  `testmap.py` detects the end that way.
- **Placing a player inside a trigger does not fire it**: the teleport pad and the exits must be walked into.
- **Once per game run**: the teleport fires on the first walk-on only, and E2 stays at the top (it has no top
  button). `testmap.sh` runs those zones once per game run.
- **A ladder climbs only while the view is pitched up.** With a level view the player attaches (heartbeat mode 3)
  and hangs. LG's own ladder (MISS2 obj 513) behaves the same. `+lookup` is a held key: a second `+lookup` does
  nothing until `-lookup`. At the top, levelling the view with forward held steps onto the ledge; `jump` lets go and
  pushes the player off. Heartbeat modes seen: 0 on foot, 3 on a ladder or rope, 6 jumping.
- The moving platform shoves a player standing on the floor beside its path along with it (x −71 → −55 in 7.6 s at
  z 3.00), so a moved distance alone doesn't prove a ride; the judge also checks the height.
- Bot input: `bind jump` alone toggles a held jump (use `jump 1` / `jump 0`); at speeds 1–2 the player stops at a
  ledge edge (speed 4 walks off); `place` ignores collision, keeps the facing and does not move a player on a rope;
  frob hits only the object in the view centre.
- **A real mouse pointer resting over a game window turns that player continuously** (QA on). The pointer at
  (469, 326) inside the window turned the view; outside the window the view held still for 5 s. `testmap.py` parks
  the pointer in the bottom-right screen corner (`lanes.park_cursor()`).
- `T2MPFix_tel.csv` is flushed every 120 frames, so a read right after a QA command can be truncated. `testmap.py`
  starts each batch with a unique mark and waits until the batch's own `qa status` row is in the file.
- **Multiplayer**: with `FM=t2mpfix_test` in `lanes.py setup`, host and client1 both load the FM and **both spawn
  at (0, −20, 3.002)**, stacked on the one start point, and see each other. `testmap.py --lane client1 --zones
  H,D,SF,C,M` on the client: 39/39 PASS (stairs, drops, mantles, crawlspace), and the host's `R` row followed the
  client. `FM=t2mpfix_test players.sh 8 client8`: PASS (8 play in the FM hub, the 9th is kept out). `regress.sh`
  without an FM afterwards: ALL PASS (stock p95 6.67 max 8.67; all fixes max 0.13).

Derived:
- Player model (exe bytes at `0x548f10`): submodel z +1.8 / −3.0 / −0.6 / −2.6 / −2.2, radius 1.2 → standing height
  6.0, width 2.4; crouched height ~3.97 (matches the crawlspace result). Eye ≈ centre + 2.6 (from screenshots).
- The ladder report's data difference (our `PHYS_SYSTEM` stores per-face offsets 0.125/0.749/8.99, LG's
  0.25/0.75/9) is harmless: our ladder climbs with it.
- Stored `PhysAttr` order (decompile `0x540980`): gravity % 0, mass 4, density 8, elasticity 0xc, friction 0x10,
  COG 0x14, rotation axes 0x20, rest axes 0x24, **climbable sides 0x28** (copied to the OBB's climbable mask at
  +0x20c), flags 0x2c (bit 0 = edge trigger), pore size 0x30. `dump_props_full` lists the fields in a different order.
- With QA on, the window subclass makes the game act as if focused, so its mouse look reads the real pointer.

Unknown:
- Why the debrief's goal text is empty.
- Why the teleport and E2 work only once per game run, and which player a `TeleportTrap` moves in MP.
- The `TPath` "Path Limit" field.
- Not run yet: the lifts, platform, ladder, rope, pool, teleport or exit on a client; more than one player on a lift
  or the platform; goal completion by a client; and **how T2MPFix's remote avatars do on them** (no `path_dev`
  measurement on the test FM yet). Several players all spawn on the one start point.

## Test-FM judges and harness made honest (2026-12-09)

What changed (`tools/qa/testmap.py`, `testmap.sh`, `lanes.py`, `tools/testmap/gen.py`; unit tests in
`tools/testmap/test_testmap.py` and `tools/qa/test_lanes.py`):
- **Swim** needs the player's own heartbeat mode 2 (swimming) at the end, not just z below the surface: a dry basin
  floor passed before.
- **Lava with `damage_fix=0`** needs the player alive at the end (no death heartbeat, sim time running) and in the lava
  the whole time; with `damage_fix=1`, damage lines and death. Before, the 0 case could not fail (the hook isn't
  installed, so "0 damage lines" always held).
- **"Stay short"** gates need the player to come within 3 units of the gate (the bot really pushed), and "must not
  climb" needs a jump of at least 1: a bot that never moved passed both.
- An empty or unknown zone list FAILs (`--zones D` used to print ALL PASS for mission 2 and lava); a batch whose
  telemetry never arrives FAILs its target instead of judging partial rows.
- `gen.py --check` also compares every spec brush (medium, box, flow group; extra non-room brushes), object positions
  and headings, and FlowGroup, AI_Patrol, TrapQVar, Light brightness, PhysDims size, PhysRope lengths and Scripts.
- `lanes.py setup` first moves the lane's `T2MPFix.log`, telemetry, `crash.dmp` and `qa_status.txt` into
  `tools/qa/results/lanes/<time>_<lane>/` with a `meta.json`. Every result JSON (testmap, run_ab/regress
  `summary.json`) records lane, mode, ini, `dinput.dll` SHA-256, FM name, the FM's SHA-256 over the files its
  `SHA256SUMS` lists (the game writes `startmis.sav` into the lane's FM folder, Observed, so a whole-folder hash
  changed with every run; such files are listed as `fm_extra_files`), repo commit.
- `testmap.sh`: the game runs ignore the caller's FM/DAMAGE/MAXP/STEER/NETSIM, check that the lane's FM hash equals the
  checked build, look for crash dumps (also ones kept later), restore the host lane without the caller's environment
  and check it (no `FMs/`, no active `fm` line). Options go to the mission-1 run only.

Observed (host lane, `817cbee6…`, stock mode; results `tools/qa/results/testmap_20261209_11*.json`, evidence in
`results/lanes/`):
- Heartbeat modes: 0 standing, 1 crouched, **2 swimming**, 3 on a ladder or rope, 6 jumping, **7 dead**, 10 while
  mantling (ledges 3 to 8). Derived: 0–7 fit the Dark player modes stand, crouch, swim, climb, body carry, slide, jump,
  dead; 10 is outside that list (Unknown).
- In the lava with `damage_fix=1` the player dies about 2 s in (death heartbeat mode 7), the body bobs up to z 0.8
  above the lava surface, sinks to z −2.79, and the sim time stops. The first run of the new judge failed on that bob;
  it now judges "in the lava" only until the death heartbeat.
- Mutation twins, each FAILed as it must: lava judged as `damage_fix=0` on a `damage_fix=1` lane (died, +3 lines); lava
  judged as 1 on a 0 lane (alive, +0 lines); zone W on a build without the pool's water (`TESTMAP_MUTANT=dry_pool`):
  both swim targets FAIL with mode 0 at z −7.99 (the old z-only judge passed them), and `gen.py --check` of that build
  against the normal spec lists 16 problems.
- Margins over three full runs: the closed door stops 2.33 short of its gate (NEAR 3.0), the standing crawl 1.48–1.69;
  the 10-high ledge jump peaks 2.35–2.38 above the start (PUSH_PEAK 1.0).
- **`testmap.sh` ALL PASS with the new judges** (11:39–11:42, and again 12:40–12:43 with the final code): mission 1
  58/58, mission 2 2/2, lava `damage_fix=0` (alive, +0 lines) and 1 (death heartbeat, +3 lines), restore checked, no
  crash dump. Swim targets: mode 2 at z −6.00 and −7.95. Offline: `test_testmap.py` 35 OK, `test_lanes.py` 4 OK,
  `test_analyze.py` ALL OK, `make -C mod test`.
- Not changed (findings for later): mission 2's start lies inside the mission-1 hub (the exit judge still catches a
  failed change: it needs the debrief and the start within 1); mantles 2 and 3 can be reached by a plain jump; zones
  A and I only check standing; `players.sh` and `lava.sh` don't check crash dumps; `results/lanes/` is never pruned.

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

## Lift telemetry: lift desync vs avatar error (2026-12-09, `bcb83888…`, refine item 3b)

QA-only DLL change (`main.c`, `engine.h`; no fix's behaviour changed): telemetry rows got columns at the end (old
readers take the front ones):
- `L,t,sim,obj,x,y,z,relobj,rx,ry,rz`: the moving terrain under the local player at its last send decision (the
  decide writes it to the send buffer at +0x22, `HB_RELOBJ`, 0 = none) and that object's world position (position
  table, what the steer adds in `0x553340`);
- `S,…,mode,relobj,rx,ry,rz,vx,vy,vz`: the sent heartbeat's relobj, its world position, the heartbeat velocity;
- `H,…,mode,relobj,vx,vy,vz`: the received info block's relobj (`RG_INFO_RELOBJ` 0x2e) and velocity;
- `R,…,fallback,relobj,rx,ry,rz`: the ghost's relobj (`RG_RELOBJ` 0x58) and the receiver's position of it.

`analyze.py` (docstring "lift_*"; tests `r` in test_analyze.py) on the receiver's frames whose ghost is relative to a
lift: `lift_desync` (the receiver's lift − the sender's same lift at the same moment), `lift_shift_ms` (the best time
shift between the two, fitted while the lift moves), `path_dev_rel` (path_dev in each machine's lift frame), split into
`target_dev_rel` (the steering target R.target against the rider's relative path) and `aim_err_rel` (avatar − its own
lift − R.target), all against the nominal AvatarZOffset; `hb_rel_vz_max`. `fm_table.py` prints a lift table.

Runs (`tools/qa/fm_remote.sh stock fixed`, ZONES=E,PT, twice: `tools/qa/results/20261209_140145_fm_{stock,fixed}`,
`20261209_140829_fm_{stock,fixed}`, table `20261209_item3b_fm_table.md`; all local targets PASS, no crash dump):

| target | mode (run 1; 2) | lift desync p50/max | shift ms | path_dev max | path_dev_rel max | target_dev_rel p95 | aim_err_rel max |
|---|---|---|---|---|---|---|---|
| E1 ride (lift 27) | stock | 0.10/0.32; 0.08/0.24 | 100; 75 | 8.68; 11.29 | 8.68; 11.29 | 0.02; 0.02 | 8.68; 11.29 |
| E1 ride | fixed | 0.09/0.28; 0.17/0.34 | 100; 100 | 11.10; 10.57 | 11.10; 10.57 | 0.02; 0.02 | 11.10; 10.57 |
| E2 up (lift 30) | stock | 0.09/0.19; 0.08/0.14 | 50; 25 | 7.85; 7.74 | 7.85; 7.74 | 0.04; 0.04 | 7.85; 7.74 |
| E2 up | fixed | 0.09/0.19; 0.08/0.21 | 25; 50 | 7.63; 7.73 | 7.63; 7.73 | 0.04; 0.04 | 7.63; 7.73 |
| PT platform (35) | stock | 0.88/1.05; 0.69/0.84 | 400; 325 | 0.00; 0.01 | 1.05; 1.05 | 0.00; 0.00 | 1.85; 1.78 |
| PT platform | fixed | 0.83/0.97; 0.97/1.17 | 400; 450 | 0.69; 0.58 | 1.04; 1.05 | 0.00; 0.00 | 1.15; 1.05 |

Observed:
- The lift object ids are the same on both machines (27, 30, 35), and the rider's S position equals L − its lift's
  position within 0.02 (Position and the physics model agree for the player).
- **The vertical lifts run nearly in phase** (desync p50 ≤ 0.17, max ≤ 0.34, shift 25–100 ms). **The platform runs
  325–450 ms apart** (desync ~0.7–1.0 at its ~2.1 u/s). Item 3's "0.85–2.0 s out of phase" was the avatar's track,
  which adds the trail below.
- **The steering target is right on every lift** (target_dev_rel p95 ≤ 0.04): R.target holds the rider's relative
  height (4.87 = 3.46 + 1.41) for the whole ride. The heartbeat velocity is not what moves the avatar: the first
  heartbeat when a lift starts carries the lift's speed (vz 3.0 on E1, 4.0 on E2, flags 0x418), the next one 0.1 s
  later 0 (0x1419), and the target doesn't move.
- **The overshoot is the avatar leaving its own target on the receiver** (aim_err_rel = path_dev_rel): while the
  receiver's lift moves, the avatar's height above that lift changes by 0.91 u/s in the lift's direction, on E1
  (~2 u/s) and E2 (~3 u/s) alike, in stock and fixed; when the lift stops it stays where it is. No warp (R flags 0x3
  only; the error stays under the 12-unit warp distance). E1 rel height 8.3 → 12.1 → 8.3 per cycle (the displayed
  swing 11.8 for the lift's 8.0); E2 0.27 → 7.9 over the ride, the avatar then hangs ~7.8 above the rider.
- **The platform avatar trails its target by a constant ~1.04** in the direction of travel (both directions), stock and
  fixed. Derived: the steer's standing velocity d·2.0 is a spring with gain 2/s; at the platform's 2.1 u/s it settles
  at 2.1/2 = 1.05 behind.
- E2 overshot in all 4 runs here. An A/B with the previous DLL (`817cbee6…`, stock, zones E only, twice:
  `20261209_143933_fm_stock`, `144125_fm_stock`) overshot as well (E2 rest error 7.77/7.80, E1 9.89/11.36), so the new
  DLL is not the cause. Item 3's good E2 runs (0.20–0.40) all came from full-zone runs; with zones E(,PT) only, E2
  overshot in 8 of 8 runs.
- In those E-only runs the run-level offset fit reads z 7.5/8.4 (the lift frames dominate and a vertical lag explains
  them), so their world path_dev is not trustworthy; the lift metrics use the nominal 1.41 and are not affected.
- `regress.sh` with `bcb83888…`: run 1 FAILED one bar: fixed at 150±75 ms/10 % path_dev max 0.683 (one frame of
  6750, p95 0.007, 0 frames > 1, 0 jumps; recv_fix extrapolated ~55 ms along a stale sideways velocity, mode 1, on a
  straight path, then snapped back; the fix code is unchanged, earlier runs 0.12–0.29). Run 2 ALL PASS: stock p95 6.78
  max 8.29; fixed 0.126, 0.129 (60±30/2 %), 0.214 (150±75/10 %); send_fix only 8.15; steer_fix only 3.90; mixed 3.04.
- **recv_fix only now reads like stock: max 7.28 and 7.40** (2026-11-26: 2.99; 2026-12-09 morning: 3.02). That mode
  hooks the steer with steer_fix off, so the engine's unwritten stack floats (`0x553f07`) decide the branch, and the new
  telemetry code in `hk_steer` leaves other values there (Derived; the lesson below). Its bars (hb/s < 3, no
  interpolation) pass.

Derived: lift desync is not what makes the remote avatar wrong on lifts. The receiver's avatar is not held to its
lift: standing (mode 0) it gets the steer's d·2.0 velocity, which leaves it behind on the platform and does not stop
a vertical drift (cause of the 0.91 u/s Unknown: the physics contact with the moving terrain, `0x51b7f0`/`0x51b950` on a
relobj change, or gravity being off for a remote avatar are candidates). Mode comparisons on lifts can now use
path_dev_rel; plain path_dev stays valid where the desync is small (vertical lifts).

Unknown: where the 0.91 u/s comes from and why it doesn't scale with the lift's speed; why E2 behaves with all zones
run first; why the platform runs 325–450 ms apart and the vertical lifts don't.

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

## Sender classification by seq rate (2026-12-09, `8c1810c6…`, refine item 5)

Before: recv_fix interpolated a sender once it had counted ≥ 18 received snapshots in 1.5 s, judged only while the
newest heartbeat said |vel| ≥ 1, and flipped it back to stock at ≤ 4 snapshots in 1.5 s (with 1.5 s of history).
Three faults, all Observed in stored telemetry:
- **Every walk start after a stand of more than 1.5 s flipped a send_fix sender to stock** for 0.9–1.3 s (the first
  moving heartbeat found ≤ 4 snapshots in the last 1.5 s): 4 times per regress run (`20261209_153608_fixed`: stock
  21055–21945, 30075–30950, 51068–51954, 60076–60956 ms; 318–412 stock frames per fixed run with `ee19faa3…`), and the
  ladder's 0.6 s after a place (item 3's explanation, the ring reset, was wrong).
- A rider standing on a moving lift sends ~18/s with velocity 0 relative to the lift, so it was never judged: 4–10 s of
  stock steering on E1 and the platform (item 4).
- Counting received snapshots mixes in loss and same-frame collapse: 11.6 received/s at 150±75 ms / 10 % against
  the 12/s bar, while the sender sent 16.4/s.

Change (`mod/src/sender_class.h`, pure; `fix_recv.c` uses it; tests `mod/tests/test_class.c`): the evidence is the
sender's seq, which goes up by 1 per send (`0x554d40`) and of which the receiver keeps the newest (`0x5539d0`), so the
seq advance counts the sends, the lost ones included.
- **Fast:** over the newest run of heartbeats (no receive gap > 500 ms, at most 2 s back) the seq advanced ≥ 8 at
  ≥ 11/s with 100 ms added to the time (jitter and a receiver frame at both ends). No motion gate.
- **Slow:** the gaps between consecutive seqs (Δseq = 1) that start at a heartbeat with |vel| ≥ 1 add up to ≥ 1 s
  within the last 2 s at ≤ 3 sends/s. Gaps after a heartbeat at rest, or with a lost seq (a lost "stopped" heartbeat
  followed by a stand), are no evidence.
- **Reset:** a seq that goes back, or jumps more than 64 and faster than 100/s, is a new ghost: history and class
  start over.
- A log line per remote player when the class flips (`recv_fix: player 999 fast (17.7 sends/s over 451 ms, seq 9)`),
  counters on the exit line.
- Stock's regular minimum interval is 100 ms (`0x55543c`), so ~10/s at most while something changes every frame; mode
  changes and some state flags send past it (bursts of 2.5–11 ms gaps in stored stock runs). Stored stock runs reached
  7 seq steps in 1 s. send_fix sends every 50 ms rounded up to whole frames: 20/s at 60 fps (16–20 measured), 16.7/s
  at 33, 12.5/s at 25, 11/s at 22 fps.

Offline (Observed): `make -C mod test` (class: simulated streams at 22/25/33/60 fps, 0/10/20/30 % loss, localhost and
150±75 ms, stock sparse and every-100-ms streams at 60/144 fps, a lift rider, u16 wrap, resets, exact thresholds).
Simulated, 5 seeds per cell: the new rule is fast after 0.42–0.61 s at 60 and 33 fps, 0.65–1.02 s at 25 fps, at every
loss; never slow. The old rule: 6 slow flips per 60 s walker (one per stand), at 25 fps with 20–30 % loss fast after
9–28 s or never. 22 fps (11/s) is not recognised on localhost (a known limit: too close to stock's 10/s for the
margin). Replayed over every stored receiver log (H rows, `tools/qa/results/2026*`): no stock, recv_only, steer_only or
mixed sender ever fast; no send_fix sender ever slow; fast 0.41–0.70 s after the first heartbeat. An independent review
(`local/` report) confirmed that; its findings: the "at most 10/s" claim ignored the mode-change bursts (a stock player
who turns all the time and jumps every 0.6–0.7 s passes the fast rule in simulation, the old rule too; the slow rule
takes them back within ~2.5 s of walking straight: now a test), and 8 of 51 mutants survived (four tests added; the
`0x8000` boundary is equivalent).

In game (Observed, DLL `8c1810c6…`, twin = the previous DLL `ee19faa3…` swapped into `mod/build` and back):

| run | DLL | frames interpolated | path_dev p95/max | other |
|---|---|---|---|---|
| regress fixed localhost | `8c1810c6` | 6767/6767 | 0.003/0.080 | fast 0.43 s after the first heartbeat |
| | `ee19faa3` (session 5) | 6452/6770 | –/0.133 | |
| regress fixed 60±30 / 2 % | `8c1810c6` | 6882/6882 | 0.003/0.122 | |
| | `ee19faa3` (session 5) | 6435/6764 | –/0.101 | |
| regress fixed 150±75 / 10 % | `8c1810c6` | 6749/6749 | 0.007/0.222 | 11.4 hb/s received |
| | `ee19faa3` (session 5) | 6439/6851 | –/0.187 | |
| fixed 150±75 / 20 % | `8c1810c6` | 6749/6749 | 0.009/0.653 | fast after 0.58 s; 205 extrapolated, 570 held frames; 0 > 1, 0 jumps |
| | `ee19faa3` | 6440/6872 | 0.009/0.355 | 4 flips to stock |
| sender capped at 25 fps (measured 24.3 fps, 12.2 sends/s) | `8c1810c6` | 6480/6480 | 0.005/0.187 | fast after 0.90 s |
| | `ee19faa3` | 5977/6451 | 0.005/0.184 | 4 flips to stock |

The 25 fps sender: `framerate_cap 25.0` in the mover's `cam_ext.cfg` (NewDark: a software limiter that works with
`single_display_mode`, which the lanes use; their value is 100). At 24.3 fps the old rule's 12/s bar is reached too
(12.2/s); its miss here is the walk-start flips. Path_dev barely shows those stock seconds on the regress walker
(straight walking: stock steering is right there for ~1 s); on the lifts it does:

| lift window (`ZONES=E,PT fm_remote.sh fixed`) | DLL | interpolated | first interpolated frame after the mark | aim_err_rel p95/max | path_dev p95/max |
|---|---|---|---|---|---|
| E1 | `8c1810c6` run 1; 2 | 100 %; 100 % | 4 ms; 0 ms | 0.00/0.00; 0.00/0.00 | 0.02/0.02; 0.01/0.01 |
| E1 | `ee19faa3` twin; session 5 ×2 | 80.6 %; 81.6 %, 50.9 % | 3993 ms; 3985, 10185 ms | 9.23/10.14; 9.10/10.07, 9.93/9.93 | 8.90/10.03 |
| E2 | `8c1810c6` run 1; 2 | 100 %; 100 % | 6 ms; 5 ms | 0.00/0.00 | 0.00/0.00 |
| E2 | `ee19faa3` twin; session 5 ×2 | 64.9 %; 55.2 %, 57.3 % | 1 ms; 7, 8 ms | 0.00/0.00 (stock frames off the lift) | 0.00/0.00 |
| PT platform | `8c1810c6` run 1; 2 | 100 %; 100 % | 9 ms; 0 ms | 0.00/0.00 | 0.00/0.00 |
| PT platform | `ee19faa3` twin; session 5 ×2 | 100 %; 71.2 %, 72.4 % | 8 ms; 6181, 5947 ms | 0.00/0.00; 1.03/1.05 | 0.00/0.00 |

(Per-window numbers from `local/refine/lift_windows_item5.py`, R rows split by R.fixed; aim_err_rel and path_dev from
fm_table. Runs `tools/qa/results/20261209_183255_fm_fixed`, `183547_fm_fixed`, twin `183858_fm_fixed`; regress
`20261209_180909…182536`; 20 % `182757_fixed_client1_net150-75-20-7`, twin `184407…`; 25 fps
`183026_fixed_client1_fps25`, twin `184149_fixed_client1_fps25_twin_ee19faa3`.) In the twin the platform was fine
because the class was already fast from E2 and nobody stood still before it.

`regress.sh` with `8c1810c6…`: **ALL PASS** first run: stock p95 6.47 max 7.55; fixed 0.080 (0.122 at 60±30/2 %,
0.222 at 150±75/10 %); send_fix only 8.34; recv_fix only 7.73 (stack-leftover branch, as since session 4); steer_fix
only 3.64; mixed 3.02, fixed frames 0 (the stock mover was never classified fast). No crash dump.

Left (Derived/Unknown): a sender below ~23 fps keeps stock steering; a sender stall of ≥ 1.75 s while moving (alt-tab
with QA off) flips slow until it sends again (~0.45 s); the class slots (`rs[16]`) are still never freed (item 11).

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
- On the test FM (`ZONES=LR,W,C fm_remote.sh stock fixed`, `20261209_195313_fm_{stock,fixed}`, table
  `20261209_195313_fm_table.md`): climb (3), swim (2), crouch (1) and jump (6) reach the avatar in both modes, 0
  missed, 0 mismatch frames, mode lag 12–22 ms; facing error ≤ 0.4° (the FM bots never turn). All local targets PASS.

## The avatar comes to rest correctly (2026-12-09, `1a7a42b2…`, refine item 7)

The claim (independent review F5): send_fix sends one final "stopped" heartbeat; when it is lost, the avatar rests
off its place (0.63 measured at 150±75 ms / 10 %) or faces the wrong way until stock's 30 s keep-alive.

Measured first (DLL `818c8ea1…`, a new bot `tools/qa/bots/stopper.txt`: six short moves per 18 s loop, each followed
by 2.5 s standing; `BOT=stopper NETSIM=150,75,<loss>,7 run_ab.sh 180 fixed`; analyze.py now reports per stop:
`rest_stops`, `rest_stops_off` (median rest_err > 0.1), `rest_stop_err_max`, and the same for the heading):
- Observed: the player slows down over ~150 ms and send_fix sends each slower step (e.g. 3.85, 3.14, 1.44, 0 u/s), so
  losing only the final heartbeat leaves the avatar 0.01–0.14 off (the extrapolated last-but-one); the last two lost:
  0.24. At 10 % loss the final heartbeat was lost at 3 of 42 stops (0.007, 0.027, 0.142), at 25 % at 5 of 41 (up to
  0.243). The avatar stays there for the whole rest. Heading at rest: worst stop 0.23° (turns slow down too).
- Observed: the 0.2–0.79 rests of the regress walker at 150±75 / 10 % (6 of 7 stored runs, always the same stop) are
  the bot running into a wall: velocity stays 5.48 u/s, the position doesn't change. The send (`0x554d40` →
  `0x554ac0`, disassembly `0x554af3..0x554b37`) then picks the facing-only message (`0xab9e28`) because velocity and
  position equal the last sent within 0.02 per axis (`0x68e9c0`, epsilon `0x81a3b0` = 0.02), and the receiver's
  handler `0x552780` fills position and velocity from its own current state (flags `0xc000` in H rows). Under netsim
  that fill happens at arrival, before older queued heartbeats are applied: 16 heartbeats in a row carried a position
  from 1 s earlier (a netsim artifact like the mode one; on a real network the fill is stale only if the last
  position message was lost).
- Derived: so a plain repeat at rest would carry no position either: it would go out facing-only.

Change (`send_rule.h`, `fix_send.c`; tests `test_send.c`, the stream simulator in `test_class.c`):
- After any activity (moved, moving, turned, lift) ends, the rest state is sent 4 more times, 300 ms apart (more than 3×
  the 50 ms interval, so recv_fix's `interp_push` treats the gaps as idle and they don't feed its jitter estimate).
  All five lost together: p^5 (0.1 % at 25 %). Cost: 4 heartbeats per stop.
- Every forced send carries the position: when the engine would send the facing only (`send_keep_pos()`), the
  ghost's last sent position (lg+0x10) is moved 1 unit off on x just before the send; `0x5556a0` calls `0x554d40`
  right after the decide, which reads it only in that test and then copies the new heartbeat over it (Observed in the
  disassembly; the review found no other caller or reader). Turning on the spot, pushing a wall and riding a lift
  standing now send position messages.
- The log's exit line counts the rest repeats and the sends made to carry the position.

Results (`1a7a42b2…`; the before runs are the mutation twin; bar: worst stop < 0.1):

| run | DLL | stops | off (> 0.1) | worst stop | rest_err p95/max | facing stops, off | sends/s | facing-only H rows |
|---|---|---|---|---|---|---|---|---|
| stopper 150±75/10 % | `818c8ea1` (`225013`) | 42 | 1 | 0.142 | 0.007/0.148 | 63, 0 | 4.6 | |
| stopper 150±75/10 % | `1a7a42b2` (`230537`) | 41 | 0 | 0.000 | 0.000/0.049 | 62, 0 | 5.9 | |
| stopper 150±75/25 % | `818c8ea1` (`230029`) | 41 | 2 | 0.243 | 0.041/0.244 | 62, 0 | 4.7 | 120 |
| stopper 150±75/25 % | `1a7a42b2` (`231000`) | 41 | 0 | 0.000 | 0.000/0.132 | 62, 0 | 5.9 | 1 |
| walker 150±75/10 % | 6 stored runs, `817cbee6`..`818c8ea1` | 7 each | 1 in 6 runs | 0.22–0.79 | | | | |
| walker 150±75/10 % | `1a7a42b2` (regress `232208`) | 7 | 0 | 0.012 | /0.045 | 4, 0 | 16.7 | |

`regress.sh` with `1a7a42b2…`: **ALL PASS** first run (`20261209_231507…233135`): stock p95 6.50 max 7.67; fixed 0.086
(0.099 at 60±30/2 %, 0.155 at 150±75/10 %), every frame interpolated; send_fix only 11.82; recv_fix only 7.84;
steer_fix only 3.61; mixed 3.04. Stock-steered modes rest off at 5–7 of 7 stops (0.33–0.64; stock steering, not
this fix). The netsim mode corruption is unchanged (mismatch 946 and 1302 frames; item 9).
Lifts (a standing rider now sends position messages): `ZONES=E,PT fm_remote.sh fixed` (`20261209_233619_fm_fixed`,
5/5 local targets PASS): E1, E2 and the platform aim_err_rel 0.00/0.00, 18.0–18.1 sends/s while the lift moves, every
lift frame interpolated (as session 6).
- Unknown/not covered: the mode. No message the repeats use carries it (the review, Derived); a lost mode change
  while standing still stays until the next full heartbeat. Item 9 first fixes netsim's own mode corruption.

## Normal quit and DLL lifetime (2026-12-10, `d87924d3…`, refine item 8)

The claim (independent review F4): no QA run ever quit normally (every harness ends in `taskkill /F`), and the exe
`FreeLibrary`s `dinput.dll` at exit while the hooks still lead into it.
- Observed (disassembly): `0x78b950` = `if (h) FreeLibrary(h)` for the handle `0x68a1e0` got from
  `LoadLibraryA("dinput.dll")`; it is an atexit handler (`push 0x78b950; call atexit` at `0x789e60`, a static
  initializer). The engine command `quit_game` (`0x42eb60`) and the menus (in-game menu Quit → main menu → Quit) end
  the game through it.
- Observed: WM_CLOSE (the window's close button, `taskkill` without `/F`) does nothing, in the main menu and in a
  mission: the window proc `0x6999d0` only sets a flag. Not a quit path.
- Observed: real mouse and keyboard input (SendInput) reaches the game while its window is the foreground window, so a
  QA-off game can be driven: `local/refine/quit_item8_real.ps1` (workspace) focused the window, pressed Esc and
  clicked through the lobby and the menus.

Measured with the old DLL `1a7a42b2…` (QA on): `quit_game` from the main menu and from a mission (host and client),
and the menu path: every game exited within 0.2–0.4 s (`quit_game`) or ~5 s (menus) with code 0, wrote the fixes'
exit counters and the `exit:` line, left no crash.dmp and no Application Error/WER event. The old exit line doesn't
say whether the DLL was unloaded, so the change logs it: the exit line now ends with `process exit (N hooks, pinned)`
(`DLL_PROCESS_DETACH` with `lpReserved != NULL`) or `UNSAFE: unloaded by FreeLibrary while hooks lead into it`
(`lpReserved == NULL` with hooks or the QA window subclass installed; `detach_note` in `fixes.h`, unit tested).
- Observed (twin `363b1358…` = the new code without the pin): every quit logged `UNSAFE` (7 entry points with QA on:
  5 ghost/damage hooks, PeekMessageA, the window subclass; 4 with the shipped ini: send_decide, steer, damage,
  PeekMessageA). The DLL was unmapped under live hooks at every normal quit. The processes still exited with code 0:
  nothing called a hook between the FreeLibrary and the end of the process.
- Derived (review, `local/refine/reports/` in the workspace): 143 static destructors run after `0x78b950`; none
  reaches a hooked engine function or a USER32 import by direct calls, 28 indirect calls unresolved. A latent risk
  (e.g. another thread in PeekMessageA during exit), not an observed crash.

Change (`main.c`): `pin_self()` pins the DLL (`GetModuleHandleExW(FROM_ADDRESS | PIN)`) once the exe is the 1.29 MP
one, before any hook; the exe's FreeLibrary is then a no-op and the detach comes at process exit. `shutdown_` clears
the log and telemetry pointers before closing them, so a hook running after the detach finds no file instead of a
closed one. Harness: `lanes.py quit_games` (`cmd quit_game`, client1 then host, reports `exit_state`); `run_ab.sh`
ends every run with it before the kill (so every regress run quits normally and its logs carry the exit counters;
telemetry now ends at the quit instead of the last flush); `regress.sh` bar: every run_ab log ends with `process exit`
(two per run).

Results with `d87924d3…` (`tools/qa/results/20261210_19*_quit_*`, driver `local/refine/quit_item8.py`; PASS = exit
code 0, no dump, no Windows event, exit line `process exit`, in the mission for mission runs):

| scenario | lanes | old `1a7a42b2` | twin, no pin | pinned |
|---|---|---|---|---|
| mission, `quit_game` (QA on) | client1, host | exit 0, clean | | PASS |
| mission, menus (QA clicks) | client1, host | exit 0, clean | UNSAFE ×2 | PASS |
| mission, shipped ini (QA off), real Esc + clicks | client1, host | | UNSAFE ×2 | PASS |
| main menu, Quit click (QA on) | host | exit 0, clean | UNSAFE | PASS |
| main menu, `quit_game` (QA on) | host | exit 0, clean | | PASS |
| main menu, shipped ini (QA off), real click | host, client1 | host: clean (code not recorded) | | PASS |

`regress.sh` with `d87924d3…`: **ALL PASS** (`20261210_191032…`): stock p95 6.54 max 7.62; fixed 0.074 (0.116 at
60±30/2 %, 0.195 at 150±75/10 %), every frame interpolated; send_fix only 8.35; recv_fix only 7.53; steer_fix only
3.01; mixed 3.04; normal quit 14/14 logs `process exit`. Again after the review's harness changes (`quit_games`
fails on a game that is already gone; the bar also needs two logs per run) (`20261210_192801…194223`): **ALL PASS**,
stock p95 7.07 max 7.85; fixed 0.049 (0.144, 0.136); send_fix only 7.93; recv_fix only 7.39; steer_fix only 2.97;
mixed 3.08; normal quit 14/14 (7 runs). Offline: `make -C mod test`, `test_lanes.py` (11), `test_analyze.py`,
`test_fm_table.py` all OK.
- Unknown: a quit while another player is still mid-session on a real network, alt-F4 style kills, and Windows'
  own handling of a crash at exit (WER may be off on other PCs).

## Lessons (candidates for playbook/lessons.md)

Sent to coop-anything `playbook/lessons.md`: `ret N` and `-mstackrealign` = 60, the hook that changes stock steering =
62 (61, the path-deviation metric, comes from the QA section), log each hop = 64, locked session = 65. The focus
one is already covered by lesson 23 and `playbook/methods.md`.

- `0x516c90` is `__stdcall` (`ret 4`) although Ghidra shows a plain one-argument function. Calling it as cdecl drifted
  ESP by 4 per call and crashed both games on the first in-mission frame. Check `ret N` of every engine function you
  call, not only the decompiler's signature.
- Hooks called from MSVC code get a 4-byte-aligned stack; clang/gcc for i686 assume 16 and emit `movapd` to the stack.
  Build hook DLLs with `-mstackrealign`. The fault shows up as an access violation at address 0xffffffff.
- Thief2MP pauses its whole loop on `WM_ACTIVATEAPP(FALSE)`, and only accepts injected mouse events while its window
  is *not* the foreground window. For two instances on one desktop: subclass the window, swallow deactivation, send a
  synthetic activate, and keep both windows in the background. Mouse coordinates are in a space scaled 1.28 from the
  800x600 client (menus are 640x480-based).
- When a stimulus "does nothing", log each hop (propagator -> sensor -> receptron -> effect -> damage model ->
  filters) on the live game before reading more decompile: here the decompile of the stimulator had "unreachable"
  blocks removed, and the real cause was a damage filter three layers further down.
- A hook in front of an engine function can change that function's behaviour without touching its data: the
  stock steer code reads stack slots it never writes, so what our hook left there decided whether avatars drift.
  Measure the stock control with nothing hooked in that call chain, and A/B a refactor's *stock* mode too.
  Seen again 2026-12-09 (refine item 3b): adding telemetry columns in `hk_steer` moved the recv_fix-only mode (steer
  hooked, steer_fix off) from path_dev max ~3 to ~7.3 in two regress runs; modes with steer_fix on were unchanged.
- A locked Windows session makes every visual or input test fail silently (D3D can't present); check `LogonUI` first.
- When an editor builds content from text, check the saved file, not the editor's silence: DromEd dropped a bare DML
  link line together with every later link, and an object whose name matched an archetype, without a message. A
  checker that reads the saved mission back (`gen.py --check`) found both.
- Before blaming generated content, run the same bot on the original game's content: our ladder "didn't climb", and
  neither did LG's, because the climb needs the view pitched up.

## Unknowns

- Remote players on elevators and moving platforms are measured (sections "Lift telemetry" and "send_fix on moving
  terrain": relative heartbeats are interpolated, not stock; v0.3's send_fix fell back to the stock rate there), so
  are ladders, rope arrows and swimming ("Remote avatars on the test FM"), and the avatar's heading and heartbeat mode
  ("Heading and mode telemetry"). Mantling, saves/loads, a session over
  the Internet (network impairment was only simulated in the DLL): the avatar quality is not measured. The test FM now has a zone with known coordinates for
  each, and the local player passes them all (see "Test missions: build and results").
- Mission changes and fan missions: the host goes mission 1 → 2 → campaign end in the test FM, and clients load the
  FM (2 and 8 players); a mission change with clients connected is not tested.

Resolved: player heartbeat rate and warp threshold (see "Derived"); several `Thief2MP.exe` instances run on one PC
(tested with 4).
