## Test-FM judges and harness made honest (2026-12-09)

What changed (`tools/qa/testmap.py`, `testmap.sh`, `lanes.py`, `tools/testmap/gen.py`; unit tests in
`tools/testmap/test_testmap.py` and `tools/qa/test_lanes.py`):
- **Swim** needs the player's own heartbeat mode 2 (swimming) at the end, not just z below the surface: a dry basin
  floor passed before.
- **Lava with `damage_fix=0`** needs the player alive at the end (no death heartbeat, sim time running) and in the lava
  the whole time; with `damage_fix=1`, damage lines and death. Before, the 0 case could not fail (the hook isn't
  installed, so "0 damage lines" always held).
- **"Stay short"** gates need the player to come within 3 units of the gate (the bot really pushed), and "must not
  climb" needs a jump of at least 1: a bot that never moved passed both.
- An empty or unknown zone list FAILs (`--zones D` used to print ALL PASS for mission 2 and lava); a batch whose
  telemetry never arrives FAILs its target instead of judging partial rows.
- `gen.py --check` also compares every spec brush (medium, box, flow group; extra non-room brushes), object positions
  and headings, and FlowGroup, AI_Patrol, TrapQVar, Light brightness, PhysDims size, PhysRope lengths and Scripts.
- `lanes.py setup` first moves the lane's `T2MPFix.log`, telemetry, `crash.dmp` and `qa_status.txt` into
  `tools/qa/results/lanes/<time>_<lane>/` with a `meta.json`. Every result JSON (testmap, run_ab/regress
  `summary.json`) records lane, mode, ini, `dinput.dll` SHA-256, FM name, the FM's SHA-256 over the files its
  `SHA256SUMS` lists (the game writes `startmis.sav` into the lane's FM folder, Observed, so a whole-folder hash
  changed with every run; such files are listed as `fm_extra_files`), repo commit.
- `testmap.sh`: the game runs ignore the caller's FM/DAMAGE/MAXP/STEER/NETSIM, check that the lane's FM hash equals the
  checked build, look for crash dumps (also ones kept later), restore the host lane without the caller's environment
  and check it (no `FMs/`, no active `fm` line). Options go to the mission-1 run only.

Observed (host lane, `817cbee6…`, stock mode; results `tools/qa/results/testmap_20261209_11*.json`, evidence in
`results/lanes/`):
- Heartbeat modes: 0 standing, 1 crouched, **2 swimming**, 3 on a ladder or rope, 6 jumping, **7 dead**, 10 while
  mantling (ledges 3 to 8). Derived: 0–7 fit the Dark player modes stand, crouch, swim, climb, body carry, slide, jump,
  dead; 10 is outside that list (Unknown).
- In the lava with `damage_fix=1` the player dies about 2 s in (death heartbeat mode 7), the body bobs up to z 0.8
  above the lava surface, sinks to z −2.79, and the sim time stops. The first run of the new judge failed on that bob;
  it now judges "in the lava" only until the death heartbeat.
- Mutation twins, each FAILed as it must: lava judged as `damage_fix=0` on a `damage_fix=1` lane (died, +3 lines); lava
  judged as 1 on a 0 lane (alive, +0 lines); zone W on a build without the pool's water (`TESTMAP_MUTANT=dry_pool`):
  both swim targets FAIL with mode 0 at z −7.99 (the old z-only judge passed them), and `gen.py --check` of that build
  against the normal spec lists 16 problems.
- Margins over three full runs: the closed door stops 2.33 short of its gate (NEAR 3.0), the standing crawl 1.48–1.69;
  the 10-high ledge jump peaks 2.35–2.38 above the start (PUSH_PEAK 1.0).
- **`testmap.sh` ALL PASS with the new judges** (11:39–11:42, and again 12:40–12:43 with the final code): mission 1
  58/58, mission 2 2/2, lava `damage_fix=0` (alive, +0 lines) and 1 (death heartbeat, +3 lines), restore checked, no
  crash dump. Swim targets: mode 2 at z −6.00 and −7.95. Offline: `test_testmap.py` 35 OK, `test_lanes.py` 4 OK,
  `test_analyze.py` ALL OK, `make -C mod test`.
- Not changed (findings for later): mission 2's start lies inside the mission-1 hub (the exit judge still catches a
  failed change: it needs the debrief and the start within 1); mantles 2 and 3 can be reached by a plain jump; zones
  A and I only check standing; `players.sh` and `lava.sh` don't check crash dumps; `results/lanes/` is never pruned.

