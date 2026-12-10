## Test missions: build and results (2026-12-09)

The test FM `t2mpfix_test` is generated from `tools/testmap/spec.py` by `gen.py` (brushes, DML, DromEd build script,
`missflag.str`, `goals.str`, `zones.json`, `docs/TESTMAP.md`) and built by `tools/testmap/build.sh` in the `dromed` lane
(~20 s for both missions; `gen.py --check` then checks every spec object, link and script module in the saved missions,
and since 2026-12-09 brushes, positions, headings and key properties). The built `.mis` files stay in the workspace
(`local/testmap/`), never in this repo. Mission 1 holds one zone per feature (hub H, doors D, stairs and drops SF,
mantle M, crawlspace C, ladder and rope LR, pool W, lava V, lifts E, platform and teleport PT, AI A, items I, exit X);
mission 2 is one room with an exit. The coordinates and expectations are in [TESTMAP.md](../TESTMAP.md).
`tools/qa/testmap.py` places the local player on each target through the QA channel and judges the telemetry `L` rows;
`tools/qa/testmap.sh` runs everything (offline tests, build check, mission 1 → 2 → campaign end, lava with `damage_fix`
0 and 1) and restores the host lane.
All runs below: Thief2MP 1.29, `dinput.dll` `817cbee6…`, stock mode (no avatar fixes), one Windows PC.

Observed, building with DromEd 1.29:
- **A bare DML `+Link a b "Rel"` line (no `{ }` block) swallows the next statement.** In our link file it ate the
  first `TPath` link and no later link was saved. The lifts then had no path, and `ai_build_path_database` asserted
  "Moving terrain … didn't generate any cells!" (`aipathdb.cpp` line 4090). Probes, one link per file: block then bare
  keeps both; bare then anything loses the second. With a block on every link (an empty `{` `}` when there is no
  data) all links land, `TPathNext` included. The spike's "a `Link` in the `@post` phase is silently dropped" may be
  the same bug (not rechecked).
- **An object named like an archetype is not created.** `Create Wood4x8 "door1"` makes nothing, silently: `Door1`
  is an archetype, and names compare without case. Also `key1` (`Key1`) and `servant`. Renamed (`tm_door`, `tm_key`,
  `tm_servant`), all are created, the door in a 4.2 × 8.2 doorway too.
- **Without `script_load convict` and `script_load gen` no script runs**: the `ScrModules` chunk was empty, so doors,
  buttons, triggers, the teleport and the exit did nothing (moving terrain still cycled). Every LG mission loads
  convict, 13 of 15 also gen. The build script loads both; DromEd saves them as `convict.osm`, `gen.osm`.
- `PhysRope` is stored as {Length, ?, Desired Length}: DML `"Desired Length"` fills the third dword and `"Length"`
  the first. With both 30 (the archetype's default) the rope hangs and climbs.
- DromEd asserts are modal (the build script times out), but `DromEd.log` records them (`: Assertion Failure: …`).
- Builds are not byte-reproducible: two builds have the same sizes and differ only in the `AIPATH`, `BRHEAD`,
  `CRET_SYSTEM`, `PHYS_SYSTEM` and `SCRIPTSTATE` chunks. Compare contents, not hashes.
- A DML `"Heading"` is hex: `4000` = 90°.

Observed in game (host lane, the full build; result JSONs in `tools/qa/results/testmap_20261209_*`):
- The player spawns at (0, −20, 3.002). Ambient 160 plus one light per room: every zone well lit.
- `testmap.sh`: **mission 1 58/58 targets, mission 2 2/2, lava 0 and 1 PASS.** Per zone:
  - doorways 2.9 and 3.9 wide: walked through; the door (frob = `use_item 1`, `use_item 0`) blocks when closed,
    opens, is walked through;
  - stairs rise 1 run 2 climbed (rise 2 stopped the player); drops of 12 and 30 land (30 takes most of the health);
  - mantles 2, 3, 4.5 with a 400 ms jump, 6 with a 1500 ms jump hold, 8 with a held jump; 10 never;
  - crawlspace 5 high: a standing player stops at the lintel (x −94.81 = lintel − radius), a crouched one gets in;
  - pool: placed in it, run off the edge into it (z −7.95), swim out up the steps with jump held;
  - ladder: jump on, then climb with the view pitched up (rose 18.02, onto the 18-high ledge); rope: jump on, climb
    with the view pitched up (peak 16.47), `jump` lets go;
  - lift E1 (cycles by itself): carried 8.0 while on it for 21 s; lift E2 (button): rose 24.0 after frobbing the
    button from the lift;
  - horizontal platform: carried 29.1 while on it for 21.7 s (z 3.96 throughout); teleport pad: arrived within 0.05
    of the destination;
  - lava: with `damage_fix=0` no damage lines and full health; with `damage_fix=1` three "local-only damage" lines
    (culprit = the lava flow object) and the player dies;
  - AI patrol, items, body: screenshots only.
- **Mission change**: the exit trigger completes the goal → debrief → Continue → mission 2 at its start, no briefing;
  mission 2's exit → debrief → Continue → the main menu. The FM's `missflag.str` (`miss_1`, `miss_2`:
  `no_briefing,no_loadout`, plus `end` on mission 2; no `miss_1_next`, mission 2 follows by default) is honoured. The
  debrief's goal line is empty (a checked box, no text), with LF and CRLF `goals.str` alike.
- After a mission ends the sim time freezes, but `L` rows keep coming (on the debrief, even in the main menu);
  `testmap.py` detects the end that way.
- **Placing a player inside a trigger does not fire it**: the teleport pad and the exits must be walked into.
- **Once per game run**: the teleport fires on the first walk-on only, and E2 stays at the top (it has no top
  button). `testmap.sh` runs those zones once per game run.
- **A ladder climbs only while the view is pitched up.** With a level view the player attaches (heartbeat mode 3)
  and hangs. LG's own ladder (MISS2 obj 513) behaves the same. `+lookup` is a held key: a second `+lookup` does
  nothing until `-lookup`. At the top, levelling the view with forward held steps onto the ledge; `jump` lets go and
  pushes the player off. Heartbeat modes seen: 0 on foot, 3 on a ladder or rope, 6 jumping.
- The moving platform shoves a player standing on the floor beside its path along with it (x −71 → −55 in 7.6 s at
  z 3.00), so a moved distance alone doesn't prove a ride; the judge also checks the height.
- Bot input: `bind jump` alone toggles a held jump (use `jump 1` / `jump 0`); at speeds 1–2 the player stops at a
  ledge edge (speed 4 walks off); `place` ignores collision, keeps the facing and does not move a player on a rope;
  frob hits only the object in the view centre.
- **A real mouse pointer resting over a game window turns that player continuously** (QA on). The pointer at
  (469, 326) inside the window turned the view; outside the window the view held still for 5 s. `testmap.py` parks
  the pointer in the bottom-right screen corner (`lanes.park_cursor()`).
- `T2MPFix_tel.csv` is flushed every 120 frames, so a read right after a QA command can be truncated. `testmap.py`
  starts each batch with a unique mark and waits until the batch's own `qa status` row is in the file.
- **Multiplayer**: with `FM=t2mpfix_test` in `lanes.py setup`, host and client1 both load the FM and **both spawn
  at (0, −20, 3.002)**, stacked on the one start point, and see each other. `testmap.py --lane client1 --zones
  H,D,SF,C,M` on the client: 39/39 PASS (stairs, drops, mantles, crawlspace), and the host's `R` row followed the
  client. `FM=t2mpfix_test players.sh 8 client8`: PASS (8 play in the FM hub, the 9th is kept out). `regress.sh`
  without an FM afterwards: ALL PASS (stock p95 6.67 max 8.67; all fixes max 0.13).

Derived:
- Player model (exe bytes at `0x548f10`): submodel z +1.8 / −3.0 / −0.6 / −2.6 / −2.2, radius 1.2 → standing height
  6.0, width 2.4; crouched height ~3.97 (matches the crawlspace result). Eye ≈ centre + 2.6 (from screenshots).
- The ladder report's data difference (our `PHYS_SYSTEM` stores per-face offsets 0.125/0.749/8.99, LG's
  0.25/0.75/9) is harmless: our ladder climbs with it.
- Stored `PhysAttr` order (decompile `0x540980`): gravity % 0, mass 4, density 8, elasticity 0xc, friction 0x10,
  COG 0x14, rotation axes 0x20, rest axes 0x24, **climbable sides 0x28** (copied to the OBB's climbable mask at
  +0x20c), flags 0x2c (bit 0 = edge trigger), pore size 0x30. `dump_props_full` lists the fields in a different order.
- With QA on, the window subclass makes the game act as if focused, so its mouse look reads the real pointer.

Unknown:
- Why the debrief's goal text is empty.
- Why the teleport and E2 work only once per game run, and which player a `TeleportTrap` moves in MP.
- The `TPath` "Path Limit" field.
- Not run yet: the lifts, platform, ladder, rope, pool, teleport or exit on a client; more than one player on a lift
  or the platform; goal completion by a client; and **how T2MPFix's remote avatars do on them** (no `path_dev`
  measurement on the test FM yet). Several players all spawn on the one start point.

