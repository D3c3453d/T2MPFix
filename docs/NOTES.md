# Thief II: The Metal Age: co-op notes

Working notes, written as I go. Observations, derived facts, guesses and unknowns are kept apart.

## Game identity (rule 5)

| Field | Value |
|---|---|
| Store | Steam, app 211740, buildid 1970 |
| Stock exe | `thief2.exe` (OldDark 1.18 + ddfix), SHA-256 `f21cfc6d5fa73404637621e06cb20cade31a733508692fa8f7296a078dc74386` |
| Engine | Dark Engine (Looking Glass), patched by NewDark (unofficial, closed source) |
| MP exe targeted | NewDark 1.29 `Thief2MP.exe`, SHA-256 `e86b0645295e24f85747607c106beb9e94e4c21314f09156d4813c931d521fe0` (5,615,616 bytes) |
| MP exe 1.27 (reference) | SHA-256 `a22b3d0e6a254fe5247019bbd5a4d93bcfec234b51e67adf898825a442d45927`, PE timestamp 2019-06-15 |
| OS | Windows (32-bit PE, i386); tested from WSL2 on Windows |

## Downloads (pinned)

| File | SHA-256 | Source |
|---|---|---|
| `t2_v127.zip` (NewDark 1.27) | `33caca92a14acdb366211b464fbaa73113e028e9d024c9636e5a74890157ce26` | TTLG t=146448 mirror (MediaFire, via bit.ly/2KV5oDU) |
| `t2_v129.zip` (NewDark 1.29) | `c2de1addf3e61b81ec55de6b4df0154d42a174b0c2e9fce4cc3c768855183952` | Google Drive id pinned in T2Fix `fetchresources.sh`; MD5 `991b0ad2…` matches the TTLG t=153456 post |
| `T2Fix_1.29-2026-09-16.exe` | `4982266e7777683285dcf88311377257fe6be8880010458b3c6255bf2c78730f` | github.com/Xanfre/T2Fix releases (not needed in the end: Inno 6.4.3, innoextract master can't parse it) |

## Sources

- Video guide (WungusDasPungus, "How to Make Thief 2 Multiplayer Actually Work"): https://www.youtube.com/watch?v=aRiVJqx9cnQ
- NewDark 1.27: https://www.ttlg.com/forums/showthread.php?t=146448 ("added multiplayer beta (separate executable)")
- NewDark 1.29: https://www.ttlg.com/forums/showthread.php?t=153456
- T2Fix: https://www.ttlg.com/forums/showthread.php?t=149669, https://github.com/Xanfre/T2Fix
- Figgis, SS2/T2 MP improvements: https://www.systemshock.org/index.php?topic=12190.0
- Global server: https://github.com/sungaila/NewDarkGlobalServer
- Costume add-on: https://github.com/vfig/t2mpfun

## Observations

- The "Thief 2 Multiplayer" in the hub directory (2007 fan mod for OldDark 1.18) is a different project. Since NewDark 1.27
  (2019-06-15) the NewDark team ships its own MP beta as `mp.zip` → `Thief2MP.exe`. The video and T2Fix use that one.
- 1.28 and 1.29 release notes list MP fixes for server-list and readables crashes and centered name labels. Nothing about
  avatar/ghost movement (release_notes.txt in t2_v129.zip).
- `mp_release_notes.txt` in 1.29's `mp.zip`: a beta, "do not expect a fully working game"; some missions have
  completion conditions only the host player can perform; an alive player revives a dead one by frobbing them, and it's
  game over only when all players are dead; no built-in chat.
- The MP exe uses the original Looking Glass "ghost" system: RTTI `cGhostLocalHash`, `cGhostRemoteHash`; net message names
  `GhostFullHB`, `GhostNormHB`, `GhostMiniHB`, `GhostHBTerse`, `GhostRotHB`, `GhostObjHB`, `GhostAIHB`. The only config
  vars are `ghost_local_frame_rate`, `ghost_local_process_ms`, `ghost_spew`, so no knob for remote smoothing.
- Figgis (2023) lists as unsolved: "Sometimes a remote player can get stuck on geometry and then warp to the proper
  position after a while." This matches the owner's bug report.
- Figgis's player-cap byte "offset 0x2F440 in Thief2MP.exe": in the 1.27 exe from t2_v127.zip that file offset is a function
  prologue (`6a ff 68 …`), not `04`. Resolved: the constant is at file offset 0x2F4FF in 1.27 and 0x3813F in 1.29
  (`mov [edi+0x136], 4`, see "Player cap" below); the offset is wrong, the finding (cap N+1) is right. The Google
  Drive patched exe from the video description returns 404 (checked 2026-10-26).
- YouTube transcript points: 4th player joining kicks two others (Figgis's patch fixes it); server browser crash in T2Fix
  1.27 (fixed in 1.29 per notes); teleports in FMs break sessions; items picked up by a client can vanish.

## Derived (from the Ghidra 12.2 decompile of the 1.29 MP exe; addresses are preferred VAs, base 0x400000)

Ghost (network object movement) pipeline:

| Address | Role |
|---|---|
| `0x5516e0` | per-frame ghost tick (dt ms): each local ghost `0x5556a0`, then each remote ghost `0x554980` |
| `0x5556a0` | local ghost: run the receiver's predictor on our own state, ask `0x554fe0` whether to send, send with `0x554d40` |
| `0x554fe0` | send decision (s = per-ghost scale, float [lg+8]; `0x437198` adds the player's local ghost with 1.0). Builds the heartbeat (pos from phys model +0x34), then sends if, among others, the velocity is off the last sent one by more than 4·s on an axis (`0x81a108` = 4.0, `0x555509`), the position is off the last sent one by more than 20·s on an axis (`0x81a220` = 20.0, `0x555568`) or off the receiver's prediction by more than 4·s (lg+0x3a, `0x555592`), the heading is off the prediction by more than 22.5° (with flag 2: any rotation off the last sent one by 45°), the mode or relobj changed, it starts or stops moving or turning, or the turn rate (or pitch) changed. No keep-alive: past 30 s since the last send (`0x5554c2`) it only adds one trigger (moved > 0.02 and a rotation check, `0x554a00`), so a resting player sends nothing (217 s seen). Minimum interval by ghost type table `0x889f1c` = {0, 500, 250, 100} ms (`0x55542e`); type 3 = player; a mode change sends before that check |
| `0x5539d0` | receive heartbeat (all message handlers `0x552620..0x552800` funnel here). Copies into the remote ghost's info block (+0x0c); adds the `AvatarZOffset` property to z |
| `0x553bd0` → `0x553520` | receiver prediction: gravity if not grounded, blend velocity, pos += vel·dt, then a raycast (`0x54a880`) that stops the prediction at walls |
| `0x553dc0` | steer the avatar toward the prediction: error d = pred − physics position. If \|d\|² > 144 (`0x81a9a0`) or flag 0x200000: warp via `0x5534c0` (which fails if the physics spheres don't fit there, `0x547220`). Else set a physics velocity d·2.0 (`0x819aa0`) or predicted velocity + d, so the avatar is moved by local physics, with collisions |
| `0x516c90` | object → physics model (`+0x34` position) |
| `0x41a940` | engine command line (EAX = string) |

Conclusion: the remote avatar is a locally simulated physics body chasing a coarse guess. It may be up to 12 units away
before the engine snaps it, collides with door frames and stairs that the real player passed, follows a gravity-and-raycast
prediction (sinks or floats until the next update), and the sender only corrects when the guess is 4+ units off. That
matches all reported symptoms. There is no config var for any of these thresholds.

UI and input facts (for test automation):
- The window procedure (`0x6999d0`) handles `WM_ACTIVATEAPP(FALSE)` by calling a pause method (vtable +0x5c), so an
  inactive window freezes the whole game loop (also what Figgis saw: saves stall until everyone alt-tabs back).
- Mouse events go to the Looking Glass mouse queue `0x689480` ({x, y, type, time, buttons}).
- `screen_dump` captures the 3D back buffer only, which is empty in menus.
- With the Windows session locked, D3D can't present and nothing can be tested live.

## Fix: T2MPFix (mod/, dinput.dll proxy)

Four independent fixes, one module each, each switched by its own `T2MPFix.ini` key (`mod/src/fixes.h`). A fix
that is off or whose signatures don't match hooks nothing; `T2MPFix.log` has one status line per fix and an
`active:` line. The core (`main.c`) owns the ghost hooks (`0x5516e0`, `0x554fe0`, `0x554d40`, `0x553dc0`) because QA
needs some of them with every fix off; the avatar fix plugs in through `ghost_send_force` and
`ghost_steer_pre`/`ghost_steer_post`, and each hook is installed only when a fix or QA needs it
(`ghost_hooks_needed`, unit tested). With all fixes and QA off nothing is hooked. The steer function `0x553dc0` is
hooked only for `recv_fix`: hooking it changes stock steering (fix 2), so telemetry reads the remote players by
walking the remote ghost hash `0x8c5a80` around the ghost frame instead. When the exe is the 1.29 MP one, the DLL pins
itself (`GetModuleHandleExW(…PIN…)`): the exe frees `dinput.dll` in an exit handler while the hooks still lead into
it (see "Normal quit and DLL lifetime").

1. Smooth remote players, two halves:
   - `send_fix` (`fix_send.c`): for the local player ghost, `0x554fe0` is forced to "send" every 50 ms while
     moving, turning or standing on terrain that moves, and the rest state is sent 4 more times after that. Measured
     16.3 heartbeats/s while moving vs 1.3/s stock.
   - `recv_fix` (`fix_recv.c`), only for senders whose sequence numbers show they run `send_fix` (≥ 11 sends/s,
     see "Sender classification by seq rate"): per remote player, buffer received states (receive time, pos, vel, heading) and show the
     state at now − delay (delay = 1.5 × mean gap + 2 × jitter, clamped 60..300 ms, changing by at most 10 % of the elapsed time; a gap over 150 ms counts
     as a stand only after a snapshot at rest; across a gap over 100 ms a jump or a fall follows gravity from the airborne end's
     velocity; after a hold, and where heartbeats are missing, it catches up along the path at 30 units/s, faster only in a long fall). The interpolated state is written into the ghost's prediction block and flag 0x200000 makes the
     stock steer code warp there. Past the newest state the avatar goes on for at most 100 ms along the last step, not along the heartbeat's
     velocity (along a wall that points into it), slowing down; in the air along the flight, not below the ground it began on. If the warp refused (the avatar's body doesn't fit: its one
     sphere stays at standing height when the player crouches) a place the sender reported, not relative to a lift, `0x559c30`
     (ObjPosUpdate) places it there on every such frame; a guess is never placed. See "recv_fix places avatars where the sender was".
   - Alone: `send_fix` gives receivers ~16 heartbeats/s, but their stock steering still sticks on the same geometry
     (path_dev no better than stock); `recv_fix` does nothing until a sender runs `send_fix`. Both pinned by
     `regress.sh` (send_only, recv_only).
2. `steer_fix` (`fix_steer.c`): a 6-byte patch in the stock steering, see "Stock steering reads uninitialized
   stack" below.
3. `max_players` (`fix_players.c`): `SetMaxPlayers(N+1)` once the net manager exists (below).
4. `damage_fix` (`fix_damage.c`): the damage filter hook, see "Lava does no damage" below.

## Results: one file per measurement (`docs/results/`)

Each file has the method, the numbers and what is Observed, Derived or Unknown. Newest last.

- [Test results (2026-10-26, NewDark 1.29 MP, Steam build 1970, 2 instances on one PC, mission 1)](results/2026-10-26-first-runs.md)
- [Test results (2026-10-28, modules, build `dinput.dll` `04d806c9…`, mission 1)](results/2026-10-28-modules.md)
- [Test results (2026-10-29, version 0.3, build `dinput.dll` `817cbee6…`)](results/2026-10-29-v0.3.md)
- [Test missions from text sources (spike, 2026-12-08)](results/2026-12-08-test-missions-spike.md)
- [Analyzer metrics beyond path_dev (2026-12-09, stored runs re-analysed, no game run)](results/2026-12-09-analyzer-metrics.md)
- [Heading and mode telemetry (2026-12-09, `818c8ea1…`, refine item 6)](results/2026-12-09-heading-and-mode.md)
- [Lift telemetry: lift desync vs avatar error (2026-12-09, `bcb83888…`, refine item 3b)](results/2026-12-09-lift-telemetry.md)
- [Remote avatars on the test FM, stock vs all fixes (2026-12-09, `817cbee6…`)](results/2026-12-09-remote-avatars-on-the-fm.md)
- [The avatar comes to rest correctly (2026-12-09, `1a7a42b2…`, refine item 7)](results/2026-12-09-rest.md)
- [send_fix on moving terrain (2026-12-09, `ee19faa3…`, refine item 4)](results/2026-12-09-send-fix-on-moving-terrain.md)
- [Sender classification by seq rate (2026-12-09, `8c1810c6…`, refine item 5)](results/2026-12-09-sender-classification.md)
- [Test-FM judges and harness made honest (2026-12-09)](results/2026-12-09-test-fm-judges.md)
- [Test missions: build and results (2026-12-09)](results/2026-12-09-test-missions.md)
- [Normal quit and DLL lifetime (2026-12-10, `d87924d3…`, refine item 8)](results/2026-12-10-normal-quit.md)
- [Regress bars that can fail: analyzer window, new metrics, bars.py (2026-12-13, `d87924d3…`, refine item 1b)](results/2026-12-13-bars-that-can-fail.md)
- [Verify what ran (setup, check_ran, netsim at work, crash dumps); baseline on the FM, lava, 8 players (2026-12-15, `d87924d3…`, refine item 2b)](results/2026-12-15-verify-what-ran.md)
- [A netsim that behaves like the game's transport; stock and fixed baselines under loss (2026-12-15, `bbd217a4…`, refine item 9a)](results/2026-12-15-realistic-netsim.md)
- [Forced stops, relobj changes and ends of turns go guaranteed; the offset band (2026-12-15, `d218d033…`, refine item 7b)](results/2026-12-15-guaranteed-forced-sends.md)
- [recv_fix no longer stutters on loss and jitter (2026-12-20, `d342b7b6…`, refine item 5b)](results/2026-12-20-recv-fix-loss-stutter.md)
- [recv_fix places avatars where the sender was, and no longer guesses into walls (2026-12-20, `494c8be5…`, refine item 5ca)](results/2026-12-20-placement-fallback.md)
- [recv_fix keeps to the arc of a jump when heartbeats are lost (2026-12-22, `11d483b7…`, refine item 5cb)](results/2026-12-22-jumps-across-a-gap.md)
- [Bursts, stalls, blackouts, unequal links and lifts under loss: stock and fixed (2026-12-22, `f4b3c4ec…`, refine item 9b)](results/2026-12-22-harder-network.md)
- [After an outage the avatar runs after its player instead of hopping (2026-12-23, `a847b852…`, refine item 9c)](results/2026-12-23-catch-up-after-an-outage.md)
- [A nearly vertical jump no longer drops back when a guess ends (2026-12-23, `982db3a1…`, follow-up to item 9c)](results/2026-12-23-jump-on-the-spot.md)
- [The catch-up no longer stalls at a landing above ~300 fps nor hops in a vertical fall (2026-12-25, `51f8f805…`, refine item 9d)](results/2026-12-25-catch-up-leftovers.md)
- [The QA tools report no pass or number they didn't earn; the simulated loss is too gentle (2026-12-25, tools only, refine item 2c)](results/2026-12-25-harness-leftovers.md)
- [What the game's real transport does with a lost packet: the sender stops for 0.5–1.1 s (2026-12-27, `11718578…`, refine item 9ea)](results/2026-12-27-real-transport-under-loss.md)
- [The netsim is a DirectPlay link per player and matches the real one; the fixed avatar misses the net bars on it (2026-12-27, `6082861e…`, refine item 9eb)](results/2026-12-27-netsim-models-the-link.md)
- [link_fix: copies of DirectPlay's packets, so a lost one no longer stops the avatar (2026-12-27, `ed0d714a…`, refine item 9f)](results/2026-12-27-link-fix.md)
- [`net_delivered_per_s` counts the heartbeats that arrived; a turn that starts inside a batch is held back (2026-12-27, `ed0d714a…`, refine item 3ca)](results/2026-12-27-heartbeats-that-arrived.md)
- [A turn that starts inside a batch of heartbeats is no longer held back: recv_fix reads the turn rate and the seqs (2026-12-27, `e028019a…`, refine item 5e)](results/2026-12-27-turn-hidden-in-a-batch.md)
- [A mantling player's avatar goes up and then onto the ledge, no longer through its corner (2026-12-27, `9e94ad8b…`, refine item 3cb)](results/2026-12-27-mantling-seen-remotely.md)
- [link_fix on a full line: no copies for a player whose line they fill; no more freezes from 3 kB/s each way, lag bar missed in places, worse than off below (2026-12-27, `4ccc22fe…`, refine item 9g)](results/2026-12-27-congested-link.md)

## Stock steering reads uninitialized stack (fixed by `steer_fix`)

Found when the module split moved code around in `hk_steer` and the *stock* control got worse (path_dev max 3.0 ->
7.5, lag p50 1.0 -> 3.0) with the same game. A/B with old and new DLLs split by side: only the receiver's DLL mattered.

`0x553dc0` (steer), moving player (`|pred vel|^2 > 1`), at `0x553f07`: `fld [esp+0x14]; fld [esp+0x10]; fld [esp+0x18]`,
`|.|^2` compared with 1.0, `jp 0x553fbd`. Those three floats are never written on this path (Ghidra: `local_24/20/1c`).
- `|garbage|^2 <= 1` -> `0x553fbd`: physics velocity = predicted velocity only. The avatar never closes the gap and
  trails until the 12-unit warp.
- otherwise: velocity = (pred - pos) + predicted velocity (pulls toward the prediction, time constant 1 s).
- The slots hold whatever the previous call at that stack depth left, so any hook in the call chain (our old
  `hk_steer`) changes the result. The old DLL happened to leave large values; the plain game doesn't.

Measured (host observes, client1 walks with stock sending, 70 s, mission 1):

| Receiver | path_dev p95 | max | lag p50 |
|---|---|---|---|
| real stock (steer not hooked, telemetry from the ghost hash) | 6.63 | 7.75 | 3.03 |
| stock behind the new `hk_steer` (no fix) | 6.49 | 7.52 | 3.06 |
| stock behind the old `hk_steer` (no fix), the "stock" of the earlier tables | 2.39 | 3.00 | 1.09 |
| patch: read `d = pred - pos` instead ("correct only when > 1 unit off") | 5.63 | 8.11 | 1.15 |
| patch: drop the branch (always correct), shipped as `steer_fix` | 2.37 | 3.04 | 1.09 |

So the earlier "stock" rows (path_dev max ~3) were stock plus our hook's lucky stack; real stock is ~7.7 here (later
runs: p95 6.5–7.3, max up to 17.7, set by a few snaps). The
`d` variant is the code's likely intent but is worse here, so `steer_fix` NOPs the `jp` at `0x553f35`
(`0f 8a 82 00 00 00` -> `66 0f 1f 44 00 00`), after checking 52 bytes from `0x553f07`.

## Lava does no damage in multiplayer (fixed by `damage_fix`)

Observed: Soulforge (mission 15, `miss16`): the lava trough next to the start does nothing in `Thief2MP.exe`, kills in
`thief2.exe`; the ladle (a physical object) hurts in both. Reproduced with all T2MPFix hooks off and `max_players=0`.

Traced with a throwaway logging build, step by step (each step logged on the live game):
- The lava is a water room whose cells carry flow group 2. Object 1739 (`Water Flow Group`, `FlowGroup` = 2) has
  stim sources FireStim and WaterStim. On a medium change the physics media callback (`0x486d00`) calls the flow
  propagator (`0xab9a70`, a `cPeriodicPropagator`), which links 1739 -> player and sends FireStim (intensity 14) now
  and every 1000 ms. This all works in MP.
- The player's receptrons: `M-GarrettDiffNormal` Amplify 0.8 (-> 11.2), then `FireDamaged` `damage` (effect 21,
  handler `0x596fc0`), which calls `IDamageModel::DamageObject` (`0x5a4da0`) with victim = player, culprit = 1739,
  amount 11-12.
- `DamageObject` runs the damage filters (`0x5963f0`, array at model+0x20). Filter `0x44bce0` (MP only, `__stdcall`
  (victim, culprit, msg, data)) zeroes the amount and returns 1, so `DamageObject` returns 1 ("status quo").
- Its logic: allow if not networking or if the victim is local-only; if the culprit is hosted here and the victim
  is a proxy, send the damage to the owner (`0x44c080`) and zero it locally; if the culprit is neither hosted here
  nor a proxy, zero it unless it has `LocalCopy` (the out value of that property query reuses an argument slot, so
  a missing property also blocks). Measured: player f1c 0 / f20 1 / f24 0, lava 1739 f1c 0 / f20 0 / f24 1
  (`IObjectNetworking` at `0xab83ac`, slots +0x1c proxy, +0x20 hosted here, +0x24 local only).
- Result: any damage whose culprit is a Local Only object is dropped on every machine. `dark_net.dml` makes
  `physical` objects Hosted, which is why the ladle works.

Fix: hook the filter; if the culprit is local-only and the victim is hosted here (not a proxy), return 0 (no
opinion) and let the damage through. Each machine applies it to the objects it owns (its own player; AI on the
host); proxies still go through the stock filter and stay blocked, so nothing is applied twice.
Verified: host and client each die within ~2 s in the Soulforge lava; the other player keeps full health.

## Lessons (candidates for playbook/lessons.md)

Sent to coop-anything `playbook/lessons.md`: `ret N` and `-mstackrealign` = 60, the hook that changes stock steering =
62 (61, the path-deviation metric, comes from the QA section), log each hop = 64, locked session = 65. The focus
one is already covered by lesson 23 and `playbook/methods.md`.

- `0x516c90` is `__stdcall` (`ret 4`) although Ghidra shows a plain one-argument function. Calling it as cdecl drifted
  ESP by 4 per call and crashed both games on the first in-mission frame. Check `ret N` of every engine function you
  call, not only the decompiler's signature.
- Hooks called from MSVC code get a 4-byte-aligned stack; clang/gcc for i686 assume 16 and emit `movapd` to the stack.
  Build hook DLLs with `-mstackrealign`. The fault shows up as an access violation at address 0xffffffff.
- Thief2MP pauses its whole loop on `WM_ACTIVATEAPP(FALSE)`, and only accepts injected mouse events while its window
  is *not* the foreground window. For two instances on one desktop: subclass the window, swallow deactivation, send a
  synthetic activate, and keep both windows in the background. Mouse coordinates are in a space scaled 1.28 from the
  800x600 client (menus are 640x480-based).
- When a stimulus "does nothing", log each hop (propagator -> sensor -> receptron -> effect -> damage model ->
  filters) on the live game before reading more decompile: here the decompile of the stimulator had "unreachable"
  blocks removed, and the real cause was a damage filter three layers further down.
- A hook in front of an engine function can change that function's behaviour without touching its data: the
  stock steer code reads stack slots it never writes, so what our hook left there decided whether avatars drift.
  Measure the stock control with nothing hooked in that call chain, and A/B a refactor's *stock* mode too.
  Seen again 2026-12-09 (refine item 3b): adding telemetry columns in `hk_steer` moved the recv_fix-only mode (steer
  hooked, steer_fix off) from path_dev max ~3 to ~7.3 in two regress runs; modes with steer_fix on were unchanged.
- A locked Windows session makes every visual or input test fail silently (D3D can't present); check `LogonUI` first.
- When an editor builds content from text, check the saved file, not the editor's silence: DromEd dropped a bare DML
  link line together with every later link, and an object whose name matched an archetype, without a message. A
  checker that reads the saved mission back (`gen.py --check`) found both.
- Before blaming generated content, run the same bot on the original game's content: our ladder "didn't climb", and
  neither did LG's, because the climb needs the view pitched up.

## Unknowns

- Remote players on elevators and moving platforms are measured (sections "Lift telemetry" and "send_fix on moving
  terrain": relative heartbeats are interpolated, not stock; v0.3's send_fix fell back to the stock rate there), so
  are ladders, rope arrows and swimming ("Remote avatars on the test FM"), mantling (`results/2026-12-27-mantling-seen-remotely.md`), and the
  avatar's heading and heartbeat mode ("Heading and mode telemetry"). Saves/loads, a session over
  the Internet (network impairment was only simulated in the DLL): the avatar quality is not measured. The test FM now has a zone with known coordinates for
  each, and the local player passes them all (see "Test missions: build and results").
- Mission changes and fan missions: the host goes mission 1 → 2 → campaign end in the test FM, and clients load the
  FM (2 and 8 players); a mission change with clients connected is not tested.

Resolved: player heartbeat rate and warp threshold (see "Derived"); several `Thief2MP.exe` instances run on one PC
(tested with 4).
