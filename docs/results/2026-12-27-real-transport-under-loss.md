# What the game's real transport does with a lost packet (2026-12-27, refine item 9ea)

DLL `11718578b40aa949…` = `51f8f805…` plus the QA command `port`; the fixes are the same. Evidence labels: Observed, Derived, Unknown.

## Method
`tools/qa/relay.py run`: host and client1 on one PC, no netsim. The client joins through `tools/win/relay.ps1`, a UDP relay that delays and drops real packets and logs each one with the clock of the telemetry.
`relay.py read` joins its log to both telemetries. client1 walks (all fixes on, ~16.5 heartbeats/s), the host stands. One session per table; single runs, so take the numbers to ~10 %.
- The session really goes through the relay (Observed): with everything dropped for 6 s, no heartbeat arrived; it went on afterwards.
- The relay adds ≤ 2 ms per round trip (Observed: the fastest acknowledgements at delay 0).
- One stall of 0.7 s without a loss was Windows': the sender and the relay stood still too.

## One lost packet (one data packet of the client's every 5 s, nothing else lost; Observed)
| One way | Lost → a newer heartbeat at the host, median (max) | Lost → heartbeats as fresh as before | Gap at the host | Netsim's gap | By the specification |
|---|---|---|---|---|---|
| 0 ms | 200 (208) ms, n 11 | 307 (314) | 181–256 | 120 | 150–190 |
| 60 ms | 566 (580) ms, n 23 | **791 (814)** | 484–591 | 120, guaranteed 240 | 270–310 |
| 150 ms | 1117 (1399) ms, n 23 | **1520 (1595)** | 981–1233 | 120, guaranteed 420 | 450–490 |

- That is ~200 ms + 6 × the one-way delay (Derived). DirectPlay does **not** use the quick repair of its specification: the receiver reports the gap at once, but the sender waits for its full retry timer.
- The timer (Observed): a packet with a guaranteed message is repeated after 446–462 ms at 60 ms one way and 911–925 at 150; one without is given up after 470–515 and 945–1029. That fits 2.5 round trips + 100 ms, with the measured round trip (132 and 312 ms), + 15–35 ms (Derived).
- Of a packet that held both kinds, only the guaranteed messages are repeated; the others are lost.
- **In the meantime the sender stops too**: 1–4 more packets, then its window is full (packets that arrived behind the lost one still count). What the game sends waits there and goes out in one or two packets afterwards. So what arrives first after the hold is old: it waited at the host,
  sent right after the lost one; fresh positions come a round trip + ~100 ms later.

## The send window, also without any loss (Observed)
- 2 packets in flight most of the time, now and then 3, at most 5; without loss at most 3 (60 ms) and 4 (150 ms). It also shrinks without a loss. The rule: Unknown.
- So the link carries about two packets per round trip: 14 per second at 60 ms, 6–7 at 150 ms, while 16.5 heartbeats per second are sent. The rest waits at the sender and shares a packet with the next ones.
- At 150 ms without loss a heartbeat reaches the host 249 ms after it was sent (median; p95 400), of which ~90 ms at the sender (p95 240); the host sees one group per ~135–270 ms. At 60 ms: 106 (p95 147), of which ~40 at the sender.

## Random loss, as in regress.sh's settings but on every packet, both ways (Observed)
| | 60 ± 30 ms, 2 % | 150 ± 75 ms, 10 % |
|---|---|---|
| sent → at the host, median / p95 / max | 102 / 605 / 1065 ms | 774 / 2536 / 3463 ms |
| gap at the host while the player moves, p95 / max | 188 / 1043 ms | 1494 / 3302 ms |

## What the avatars look like on it (analyze.py per phase; Observed, one run each)
| Link | DLL's fixes | path_dev p95 / max | largest step | lag p95 | longest freeze | frozen while moving |
|---|---|---|---|---|---|---|
| 60 ms | on | 0.00 / 0.11 | 0.34 | 260 ms | 21 ms | 0.1 % |
| 150 ms | on | 0.03 / 1.45 | 1.30 | 522 ms | 66 ms | 0.9 % |
| 60 ms, one lost per 5 s | on | 0.00 / 0.95 | 0.40 | 572 ms | 357 ms | 7.8 % |
| 150 ms, one lost per 5 s | on | 0.05 / 2.19 | 0.58 | 1249 ms | 825 ms | 13.7 % |
| 60 ± 30 ms, 2 % | on | 0.01 / 0.54 | 0.41 | 696 ms | 537 ms | 11.8 % |
| 150 ± 75 ms, 10 % | on | 2.45 / 13.6 | 1.14 | 1503 ms | 2775 ms | 48 % |
| 60 ± 30 ms, 2 % | off (stock) | 7.79 / 32.6 | 33.3 | 1334 ms | 2185 ms | 8.1 % |
| 150 ± 75 ms, 10 % | off (stock) | 10.4 / 47.2 | 47.9 | 1477 ms | 569 ms | 5.5 % |

The netsim had shown the fixed avatar at 60 ± 30 ms / 2 % with a p95 lag of ~240 ms and 0–0.16 % frozen, at 150 ± 75 / 10 % with ~435 ms and ≤ 0.7 %. So **the fixes still beat stock on a lossy link** (no hops of 30 units, on the path), **but the avatar stops for about half a second at every lost packet**, where the netsim
let it walk on. Every number with simulated loss in this folder from before `6082861e…` is from the gentler link.

## What follows
- Item 9eb: the netsim models the window, the shared packets and the retry timer: done the same day, `2026-12-27-netsim-models-the-link.md` (with the finer rules of the timer, the pauses and the window, and a third relay session).
- Item 9f: shorten the hold. DirectPlay documents a longest pause between send attempts ([DPN_CAPS_EX](https://documentation.help/DirectPlay/dpn_caps_ex.htm), `dwMaxSendRetryInterval`); the game doesn't seem to set it (Derived: no such call in the decompile of its DirectPlay wrapper). Whether it helps: Unknown.

## Checked independently
A reviewer with their own script and packet decoder got the same holds, timers, windows and waits from the raw logs, and added the "as fresh as before" column. `relay.py`'s reading: 20 mutants, 19 killed by `test_relay.py`, one without effect.

## A trap found on the way
Windows can refuse the harness's request to take the focus from the last game started, silently: that game then ignores the injected menu clicks and no session starts (Observed: three failed starts in a row). `unfocus.ps1` now goes through that window's input queue and says so if it still fails.
