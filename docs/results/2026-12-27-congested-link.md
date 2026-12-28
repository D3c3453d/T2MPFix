# link_fix on a full line: its copies are left out for a player whose line they fill (2026-12-27 and 28, refine item 9g)

Old DLL `9e94ad8bed35755e…`, new DLL `4ccc22fe9a3c931e…`, final DLL `2c005c06ef97d0c9…` (the section "Final DLL"). Evidence labels: Observed, Derived, Unknown. Run folders are under `tools/qa/results/` (not in git).

## The question
`link_fix` sends every small DirectPlay packet four times (`2026-12-27-link-fix.md`). That hides random loss. Where packets are lost or late because the line is full, the copies could make it worse.
**Bar, set before measuring:** wherever the session works with `link_fix` off (nobody dropped, frozen while moving ≤ 50 %, lag p95 ≤ 1500 ms), it is with `link_fix` on at most 2 points of frozen time and 20 % of lag p95 worse, and nobody is dropped.

## How it was measured
- The relay (`tools/win/relay.ps1`) carries the real packets between two games and limits each direction: `rate` (bytes/s, IP headers included), `queue` (ms the line may hold; what doesn't fit is dropped and counted apart from random loss), `bg` (bytes/s of made-up traffic on the same line).
- `tools/qa/congest.py run/table`: both players walk, phases of ~94 s, each starting with all copies on; `link_fix=1` against `link_fix=0`, order alternated. A direction whose test bot got stuck and barely moved counts as no data (–). 30 ± 5 ms each way unless a row says otherwise.
- One direction without copies needs 1.6–1.9 kB/s, with three copies 6.9–7.5 (Observed).

## Before: the copies break slow lines (Observed, `9e94ad8b`, congest_A_*)
Up / down; queue 200 ms.
| kB/s each way | frozen %, on | frozen %, off | lag p95 ms, on | lag p95 ms, off |
|---|---|---|---|---|
| 8 | ~0 | ~0 | 253 / 289 | 160 / 160 |
| 6 | ~0 | ~0 | 432 / 444 | 163 / 164 |
| 4.5 | ~0 | ~0 | 598 / 519 | 170 / 170 |
| 3 | 17 / 8 | ~0 | 1469 / 1224 | 213 / 229 |
| 2 | 51 / 57 | 1.5 / 0 | 1509 / 1508 | 513 / 382 |
| 1.5 | off fails too | | | |

With a queue of 1000 ms: frozen 28 / 35 % at 3 kB/s and 48 / 57 % at 2 kB/s.

## The fix (`mod/src/adapt.h`)
Every 250 ms the DLL reads DirectPlay's own round trip and repeat count for each player.
- **Full line** = the round trip stays well above its usual value for 3 s, or packets are repeated in spite of the copies. That player gets no copies.
- **Needed** = at least 2 repeats in 20 s without copies (4 if the line looks full), from about 10 s after the stop. All copies come back. If that makes it worse, they stop for 2 to 16 minutes.
- Otherwise it tries again, one copy more every 4 s, 2, 4, 8 and 16 minutes after a stop.

Losses alone also raise the round trip (294 → 390 ms at 10 % loss, Observed), so a single high value never stops the copies.

## After (Observed, `4ccc22fe`, congest_F_*)
**Queue 200 ms, two runs each** (up / down, median of the two runs):
| kB/s each way | frozen %, on | frozen %, off | lag p95 ms, on | lag p95 ms, off | bar |
|---|---|---|---|---|---|
| no limit | 0 / 0 | 0.02 / 0 | 150 / 153 | 150 / 150 | met |
| 8 | 0 / 0.03 | 0.02 / 0.03 | 179 / 180 | 177 / 158 | met |
| 6 | 0.06 / 0 | 0 / 0.05 | 185 / 160 | 163 / 161 | met |
| 4.5 | 0 / 0.02 | 0.02 / 0 | 199 / 167 | 171 / 166 | met |
| 3 | 0.06 / 0.21 | 0.11 / 0.02 | 196 / 265 | 274 / 185 | **missed: lag, down** |
| 2 | 32 / 14 | 3.6 / – | 1256 / 468 | 511 / – | **missed** (up) |
| 1.5 | 77 / 58 | 60 / – | | | off fails |

At 2 kB/s the two runs up differ a lot: frozen 3 % and 61 %. In the second, the copies came back 19 s into the phase, at a round trip of 1225 ms (110 before the stop), and stayed for 85 s. Down at 2 and 1.5 kB/s is one run each.

**Queue 1000 ms, one run each:**
| kB/s each way | frozen %, on | frozen %, off | lag p95 ms, on | lag p95 ms, off | bar |
|---|---|---|---|---|---|
| 8 | 0.04 / 0.04 | 0.04 / 0.19 | 162 / 194 | 161 / 184 | met |
| 6 | 0 / 0 | 0 / 0.03 | 163 / 198 | 163 / 163 | **missed: lag, down** (by 2 ms) |
| 4.5 | 0 / 0.05 | 0.09 / 0.11 | 167 / 204 | 169 / 168 | **missed: lag, down** (by 2 ms) |
| 3 | 0 / 0.13 | 0 / 0 | 214 / 262 | 187 / 180 | **missed: lag, down** |
| 2 | 0.08 / 0.85 | 0.31 / 0.79 | 492 / 519 | 465 / 446 | met |
| 1.5 | 24 / – | 2.4 / 0 | 1469 / – | 614 / 559 | **missed** (up) |

**Queue 60 ms, one run each** (at these rates it holds less than one large packet): nothing frozen with it on beyond 0.11 % at 6, 4.5 and 3 kB/s. Lag missed at 4.5 up (207 against 168 ms) and 3 down (265 against 185).

**Ten minutes at 4.5 kB/s, queue 200 ms, one run each:** bar met. Frozen 0.08 / 0.43 % against 0.03 / 0.12 %, lag 195 / 226 against 171 / 236 ms. Copies stopped 3 s after the start, and the tries after 2 and 6 minutes each ended within 8 s.

**A 64 kB/s line shared with other traffic, two runs each** (median):
| queue ms, other traffic kB/s | frozen %, on | frozen %, off | lag p95 ms, on | lag p95 ms, off | bar |
|---|---|---|---|---|---|
| 200, 48 | 0.13 / 0.44 | 0.09 / 0.52 | 335 / 370 | 325 / 382 | met |
| 200, 58 | 2.2 / 1.0 | 4.3 / 1.1 | 708 / 565 | 757 / 551 | met |
| 200, 64 | 9.8 / 6.6 | 28 / 25 | 1135 / 915 | 1464 / 1397 | met |
| 200, 70 | 2.3 / 11 | 66 / 66 | 625 / 992 | 1507 / 1505 | off fails |
| 1000, 48 | 0.32 / 0.49 | 0.32 / 0.71 | 491 / 511 | 448 / 402 | **missed: lag, down** |
| 1000, 58 | 8.4 / 5.4 | 9.8 / 7.4 | 891 / 740 | 987 / 764 | met (up with it off: one run) |
| 1000, 64 and 70 | 46–96 | 65–92 | | | off fails |

On a short queue full of other traffic the copies help: those losses are like random ones. With the old DLL the 1000 ms rows were 0.7 % at 48, 16 / 12 % at 58 and 74 / 72 % at 64 (one run).

**Random loss is no worse than before** (one run each, up / down):
| each way | frozen %, off | old DLL (two runs) | new DLL | lag p95 ms, new DLL |
|---|---|---|---|---|
| 60 ± 30 ms | 0 / 0.11 | 0–0.18 | 0.10 / 0.15 | 320 / 223 |
| 60 ± 30 ms, 2 % | 11.6 / 13.4 | 0–0.49 | 0.12 / 0.06 | 226 / 223 |
| 150 ± 75 ms | 1.4 / 0.5 | 0.3–1.28 | 0.83 / 0.43 | 558 / 495 |
| 150 ± 75 ms, 10 % | 73 / 60 | 0.08–0.72 | 0.24 / 0.66 | 565 / 556 |

At 60 ± 30 ms without loss the lag bar is missed up (320 against 228 ms). There the lag p95 is either 223–233 or 308–330 ms in single runs, with `link_fix` on or off and with both DLLs, so this is not put down to the copies.

## Final DLL: a jam's repeats are no losses (Observed, `2c005c06`, congest_G_*)
The packets that wait behind the copies are repeated too, and that looked like random loss. Now the round trip from before the stop is remembered. While the average is above twice that + 400 ms, repeats don't bring the copies back, for at most 2 minutes after the stop. Where copies helped in earlier runs, the average without them was at most 508 ms.

Replayed on 148 recorded phases, the rule changes 6, all on jammed lines.

**What had missed the bar, four runs each** (up / down, medians; ¹ = one usable run):
| line | frozen %, on | frozen %, off | lag p95 ms, on | lag p95 ms, off | bar |
|---|---|---|---|---|---|
| 4.5 kB/s, queue 200 ms | 0.59 / 2.5 | 0.09 / 0.46 | 332 / 370 | 348 / 423 | met, just (down: 2.0 points) |
| 3 kB/s, 200 | 0.05 / 0.05 | 0 / 0.04 | 265 / 348 | 232 / 195 | **missed: lag, down** |
| 6 kB/s, 1000 | 0.05 / 0.03 | 0.05 / 0 | 162 / 163 | 162 / 161 | met |
| 4.5 kB/s, 1000 | 0.04 / 0 | 0.04 / 0 | 168 / 168 | 168 / 166 | met |
| 3 kB/s, 1000 | 0.48 / 0.02 | 0.02 / 0.03 | 273 / 211 | 198 / 190 | **missed: lag, up** |
| 64 kB/s, 1000, other traffic 48 | 0.43¹ / 2.2 | 1.1 / 1.2 | 381¹ / 379 | 335 / 357 | met |
| 64 kB/s, 1000, other traffic 58 | 3.2¹ / 6.0 | 2.0 / 2.9 | 602¹ / 798 | 567 / 881 | **missed: frozen, down** (3.1 points) |
| 2 kB/s, 200 | 18¹ / 31 | 1.6 / 1.5 | 1289¹ / 1486 | 424 / 445 | **missed** |

- The first row was each session's first phase. Its lag is about twice that of the 27th's runs, with `link_fix` on and off (cause Unknown).
- **2 kB/s is not solved.** Down: frozen 2, 25, 37 and 49 % in the four runs. In three of them the copies still came back, 14 to 31 s into the phase, at 290 to 860 ms, for 6 to 58 s. That isn't far enough above the round trip before the stop (175 to 210 ms here, after a phase with other traffic) to tell a jam from losses. In the fourth they stayed away: 2.2 % down, but lag p95 931 ms.

**Random loss** (one run each, up / down, the same phases as on the 27th): 60 ± 30 ms, 2 %: 0.15 / 0.07 %. 150 ± 75 ms, 10 %: 0.93 / 0.54 % (off: 55 / 51 %).
- If the way jumps from 60 to 150 ms at the moment the 10 % loss begins, the copies stop first and are back after 15 and 29 s: frozen 6.6 / 10 % in that phase (off: 65 / 51 %). In the replay the rule before stops them there as well, and has them back up to 9 s sooner.
- On a 64 kB/s line with a 200 ms queue the copies still come back and help: 0.7 / 3.4 % against 6.4 / 5.6 % at 58 kB/s of other traffic, 7.0 / 0.7 % against 19 / 13 % at 64.

## Verdict
**The bar as set is not met everywhere.**
- **From 4.5 kB/s each way, on a line of its own:** met. The lag misses of the 27th at 4.5 and 6 kB/s didn't come back in four runs each, so they were chance (Derived). The 60 ms queue wasn't run again.
- **3 kB/s:** the freezes are gone (≤ 0.7 % per run; before, up to 35 %), but the avatar is shown later: lag p95 20 to 153 ms more in the median, over the bar in two of four directions. No copies are sent by then. The cause is Unknown; chance is unlikely, it was so in both days' runs (Derived).
- **2 kB/s and below:** missed. `link_fix=0` is better there.
- **A line filled by other traffic, 1000 ms queue:** down at 58 kB/s missed by 1.1 points in four runs, met in the two of the 27th. Single runs range from 2 to 14 % on and 2 to 11 % off, so this is undecided.

## Unknown
- How long the lines of real players queue, and how often one is this slow.
- More than two players: the rule works per player, but only one other player was measured.
- Loss in bursts of 150 ms: in a model (not in game) the copies are missing up to 20 % of the time at 3 % loss.

## `regress.sh` and tests (Observed)
- `regress.sh` on the final DLL, idle PC: ALL PASS (on `4ccc22fe` too). At 60 ± 30 ms / 2 %: path_dev max 0.081, lag p95 322 ms, freeze 12 ms; at 150 ± 75 ms / 10 %: 0.34, 562 ms, 22 ms. The network simulator always models three copies, so only the relay runs above test the new rule.
- `testmap.sh`: ALL PASS (both).
- `make -C mod test` passes, with `test_adapt.c` for the rule. Of 141 mutants of `4ccc22fe`'s `adapt.h` 13 survive, all of them `>` against `>=` at exact equality; of 17 more in the final change none. The old DLL is the twin that fails the bar ("Before").
- Four independent reviews. The last one took the final change: it found that a line which turns slower for good would have stayed without copies for up to 16 minutes, and that a jam's leftovers could bring them back as it ended. Both are fixed and were checked again, in its models.
