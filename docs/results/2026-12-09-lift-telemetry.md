## Lift telemetry: lift desync vs avatar error (2026-12-09, `bcb83888…`, refine item 3b)

QA-only DLL change (`main.c`, `engine.h`; no fix's behaviour changed): telemetry rows got columns at the end (old
readers take the front ones):
- `L,t,sim,obj,x,y,z,relobj,rx,ry,rz`: the moving terrain under the local player at its last send decision (the
  decide writes it to the send buffer at +0x22, `HB_RELOBJ`, 0 = none) and that object's world position (position
  table, what the steer adds in `0x553340`);
- `S,…,mode,relobj,rx,ry,rz,vx,vy,vz`: the sent heartbeat's relobj, its world position, the heartbeat velocity;
- `H,…,mode,relobj,vx,vy,vz`: the received info block's relobj (`RG_INFO_RELOBJ` 0x2e) and velocity;
- `R,…,fallback,relobj,rx,ry,rz`: the ghost's relobj (`RG_RELOBJ` 0x58) and the receiver's position of it.

`analyze.py` (docstring "lift_*"; tests `r` in test_analyze.py) on the receiver's frames whose ghost is relative to a
lift: `lift_desync` (the receiver's lift − the sender's same lift at the same moment), `lift_shift_ms` (the best time
shift between the two, fitted while the lift moves), `path_dev_rel` (path_dev in each machine's lift frame), split into
`target_dev_rel` (the steering target R.target against the rider's relative path) and `aim_err_rel` (avatar − its own
lift − R.target), all against the nominal AvatarZOffset; `hb_rel_vz_max`. `fm_table.py` prints a lift table.

Runs (`tools/qa/fm_remote.sh stock fixed`, ZONES=E,PT, twice: `tools/qa/results/20261209_140145_fm_{stock,fixed}`,
`20261209_140829_fm_{stock,fixed}`, table `20261209_item3b_fm_table.md`; all local targets PASS, no crash dump):

| target | mode (run 1; 2) | lift desync p50/max | shift ms | path_dev max | path_dev_rel max | target_dev_rel p95 | aim_err_rel max |
|---|---|---|---|---|---|---|---|
| E1 ride (lift 27) | stock | 0.10/0.32; 0.08/0.24 | 100; 75 | 8.68; 11.29 | 8.68; 11.29 | 0.02; 0.02 | 8.68; 11.29 |
| E1 ride | fixed | 0.09/0.28; 0.17/0.34 | 100; 100 | 11.10; 10.57 | 11.10; 10.57 | 0.02; 0.02 | 11.10; 10.57 |
| E2 up (lift 30) | stock | 0.09/0.19; 0.08/0.14 | 50; 25 | 7.85; 7.74 | 7.85; 7.74 | 0.04; 0.04 | 7.85; 7.74 |
| E2 up | fixed | 0.09/0.19; 0.08/0.21 | 25; 50 | 7.63; 7.73 | 7.63; 7.73 | 0.04; 0.04 | 7.63; 7.73 |
| PT platform (35) | stock | 0.88/1.05; 0.69/0.84 | 400; 325 | 0.00; 0.01 | 1.05; 1.05 | 0.00; 0.00 | 1.85; 1.78 |
| PT platform | fixed | 0.83/0.97; 0.97/1.17 | 400; 450 | 0.69; 0.58 | 1.04; 1.05 | 0.00; 0.00 | 1.15; 1.05 |

Observed:
- The lift object ids are the same on both machines (27, 30, 35), and the rider's S position equals L − its lift's
  position within 0.02 (Position and the physics model agree for the player).
- **The vertical lifts run nearly in phase** (desync p50 ≤ 0.17, max ≤ 0.34, shift 25–100 ms). **The platform runs
  325–450 ms apart** (desync ~0.7–1.0 at its ~2.1 u/s). Item 3's "0.85–2.0 s out of phase" was the avatar's track,
  which adds the trail below.
  **Correction (2026-12-12):** those ranges hold for the four runs above only. Seven later runs (`20261209_152624` to
  `20261209_233619_fm_fixed`, same numbers from today's analyze.py) widen them: vertical lifts (`tm_E_1`, `tm_E_2`)
  desync p50 ≤ 0.19, max up to 0.466 (`20261209_153309_fm_fixed`, `tm_E_1`), shift 25–175 ms (175 on E1 in `153309`
  and `183255`; E2 stays 25–50 ms, max ≤ 0.24); the platform (`tm_PT_0`) 325–625 ms apart (625 in `183547`), desync
  p50 up to 1.30, max up to 1.47. One short (2.6 s) platform window outside `tm_PT_0` reads 275 ms (`233619`, as one in `140829_fm_stock`).
- **The steering target is right on every lift** (target_dev_rel p95 ≤ 0.04): R.target holds the rider's relative
  height (4.87 = 3.46 + 1.41) for the whole ride. The heartbeat velocity is not what moves the avatar: the first
  heartbeat when a lift starts carries the lift's speed (vz 3.0 on E1, 4.0 on E2, flags 0x418), the next one 0.1 s
  later 0 (0x1419), and the target doesn't move.
- **The overshoot is the avatar leaving its own target on the receiver** (aim_err_rel = path_dev_rel): while the
  receiver's lift moves, the avatar's height above that lift changes by 0.91 u/s in the lift's direction, on E1
  (~2 u/s) and E2 (~3 u/s) alike, in stock and fixed; when the lift stops it stays where it is. No warp (R flags 0x3
  only; the error stays under the 12-unit warp distance). E1 rel height 8.3 → 12.1 → 8.3 per cycle (the displayed
  swing 11.8 for the lift's 8.0); E2 0.27 → 7.9 over the ride, the avatar then hangs ~7.8 above the rider.
- **The platform avatar trails its target by a constant ~1.04** in the direction of travel (both directions), stock and
  fixed. Derived: the steer's standing velocity d·2.0 is a spring with gain 2/s; at the platform's 2.1 u/s it settles
  at 2.1/2 = 1.05 behind.
- E2 overshot in all 4 runs here. An A/B with the previous DLL (`817cbee6…`, stock, zones E only, twice:
  `20261209_143933_fm_stock`, `144125_fm_stock`) overshot as well (E2 rest error 7.77/7.80, E1 9.89/11.36), so the new
  DLL is not the cause. Item 3's good E2 runs (0.20–0.40) all came from full-zone runs; with zones E(,PT) only, E2
  overshot in 8 of 8 runs.
- In those E-only runs the run-level offset fit reads z 7.5/8.4 (the lift frames dominate and a vertical lag explains
  them), so their world path_dev is not trustworthy; the lift metrics use the nominal 1.41 and are not affected.
- `regress.sh` with `bcb83888…`: run 1 FAILED one bar: fixed at 150±75 ms/10 % path_dev max 0.683 (one frame of
  6750, p95 0.007, 0 frames > 1, 0 jumps; recv_fix extrapolated ~55 ms along a stale sideways velocity, mode 1, on a
  straight path, then snapped back; the fix code is unchanged, earlier runs 0.12–0.29). Run 2 ALL PASS: stock p95 6.78
  max 8.29; fixed 0.126, 0.129 (60±30/2 %), 0.214 (150±75/10 %); send_fix only 8.15; steer_fix only 3.90; mixed 3.04.
  **Correction (2026-12-12):** not the extrapolation limit. That frame (t 34619352.862, `20261209_142656_fixed_client1_net150-75-10-7`)
  is the run's only R row with `fallback` = 1, on an extrapolated frame (mode 1): recv_fix's placement fallback
  (`post()` in `fix_recv.c`: ObjPosUpdate when the avatar is still > 0.5 off its target and relobj is 0) put the
  avatar at x 74.52, 0.68 past the plane x 75.204 the sender was sliding along (its S rows: x stays 75.204 at velocity
  x −7 to −11; Derived: a wall). The next frame it was back at 75.20. Without that frame the run's max is 0.260.
- **recv_fix only now reads like stock: max 7.28 and 7.40** (2026-11-26: 2.99; 2026-12-09 morning: 3.02). That mode
  hooks the steer with steer_fix off, so the engine's unwritten stack floats (`0x553f07`) decide the branch, and the new
  telemetry code in `hk_steer` leaves other values there (Derived; the lesson below). Its bars (hb/s < 3, no
  interpolation) pass.

Derived: lift desync is not what makes the remote avatar wrong on lifts. The receiver's avatar is not held to its
lift: standing (mode 0) it gets the steer's d·2.0 velocity, which leaves it behind on the platform and does not stop
a vertical drift (cause of the 0.91 u/s Unknown: the physics contact with the moving terrain, `0x51b7f0`/`0x51b950` on a
relobj change, or gravity being off for a remote avatar are candidates). Mode comparisons on lifts can now use
path_dev_rel; plain path_dev stays valid where the desync is small (vertical lifts).

Unknown: where the 0.91 u/s comes from and why it doesn't scale with the lift's speed; why E2 behaves with all zones
run first; why the platform runs 325–450 ms apart and the vertical lifts don't. (**Correction (2026-12-12):** 325–625 ms
in later runs, see above.)

