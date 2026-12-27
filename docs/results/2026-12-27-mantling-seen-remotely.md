# A mantling player's avatar no longer cuts the corner of the ledge (2026-12-27, refine item 3cb)

DLL `9e94ad8bed35755e…`; the one before it, the twin, `e028019a9ddff3e4…`. Labels: Observed, Derived, Unknown. Test mission, zone M (`ZONES=M fm_remote.sh`): the host mantles ledges 3, 4.5, 6 and 8 high, client1 watches. Run folders are under `tools/qa/results/` (not in git).

## What a mantle looks like (Observed, the host's own positions)
The engine moves the player in one-frame steps while the heartbeat mode is 10: from ledge 4.5 up first 1.9 / 3.4 / 5.4 up (0.4 on), 80–290 ms later 1.8 up, **one frame later 2.39 on**, onto the ledge, and ~390 ms later 0.8 up (standing up).
Until then the player drifts at most ~0.2 on at the wall. The heartbeat's velocity is the push of the legs (5.5) all the time.

## The ruler
analyze.py took a step > 3 for a teleport, so on ledges 6 and 8 an avatar on its way along the step was measured against the nearer end. A rise of up to 7.5 between two rows in mode 10 (at most 3 sideways) is path now. The six stored runs with this zone, measured again: ledge 6 1.43–1.69 → 0.85–0.98, ledge 8 2.23–2.55 → 0.01 or 0.84–0.92; the other ledges unchanged.
Eight stored runs without a mantle give identical results.

## The cause of the rest (Observed)
A heartbeat goes out every ~55 ms; the player is at the corner (up, not yet on) for one frame, 10–12 ms. In 32 mantles on localhost with the old rule:

| a heartbeat from the corner | mantles | path_dev max |
|---|---|---|
| received | 8 | ≤ 0.014 |
| none sent | 24 | 0.81–1.02 |

Without it recv_fix drew the straight line, through the ledge; the most that can be off is 1.8 × 2.39 / (1.8 + 2.39) = 1.03.

## The rule now (`mantle()` in `interp.c`)
From a snapshot in mode 10, a rise comes first and then the way over, at an even speed; straight as before if the level part is < 1, if it goes down, or if the next snapshot is a jump (that jump may have done the rise).

| path_dev max, ledges 3 / 4.5 / 6 / 8 | `e028019a` | `9e94ad8b` |
|---|---|---|
| localhost, 3 and 5 runs, the worst | 0.96 / 0.97 / 1.02 / 0.91 | **0.004 / 0.010 / 0.012 / 0.011** |
| 60 ± 30 ms / 2 %, one run | 0.99 / 0.96 / 0.77 / 1.00 | 0.003 / 0.027 / 0.009 / 0.029 |
| 150 ± 75 ms / 10 %, one run | 1.02 / 0.99 / 1.00 / 1.00 | 0.41 / 0.26 / 0.44 / 0.10 |
| stock, localhost and 150 ± 75 / 10 %, one run each | 5.7 / 7.3 / 8.4 / 4.4 and 6.2 / 14.1 / 7.7 / 4.4 | |

- The bar, set before: < 0.5 on all ledges in five runs. In 16 of those 20 mantles no heartbeat came from the corner. No crash dump, all quits normal, every local target passed. `regress.sh` on `9e94ad8b`: ALL PASS.
- **The same heartbeats through both versions** (offline replay): 0.99 → 0.05 and 1.00 → 0.05 at 60 ± 30 / 2 %, 1.53 → 0.44 and 1.02 → 0.45 at 150 ± 75 / 10 %. The avatar is frozen no more often.
- Simulated links up to 150 ± 75 ms / 20 % loss with batches, 12 recorded mantles (25 200 runs): mean of the largest deviation 0.76–0.95 → 0.02–0.24; one run worse, by 0.09.

## Limits
- What is left with loss (≤ 0.45): the first step's 0.4 on at the wall comes too late when one gap hides both steps (simulated).
- The avatar goes 4.2 units instead of 3.0 in the same ~55 ms, so its largest step in one frame is up to 0.6 bigger (simulated); the player's own is 2.4–5.4.
- A player who climbs stairs while still in mode 10 would be drawn up first (simulated, up to 1.4 worse). In all recorded mantles they stood still until the mode ended.
- Mantling onto a moving lift isn't tested in game; `path_dev_rel` still breaks at a step > 3 there.
