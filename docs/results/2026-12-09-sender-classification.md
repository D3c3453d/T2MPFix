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
confirmed that; its findings: the "at most 10/s" claim ignored the mode-change bursts (a stock player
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

**Correction (2026-12-12):** the 20 % max 0.653 (t 2366148.628, `20261209_182757_fixed_client1_net150-75-20-7`) is that run's only frame
with `fallback` = 1: recv_fix's placement fallback on an extrapolated frame (mode 1) put the avatar at x 74.55, 0.65 past
the plane x 75.204 the sender was sliding along (velocity x −9.9), as for the 0.683 in "Lift telemetry". Without it the max is 0.225.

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

(Per-window numbers from a helper script outside this repo, R rows split by R.fixed; aim_err_rel and path_dev from
fm_table. Runs `tools/qa/results/20261209_183255_fm_fixed`, `183547_fm_fixed`, twin `183858_fm_fixed`; regress
`20261209_180909…182536`; 20 % `182757_fixed_client1_net150-75-20-7`, twin `184407…`; 25 fps
`183026_fixed_client1_fps25`, twin `184149_fixed_client1_fps25_twin_ee19faa3`.) In the twin the platform was fine
because the class was already fast from E2 and nobody stood still before it.

`regress.sh` with `8c1810c6…`: **ALL PASS** first run: stock p95 6.47 max 7.55; fixed 0.080 (0.122 at 60±30/2 %,
0.222 at 150±75/10 %); send_fix only 8.34; recv_fix only 7.73 (stack-leftover branch, as since session 4); steer_fix
only 3.64; mixed 3.02, fixed frames 0 (the stock mover was never classified fast). No crash dump.

Left (Derived/Unknown): a sender below ~23 fps keeps stock steering; a sender stall of ≥ 1.75 s while moving (alt-tab
with QA off) flips slow until it sends again (~0.45 s); the class slots (`rs[16]`) are still never freed (item 11).

