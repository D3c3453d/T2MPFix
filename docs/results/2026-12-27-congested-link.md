# link_fix on a full line: its copies are left out for a player whose line they fill (2026-12-27, refine item 9g)

Old DLL `9e94ad8bed35755e…`, new DLL `4ccc22fe9a3c931e…`. Evidence labels: Observed, Derived, Unknown. Run folders are under `tools/qa/results/` (not in git).

## The question
`link_fix` sends every small DirectPlay packet four times (`2026-12-27-link-fix.md`). That hides random loss. Where packets are lost or late because the line is full, the copies could make it worse.
**Bar, set before measuring:** wherever the session works with `link_fix` off (nobody dropped, frozen while moving ≤ 50 %, lag p95 ≤ 1500 ms), it is with `link_fix` on at most 2 points of frozen time and 20 % of lag p95 worse, and nobody is dropped.

## How it was measured
- The relay (`tools/win/relay.ps1`) carries the real packets between two games and limits each direction: `rate` (bytes/s, IP headers included), `queue` (ms the line may hold; what doesn't fit is dropped and counted apart from random loss), `bg` (bytes/s of made-up traffic on the same line).
- `tools/qa/congest.py run/table`: both players walk, phases of ~94 s, each starting with all copies on; `link_fix=1` against `link_fix=0`, order alternated. 30 ± 5 ms each way unless a row says otherwise.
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
| 2 | 32 / 21 | 3.6 / 2.4 | 1256 / 988 | 511 / 348 | **missed** |
| 1.5 | 77 / 58 | 60 / – | | | off fails |

At 2 kB/s the two runs differ a lot: frozen 3 / 14 % and 61 / 28 %. Down with it off at 2 kB/s and down at 1.5 kB/s are one run each (the other gave no value).

**Queue 1000 ms, one run each:**
| kB/s each way | frozen %, on | frozen %, off | lag p95 ms, on | lag p95 ms, off | bar |
|---|---|---|---|---|---|
| 8 | 0.04 / 0.04 | 0.04 / 0.19 | 162 / 194 | 161 / 184 | met |
| 6 | 0 / 0 | 0 / 0.03 | 163 / 198 | 163 / 163 | **missed: lag, down** (by 2 ms) |
| 4.5 | 0 / 0.05 | 0.09 / 0.11 | 167 / 204 | 169 / 168 | **missed: lag, down** (by 2 ms) |
| 3 | 0 / 0.13 | 0 / 0 | 214 / 262 | 187 / 180 | **missed: lag, down** |
| 2 | 0.08 / 0.85 | 0.31 / 0.79 | 492 / 519 | 465 / 446 | met |
| 1.5 | 24 / 9.3 | 2.4 / 0 | 1469 / 641 | 614 / 559 | **missed** |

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
| 1000, 58 | 8.4 / 5.4 | 5.9 / 7.4 | 891 / 740 | 767 / 764 | **missed: frozen, up** (2.5 points) |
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

## Verdict
**The bar as set is not met everywhere.**
- **From 3 kB/s each way, on a line of its own:** the freezes are gone (≤ 0.3 % per run in the 94 s phases; before, up to 35 %), but lag p95 misses its 20 % in 6 of 24 directions, by 2 to 46 ms. It isn't the first seconds of a phase, when the copies are still on: without each phase's first 10 s, 5 of the 6 still miss (3 kB/s down: 266 against 186 ms). No copies are sent by then, so the cause is Unknown. With `link_fix` off single directions also reach 268–280 ms at 3 kB/s, so it may be chance.
- **Below 3 kB/s:** missed at 2 kB/s with the short queue and at 1.5 kB/s with the long one (2 kB/s with the long one met it, one run). The seconds with copies probably build a backlog that a line this slow hardly works off (Derived). `link_fix=0` is better there.
- **On a line filled by other traffic with a long queue:** at most 2.5 points of frozen time and 125 ms of lag p95 worse than off, as long as the session works without it.

## Unknown
- How long the lines of real players queue, and how often one is this slow.
- More than two players: the rule works per player, but only one other player was measured.
- Loss in bursts of 150 ms: in a model (not in game) the copies are missing up to 20 % of the time at 3 % loss.

## `regress.sh` and tests (Observed)
- `regress.sh` on the new DLL, idle PC: ALL PASS. At 60 ± 30 ms / 2 %: path_dev max 0.094, lag p95 323 ms, no freeze; at 150 ± 75 ms / 10 %: 0.258, 557 ms, 33 ms. The network simulator always models three copies, so only the relay runs above test the new rule.
- `testmap.sh`: ALL PASS.
- `make -C mod test` passes, with `test_adapt.c` for the rule. Of 141 mutants of `adapt.h` 13 survive, all of them `>` against `>=` at exact equality. The old DLL is the twin that fails the bar ("Before").
- Three independent reviews of earlier versions of the rule. Its last changes (tighter limits, 10 s before the usual round trip is learned again, a first pause of 2 minutes) had no review of their own.
