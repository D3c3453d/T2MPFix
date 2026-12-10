## Normal quit and DLL lifetime (2026-12-10, `d87924d3…`, refine item 8)

The claim (independent review F4): no QA run ever quit normally (every harness ends in `taskkill /F`), and the exe
`FreeLibrary`s `dinput.dll` at exit while the hooks still lead into it.
- Observed (disassembly): `0x78b950` = `if (h) FreeLibrary(h)` for the handle `0x68a1e0` got from
  `LoadLibraryA("dinput.dll")`; it is an atexit handler (`push 0x78b950; call atexit` at `0x789e60`, a static
  initializer). The engine command `quit_game` (`0x42eb60`) and the menus (in-game menu Quit → main menu → Quit) end
  the game through it.
- Observed: WM_CLOSE (the window's close button, `taskkill` without `/F`) does nothing, in the main menu and in a
  mission: the window proc `0x6999d0` only sets a flag. Not a quit path.
- Observed: real mouse and keyboard input (SendInput) reaches the game while its window is the foreground window, so a
  QA-off game can be driven: `local/refine/quit_item8_real.ps1` (workspace) focused the window, pressed Esc and
  clicked through the lobby and the menus.

Measured with the old DLL `1a7a42b2…` (QA on): `quit_game` from the main menu and from a mission (host and client),
and the menu path: every game exited within 0.2–0.4 s (`quit_game`) or ~5 s (menus) with code 0, wrote the fixes'
exit counters and the `exit:` line, left no crash.dmp and no Application Error/WER event. The old exit line doesn't
say whether the DLL was unloaded, so the change logs it: the exit line now ends with `process exit (N hooks, pinned)`
(`DLL_PROCESS_DETACH` with `lpReserved != NULL`) or `UNSAFE: unloaded by FreeLibrary while hooks lead into it`
(`lpReserved == NULL` with hooks or the QA window subclass installed; `detach_note` in `fixes.h`, unit tested).
- Observed (twin `363b1358…` = the new code without the pin): every quit logged `UNSAFE` (7 entry points with QA on:
  5 ghost/damage hooks, PeekMessageA, the window subclass; 4 with the shipped ini: send_decide, steer, damage,
  PeekMessageA). The DLL was unmapped under live hooks at every normal quit. The processes still exited with code 0:
  nothing called a hook between the FreeLibrary and the end of the process.
- Derived (review, `local/refine/reports/` in the workspace): 143 static destructors run after `0x78b950`; none
  reaches a hooked engine function or a USER32 import by direct calls, 28 indirect calls unresolved. A latent risk
  (e.g. another thread in PeekMessageA during exit), not an observed crash.

Change (`main.c`): `pin_self()` pins the DLL (`GetModuleHandleExW(FROM_ADDRESS | PIN)`) once the exe is the 1.29 MP
one, before any hook; the exe's FreeLibrary is then a no-op and the detach comes at process exit. `shutdown_` clears
the log and telemetry pointers before closing them, so a hook running after the detach finds no file instead of a
closed one. Harness: `lanes.py quit_games` (`cmd quit_game`, client1 then host, reports `exit_state`); `run_ab.sh`
ends every run with it before the kill (so every regress run quits normally and its logs carry the exit counters;
telemetry now ends at the quit instead of the last flush); `regress.sh` bar: every run_ab log ends with `process exit`
(two per run).

Results with `d87924d3…` (`tools/qa/results/20261210_19*_quit_*`, driver `local/refine/quit_item8.py`; PASS = exit
code 0, no dump, no Windows event, exit line `process exit`, in the mission for mission runs):

| scenario | lanes | old `1a7a42b2` | twin, no pin | pinned |
|---|---|---|---|---|
| mission, `quit_game` (QA on) | client1, host | exit 0, clean | | PASS |
| mission, menus (QA clicks) | client1, host | exit 0, clean | UNSAFE ×2 | PASS |
| mission, shipped ini (QA off), real Esc + clicks | client1, host | | UNSAFE ×2 | PASS |
| main menu, Quit click (QA on) | host | exit 0, clean | UNSAFE | PASS |
| main menu, `quit_game` (QA on) | host | exit 0, clean | | PASS |
| main menu, shipped ini (QA off), real click | host, client1 | host: clean (code not recorded) | | PASS |

`regress.sh` with `d87924d3…`: **ALL PASS** (`20261210_191032…`): stock p95 6.54 max 7.62; fixed 0.074 (0.116 at
60±30/2 %, 0.195 at 150±75/10 %), every frame interpolated; send_fix only 8.35; recv_fix only 7.53; steer_fix only
3.01; mixed 3.04; normal quit 14/14 logs `process exit`. Again after the review's harness changes (`quit_games`
fails on a game that is already gone; the bar also needs two logs per run) (`20261210_192801…194223`): **ALL PASS**,
stock p95 7.07 max 7.85; fixed 0.049 (0.144, 0.136); send_fix only 7.93; recv_fix only 7.39; steer_fix only 2.97;
mixed 3.08; normal quit 14/14 (7 runs). Offline: `make -C mod test`, `test_lanes.py` (11), `test_analyze.py`,
`test_fm_table.py` all OK.
- Unknown: a quit while another player is still mid-session on a real network, alt-F4 style kills, and Windows'
  own handling of a crash at exit (WER may be off on other PCs).

