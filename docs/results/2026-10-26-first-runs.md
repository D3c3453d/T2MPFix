## Test results (2026-10-26, NewDark 1.29 MP, Steam build 1970, 2 instances on one PC, mission 1)

The "stock" rows here were measured with the steer function hooked for telemetry, which changed stock steering (see
"Stock steering reads uninitialized stack"): they are closer to `steer_fix` than to the real game.

Harness: `tools/qa/run_ab.sh` (A/B: identical session and bot, only the ini differs), metric `tools/qa/analyze.py`.
One player runs `tools/qa/bots/walker.txt` (walk, run, jump, strafe, turn, crouch, back, circle; 30 s loop), the
other stands still; 65 s measured. path_dev = distance of the shown avatar from the true path (lag excluded).

| Run | path_dev p95 | path_dev max | frames >1 unit off path | lag p50 | heartbeats/s |
|---|---|---|---|---|---|
| stock, client moving, localhost | 2.371 | 3.031 | 2338 / 5926 | 0.982 | 1.3 |
| T2MPFix, client moving, localhost | 0.002 | 0.077 | 0 / 5926 | 0.314 | 16.3 |
| stock, host moving, localhost | 2.367 | 3.041 (lag max 14.3, 1 warp) | 2360 | 1.053 | 1.3 |
| T2MPFix, host moving, localhost | 0.002 | 0.066 | 0 | 0.307 | 16.3 |
| stock, 60±30 ms, 2% loss | 2.428 | 3.38 | 2171 | 1.054 | 1.3 |
| T2MPFix, 60±30 ms, 2% loss | 0.004 | 0.094 | 0 | 0.648 | 16.3 |
| stock, 150±75 ms, 10% loss | 2.651 | 7.13 | 2328 | 1.291 | 1.3 |
| T2MPFix, 150±75 ms, 10% loss | 0.011 | 0.249 | 0 | 1.059 | 16.3 |

Network impairment is applied in the DLL in front of the heartbeat receiver (QA only; doing it there is simpler than putting
the hub's UDP chaos relay in front of DirectPlay's ports). Visual check: screenshot of the host's view
shows the client's avatar on the ground at the telemetry position (tools/qa shots, not committed).

The game transport is DirectPlay: Windows offers to install DirectPlay on the game's first launch, and the exe has
`Could not initialize DirectPlay` (0x683f60), `DPlay initialization error: %s (0x%X)`, `DPlayException` and
`cCDPlayer` RTTI. The exe imports no sendto/recvfrom/bind; DirectPlay's own DLLs do the socket work.

- Player cap: `cNetManager` field +0x136 (default 4 written at `0x438d39`), `SetMaxPlayers` = vtable slot 40
  (`0x43a230`, stdcall). Stock lobby with 4 instances: Client3 joining kicked Client1 and Client2 (reproduced).
  With the cap set to 5: all 4 stay and play.
- Upper bound: the host's DirectPlay8 `DPN_APPLICATION_DESC` (built at `0x68424d`: dwSize 0x48, flags 0x40 NODPNSVR)
  has `dwMaxPlayers = 8` (`mov [ebp+0x28],8` at `0x684254`, the only such write; no SetApplicationDesc later), so
  DirectPlay refuses a 9th peer whatever the game cap is. `max_players` is clamped to 8. The join handler
  (`0x437c20`) sends the joiner the other players' ids in a fixed `int[8]`, fine up to 10. 5 and 8 tested live (below).

