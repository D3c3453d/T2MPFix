# The QA tools report no pass or number they didn't earn (2026-12-25, refine item 2c)

QA only: the DLL is unchanged (`51f8f805fa26269a…`). Evidence labels: Observed, Derived, Unknown.

## Is the simulated network's loss honest? No: too gentle (Derived from the specification)
Microsoft's [MC-DPL8R], read page by page:
- [3.1.5.2.1](https://learn.microsoft.com/en-us/openspecs/windows_protocols/mc-dpl8r/7ea622d4-39e7-4a0a-98b7-804c7a45a2e3): a packet that arrives out of order is queued "until it receives either" the missing one, or "a subsequent packet with a send mask indicating that the missing packet or packets did not use PACKET_COMMAND_RELIABLE and will never be retried".
  So a lost heartbeat holds up what follows it **whether or not it was guaranteed**.
- The receiver reports the gap after 20 ms ([3.1.2.2](https://learn.microsoft.com/en-us/openspecs/windows_protocols/mc-dpl8r/5569685f-f592-4c35-b552-a527323b94c5)); the sender then shortens the retry timer to 10 ms ([3.1.5.2.3](https://learn.microsoft.com/en-us/openspecs/windows_protocols/mc-dpl8r/7de4fc97-3635-4702-8b2e-40996363bb95)), otherwise it is 2.5 round trips + 100 ms, and when it ends an unreliable packet is announced as dropped ([3.1.6.5](https://learn.microsoft.com/en-us/openspecs/windows_protocols/mc-dpl8r/e405cf91-2da4-46c8-8326-4ead570d16c8)),
  within 40 ms ([3.1.2.3](https://learn.microsoft.com/en-us/openspecs/windows_protocols/mc-dpl8r/40c7f0ce-04aa-433c-8c55-1179630a9f61)). All of these are recommendations ("SHOULD"); what Windows' DirectPlay does is Unknown.
- Derived, for 16.6 heartbeats/s and a one-way delay d: a lone lost heartbeat makes a gap of 150–190 ms + 2 d, without the shortened timer 200 ms + 5 d. Our netsim: 120 ms if it wasn't guaranteed, 120 ms + 2 d if it was.

| One way | netsim, not guaranteed | netsim, guaranteed | specification | without the shortened timer |
|---|---|---|---|---|
| 60 ms | 120 | 240 | 270–310 | 500 |
| 150 ms | 120 | 420 | 450–490 | 950 |

Every result with simulated loss in this folder was measured on that easier link. Changing the netsim is its own item (9e).

## Why the stock control sometimes failed on its height (Observed)
In `regress.sh` a stock avatar really sits 1.5–4 units low twice in 70 s, for about 12 s each, after two of the walker's jumps (then it climbs back while the player stands). That is about half the run, so the median height, which
`analyze.py` took as the avatar's offset, said which half was longer: mostly 1.35, 1.17 in the run that failed, 0.69 once. In that run the last seconds sat low (1.1) where the next run's sat high (2.0). recv_fix was off: not our code.
A stock-steered avatar is now judged by the share of frames, with the true player on level ground for 1.5 s, in which it is at the right height: 0.40–0.89 in 130 stored runs, bar ≥ 0.25. Its low stretches count as deviation from the path. One that recv_fix steers is
still judged by its height over the whole run, now at the one lag that fits the run best, so a sunk one is caught even while its player jumps.

## analyze.py, old → new on 348 stored runs (Observed)
- 166 recv_fix-steered runs outside the test FM: 153 identical, 11 differ by rounding (distances by ≤ 0.001, a few frames more or less over a limit), and the two of the bot that jumps on the spot are right now
  (offset z 0.06 → 1.41, false path deviation of up to 1.36 gone). 9 runs lose a false offset warning, none gains one.
- `path_dev_rel` counts the pieces of path at its window's edges: changes ≤ 0.001. New warning when the machines number a lift differently: no stored run has it.
- CPU time for all of them 7312 s → 1922 s; the longest runs on lifts take about a third.
- No result (no telemetry) is now exit 1, not 0.

## The scripts (each with an offline test that failed before: `tools/qa/test_scripts.py` runs the real scripts with a stand-in for the game)
| Before | Now |
|---|---|
| `testmap.sh` with `--zones`, `SKIP_LAVA`, `SKIP_OFFLINE` could end in ALL PASS | PARTIAL, with what was left out |
| `run_ab.sh 70 stock stock` wrote both runs into one folder; no mode at all, or forgotten seconds, passed | refused before a lane is touched |
| after a failed launch, or a lane that ran something else, `run_ab.sh` and `fm_remote.sh` went on and tried twice | they stop there, say why, end a game that did start and leave no numbers |
| `testmap.sh`, `lava.sh`, `players.sh` and regress's mixed run ended with a kill | a normal quit, checked |
| a QA command over 159 characters ran as two, the 65th was lost | `lanes.py` refuses them |
| late telemetry after a crouch target failed a target already judged | noted, not failed; a game that didn't run the batch still fails it |
| TESTMAP.md described looser judges than `testmap.py` applies | the same rules |

Closed without a change: `check_ran` compares the DLL's *file*, which is what the game loaded (Derived: only our DLL writes the log it reads, and a loaded DLL's file can't be replaced). For item 17 (a DLL change): the log names no build; the L row's relobj is one decision old.

## Game runs (Observed, idle PC, `51f8f805`)
- `regress.sh`: ALL PASS on the first run; stock path_dev max 7.92, fixed 0.070 / 0.088 / 0.285 (localhost / 60±30 ms 2 % / 150±75 ms 10 %), every frame steered; normal quit 8 runs, 16 logs (the mixed run is new).
- `testmap.sh`: ALL PASS (58 + 2 + 2 targets), three normal quits, also with the player dead in the lava. `--zones X` without the offline and lava parts: PARTIAL.
- `lava.sh 0` and `1`: PASS. `players.sh 8 client8`: PASS, nine normal quits.
- A launch that really failed (client1's exe moved away): one try, the reason, no game left running, no summary.
- `fm_remote.sh fixed` on the pool zone: done, 4 of 4 targets, path_dev max ≤ 0.17.
- The jumping bot on localhost, for the first time with a path_dev that means something: no warning, max 0.004 on the frames recv_fix steers. The run's own max is 0.65, all of it in the first 9.6 s, before this player counted as a fast
  sender (short jumps with stands between them): until then their avatar is stock-steered. In two stored runs of this bot (150±75 ms, 20 % loss) that took 3.5 and 7.9 s; a walking player needs under 2 s after both are in the mission.

## Review
An independent review found forgotten seconds, the exit code without a result, and that a sunk stock avatar of a player who jumps all the time still passed: fixed, each with a test. 27 mutants of the changed lines: 25 killed, 2 without effect on a verdict.
