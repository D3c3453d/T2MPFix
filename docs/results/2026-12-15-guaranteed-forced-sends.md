# Forced stops, relobj changes and ends of turns go guaranteed (2026-12-15, refine item 7b)

DLL `d218d0338f2ce774…` (commit 302e982) against `bbd217a45fdef7f4…` (the DLL before it). Run folders are under `tools/qa/results/` (not in git).
Evidence labels: Observed (seen in a run, a test or the disassembly), Derived, Unknown.

## What was wrong (Observed)
Heartbeat flag bit 0 makes the engine send a heartbeat guaranteed and lets the receiver take its mode and relobj even when it arrives after
a newer one. In three cases stock sets it only after the player's 100 ms minimum interval (`0x55542e`): a relobj change (`0x555442`), a stop
(`0x55544a`) and a turn that stops (`0x55547b`–`0x5554a9`). send_fix forces at 50 ms, so it sent the news first, without the bit, and stock
had nothing left to send. No other case can be pre-empted: the rest (a mode change, …) come before the interval check.

## The turn that stops
- `0x554eb0` (disassembly): the turn rate (hb+0x1a) is the sum of the last 8 frames' heading steps × 250 / ms; `lg+0xb4` counts frames in a row with
  (> 0) or without (< 0) a heading change, so stock's "`lg+0xb4` ≤ −2" means two frames without turning. The receiver's predictor goes on
  turning at that rate (`0x5537bb`–`0x5537ea`); recv_fix doesn't use it.
- On firm ground at 100 fps send_fix does **not** pre-empt it: the last forced send of a turn on the spot still carries a rate, and stock's own
  guaranteed heartbeat follows ~200 ms after the key is released (21 of 21 turns in each of four stored stopper runs, 20 of 20 today).
- On a moving lift it does: a send is forced every 50 ms, and the first one with rate 0 leaves stock nothing. The host turning on E1 and the
  platform (one run each, localhost): the old rule (with the new telemetry) 7 of 9 ends of turns without bit 0, the new one **0 of 8**.
- Decision: bit 0 when the player stands (velocity exactly 0), the rate is 0 and the last sent one is not. A turn that ends while walking stays
  unguaranteed on purpose: the next send, 50 ms later, repeats it, and a lost guaranteed heartbeat holds up the ones behind it for a round trip.

## Numbers (Observed)
`BOT=stopper NETSIM=150,75,25,7 run_ab.sh 180 fixed`, one run each:

| | old `bbd217a4` | new `d218d033` | new, without rest repeats |
|---|---|---|---|
| stops without bit 0 | 40 of 40 | **0 of 40** | 0 of 40 |
| stop heartbeats never delivered (whole run, D rows) | 9 of 41 | **0 of 41** | 0 of 41 |
| guaranteed sent / undelivered | 19 / 0 | 58 / 0 | 58 / 0 |
| stops resting off > 0.1 (worst) | 0 of 41 (0.00) | 0 of 41 (0.00) | 0 of 41 (0.001) |
| headings off at rest > 2° | 0 of 61 | 0 of 61 | 0 of 61 |
| avatar within 0.05 of the resting place, ms after the stop was sent: p50 / p90 / max | 257 / 373 / 841 | 226 / 436 / 746 | 237 / 460 / 847 |
| sends per s | 5.9 | 5.9 | 4.7 |

analyze.py warns "sender barely moved" on these runs: the stopper stands most of the time by design.

`ZONES=E,PT fm_remote.sh fixed` on the test FM's lifts. `path_dev_rel` max in the ride windows `tm_E_1`, `tm_E_2`, `tm_PT_0`:

| Setting | DLL | runs | stops, relobj changes without bit 0 | out of order | path_dev_rel max |
|---|---|---|---|---|---|
| no netsim (reference) | new | 2 | 0 of 31, 0 of 9 | – | ≤ 0.001 |
| 60±30/2 %, in order | new | 2 | 0 of 32, 0 of 9 | 0 | ≤ 0.001 |
| 60±30/2 %, `NET_REORDER=1` | new | 3 | 0 of 47, 0 of 14 | 4, 3, 1 | ≤ 0.001 |
| 60±30/2 %, `NET_REORDER=1` | old | 2 | 36 of 36, 10 of 10 | 5, 1 | ≤ 0.001 |
| 150±75/10 %, `NET_REORDER=1` | new | 2 | 0 of 37, 0 of 10 | 156, 136 | ≤ 0.001 |
| 150±75/10 %, `NET_REORDER=1` | old | 2 | 35 of 35, 10 of 10 | 154, 162 | 0.143; none in `tm_PT_0` of one run (below) |

- Tolerance: the in-order runs' worst is 0.001, the telemetry's last digit, so 0.002 (one more digit of rounding). The reordered runs of
  the new DLL are within it.
- **path_dev_rel can't see the defect**: an avatar that missed a relobj change isn't on the lift, so its frames have no relative position. Per
  relobj change, from the D and R rows: an overtaken one never reached the avatar on the old DLL, 3 of 3 (two left it bound to the lift the
  player had left; after the third it stayed off the platform for the whole 24 s ride: path_dev 17.7, rest_err 18.0). On the new DLL one of
  the two overtaken ones was applied on arrival (241 ms). All the others, on both, were applied on arrival.
- **The other one was not** (stress mode only): the relobj change (seq 935, lost once, resent after 534 ms) arrived after the stop sent 57 ms
  later (seq 936, bit 0 too). The engine accepts a late bit-0 heartbeat only if it is newer than the last bit-0 one (RG+0x62). It needs two
  guaranteed messages swapped, which an ordered transport doesn't do (Derived).

## The rest repeats (4 × 300 ms) stay
Stops, relobj changes and ends of turns on the spot no longer need them (third column above). What still goes unguaranteed is a position that changes
while the velocity is 0. In the stored fixed runs that is QA places, teleports and slides of ~0.02 on a lift, never in a walker or stopper run. The repeats
are the only cover there, for about one send per second more in the stopper's routine.

## Regress
- `d218d033…`, first run (`20261215_211244…212741`): one FAIL, recv_only on the fitted offset alone (|xy| 0.402, bar 0.4); everything else PASS.
  send_fix is off in that mode. Cause: the band, not the avatar. Stock-steered avatars cut corners, which biases the fit: 75 stored runs up to 0.43, one
  0.73. Every run steered by recv_fix (101) fits 0.00. The band is now 1.0 for stock-steered avatars and 0.4 as before for the others.
- Whole regress again with that band (`20261215_213210…214708`): **ALL PASS**. Both runs: fixed path_dev max 0.084–0.088 localhost, 0.083–0.091 at 60±30/2 %,
  0.282–0.727 at 150±75/10 %; 16 guaranteed sent (10 before), 0 undelivered.
- New bars for every send_fix scenario: `stops_sent` ≥ 3, `stops_unguaranteed` 0. The old DLL's regress run fails it (6 of 6).

## Tests
`mod/tests/test_send.c` (`send_guarantee()`), `test_analyze.py` (`stops_*`, `relobj_changes_*`, `turn_stops_*`, the offset band), `test_bars.py`. An independent review's
surviving mutants are killed. Not covered by a host test: the glue in `fix_send.c` (the S rows above are its check).
