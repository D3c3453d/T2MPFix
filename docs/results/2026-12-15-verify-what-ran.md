# Verify what ran; baseline of `d87924d3…` on the test FM, lava and 8 players (2026-12-15, refine item 2b)

QA only: no DLL change. DLL `d87924d37eda7674…` (Thief2MPFix a672692) in every lane. Run folders are under `tools/qa/results/`
(not in git). Evidence labels: Observed (seen in a run or a test), Derived, Unknown.

## What the harness now checks
- `lanes.py setup` checks every argument, the bots and `NETSIM` (3 or 4 whole numbers, no spaces), `STEER`/`DAMAGE` (0|1) and
  `MAXP` (0..64) before it touches a lane, and exits 1 on any failure; `kill` returns False if a game survives; `launch`
  refuses a lane whose `T2MPFix.log` is left from an earlier run and returns False if a QA channel doesn't come up.
- `lanes.py check_ran` (after launch, same arguments and env as setup): each lane holds the ini setup writes and the DLL in
  `mod/build/`, and its log shows exactly the fixes that ini turns on (`active:`), every hook `MH_OK`, no signature mismatch,
  failed hook or missing bot, and the `netsim:` line with the ini's values (and an `MH_OK` recv_heartbeat hook) iff asked.
  The DLL is checked by its file: the log names no build (Derived: a failed copy is caught, a DLL swapped after launch is not).
- Netsim at work (`lanes.netsim_problems`, in `quit_games` and regress's `check_quits`): each net lane's exit line handled
  a heartbeat (delayed + dropped > 0) and the run's lanes delayed > 0 in all. Not "delayed > 0 per lane": a lane whose peer
  is idle without send_fix receives only its few spawn heartbeats, and loss can drop them all (review of this change).
- Crash dumps: `lanes.py crashes <marker>` finds run copies (`results/*/*_crash.dmp`) and dumps a retry's setup kept
  (`results/lanes/*/crash.dmp`); `KEEP=0` no longer deletes a crash.dmp. run_ab, regress, fm_remote, testmap, players and
  lava all fail on one. Retried session starts print `retry`; regress prints run_ab's FAIL and retry lines.
- `fm_remote.sh` takes `NETSIM` (both lanes; `meta.json`/`summary.json` record `netsim` per lane; folders `…_net<d-j-l>`)
  and ends each run with a normal quit (`quit.txt`), so its logs have exit lines.
- Tests: `test_lanes.py` 30 tests (19 → 30 this item). An independent review ran 69 mutants of the new code against the
  first version of the tests: 27 survived; the tests added after it target those that change behaviour.

## Twins (each must FAIL; all Observed)
| Twin | Result |
|---|---|
| `NETSIM=150,75 run_ab.sh 70 fixed` | `FAIL parse_netsim: … want delay_ms,jitter_ms,loss_pct[,seed]`, exit 1; `lanes.py setup` with it exits 1; both lanes' ini and DLL unchanged (SHA-256 before = after) |
| wrong DLL in client1 (another dinput.dll, a backup from an earlier diagnosis, copied in after setup), `launch` + `check_ran` | `client1: FAIL dinput.dll 72bcefc0d6ba962f != mod/build d87924d37eda7674; no T2MPFix.log`, exit 1 (its QA channel never came up either: `launch` exit 1) |
| failed DLL copy: client1's dinput.dll held open exclusively by another process, then `run_ab.sh 70 fixed` | setup: `PermissionError … client1/dinput.dll`; `FAIL fixed: lanes.py setup`, exit 1 (before: the run went on with the DLL left in the lane) |
| planted `results/lanes/29990101_000000_client1_planted/crash.dmp` during `run_ab.sh 70 fixed` (deleted afterwards) | `CRASH lanes/29990101_…/crash.dmp`, `FAIL crash dump(s) from this script's game runs`, exit 1; the run itself: both lanes "ran as asked", bars PASS |

`NETSIM=60,30,2 ZONES=D fm_remote.sh fixed` (`20261215_030502_fm_fixed_net60-30-2`): both lanes "ran as asked" with
`netsim: delay 60 ms, jitter +-30 ms, loss 2%, seed 1`; normal quit; exit lines `netsim delayed 492 dropped 9` (client1, the
observer) and `netsim delayed 2 dropped 0` (host: its peer is idle); 8/8 local targets PASS.

## Baseline of `d87924d3` (Observed)
- `MODE=fixed testmap.sh`: ALL PASS (76 PASS lines: offline tests, build check, mission 1 targets, exit to mission 2, campaign
  end, lava with damage_fix 0 and 1); each of its three game runs "ran as asked".
- `ZONES=D,SF,LR,W,E,PT,C,M fm_remote.sh fixed` (`20261215_032210_fm_fixed`): exit 0, 51/51 local targets PASS, both lanes
  ran as asked, normal quit. Per target window (host moving, client1's avatar of it, localhost):
  - doorways D, stairs SF, drops, ladder and rope LR, pool W: path_dev max ≤ 0.17, no jump, no freeze ≥ 200 ms, rest ≤ 0.05.
  - lifts: E1 18 sends/s while it moves, path_dev_rel 0.00/0.00 (path_dev 0.25/0.28 is the lift's own motion); E2 0.00;
    platform PT 18.2 sends/s, path_dev_rel 0.00 (path_dev 2.22/2.25, rest 3.15: lift frame, not a defect by the lift metrics).
  - **crawlspace C** (`tm_C_2`, crouched in): path_dev 0.42/0.42, rest 0.42, **13 fallback frames**, frozen_moving_pct 100:
    item 5c's defect, as on `818c8ea1` (where path_dev was 0.18, rest 0.43).
  - **mantles M** (first remote measurement): ledges 2.0, 4.5, 10.0 path_dev max ≤ 0.04; **3.0: 0.93, 6.0: 1.69, 8.0: 2.26**
    (p95 0.00; no jump > 3, no freeze ≥ 200; path_len_ratio 0.92 / 1.16 / 1.37; frozen_moving_pct ≤ 1.35; fallback 0). A short
    spike while the sender mantles; cause Unknown.
  - Every window: avatar_missing_ms 0, r_gap_max_ms ≤ 42 (the engine kept writing R rows at every FM distance seen here).
- `lava.sh 1`: PASS, "local-only damage … applied" 3 times, player at (80.0, 29.0, -5.6). `lava.sh 0`: PASS (applied 0,
  `damage_fix: off`) — this one can't FAIL on wrong lava behaviour (it counts a line only damage_fix=1 writes); testmap's lava
  judge is the real check and passed both ways above.
- `players.sh 8 client8`: PASS. 7108 MB free with 9 instances, 6476 MB in mission; every lane sees 7 remote players in each
  of the last 60 s; host `max_players: 8 players (cap field 4 -> 9)`; client8 kept out (`local_player 0`; can't tell a
  refusal from a dropped join click).

## regress.sh with the new checks (2026-12-15, Observed)
7 of 9 PASS; **SOME FAILED**: the stock control and recv_only FAIL one bar, `warnings == []`: the fitted avatar offset
`[-0.13, 0.41, 1.35]` / `[-0.13, 0.41, 1.36]`, |xy| 0.43 > the 0.4 band (analyze.py, item 1b). Both are stock-steered (no
send_fix on the mover, 1.3 hb/s); every other number of theirs is in its usual range (stock path_dev p95 6.40 max 7.57).
Earlier stock-steered runs (stock, send_only, recv_only, 2026-12-09…13, 16 runs) fit y 0.12–0.33, one 0.72 (`20261209_192606`);
a stock rerun right after gave y 0.29, no warning. So the band sits inside the run-to-run spread of stock-steered avatars:
a flaky bar, not a change of the build (the DLL, analyze.py and bars.py are unchanged; Derived). Fixed at localhost,
60±30/2 % and 150±75/10 %: PASS (path_dev max 0.082 / 0.128 / 0.103, every frame steered, avatar never missing);
send_only, steer_only, mixed PASS; normal quit PASS (7 runs, 14 logs and quit.txt); every lane "ran as asked"; no crash dump,
no retry.
