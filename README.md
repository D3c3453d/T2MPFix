# T2MPFix: fixes for Thief 2 multiplayer (NewDark 1.29)

Four separate fixes for Thief II multiplayer, each with its own switch in `T2MPFix.ini`:

1. **Smooth remote players** (`send_fix` + `recv_fix` + `link_fix`): the other players' avatars no longer show up in
   the wrong place (lagging behind, sticking on door frames and stairs, walking through walls, floating,
   vanishing), nor stop for half a second or more whenever the connection loses a packet.
2. **Stock steering bug** (`steer_fix`): players that fix 1 doesn't cover (those without T2MPFix) no longer
   drift several units behind, caused by an uninitialized read in the engine's steering code.
3. **Player limit** (`max_players`): up to 8 players can play (DirectPlay's limit) without anyone being dropped;
   stock's cap is off by one, so the last player to join drops others. Example: a 4th player joining kicks two others.
4. **Environmental damage** (`damage_fix`): hazards each game runs locally hurt players again; stock
   multiplayer drops their damage. Example: lava does nothing.

**Everyone in the session should install it.** The avatar fix changes how often your own position is sent as
well as how the others are shown. A player without it is still shown by the stock code (plus fix 2 on the
machines that have T2MPFix), but only players who have it are shown smoothly. It only works with the NewDark
1.29 multiplayer exe (`Thief2MP.exe` from `t2_v129.zip` / T2Fix 1.29 with the multiplayer component). With any
other exe it does nothing.

## Install

1. Have a working Thief 2 + NewDark 1.29 + multiplayer install (T2Fix 1.29 from
   https://github.com/Xanfre/T2Fix, tick "Thief 2 Multiplayer Beta"). Everyone must use the same version.
2. Copy `dinput.dll` and `T2MPFix.ini` from the release zip into the game folder (next to `Thief2MP.exe`).
3. Start `Thief2MP.exe` as usual. A `T2MPFix.log` file appears in the game folder; its first line
   should say `T2MPFix 0.3 on Thief2MP 1.29`.

Hosting and joining are unchanged: the host forwards port 5198 (5199 too for the global server) or
everyone uses a LAN VPN.

Uninstall: delete `dinput.dll` and `T2MPFix.ini`. Single-player `thief2.exe` is not affected.

## The four fixes

Each fix is its own module (`mod/src/fix_*.c`) with its own key in `T2MPFix.ini`. A fix that is off, or
whose engine code doesn't match, hooks nothing and leaves that part of the game stock; the others are not
affected.

### 1. Smooth remote players: `send_fix`, `recv_fix` and `link_fix`

The stock engine sends a player's position only when the receiver's dead-reckoned guess is 4+ units
off, moves the remote avatar as a local physics body chasing that guess (colliding with the world on
the way), and only snaps it into place when it is 12 units off. The fix has two halves, one on each end:

| Key | Default | Half | What it does |
|---|---|---|---|
| `send_fix` | 1 | sending (`fix_send.c`) | While you move or turn, or ride a moving lift or platform, send your position every 50 ms (measured ~16/s, ~18/s on a moving lift; stock: about 1.3/s, 0.1–0.3/s on a lift); a stop goes guaranteed, as in the stock game; after it, send where you stand 4 more times, 0.3 s apart, so a lost packet doesn't leave you shown in the wrong place |
| `recv_fix` | 1 | receiving (`fix_recv.c`) | Buffer the received positions and place each player on their interpolated real path, about 0.1 s behind, with the engine's own teleport, instead of steering their body through local physics |
| `send_interval_ms` | 50 | sending | Send interval while moving (receivers also use it as the expected gap) |
| `delay_min_ms` / `delay_max_ms` | 60 / 300 | receiving | Bounds for the display delay (it adapts to your connection's jitter) |

The third part keeps lost packets from stopping everything. The game's transport (DirectPlay) sends nothing new behind a
lost packet until its own timer repeats it: ~200 ms + 6 × the one-way delay, 0.5 s on a 120 ms ping, and the avatar stands still.

| Key | Default | Half | What it does |
|---|---|---|---|
| `link_fix` | 1 | sending (`fix_link.c`) | Send each small DirectPlay packet again 20, 60 and 120 ms later, as an exact copy (the receiver drops what it already has, so it needs no mod). Also keep DirectPlay's pauses between repeats at 1 s at most (stock: up to 5 s), so the game goes on soon after an outage. Costs 3–6 kB/s more upload per other player; while the copies themselves fill a slow line, that player gets none, until packets get lost without them (`T2MPFix.log` says when) |
| `link_copies` / `link_copy_ms` | 3 / 20 | sending | How many copies at most (0–3), and when the first one goes |

Measured on the real transport, a walking player seen by another: at 60 ± 30 ms one way and 2 % loss the avatar stood still for 8–12 % of the
time without `link_fix` and about 0.1 % with it; at 150 ± 75 ms and 10 % loss, 48 % and 0.3–1 %.

On a slow line of its own the copies stop after a few seconds. From 3 kB/s each way the avatar then stood still for at most 0.3 % of the
time in 94-second tests, as without `link_fix`; in some of them it was shown up to 0.08 s later. **Below 3 kB/s each way (about a modem) set `link_fix=0`:**
at 2 kB/s it stood still for 3–61 % of the time with `link_fix` and 1–6 % without, on a line that queues 0.2 s.

The first two halves can be switched independently, but only work together. `recv_fix` only interpolates a player
whose send rate proves they run `send_fix` (counted from the heartbeats' sequence numbers, so lost packets don't
hide it; about half a second of sending is enough, standing on a moving lift included); anyone else keeps the stock
steering (see fix 2). A sender below about 23 frames per second sends too slowly to be told apart from stock and
keeps stock steering. `send_fix`
alone doesn't help either: a receiver without `recv_fix` gets ~16 updates a second instead of ~1.3, but its stock
steering still lags and sticks (measured: no better than stock, see Results).

### 2. Stock steering bug: `steer_fix`

| Key | Default | What it does |
|---|---|---|
| `steer_fix` | 1 | For a moving remote player, the engine's steering code decides whether to pull the avatar toward its predicted position by testing three stack values it never wrote. In the 1.29 MP exe the test fails, so the avatar only follows the predicted velocity and drifts behind (several units) until the 12-unit snap. This 6-byte patch (`fix_steer.c`) always pulls it toward the prediction. 0 = stock |

It only matters for players that `recv_fix` doesn't interpolate: players without T2MPFix, or everyone if you
turn `recv_fix` off. Such a player's path deviation: p95 7.1 / max 14.9 units with the stock code, 2.6 / 3.5 with
`steer_fix` (see Results).

### 3. Player limit: `max_players`

| Key | Default | What it does |
|---|---|---|
| `max_players` | 8 (0 in code) | Lets N players join: the host sets the engine's player cap to N+1 (Figgis's finding). At the stock cap the last player to join gets others kicked. Example: stock's cap is 4, so 3 fit and a 4th joiner kicks two others. 0 = leave stock. At most 8 (higher values are clamped): the game's DirectPlay session holds 8, and a 9th player waits at "Joining Game..." forever without disturbing anyone. **Keep 8**: N is not a limit that refuses players. With a smaller N, an (N+1)th player can still join and gets others kicked, as in stock (tested: `max_players=3`, a 4th joiner kicked two). Only the host's value matters. Tested with 3, 4, 5 and 8 players |

### 4. Environmental damage: `damage_fix`

| Key | Default | What it does |
|---|---|---|
| `damage_fix` | 1 | Hazards each game runs locally (local-only objects) hurt players again. Stock multiplayer zeroes their damage on every machine; with this, each player's own game applies it to them. Example: lava. 0 = stock |

### Other settings

| Key | Default | Meaning |
|---|---|---|
| `telemetry` | 0 | Write `T2MPFix_tel.csv` for debugging |

## Turning a fix off

If a NewDark update ever fixes one of these problems itself, set that key to 0 (for the avatar fix,
everyone sets `send_fix=0`, `recv_fix=0` and `link_fix=0`). `T2MPFix.log` lists each fix on startup:

```
send_fix: on
recv_fix: off in T2MPFix.ini
steer_fix: on
link_fix: on
max_players: on
damage_fix: on
active: send_fix steer_fix link_fix max_players damage_fix
```

With all of them off it hooks nothing and is a plain `dinput.dll` pass-through. Note that a new NewDark exe
also has new addresses: T2MPFix recognises only the 1.29 `Thief2MP.exe` and does nothing on any other
exe until it is ported. To remove a fix from the code, delete its `mod/src/fix_*.c`, its line in `fixes[]` in
`mod/src/main.c` and its entry in `tools/build.sh` and `mod/Makefile`.

Addresses, the derivation and all measurements: [docs/NOTES.md](docs/NOTES.md).

## Results

Two real game instances on one PC on mission 1, one player driven by a movement bot (walk, run, jump, strafe,
crouch, turn), the same session with each set of fixes (`tools/qa/regress.sh`, 2026-10-29, build `817cbee6…` =
version 0.3). path_dev = distance in Dark units of the shown avatar from the player's true path; "off>1" = frames
more than 1 unit off it. "stock" is the real game: the steer function is not hooked (telemetry reads the ghost
table instead). Stock's max depends on a few snaps and varies from run to run (7.7, 17.7, 14.3 and 14.9 in the
last four runs); its p95 stays at 6.5–7.3.

```
PASS stock localhost (control)    travelled  285.8  path_dev p95 7.052 max 14.870  off>1  4346  jumps 2  lag p50 3.03  hb/s 1.3  fixed 0/7119
PASS fixed localhost              travelled  286.1  path_dev p95 0.003 max 0.134  off>1     0  jumps 0  lag p50 0.30  hb/s 16.4  fixed 6802/7120
PASS fixed 60+-30ms 2% loss       travelled  285.2  path_dev p95 0.005 max 0.209  off>1     0  jumps 0  lag p50 0.61  hb/s 15.6  fixed 6780/7112
PASS fixed 150+-75ms 10% loss     travelled  285.2  path_dev p95 0.006 max 0.245  off>1     0  jumps 0  lag p50 0.98  hb/s 11.4  fixed 6710/7100
PASS send_fix only                travelled  287.0  path_dev p95 9.764 max 11.877  off>1  4154  jumps 2  lag p50 2.13  hb/s 16.4  fixed 0/7119
PASS recv_fix only                travelled  285.9  path_dev p95 2.676 max 3.658  off>1  2996  jumps 1  lag p50 1.13  hb/s 1.3  fixed 0/7122
PASS steer_fix only               travelled  286.7  path_dev p95 2.626 max 3.509  off>1  2981  jumps 1  lag p50 1.12  hb/s 1.3  fixed 0/7126
PASS mixed (mover without fix)    travelled  284.3  path_dev p95 2.578 max 3.424  off>1  2816  jumps 1  lag p50 1.09  hb/s 1.3  fixed 0/6891
ALL PASS
```

- "fixed" = all fixes on. "mixed": the mover has no T2MPFix; the observer's `steer_fix` handles them.
- "send_fix only": a player with T2MPFix seen by a player without it is shown no better than stock, usually a
  bit worse (path_dev p95 9.8 vs 7.1 here, 9.2 vs 6.5 on 2026-10-28: the stock steering bug with more frequent
  updates). Everyone in the session should install T2MPFix.
- "recv_fix only": `steer_fix` is off, but the result matches it: the stock steering's uninitialized read
  happened to go the good way behind this build's hook. `steer_fix` makes that deterministic.

Each fix on its own, with every other fix off:
- `max_players=4`: 4 instances all join and play; with `max_players=0` the 4th joiner drops the others
  ("Network Connection Lost!" while the host waits forever).
- `max_players=5` and `=8`: 5 and 8 instances play mission 1, each seeing all the others every second for 60 s; a 9th
  instance stays at "Joining Game..." and drops no one, even with the clamp removed (`tools/qa/players.sh`).
- `max_players=3`: 3 instances play; a 4th joining the lobby kicks Client1 and Client2 (the stock bug one player
  later), so a smaller value is not a way to keep players out.
- `damage_fix=1`: on Soulforge (mission 15) the player dies in the lava; with `damage_fix=0` they stand in it at
  full health (`tools/qa/lava.sh`).
- With all fixes off (and QA off), nothing is hooked or patched; the game runs as stock.
- Quitting normally (the in-game menu's Quit, then the main menu's Quit, or the `quit_game` command), from a mission
  or from the main menu, host and client, with the shipped settings and with QA on: the game exits by itself, no
  crash. The exe unloads `dinput.dll` in an exit handler; T2MPFix pins itself, so it stays loaded (and its hooks
  valid) until the process ends, and its log ends with `exit: …; process exit (…, pinned)`.

## Known issues

- Elevators and moving platforms (tested on the test FM's lifts): positions are sent relative to the lift. Since
  v0.3 `send_fix` keeps sending while the lift moves (v0.3 fell back to the stock rate there), and once the
  receiver interpolates, the avatar stays on its lift (within 0.001). Since the receiver recognises the sender by
  its send rate (refine item 5), that happens within about 0.5 s of sending, also for a rider standing still on a
  moving lift; in our lift runs every frame on the lifts was interpolated. Before, it took up to 10 s, and the
  avatar drifted off a vertical lift (up to ~10 units) and trailed a platform by ~1 unit meanwhile.
- Ladders, rope arrows and swimming: remote avatars measured on the test FM with all fixes (one run, DLL `818c8ea1…`
  of 2026-12-09), at most 0.16 off the path (ladder 0.05, rope 0.09). Climbing onto ledges (mantling, 2026-12-27): at most
  0.01 off, 0.44 with 150 ms of delay and 10 % loss (one run); stock 4 to 14.
- On a connection that loses packets, each lost packet still stops the other players for about half a second (60 ms one way) to a
  second (150 ms): the game's network library waits that long before it goes on (measured on one PC, 2026-12-27; stock too).
- Not tested yet: saves/loads, mission changes with clients connected, a session over the Internet
  (loss and delay were simulated, in the DLL or by a relay on one PC).
- AI and other networked objects still use the stock ghost code.
- NewDark's own MP limits stay: some missions have completion objectives only the host can do (its release notes).
- Alt-tabbing still pauses that player's game, which stalls things like saving for everyone (stock behaviour).

## Build

Needs Docker (the compiler runs in a container; nothing is installed on the host), or on Linux and
WSL bubblewrap: `BUILD_CONTAINER=bwrap tools/build.sh` (see `tools/bwrap_run.sh`).

```sh
tools/fetch_tools.sh        # pinned llvm-mingw 20261006 into tools_build/, SHA-256 checked
tools/build.sh              # -> mod/build/dinput.dll
tools/package.sh 0.3        # -> dist/T2MPFix-0.3.zip
```

The build is reproducible: the same source gives a byte-identical `dinput.dll` (no PE timestamp), so you
can rebuild a release and compare its hash with the one in the release description. The zip itself is not byte-identical (file times).

Releases are built by GitHub Actions (`.github/workflows/build.yml`) from source: every push to `main` or a `v*` tag,
every pull request and every manual run builds, runs `make -C mod test` and `test_analyze.py`, and uploads the zip as a run
artifact. To release, bump the version in `mod/src/main.c`
(`T2MPFix <version> on Thief2MP`), then `git tag v<version> && git push origin v<version>`. The workflow
creates a draft release with the zip and a description from `.github/release-notes.md` plus the hashes;
check it and publish it.

## Tests

- `make -C mod test`: unit tests for the interpolation, the damage rule, the hook selection (and what a DLL detach
  means for the hooks), `send_fix`'s
  decision with the lift speed, `recv_fix`'s sender classification on simulated streams (frame rates, loss,
  jitter, lifts, stock senders, sequence wrap and restarts), the schedule of the QA network simulator, `link_fix`'s copies and when it leaves them out, and a hook that fails to enable (host gcc).
- `python3 -I tools/qa/test_analyze.py`: self-test of the analyzer (path deviation, freeze, sink/float offset, lag,
  rest error, mark windows, heartbeat matching and ghost choice, on lifts the lift desync between the machines
  and the avatar's error in the lift's frame, and the avatar's heading error and heartbeat-mode mismatch: crouch,
  swim, climb).
- `python3 -I tools/qa/test_lanes.py`: the lane helpers (evidence keeping, run metadata, FM hash, the DLL's exit
  line); no game needed.
- `python3 -I tools/qa/test_scripts.py`: the shell scripts below, run with a stand-in for the game: failed launches,
  repeated modes, partial runs, quits; no game needed.
- `python3 -I tools/testmap/test_testmap.py`: the test FM's spec and generator, `gen.py --check`, and the judges of
  `tools/qa/testmap.py` on made-up telemetry (set `TESTMAP_TEMPLATE` to also test a generation).
- `tools/qa/lava.sh <0|1>`: `damage_fix` on Soulforge's lava (host alone, needs the host lane; the QA command
  `place x y z` puts the player in the lava, telemetry confirms it).
- `tools/qa/regress.sh`: the A/B table above, with real games on one Windows PC driven from WSL
  (~16–19 min, needs an unlocked desktop). Set up the lanes first: put a copy of a clean Thief 2 install in
  `local/vanilla/` and the zips from `t2_v129.zip` in `downloads/nd129/`, then
  `tools/make_lane.sh host` and `tools/make_lane.sh client1` (lanes go to `$T2_TEST_DIR`, which
  must be set: a folder on a Windows drive, as a WSL path, e.g. `/mnt/c/thief_coop_test`). The DLL's QA mode
  (`[qa]` in the ini, see `mod/src/qa.c`) drives the menus and the bots; the game windows must not be the
  foreground window while it runs. Every run ends with a normal quit (`lanes.py quit_games`), and each game's log
  must end with a `process exit` line (the DLL stayed loaded until the process ended).
- `tools/qa/testmap.sh`: the test FM (one zone per feature: doors, stairs, drops, mantling, crawlspace, ladder, rope,
  pool, lava, lifts, a moving platform, a teleport, AI, items, a mission change) on the host lane (~10 min): offline
  tests, a build check, every target of `tools/qa/testmap.py`, mission 1 → 2 → campaign end, lava with `damage_fix` 0
  (the player must live) and 1 (the player must die). Swimming is judged by the player's heartbeat mode, "stay short"
  targets need the bot to reach the obstacle, and a missing batch of telemetry fails the target. Every result JSON
  records the lane, mode, `dinput.dll` and FM SHA-256 (`lanes.py meta`), and `lanes.py setup` keeps the previous run's
  log, telemetry and crash dump in `tools/qa/results/lanes/`. Build the FM first with `tools/testmap/build.sh` (DromEd
  1.29 in a `dromed` lane: see the header of `build.sh` and the "Test missions" results listed in
  [docs/NOTES.md](docs/NOTES.md)); the built missions stay outside this repo. Coordinates and expectations:
  [docs/TESTMAP.md](docs/TESTMAP.md).
- `tools/qa/fm_remote.sh <mode>...`: a remote player's avatar on the test FM (host and client1 lanes, one game run per
  mode, ~6 min each): the host walks the zones' targets (`testmap.py --marks`, one window per target), client1 watches,
  `analyze.py` measures every window and `tools/qa/fm_table.py` prints the target × mode table and, for lifts and
  platforms, a table that splits the error into the lift desync and the avatar's own error, and a heading and
  mode table (`python3 -I tools/qa/test_fm_table.py` tests it).
- `tools/decompile.sh <Thief2MP.exe>` (after `tools/fetch_tools.sh ghidra`): the Ghidra decompile the
  addresses in `mod/src/engine.h` come from. Keep its output local.

## Layout

| Path | What |
|---|---|
| `mod/src/main.c` | core: exe check, config, log, the ghost hooks the avatar fixes plug into, telemetry, bot, network impairment |
| `mod/src/fixes.h` | the fix module interface and which ghost hooks are needed (unit tested) |
| `mod/src/fix_send.c` | fix 1, sending half (`send_fix`): force a heartbeat every 50 ms while moving |
| `mod/src/send_rule.h` | when `send_fix` forces a heartbeat, and the lift speed (no engine dependencies, unit tested) |
| `mod/src/sender_class.h` | `recv_fix`'s sender classification from the heartbeat sequence numbers (no engine dependencies, unit tested) |
| `mod/src/fix_recv.c` | fix 1, receiving half (`recv_fix`): interpolated placement, a log line when a sender's class changes |
| `mod/src/fix_link.c` | fix 1, against lost packets (`link_fix`): copies of DirectPlay's packets, short retry pauses |
| `mod/src/resend.h` | which packets `link_fix` copies, when, and how many bytes that may cost (no engine dependencies, unit tested) |
| `mod/src/adapt.h` | how many copies each player gets: none while they fill the line (no engine dependencies, unit tested) |
| `mod/src/fix_steer.c` | fix 2 (`steer_fix`): patch for the stock steering's uninitialized read |
| `mod/src/fix_players.c` | fix 3 (`max_players`): player cap N+1 |
| `mod/src/fix_damage.c` | fix 4 (`damage_fix`): damage filter hook |
| `mod/src/damage.h` | when local-only damage (e.g. lava) is let through (unit tested) |
| `mod/src/interp.c` | snapshot buffer and interpolation (no engine dependencies, unit tested) |
| `mod/src/engine.h` | Thief2MP 1.29 addresses, struct offsets, byte signatures checked at startup |
| `mod/src/qa.c` | QA channel: injected mouse input, engine commands, window activation |
| `mod/src/proxy.c` | forwards the real `dinput.dll` exports |
| `mod/third_party/minhook` | MinHook v1.3.3 (BSD-2-Clause, see its LICENSE.txt) |
| `tools/qa/` | lane control, A/B runner, analyzer, bots |
| `tools/testmap/` | test FM generator (`spec.py` → `gen.py` → DromEd via `build.sh`), unit tests |
| `tools/win/` | PowerShell helpers for window placement and screenshots |
| `tools/re/` | PE, minidump and command-table helpers |

## License

MIT, see [LICENSE](LICENSE). `mod/third_party/minhook` keeps its own BSD-2-Clause license.

## Credits

- NewDark team for the 1.29 multiplayer beta; Figgis (systemshock.org topic 12190) for the player-cap finding.
- MinHook by Tsuda Kageyu.
