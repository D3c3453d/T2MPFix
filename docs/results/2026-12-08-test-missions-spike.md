## Test missions from text sources (spike, 2026-12-08)

Goal: one mission with every feature (doors, stairs, drops, ladder, rope, mantling, pool, elevators, platform,
teleport, crawlspace, lava, AI, items, mission end) at known coordinates, built with no hand clicking in DromEd.
Lane `dromed` = `EDITOR=1 tools/make_lane.sh dromed`, plus `DEFAULT.BND`, `KEYBIND.CFG`, `MENUS.CFG` and the old
`DROMED.CFG` from `EDITOR/DROMED.ZIP`, and `EDITOR/DARK.GAM` (the unstripped editor gamesys) as `DARK.GAM`.

Observed:
- **DromEd runs unattended**: `edit_script <file>` in `DromEd.cfg` runs that command file on start. A script that
  ends with `quit_game` exits by itself (a 12-command probe took ~1 s). `DromEd.log` doesn't capture console output,
  and `monolog <file>` wrote nothing.
  - `wr_export_obj` opens a modal dialog and blocks the script; `wr_dump <name>` writes `<name>.txt` and doesn't block.
  - `dump_cmds <file>` writes the command list; `dump_props_full` always writes `proplist.txt`.
  - `DromEd.exe <file.mis>` on the command line does not load the file; `load_file` in the script does.
- **Brush list format (BRLIST)**, learned by diffing DromEd's own saves:
  - Each record has a 76-byte header: `id i16, time i16, primal i32, base i16, media i8, flags i8, pos 3f,
    half-size 3f, angles 3×i16, cur_face i16, grid 4f, grid orient 3×i16, grid on u8, num_faces u8, 8 bytes`.
  - Terrain brushes follow the header with `num_faces` × 10-byte faces (`tex i16, rot, scale 16, x, y`); other
    brush types have no face data.
  - Sizes are half-extents: DromEd's GUI shows 2× the stored value.
  - `media`: 0 solid, 1 air, 2 water, 3–5 other terrain operations (flood, evaporate, …), −1 light, −2 area,
    −3 object, −4 flow (`base` = flow group), −5 room (`primal` = room object id, `base` = room index).
  - `TILIST` holds one constant 12-byte record per terrain face; `BRHEAD` holds the current and next brush id.
  - Records written by our generator load, portalize (checked with `wr_dump`) and build.
- **Textures**: `add_family core_1` (etc.) fills `TXLIST`: a 12-byte header, 16-byte family names, then 20-byte
  entries (`token[1]` = family index + 1, then the name). The entry index is the face texture id. With texture −1
  the walls render as nothing in the game. Family `water` has `lava128`.
- **Rooms**: `brush_select <id>` + `brush_to_room 0` turns an air brush into a room brush inside the script.
- **DML through `dbmod_load`**: `Create` must run in the `//@pre` phase, with `+Link` in a second file loaded
  afterwards. Otherwise the `Link` to the new object is silently dropped, and the player spawns at (0, 0, 0)
  and falls ("Mission Failed!").
- **FMs in Thief2MP**: `fm_path .\FMs` + `fm <name>` in `cam_mod.ini` load `FMs\<name>\miss1.mis` through the
  harness's normal "mission 1" clicks. A test FM with stock `MISS2.MIS` spawned at that mission's `Player Start`
  (−84.52, −95.52). No loadout screen came up.
- **End to end**: generated room + pillar, `Marker` "StartingPoint" (`VictoryCheck`, `PlayerFactory` → `Garrett`)
  at (0, −20, 3) → DromEd script (`portalize`, `dbmod_load`, `optimize`, `relight_level`, `rooms_compile`,
  `ai_build_path_database`, `save_mission`) → host lane FM. The player spawns at (0.000, −20.000, 3.000), standing,
  and the textured room renders (dim at `ambient 100 100 100`).
- Relation (link flavor) numbers are per file: the mission's `Relations` chunk, not the gamesys's. The editor
  `DARK.GAM` also carries stale concrete links (obj 2 → Garrett `PlayerFactory`).

Derived: the player's centre is placed at the start marker's z (3.0 above a floor at z 0 here).

Unknown at the spike: whether `missflag.str`/`goals.str` in the FM are honoured, and whether clients load the FM in
MP. Both were checked with the real test mission: see the next section.

