# The netsim behaves as the measured transport (2026-12-27, refine item 9eb)

DLL `6082861e44fce589…`; the fixes are those of `51f8f805…`. Evidence labels: Observed, Derived, Unknown. Run folders are under `tools/qa/results/` (not in git).

## What changed (`mod/src/netsim.h`)
The QA netsim delayed and dropped each heartbeat on its own. Now it is a DirectPlay link per sending player, after the relay's measurements (`2026-12-27-real-transport-under-loss.md` and its raw logs):
- **Window:** 2 packets without acknowledgement, counted from the oldest; one more for 15 packets every 13.5 s and after each repaired loss. What the game sends meanwhile waits and shares the next packet (≤ 1250 bytes).
- **Lost packet:** the timer is 2.5 × the smoothed round trip + 122 ms. Then its guaranteed messages are repeated, the others given up 45 ms later. Further pauses 1, 1, 2, 3 × the first, then 5 s (Observed in a 10 s hole). Everything behind it waits, in order per sender.
- **Acknowledgements** leave 11 ms after arrival, can be lost, and are covered by the next one.
- Loss is drawn per packet, in both directions. New setting `/lone=EVERY`: one new packet per player lost every EVERY ms, nothing else.
- The sender of a heartbeat: the net manager's field +0x132 while the handler runs (Observed). At a mission's start some heartbeats have none there (−1; why: Unknown); they use the link used last.
- Bursts, stalls and blackouts work on this link. No number of repeats gets through a blackout. The stress mode `NET_REORDER=1` is still per message.

## The same figures on the netsim and on the real link (Observed)
client1 walks, the host stands. Relay: sessions A, B and a longer one, E (180 s and 240 s). Netsim: one run each, seed 1, all on `6082861e…`. Milliseconds. Aim: within 20 %.
| Link | | sent → host, median / p95 | gap at the host, p95 | lost → newer heartbeat, median | lost → as fresh as before, median |
|---|---|---|---|---|---|
| 60 | relay A | 106 / 147 | 89 | | |
| | netsim | 112 / 150 | 80 | | |
| 60, one lost per 5 s | relay A | 96 / 522 | 91 | 566 | 791 |
| | netsim | 111 / 551 | 87 | 559 | 787 |
| 150 | relay A | 249 / 400 | 267 | | |
| | netsim | 257 / 401 | 262 | | |
| 150, one lost per 5 s | relay A | 306 / 1213 | 403 | 1117 | 1520 |
| | netsim | 303 / 1256 | 403 | 1105 | 1511 |
| 60 ± 30, 2 % | relay B; E | 102 / 605; 98 / 579 | 188; 155 | 597; 590 | 803; 812 |
| | netsim | 111 / 591 | 160 | 567 | 813 |
| 150 ± 75, 10 % | relay B; E | 774 / 2536; 618 / 3576 | 1494; 1760 | 1598; 1760 | 1999; 2046 |
| | netsim | 830 / 3488 | 1468 | 1728 | 2209 |

**Within 20 % everywhere but at 10 % loss**, where two figures are within 20 % of only one of the two real runs: the median (+7 % and +34 %) and the p95 (+38 % and −2 %). The two real runs differ from each other by 25 % and 41 % there.
Session E's own heartbeats through `netsim.h` with 40 seeds: median 875 (10th–90th percentile 665–1198; real 618), p95 3070 (2576–4630; real 3576). So the model's median delay is somewhat too long at 10 % (Derived).

The avatar looks the same on both (fixes on; Observed):
| Link | | frozen while moving | lag p95 | longest freeze | mode changes never shown |
|---|---|---|---|---|---|
| 60 ± 30, 2 % | relay B; E | 11.8 %; 7.7 % | 696; 624 ms | 537; 367 ms | E: 0 of 23 |
| | netsim, two runs | 9.7 %, 10.6 % | 710, 707 | 386, 527 | 0 of 16, 0 of 10 |
| 150 ± 75, 10 % | relay B; E | 48 %; 47.8 % | 1503; 1503 | 2775; 3247 | E: 6 of 31 |
| | netsim, two runs | 47.5 %, 49.7 % | 1504, 1505 | 2606, 1589 | 4 of 16, 3 of 10 |

## `regress.sh` on it (Observed)
Stock, fixed on localhost, send_only, recv_only, steer_only, mixed and the normal quits: **PASS**. The two scenarios with loss: **FAIL**. The bars were earned on the gentle netsim and stay as they are: what they ask for is what item 9f has to reach.
| | bar at 60 ± 30 / 2 % | measured | bar at 150 ± 75 / 10 % | measured |
|---|---|---|---|---|
| frozen while moving | < 0.8 % | 10.6 | < 3 % | 49.7 |
| lag p95 | < 400 ms | 707 | < 700 | 1505 |
| longest freeze | < 300 ms | 527 | < 500 | 1589 |
| longest gap while moving | < 500 ms | 792 | < 800 | 1948 |
| path_dev max | < 0.5 | 1.02 | < 0.5 | 4.05 |
| frames off the path by > 1 | 0 | 3 | 0 | 444 |
| speed error p95 | < 4 | 7.9 | < 5.5 | 18.2 |
| facing error max | < 10° | 41.5 | < 15° | 128 |
| mode lag max | < 400 ms | 504 | < 1000 | 1363 |
| held / extrapolated frames | ≤ 10 / ≤ 20 | 356 / 150 | ≤ 60 / – | 1892 / 272 |
| only at 10 %: stops off; mode changes missed; heartbeats/s seen | | | 0; 0; ≥ 8 | 4 of 7; 3 of 10; 2.4 |

No step over 3 units, no placement fallback, every frame steered by recv_fix, no guaranteed heartbeat undelivered, none out of order.

## Outages (60 ± 30 / 2 % plus each, 120 s, seeds 1 and 7; the bars of 2026-12-23: hop ≤ 1.5, no step over 3, back within 1.4 s; Observed)
| Outage | hop | steps > 3 | back on the path, ms | path_dev max | frozen while moving | stops off |
|---|---|---|---|---|---|---|
| burst 4000:400:80 | 0.66, 0.48 | 0, 0 | 512, **1450** | 3.7, 2.5 | 18.9 %, 22.9 % | 0, 0 |
| stall 8000:500:2000 | 0.55, 0.45 | 0, 0 | 860, 630 | 11.5, 10.8 | 22.1 %, 23.8 % | 0, 0 |
| blackout 25000:5000 | **24.7, 19.3** | **3, 2** | **4032, 5354** | 25.9, 25.1 | 34.9 %, 39.0 % | 5, 6 |

After a blackout of 5 s the first heartbeat comes only 3.0–3.4 s after the link is back (Observed: seed 7, the three blackouts looked at): by then the pause between two repeats has grown that long. The player is then more than `snap_dist` (20 units) away, so recv_fix starts a new path at once instead of running after them (Derived from the code), and for 0.1–2 s
no frame is interpolated (65 and 213 frames; Observed). The real link shows such a hop too: a step of 20.7 in session E at 10 % loss (Observed). The catch-up of item 9c still holds after bursts and stalls.

## Checked
- `test_netsim.c`: the link's rules one by one. An independent review with its own scripts on the raw logs found eight points. Fixed: repeats that got through a blackout, 100 % loss that never ended, a link's last use, `/lone=` with `NET_REORDER`, a figure of `relay.py read`; the window's extra packet and the packet size were fitted anew.
- Mutants: the review's 32, of which 16 survived at first. With the added tests 41 were run (26 of those, 15 written anew for the final code): two live, one without effect and one that moves the packet limit by a byte.
- 399 random schedules under ASan/UBSan (12 players, 40 ghosts, all outages, full queue, time going back): order per ghost kept, nothing delivered twice, no guaranteed message lost.

## Limits
- Fitted, not derived: when the window grows, the packet size, the round trip's smoothing. The relay sessions had a standing host; a walking one acknowledges sooner (33 instead of ~107 ms for a packet that won't come).
- Acknowledgements use the receiving lane's delay and loss. Only heartbeats fill the packets, not the game's other messages. At 150 ms the queue holds ~200 short heartbeats per second and player; beyond ~300 it fills up (simulated). What the real link does there: Unknown.
- `/lone=` counts per player, the relay's setting for all together. A burst schedule stops after 256 bursts without a ghost in the game.
- One PC, no Internet. Runs with delay or loss from older DLLs aren't comparable.
