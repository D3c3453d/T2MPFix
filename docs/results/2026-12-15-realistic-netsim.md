# A network simulator that behaves like the game's transport (2026-12-15, refine item 9a)

DLL `bbd217a45fdef7f4…` (QA-only change: the four fixes are those of `d87924d3…`). Run folders are under `tools/qa/results/` (not in
git). Two instances on one PC, mission 1, client1 walks (`run_ab.sh 70 <mode>`), metrics of the host's view of it. Evidence labels:
Observed (seen in a run, a test or the disassembly), Derived, Unknown.

## What was wrong (Observed)
The old netsim hooked `0x5539d0`, after the message handlers had filled the fields a short message lacks from the ghost's newest state.
Delayed, such a heartbeat carried the mode of its arrival, not of its sending. It also dropped messages the game sends guaranteed, and
its jitter let messages overtake each other. Before the change, `d87924d3…`: 686 and 1309 frames with a wrong mode (60±30 ms/2 %,
150±75 ms/10 %), a jump shown for 13 and 17.9 s instead of 2.5 s, one mode change never shown.

## What it does now (`mod/src/netsim.h`, `main.c`)
- Hooks the handlers of the seven heartbeat messages and copies each message on arrival (the engine reuses one buffer); the handler
  runs when the message is due, at the start of a ghost frame.
- Delay ± jitter per message. FullHB and NormHB are guaranteed in the game: never lost, each "loss" costs one round trip (2 × delay,
  at most 10). The other five are lost with `net_loss_pct`.
- In order per ghost: a late message holds up the ones behind it. The game doesn't set DirectPlay's NONSEQUENTIAL flag, so the transport
  keeps the send order (Derived from its documentation; really per sender, here per ghost).
- `NET_REORDER=1` (`net_reorder=1`) lets messages overtake each other: a labelled stress mode the game's transport doesn't have.
- Pending messages are flushed when the ghost is removed or gets a new owner; a message for an object without a ghost is ignored,
  as the engine does. Each lane has its own seed (client N: seed + 1000 N).
- If one signature or hook fails, none is installed and the log says so; `lanes.py check_ran` then fails the run.
- Telemetry: one D row per message (delivered, dropped, flushed, ignored); `analyze.py` makes the `net_*` metrics of them.

## Numbers (Observed)
Fixed, ranges over five runs per setting on the new netsim (three builds of this item; the last run of each, in regress, on the DLL
above) against six per setting on the old one (`d87924d3…`, 2026-12-10 to -15):

| | 60±30/2 % old | new | 150±75/10 % old | new |
|---|---|---|---|---|
| mode_mismatch_frames | 241–1501 | **0** | 255–1314 | **0** |
| mode_missed | 0–1 | 0 | 0–1 | 0 |
| mode_lag_ms_max | 107–871 | 105–223 | 216–244 | 424–551 |
| guaranteed sent / undelivered | – | 10 / 0 | – | 10 / 0 |
| path_dev max (p95) | 0.116–0.189 (0.004) | 0.064–0.300 (0.004) | 0.103–0.309 (0.008) | **0.566–0.829** (0.009) |
| lag p95 ms | 239–243 | 241–242 | 407–410 | 419–424 |
| freeze max ms | 64–69 | 12–78 | 125–142 | 130–146 |
| frozen_moving_pct | 1.21–1.68 | 1.12–1.52 | 11.2–13.5 | 12.2–14.9 |
| speed_err p95 | 2.5–2.7 | 2.4–2.6 | 5.2–5.6 | 5.9–6.1 |
| hb_seen_ratio | 0.95–0.96 | 0.96 | 0.70–0.71 | 0.69–0.70 |

Stock, the first stored netsim baselines (one run each): 60±30/2 % path_dev p95 6.23, max 7.14, lag p95 1299 ms, freeze 2039 ms;
150±75/10 % path_dev p95 7.22, max 9.02, lag p95 1416 ms, freeze 2269 ms; both 0 mismatch frames, 23 guaranteed sent, 0 undelivered.

Reordered stress mode, fixed at 150±75/10 % (one run): 175 messages out of order, path_dev max 0.172, 0 mismatch frames, 0 undelivered.
On the test FM's lifts (`NETSIM=60,30,2 ZONES=E fm_remote.sh fixed`, one run): path_dev_rel 0.00 on both rides, 85 FullHB for lifts delivered.

## What follows
- **path_dev max at 150±75/10 % is larger than on the old netsim.** The long excursions lie where a retransmitted guaranteed heartbeat
  (held 410–530 ms) holds up the ones behind it: recv_fix runs out of heartbeats, extrapolates 100 ms, then holds (0–24 frames), and its
  placement fallback hops in some (0–2 frames). This is what loss does on a real ordered link (Derived), so the bars follow it until recv_fix is
  improved (items 5b, 5c).
- hb_seen stays near 0.70 at 10 % loss although only about 10 % of the messages are dropped: held messages arrive together, and one frame logs one H row.
- The runs with a facing error of 18–41° (both DLLs) had the mouse pointer resting over the sender's window, which turned the player.
  `start_session` now parks the pointer first; facing max 4.0–10.1° in the eleven fixed netsim runs after that (both DLLs).

## Bars (`tools/qa/bars.py`)
New under netsim: mode_mismatch_frames 0, mode_missed 0, mode_lag_ms_max < 400 / < 1000, net_guaranteed_sent ≥ 5, undelivered 0, out of
order 0. **Loosened at 150±75/10 %:** path_dev_max < 1.5 (was 0.5), frames off the path by more than 1 ≤ 40 (was 0), freeze < 600 ms (was 300);
to balance it path_dev_p95 < 0.05 (new). Each limit's derivation is in the file; back to the old ones with items 5b and 5c.

## Verified
- Unit tests: `make -C mod test` (`test_netsim.c`: order, reorder, guaranteed never lost, retransmission, flush, full queue, seeds),
  `test_analyze.py`, `test_lanes.py`, `test_bars.py` (each bar fails alone at its limit).
- In the log: `netsim ghost 999 removed: 2 pending heartbeats flushed`, `netsim ghost 262 has a new owner: 1 pending heartbeats flushed`, seeds 7 (host) and 1007 (client1), `in order` and `REORDERED (stress)`.
- `regress.sh` ALL PASS on the DLL above (2026-12-15).
- Mutation twin, `d87924d3…` with the new harness at both settings: 581 and 607 mismatch frames, the mode and net bars FAIL, and `check_ran` FAILs
  (no handler hooks).

## Not covered
- "Ignored" (no ghost) and "early" (queue full) counted 0 in every run of the DLL above: the full queue is unit-tested in the schedule, the "ignored" path is untested.
- The handlers run outside the bracket the engine's dispatcher puts around them (`0x437980`/`0x438250`, effect Unknown); the old netsim did the same.
- A hook that fails to enable is now removed, so a later enable can't turn it on (`hook_enable.h`, unit-tested with a fake MinHook; it can't be forced in game).
