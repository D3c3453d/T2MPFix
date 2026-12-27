"""python3 -I tools/qa/test_analyze.py  -> ALL OK. Synthetic traces with a known answer."""
import math, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze import analyze, ZOFF

def path(t):  # walk 10 u/s along x for 3 s, turn, walk along y; z constant
    s = t / 1000.0
    return (10 * s, 0.0, 5.0) if s < 3 else (30.0, 10 * (s - 3), 5.0)

def path_stop(t):  # walk 10 u/s along x for 3 s, then stand still at (30, 0, 5)
    return (10 * min(t, 3000) / 1000.0, 0.0, 5.0)

def write(lines):
    f = tempfile.NamedTemporaryFile('w', suffix='.csv', delete=False)
    f.write('\n'.join(lines) + '\n'); f.close(); return f.name

def L_rows(walk):
    return [f"L,{t:.3f},0,1,{p[0]:.3f},{p[1]:.3f},{p[2]:.3f}" for t in range(0, 8000, 16) for p in [walk(t)]]

def sender(walk=path, extra=()):
    return write(L_rows(walk) + list(extra))

def R_rows(show, obj=2):
    out = []
    for t in range(0, 8000, 16):
        p = show(t)
        out.append(f"R,{t:.3f},0,{obj},00000003,{p[0]},{p[1]},{p[2]},{p[0]},{p[1]},{p[2]},0,0,0,1,0,100")
    return out

def receiver(show, extra=()):
    return write(R_rows(show) + list(extra))

def lift(p, dz=ZOFF):
    return (p[0], p[1], p[2] + dz)

def hb(kind, t, obj, seq, p, flags=0x10):
    return f"{kind},{t:.3f},0,{obj},{seq},{p[0]:.3f},{p[1]:.3f},{p[2]:.3f},{flags:04x},0"

fails = 0
def check(c, msg):
    global fails
    if not c: fails += 1; print('FAIL', msg)

def near(x, want, tol):
    return x is not None and abs(x - want) <= tol

s = sender()
# 1. delayed by 150 ms and lifted by the AvatarZOffset: on the path, no warning of any kind
good = analyze(s, receiver(lambda t: lift(path(max(0, t - 150)))))
check(good['path_dev_max'] < 0.05, f"delayed path flagged: {good}")
check(abs(good['offset'][2] - ZOFF) < 0.05, f"offset not found: {good['offset']}")
check(1.0 < good['lag_err_p50'] < 2.0, f"lag error should be ~1.5: {good['lag_err_p50']}")
check(near(good['lag_ms_p50'], 150, 20) and near(good['lag_ms_p95'], 150, 30), f"lag_ms should be ~150: {good}")
check(good['freeze_max_ms'] == 0 and good['freezes_gt200'] == 0, f"freeze in a smooth run: {good}")
check(good['speed_err_p95'] < 1.0, f"speed error in a smooth run: {good['speed_err_p95']}")
check(good['offset_warning'] is None and good['warnings'] == [], f"warning on a good run: {good['warnings']}")
check(good['ghost_by'] == 'only ghost' and 'windows' not in good, f"ghost/windows: {good}")
# 2. stuck on the corner for 1.5 s (cuts the corner off the path), then warps: off path and a jump
def stuck(t):
    if 3000 <= t < 4500: return lift((28.0, 2.0, 5.0))
    return lift(path(max(0, t - 150)))
bad = analyze(s, receiver(stuck))
check(bad['frames_off_path_gt1'] > 20, f"stuck avatar not flagged: {bad}")
check(bad['jumps_gt3'] >= 1, f"warp not counted: {bad}")
# 3. floating 4 units above the path for 1 s
def floating(t):
    p = lift(path(max(0, t - 150)))
    return (p[0], p[1], p[2] + (4 if 5000 <= t < 6000 else 0))
fl = analyze(s, receiver(floating))
check(fl['path_dev_max'] > 3.5, f"floating not flagged: {fl}")
# 4. a run where the sender stands still must be flagged
still = write([f"L,{t:.3f},0,1,1.0,2.0,3.0" for t in range(0, 8000, 16)])
st = analyze(still, receiver(lambda t: (1.0, 2.0, 3.0)))
check(st['warning'] is not None, f"standing-still run not flagged: {st}")
check(good['warning'] is None, f"moving run flagged: {good}")

# 5. the review's freeze: the avatar stops for 1.2 s, then catches up at double speed along the path.
#    path_dev cannot see it (still < 0.05); freeze, speed_err and lag_ms must.
def freeze(t):
    prog = t - 150 if t < 4000 else min(t - 150, 3850 + max(0, 2 * (t - 5200)))
    return lift(path(max(0, prog)))
fz = analyze(s, receiver(freeze))
check(fz['path_dev_max'] < 0.05, f"freeze: path_dev is expected to stay blind: {fz['path_dev_max']}")
check(near(fz['freeze_max_ms'], 1200, 100) and fz['freezes_gt200'] == 1, f"freeze not measured: {fz}")
check(fz['speed_err_p95'] > 5, f"catch-up not in speed_err: {fz['speed_err_p95']}")
check(fz['lag_ms_p95'] > 1000, f"freeze lag not in lag_ms_p95: {fz['lag_ms_p95']}")

# 6. a constant sink of 3 units (and a float of 3): absorbed by the offset, so path_dev stays 0,
#    but the offset leaves the AvatarZOffset band and the warning says so
for dz in (-3.0, 3.0):
    sk = analyze(s, receiver(lambda t, dz=dz: lift(path(max(0, t - 150)), ZOFF + dz)))
    check(sk['path_dev_max'] < 0.05 and near(sk['offset'][2], ZOFF + dz, 0.05), f"sink/float {dz}: {sk['offset']}")
    check(sk['offset_warning'] is not None and sk['offset_warning'] in sk['warnings'], f"sink/float {dz} not warned: {sk}")
    check(sk['warning'] is None, f"sink/float must not set the travel warning regress.sh checks: {sk['warning']}")
# 6b. the avatar shifted 2 units in x and y the whole time: on each leg one component looks like lag,
#     the other stays (a shift along a straight path alone is indistinguishable from lag)
sd = analyze(s, receiver(lambda t: lift(tuple(a + b for a, b in zip(path(max(0, t - 150)), (2, -2, 0))))))
check(sd['offset_warning'] is not None, f"sideways offset not warned: {sd['offset']}")

# 7. rest error: the sender stops at 3 s; one avatar arrives, the other stops 0.6 short (on the path,
#    so path_dev is 0), measured on frames >= 1 s after the stop
ss = sender(path_stop)
ra = analyze(ss, receiver(lambda t: lift(path_stop(max(0, t - 150)))))
check(ra['rest_frames'] > 200 and ra['rest_err_max'] < 0.05, f"rest error on an exact stop: {ra}")
rb = analyze(ss, receiver(lambda t: lift((min(29.4, path_stop(max(0, t - 150))[0]), 0.0, 5.0))))
check(rb['path_dev_max'] < 0.05 and near(rb['rest_err_p50'], 0.6, 0.05), f"short stop not in rest_err: {rb}")

# 8. windows from marks: `mark a` (bot) at 2 s, a non-mark M row, `qa cmd mark b` (testmap.py) at 5 s;
#    the float (5..6 s) must show only in b; --window restricts the top level
sm = sender(path, ["M,2000.000,0,mark a", "M,2500.000,0,bind forward 2", "M,5000.000,0,qa cmd mark b"])
wf = analyze(sm, receiver(floating))
check(sorted(wf.get('windows', {})) == ['a', 'b'], f"windows: {sorted(wf.get('windows', {}))}")
check(wf['windows']['a']['path_dev_max'] < 0.05 and wf['windows']['b']['path_dev_max'] > 3.5, f"window split: {wf['windows']}")
check(near(wf['windows']['a']['seconds'], 3.0, 0.05) and near(wf['windows']['b']['seconds'], 3.0, 0.1), f"window seconds: {wf['windows']}")
open(sm + '.jump', 'w').write(open(sm).read().replace('mark b', 'mark jump'))
wj = analyze(sm + '.jump', receiver(floating))
check(sorted(wj['windows']) == ['a', 'jump'] and wj['path_dev_max'] > 3.5 and wj['path_dev_max_no_jump'] == wj['windows']['a']['path_dev_max'],
      f"no_jump leaves the jump windows out: {wj['path_dev_max']} {wj['path_dev_max_no_jump']}")
check(wf['path_dev_max_no_jump'] > 3.5 and good['path_dev_max_no_jump'] == good['path_dev_max'],
      f"no_jump without a jump window, without marks: {wf['path_dev_max_no_jump']} {good['path_dev_max_no_jump']}")
wa = analyze(sm, receiver(floating), windows=['a'])
check(wa['window'] == ['a'] and wa['path_dev_max'] < 0.05 and near(wa['seconds'], 3.0, 0.05), f"--window a: {wa}")
check('error' in analyze(sm, receiver(floating), windows=['zzz']), "unknown window not an error")

# 9. heartbeats: S every 50 ms (seq 1..), H 20 ms later with z + AvatarZOffset, every 10th lost;
#    4..6 s on a lift (flag 0x400, the first one also 0x4)
S, H = [], []
for i, t in enumerate(range(0, 8000, 50)):
    p = path(t)
    fl = 0x10 | (0x400 if 4000 <= t < 6000 else 0) | (0x4 if t == 4000 else 0)
    S.append(hb('S', t, 1, i + 1, p, fl))
    if i % 10 != 9:
        H.append(hb('H', t + 20, 2, i + 1, lift(p), fl))
hs = analyze(sender(path, S), receiver(lambda t: lift(path(max(0, t - 150))), H))
check(near(hs['hb_seen_ratio'], 0.9, 0.02) and near(hs['hb_delay_ms_p50'], 20, 0.5), f"heartbeat matching: {hs}")
check(hs['offset_zoff'] == ZOFF and hs['ghost_by'] == 'heartbeat seq', f"zoff/ghost from heartbeats: {hs}")
check(hs['sends_relobj'] == 40 and hs['sends_relobj_changed'] == 1, f"S relobj counts: {hs}")
check(hs['hb_relobj'] == 36 and hs['hb_relobj_changed'] == 1, f"H relobj counts: {hs}")
check(near(hs['relobj_seconds'], 2.0, 0.1) and near(hs['sends_relobj_per_s'], 20, 1), f"relobj time/rate: {hs}")
check(hs['hb_gap_moving_max_ms'] <= 100, f"gap with 10% loss: {hs['hb_gap_moving_max_ms']}")

# 10. the np_p5 case: the right ghost (obj 2) stops getting heartbeats at 3 s and stands there, while
#     another player (obj 3) walks 3 units beside the sender. The closest track is obj 3 (wrong);
#     matching heartbeats picks obj 2, and the freeze, the heartbeat gap and the seen ratio show the stop.
S2, H2 = [], []
for i, t in enumerate(range(0, 8000, 100)):
    S2.append(hb('S', t, 1, i + 1, path(t)))
    if t < 3000:
        H2.append(hb('H', t + 20, 2, i + 1, lift(path(t))))
    H2.append(hb('H', t + 30, 3, i + 1, lift(tuple(a + b for a, b in zip(path(t), (0, 3, 0))))))
right = R_rows(lambda t: lift(path(min(t, 3000))), 2)
other = R_rows(lambda t: lift(tuple(a + b for a, b in zip(path(max(0, t - 150)), (0, 3, 0)))), 3)
np5 = analyze(sender(path, S2), write(sorted(right + other, key=lambda l: float(l.split(',')[1])) + H2))
check(np5['ghost_obj'] == 2 and np5['ghost_by'] == 'heartbeat seq', f"wrong ghost: {np5['ghost_obj']} {np5['ghost_scores']}")
check(np5['hb_gap_moving_max_ms'] > 4000 and np5['hb_seen_ratio'] <= 0.25, f"heartbeat stop not shown: {np5}")
check(np5['freeze_max_ms'] > 4000, f"stopped ghost not a freeze: {np5['freeze_max_ms']}")
old = analyze(sender(path), write(sorted(right + other, key=lambda l: float(l.split(',')[1]))))
check(old['ghost_by'] == 'closest track' and old['ghost_obj'] == 3, f"fallback without S/H rows: {old['ghost_obj']}")

# 11. review of session 1: cases that passed with a broken metric
# a. AvatarZOffset measured from heartbeats (1.5 here): the band follows it
S3, H3 = [], []
for i, t in enumerate(range(0, 8000, 50)):
    S3.append(hb('S', t, 1, i + 1, path(t))); H3.append(hb('H', t + 20, 2, i + 1, lift(path(t), 1.5)))
z5 = analyze(sender(path, S3), receiver(lambda t: lift(path(max(0, t - 150)), 1.5), H3))
check(z5['offset_zoff'] == 1.5 and z5['offset_warning'] is None and z5['ghost_by'] == 'heartbeat seq', f"zoff 1.5: {z5}")
# c. walk, stand 3 s, walk; heartbeats every 50 ms while moving, delivered 200 ms late: the idle gap is not counted
def walk_stand_walk(t):
    return (10 * min(t, 3000) / 1000 + 10 * max(0, t - 6000) / 1000, 0.0, 5.0)
S4, H4 = [], []
for i, t in enumerate([t for t in range(0, 8000, 50) if not 3050 <= t < 6000]):
    S4.append(hb('S', t, 1, i + 1, walk_stand_walk(t))); H4.append(hb('H', t + 200, 2, i + 1, lift(walk_stand_walk(t))))
gw = analyze(sender(walk_stand_walk, S4), receiver(lambda t: lift(walk_stand_walk(max(0, t - 250))), H4))
check(150 <= gw['hb_gap_moving_max_ms'] <= 300, f"gap counts idle time: {gw['hb_gap_moving_max_ms']}")
# d. the sender starts at 3 s, the avatar follows 400 ms later: that is lag, not a freeze
def stand_walk(t):
    return (10 * max(0, t - 3000) / 1000, 0.0, 5.0)
sw = analyze(sender(stand_walk), receiver(lambda t: lift(stand_walk(max(0, t - 400)))))
check(sw['freeze_max_ms'] < 100 and near(sw['lag_ms_p50'], 400, 20), f"start lag read as a freeze: {sw}")
# e. R rows missing for 0.5 s; per-frame step of a 10 u/s walk at 16 ms frames
gap_rows = [l for l in R_rows(lambda t: lift(path(max(0, t - 150)))) if not 4000 <= float(l.split(',')[1]) < 4500]
rg = analyze(s, write(gap_rows))
check(near(rg['r_gap_max_ms'], 528, 1) and near(good['r_gap_max_ms'], 16, 1), f"r_gap: {rg['r_gap_max_ms']}")
check(near(good['step_max'], 0.16, 0.01) and near(rg['step_max'], 5.28, 0.05), f"step_max: {good['step_max']} {rg['step_max']}")
# f. a mark inside a freeze splits it between the two windows (documented)
fm = analyze(sender(path, ["M,2000.000,0,mark a", "M,4600.000,0,mark b"]), receiver(freeze))
check(fm['freeze_max_ms'] > 1100 and fm['windows']['a']['freeze_max_ms'] < 700 and fm['windows']['b']['freeze_max_ms'] < 700,
      f"freeze split at a mark: {fm['freeze_max_ms']} {fm['windows']['a']['freeze_max_ms']} {fm['windows']['b']['freeze_max_ms']}")
# g. lag_ms only where the truth moves: a long rest must not read as a 1.5 s lag
check(near(ra['lag_ms_p95'], 150, 20), f"lag_ms during rest: {ra['lag_ms_p95']}")
# h. no freeze, but half speed for 1 s and then double speed to catch up: speed_err sees it
def slow_fast(t):
    prog = t - 150 if t < 4000 else min(t - 150, 3850 + (t - 4000) / 2 if t < 5000 else 4350 + 2 * (t - 5000))
    return lift(path(max(0, prog)))
sf = analyze(s, receiver(slow_fast))
check(sf['freeze_max_ms'] == 0 and sf['speed_err_p95'] > 4, f"catch-up without freeze: {sf}")
# i. a label with two spans: time between them is not in r_gap or relobj_seconds
S5, H5 = [], []
for i, t in enumerate(range(0, 8000, 50)):
    fl = 0x10 | (0x400 if 2000 <= t < 3000 or 6000 <= t < 7000 else 0)
    S5.append(hb('S', t, 1, i + 1, path(t), fl)); H5.append(hb('H', t + 20, 2, i + 1, lift(path(t)), fl))
marks = ["M,2000.000,0,mark lift", "M,3000.000,0,mark floor", "M,6000.000,0,mark lift", "M,7000.000,0,mark floor"]
lw = analyze(sender(path, S5 + marks), receiver(lambda t: lift(path(max(0, t - 150))), H5))['windows']['lift']
check(near(lw['seconds'], 2.0, 0.05) and near(lw['relobj_seconds'], 2.0, 0.15) and lw['r_gap_max_ms'] <= 16
      and near(lw['sends_relobj_per_s'], 20, 1.5), f"window spans: {lw}")
# j. two ghosts with the same heartbeats (players at one spawn): ambiguous, settled by the closest track
H6 = H3 + [','.join(p[:3] + ['3'] + p[4:]) for p in (l.split(',') for l in H3)]
far = R_rows(lambda t: lift(tuple(a + b for a, b in zip(path(max(0, t - 150)), (0, 6, 0))), 1.5), 3)
amb = analyze(sender(path, S3), write(sorted(R_rows(lambda t: lift(path(max(0, t - 150)), 1.5)) + far,
                                             key=lambda l: float(l.split(',')[1])) + H6))
check(amb['ghost_obj'] == 2 and amb['ghost_by'].startswith('ambiguous'), f"ambiguous ghost: {amb['ghost_obj']} {amb['ghost_by']}")
# k. one label, two spans, each holding 400 ms of one freeze (4.0-5.2 s): two runs, not one of 800 ms
fx = analyze(sender(path, ["M,2000.000,0,mark x", "M,4400.000,0,mark y", "M,4800.000,0,mark x"]), receiver(freeze))
check(near(fx['windows']['x']['freeze_max_ms'], 400, 40), f"freeze joined across spans: {fx['windows']['x']['freeze_max_ms']}")
# l. lag_ms counts only frames where the truth moves (about 1.15 s of the 6 s window here)
check(60 <= ra['lag_frames'] <= 80, f"lag_ms frames at rest: {ra['lag_frames']}")
# m. same seq and x/y but 10 units higher (another floor): not a match, so not ambiguous
H7 = H3 + [','.join(p[:3] + ['3', p[4], p[5], p[6], f"{float(p[7]) + 10:.3f}"] + p[8:]) for p in (l.split(',') for l in H3)]
up = analyze(sender(path, S3), write(sorted(R_rows(lambda t: lift(path(max(0, t - 150)), 1.5)) + far,
                                            key=lambda l: float(l.split(',')[1])) + H7))
check(up['ghost_obj'] == 2 and up['ghost_by'] == 'heartbeat seq', f"z ignored in matching: {up['ghost_by']} {up['ghost_scores']}")
# n. the CLI stores lanes.py meta in the result JSON (--meta), next to the metrics
import json, subprocess
with tempfile.TemporaryDirectory() as d:
    mj, oj = os.path.join(d, 'meta.json'), os.path.join(d, 'out.json')
    json.dump({'host': {'mode': 'fixed', 'dll_sha256': 'ab' * 32}}, open(mj, 'w'))
    subprocess.run([sys.executable, '-I', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'analyze.py'),
                    sender(path), receiver(lambda t: lift(path(max(0, t - 150)), 1.5)), '--json', oj, '--meta', mj],
                   capture_output=True, check=True)
    cli = json.load(open(oj))
    check(cli.get('meta', {}).get('host', {}).get('mode') == 'fixed' and 'path_dev_max' in cli, f"--meta: {list(cli)}")
# o. a teleport (QA place) in the true path is a break, not motion (refine item 3 review): an avatar resting at the
# new place must give no lag frames (it read ~1.4 s: the time since the place), and an avatar half-way between the
# two ends is off the path, not on it
def hop(t):        # stand at (0, 0, 5), placed to (40, 0, 5) at 3 s, stand there
    return (0.0, 0.0, 5.0) if t < 3000 else (40.0, 0.0, 5.0)
tp = analyze(sender(hop, ["M,3300.000,0,qa cmd mark tm_X_0", "M,7000.000,0,qa cmd mark next"]),
             receiver(lambda t: lift(hop(max(0, t - 150)), 1.5)))
w = tp['windows']['tm_X_0']
check(w['lag_frames'] == 0 and w['path_dev_max'] < 0.05, f"teleport read as motion: {w['lag_frames']} lag frames, "
      f"lag_ms p95 {w['lag_ms_p95']}, path_dev max {w['path_dev_max']}")
mid = analyze(sender(hop), receiver(lambda t: lift((20.0, 0.0, 5.0) if 3000 <= t < 3400 else hop(t), 1.5)))
check(mid['path_dev_max'] > 15, f"an avatar on the teleport line counts as on the path: {mid['path_dev_max']}")
# o2. (refine item 3cb) a mantle moves the player in one-frame steps (here 5.4 up, then 1.8 up and one frame later 2.39 forward): path, not
# a teleport. An avatar that glides along them in 48 ms is on the path, one that cuts the corner is off by the cut alone (at most
# 1.8 x 2.39 / (1.8 + 2.39) = 1.03); the same step in another mode, or one as long sideways, stays a break
def ledge(t):
    return (0.0, 0.0, 3.0) if t < 3008 else (0.0, 0.37, 8.41) if t < 3312 else (0.0, 0.37, 10.21) if t < 3328 else (0.0, 2.76, 10.21)
def along(ts, ps, t):   # straight from point to point
    i = max(1, min(len(ts) - 1, sum(t >= x for x in ts)))
    u = min(1.0, max(0.0, (t - ts[i - 1]) / (ts[i] - ts[i - 1])))
    return tuple(a + (b - a) * u for a, b in zip(ps[i - 1], ps[i]))
def mantle_run(shown, walk=ledge, mode=lambda t: 10 if 2700 <= t < 4500 else 0):
    rows = [f"{r},0,0.000,0.000,0.000,16384,{mode(t)}" for t, r in zip(range(0, 8000, 16), L_rows(walk))]
    return analyze(write(rows), receiver(lambda t: lift(shown(t))))
P0, P1, P2, P3 = ledge(0), ledge(3100), ledge(3312), ledge(4000)
glide = lambda t: along((3108, 3156, 3412, 3440, 3480), (P0, P1, P1, P2, P3), t)
cuts = lambda t: along((3108, 3156, 3412, 3480), (P0, P1, P1, P3), t)
mg, mc = mantle_run(glide), mantle_run(cuts)
check(mg['path_dev_max'] < 0.05 and near(mg['sender_travelled'], 5.42 + 1.8 + 2.39, 0.02) and near(mg['path_len_ratio'], 1, 0.01),
      f"a mantle's step reads as a teleport: {mg['path_dev_max']} {mg['sender_travelled']} {mg['path_len_ratio']}")
check(0.8 < mc['path_dev_max'] < 1.04, f"the cut corner of a mantle: {mc['path_dev_max']}")
for why, r in (('not mantling', mantle_run(glide, mode=lambda t: 0)), ('mantling only after it', mantle_run(glide, mode=lambda t: 10 if t >= 3008 else 0)),
               ('mantling only before it', mantle_run(glide, mode=lambda t: 10 if t < 3008 else 0))):
    check(r['path_dev_max'] > 2 and near(r['sender_travelled'], 1.8 + 2.39, 0.02), f"a step of 5.4, {why}: {r['path_dev_max']} {r['sender_travelled']}")
down = lambda t: (0.0, 0.0, 9.0) if t < 3008 else (0.0, 2.0, 3.0)
sd = mantle_run(lambda t: along((3108, 3156), (down(0), down(4000)), t), down)
check(sd['path_dev_max'] > 2 and sd['sender_travelled'] == 0, f"a place while mantling is no path: {sd['path_dev_max']} {sd['sender_travelled']}")
from analyze import load
def loaded(q, m='10', first='10'):   # the L rows of a step from (0, 0, 3) to q in 18 ms
    return load(write([f"L,{t}.000,0,1,{x},{y},{z},0,0,0,0,16384,{mo}\r" for t, (x, y, z), mo in ((0, (0, 0, 3), first), (18, q, m))]))[0]
want = [(6.0 * i, 0.0, 0.2 * i, 3 + 2.1 * i) for i in range(4)]
got = loaded((0, 0.6, 9.3))
check(len(got) == 4 and all(near(a, b, 1e-9) for g, w_ in zip(got, want) for a, b in zip(g, w_)), f"a mantle's step in pieces: {got}")
for q, n in (((0, 0, 9), 4), ((0, 0, 10.5), 4), ((0, 0, 10.6), 2), ((0, 0, -3), 2), ((3.05, 0, 8), 2), ((0, 3.05, 8), 2), ((2.9, 0, 8), 3), ((0, 2.9, 8), 3),
             ((0, 2.39, 3), 2), ((0, 0, 'inf'), 2)):
    check(len(loaded(q)) == n, f"a step to {q}: {len(loaded(q))} rows, want {n}")
check(len(loaded((0, 0, 8), '14')) == len(loaded((0, 0, 8), first='14')) == len(loaded((0, 0, 8), 'x')) == 2, "only between two rows in mode 10")
# p. an avatar that rests 0.3 short of where the player stopped is not lagging (it read up to 1.5 s: the time since
# the stop); while the player walks, its 150 ms lag still counts
# (walk 3 s, stand 3 s, walk: the fitted offset can't absorb a rest offset that holds only during the stand)
def short_of_stop(t):
    return (29.7, 0.0, 5.0) if 3150 <= t < 6150 else walk_stand_walk(max(0, t - 150))
short = analyze(sender(walk_stand_walk), receiver(lambda t: lift(short_of_stop(t), 1.5)))
check(near(short['lag_ms_p95'], 150, 20), f"rest just short of the stop reads as lag: {short['lag_frames']} frames, "
      f"p95 {short['lag_ms_p95']}")
# q. still() needs 100 ms to tell a stop from a slow walk (2.1 u/s covers 0.04 in 20 ms); a 1 s stop is still
from analyze import still
Lq = [(t, 2.1 * min(t, 3000) / 1000, 0.0, 5.0) for t in range(0, 8000, 16)]
Lqt = [x[0] for x in Lq]
check(not still(Lq, Lqt, 1000, 1020) and not still(Lq, Lqt, 1000, 1200) and still(Lq, Lqt, 3100, 4100)
      and not still(Lq, Lqt, 2950, 4100), "still(): 20 ms of a slow walk, a walk, a stop, a walk into a stop")
# r. lifts (refine item 3b): L rows carry the sender's relobj and its position, R rows the receiver's. The rider stands
# at (1, 0, 3) on lift 77, which goes up and down 8 units every 4 s; on the receiver the same lift runs 1000 ms behind.
def lift_z(t):     # triangle 10..18, period 4 s
    u = (t % 4000) / 2000.0
    return 10 + 8 * (u if u < 1 else 2 - u)
REL = (1.0, 0.0, 3.0)
def lift_pos(t):
    return (50.0, 0.0, lift_z(t))
def L_lift(t0=0, t1=8000, on=lambda t: True):
    out = []
    for t in range(t0, t1, 16):
        lp = lift_pos(t)
        if on(t):
            w = tuple(lp[k] + REL[k] for k in range(3))
            out.append(f"L,{t:.3f},0,1,{w[0]:.3f},{w[1]:.3f},{w[2]:.3f},77,{lp[0]:.3f},{lp[1]:.3f},{lp[2]:.3f}")
        else:
            out.append(f"L,{t:.3f},0,1,40.000,0.000,5.000,0,0.000,0.000,0.000")
    return out
def R_lift(shift=1000, push=(0, 0, 0), aim=(0, 0, 0), obj=77):
    """The receiver's lift = the sender's `shift` ms earlier; the target (relative) is REL + AvatarZOffset + aim, the
    avatar sits at the receiver's lift + target + push."""
    out = []
    for t in range(0, 8000, 16):
        lp = lift_pos(t - shift)
        tg = (REL[0] + aim[0], REL[1] + aim[1], REL[2] + ZOFF + aim[2])
        a = tuple(lp[k] + tg[k] + push[k] for k in range(3))
        out.append(f"R,{t:.3f},0,2,00000003,{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},"
                   f"{tg[0]:.3f},{tg[1]:.3f},{tg[2]:.3f},0,-1,0.0,0,{obj},{lp[0]:.3f},{lp[1]:.3f},{lp[2]:.3f}")
    return out
ls = write(L_lift())
d1 = analyze(ls, write(R_lift()))
check(d1['lift_frames'] > 300 and d1['lift_objs'] == [77] and d1['lift_objs_sender'] == [77], f"lift frames: {d1}")
check(near(d1['lift_shift_ms'], 1000, 25) and d1['lift_shift_err'] < 0.1, f"lift shift: {d1['lift_shift_ms']} {d1['lift_shift_err']}")
check(near(d1['lift_desync_max'], 4.0, 0.2) and d1['lift_desync_p50'] > 3.5, f"lift desync 1 s of 4 u/s: {d1}")
check(d1['path_dev_rel_max'] < 0.05 and d1['target_dev_rel_max'] < 0.05 and d1['aim_err_rel_max'] < 0.05,
      f"a right avatar on an out-of-phase lift has relative error: {d1}")
check(d1['lag_err_max'] > 3.5, f"the world metrics should see the desync: {d1['lag_err_max']}")
# the receiver's lift on time: no desync, shift 0
d0 = analyze(ls, write(R_lift(shift=0)))
check(d0['lift_desync_max'] < 0.05 and d0['lift_shift_ms'] == 0, f"in-phase lift: {d0['lift_desync_max']} {d0['lift_shift_ms']}")
# the avatar pushed 3 up off its (right) target: aim error, not a wrong target, not desync
dp = analyze(ls, write(R_lift(shift=0, push=(0, 0, 3))))
check(near(dp['aim_err_rel_p50'], 3, 0.05) and near(dp['path_dev_rel_p50'], 3, 0.05) and dp['target_dev_rel_max'] < 0.05
      and dp['lift_desync_max'] < 0.05, f"pushed avatar: {dp}")
# a target 2 too high that the avatar follows: wrong target, no aim error
dt = analyze(ls, write(R_lift(shift=0, aim=(0, 0, 2))))
check(near(dt['target_dev_rel_p50'], 2, 0.05) and near(dt['path_dev_rel_p50'], 2, 0.05) and dt['aim_err_rel_max'] < 0.05,
      f"wrong target: {dt}")
# another object id on the receiver: no sender lift to compare with, the relative metrics have no frames
dx = analyze(ls, write(R_lift(obj=78)))
check(dx['lift_desync_frames'] == 0 and dx['path_dev_rel_frames'] == 0 and dx['lift_shift_ms'] is None
      and dx['lift_objs'] == [78], f"unknown relobj compared: {dx}")
# the sender off the lift (relobj 0) for 2.5-4.5 s: those frames are skipped, not compared with a stale lift
part = analyze(write(L_lift(on=lambda t: not 2500 <= t < 4500)), write(R_lift(shift=0)))
check(part['lift_desync_max'] < 0.05 and part['lift_desync_frames'] < part['lift_frames'] - 100,
      f"frames without the sender on the lift: {part['lift_desync_frames']} of {part['lift_frames']}")
# the receiver's lift ahead (negative shift), and a lift that waits most of the time (moves 2 s of every 8 s): the shift
# is fitted on the moving frames, so the rest doesn't pull it to 0 (review of item 3b)
dn = analyze(ls, write(R_lift(shift=-500)))
check(near(dn['lift_shift_ms'], -500, 25), f"receiver's lift ahead: {dn['lift_shift_ms']}")
def lift_pos(t):   # rises 8 in 2 s from t = 1000 (mod 8000), then waits
    u = min(max(((t % 8000) - 1000) / 2000.0, 0), 1)
    return (50.0, 0.0, 10 + 8 * u)
def R_lift_long(shift):
    out = []
    for t in range(0, 16000, 16):
        lp = lift_pos(t - shift)
        a = (lp[0] + REL[0], lp[1], lp[2] + REL[2] + ZOFF)
        out.append(f"R,{t:.3f},0,2,00000003,{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},"
                   f"{REL[0]:.3f},{REL[1]:.3f},{REL[2] + ZOFF:.3f},0,-1,0.0,0,77,{lp[0]:.3f},{lp[1]:.3f},{lp[2]:.3f}")
    return out
wl = analyze(write(L_lift(0, 16000)), write(R_lift_long(1000)))
check(near(wl['lift_shift_ms'], 1000, 25) and wl['lift_desync_max'] > 3.5,
      f"a lift that mostly waits: shift {wl['lift_shift_ms']}, desync max {wl['lift_desync_max']}")
def lift_pos(t):   # back to the triangle
    return (50.0, 0.0, lift_z(t))
# few comparable frames (the sender on the lift only 300 ms): no shift
few = analyze(write(L_lift(on=lambda t: 3000 <= t < 3300)), write(R_lift(shift=0)))
check(few['lift_shift_ms'] is None and few['lift_desync_frames'] < 30, f"shift from a few frames: {few['lift_shift_ms']}")
# new-format R rows relative to nothing (relobj 0) before 4 s: not lift frames
def R_half():
    return [l if float(l.split(',')[1]) >= 4000 else ','.join(l.split(',')[:18] + ['0', '0.000', '0.000', '0.000'])
            for l in R_lift(shift=0)]
hf = analyze(ls, write(R_half()))
check(150 < hf['lift_frames'] < 260 and hf['lift_objs'] == [77], f"relobj-0 frames counted as lift frames: {hf['lift_frames']}")
# the sender rode two lifts, the receiver's ghost only one
two = analyze(write(L_lift() + ["L,7990.000,0,1,1.000,0.000,3.000,80,0.000,0.000,0.000"]), write(R_lift(shift=0)))
check(two['lift_objs_sender'] == [77, 80] and two['lift_objs'] == [77], f"lift objects: {two['lift_objs_sender']}")
# the rider walks on the lift (x += 2 u/s relative to it): an avatar 300 ms behind on that relative path is on it, one
# 1 s ahead of it is not (path window [t - 1500, t + 100])
def walker(dt):
    out = []
    for l in L_lift():
        p = l.split(',')
        t = float(p[1])
        out.append(','.join(p[:4] + [f"{float(p[4]) + 0.002 * t:.3f}"] + p[5:]))
    return out
def R_walk(lag):
    out = []
    for l in R_lift(shift=0):
        p = l.split(',')
        t = float(p[1])
        dx = 0.002 * max(0.0, t - lag)
        p[5] = p[8] = f"{float(p[8]) + dx:.3f}"
        p[11] = f"{float(p[11]) + dx:.3f}"
        out.append(','.join(p))
    return out
wb = analyze(write(walker(0)), write(R_walk(300)))
wa = analyze(write(walker(0)), write(R_walk(-1000)))
check(wb['path_dev_rel_max'] < 0.05 and wb['target_dev_rel_max'] < 0.05 and wa['path_dev_rel_p50'] > 1.5,
      f"walking on the lift: behind {wb['path_dev_rel_max']}, ahead {wa['path_dev_rel_p50']}")
# heartbeat velocity while relative: H rows with 0x400 count, others don't; per window
Hv = [f"H,{t}.000,0,2,{t // 100},1.000,0.000,4.410,0410,0,77,0.000,0.000,{vz:.3f}" for t, vz in ((3000, 5.0), (5000, -6.5))]
Hv.append("H,6000.000,0,2,60,1.000,0.000,4.410,0010,0,0,0.000,0.000,9.000")
Hv.append("H,7000.000,0,2,70,1.000,0.000,4.410,0410,0,77,0.000,8.000,1.000")
dv = analyze(write(L_lift() + ["M,2000.000,0,mark a", "M,4000.000,0,mark b"]), write(R_lift() + Hv))
check(dv['hb_rel_vz_max'] == 6.5 and dv['hb_rel_speed_max'] == 8.06, f"heartbeat velocity on relobj: {dv['hb_rel_vz_max']} "
      f"{dv['hb_rel_speed_max']}")
check(dv['windows']['a']['hb_rel_vz_max'] == 5.0 and dv['windows']['b']['lift_frames'] > 0, f"lift per window: {dv['windows']}")
# old telemetry (no relobj columns): no lift keys at all, as before item 3b
check(not any(k.startswith(('lift_', 'path_dev_rel', 'aim_err')) for k in good), f"lift keys on old telemetry: {list(good)}")
# load(): S/H rows keep their first eight fields; the new ones parsed after them
from analyze import load, LiftTrack, load_lift
_, Rl, Hl, Sl, _ = load(write([Hv[0], "S,10.000,0,1,7,1.000,0.000,3.000,0410,0,77,50.000,0.000,12.000,0.100,0.200,0.300",
                                R_lift()[0], "S,11.000,0,1,8,1.000,0.000,3.000,0010,0"]))
check(Sl[0][:8] == (10.0, 7, 1, 1.0, 0.0, 3.0, 0x410, 0) and Sl[0][8:] == (77, (50.0, 0.0, 12.0), (0.1, 0.2, 0.3), None)
      and Sl[1][8:] == (None, None, None, None) and Hl[0][8] == 77 and Hl[0][10] == (0.0, 0.0, 5.0)
      and Rl[0]['relobj'] == 77 and Rl[0]['relpos'] == lift_pos(-1000), f"load: {Sl} {Hl} {Rl}")
lt = LiftTrack({77: [(0.0, (0, 0, 0), (0, 0, 0)), (100.0, (0, 0, 10), (0, 0, 0)), (400.0, (0, 0, 40), (0, 0, 0))]})
check(lt.lift_at(77, 0) == (0, 0, 0) and lt.lift_at(77, 400) == (0, 0, 40) and lt.lift_at(77, 50) == (0, 0, 5) and lt.lift_at(77, 100) == (0, 0, 10) and lt.lift_at(77, 250) is None
      and lt.lift_at(77, -1) is None and lt.lift_at(77, 401) is None and lt.lift_at(5, 50) is None,
      "LiftTrack.lift_at: interpolation, a gap > LIFT_GAP, the ends, another object")
# LiftTrack.path_dev: segments between rows (not only the rows), broken by a gap > LIFT_GAP or a step > TELEPORT
pt = LiftTrack({77: [(1000.0, (0, 0, 0), (0, 0, 0)), (1100.0, (0, 0, 0), (1, 0, 0)), (1150.0, (0, 0, 0), (11, 0, 0)),
                     (1500.0, (0, 0, 0), (12, 0, 0)), (1520.0, (0, 0, 0), (12, 2, 0))]})
check(pt.path_dev(77, 1600, (0.5, 0, 0)) == 0 and near(pt.path_dev(77, 1600, (6, 0, 0)), 5, 1e-9)
      and near(pt.path_dev(77, 1600, (11.5, 0, 0)), 0.5, 1e-9) and pt.path_dev(77, 1600, (12, 1, 0)) == 0
      and pt.path_dev(77, 1600, (0.5, 0, 0)) == 0 and pt.path_dev(77, 5000, (0, 0, 0)) is None,
      "LiftTrack.path_dev: segment, teleport break, gap break, window")
check(list(load_lift(ls)) == [77] and len(load_lift(write(L_rows(path)))) == 0, "load_lift: old L rows have no lift")
# s. the sender's send rate while its own lift moves (refine item 4): the triangle lift moves all the time, the waiting
# lift 2 s of every 8; sends every 50 ms (fast) or every 1000 ms (stock-like), relative to lift 77. The top level starts
# 2 s into the run (analyze()), so 8 s of telemetry give 6 s.
def S_every(ms, t1=8000, rel=77):
    return [f"S,{t}.000,0,1,{i + 1},1.000,0.000,3.000,{'0410' if rel else '0010'},0,{rel},50.000,0.000,12.000,0,0,0"
            for i, t in enumerate(range(0, t1, ms))]
fast = analyze(write(L_lift() + S_every(50)), write(R_lift(shift=0)))
slow = analyze(write(L_lift() + S_every(1000)), write(R_lift(shift=0)))
check(near(fast['lift_moving_s'], 6.0, 0.1) and near(fast['sends_lift_moving_per_s'], 20, 0.5)
      and near(slow['sends_lift_moving_per_s'], 1, 0.2), f"sends while the lift moves: {fast.get('lift_moving_s')} "
      f"{fast.get('sends_lift_moving_per_s')} {slow.get('sends_lift_moving_per_s')}")
def lift_pos(t):   # rises 8 in 2 s from t = 1000 (mod 8000), then waits
    u = min(max(((t % 8000) - 1000) / 2000.0, 0), 1)
    return (50.0, 0.0, 10 + 8 * u)
# sends every 1000 ms while the lift waits (stock-like when nothing moves) and every 50 ms while it moves
# (1000..3000, 9000..11000)
Sw = [s for s in S_every(50, 16000) if 1000 <= float(s.split(',')[1]) % 8000 < 3000] + \
     [s for s in S_every(1000, 16000) if not 1000 <= float(s.split(',')[1]) % 8000 < 3000]
ww = analyze(write(L_lift(0, 16000) + Sw + ["M,8000.000,0,mark second"]), write(R_lift_long(0)))
check(near(ww['lift_moving_s'], 3.0, 0.1) and near(ww['sends_lift_moving_per_s'], 20, 0.6)
      and near(ww['windows']['second']['lift_moving_s'], 2.0, 0.1)
      and near(ww['windows']['second']['sends_lift_moving_per_s'], 20, 0.6),
      f"a lift that mostly waits: the rest is not counted: {ww['lift_moving_s']} {ww['sends_lift_moving_per_s']} "
      f"{ww['windows']['second']}")
def lift_pos(t):   # back to the triangle
    return (50.0, 0.0, lift_z(t))
# the sender off the lift for 2.5..4.5 s: that time is not lift time; no lift at all: None
off = analyze(write(L_lift(on=lambda t: not 2500 <= t < 4500) + S_every(50)), write(R_lift(shift=0)))
check(near(off['lift_moving_s'], 4.0, 0.1) and near(off['sends_lift_moving_per_s'], 20, 0.6),
      f"off the lift: {off['lift_moving_s']} {off['sends_lift_moving_per_s']}")
nolift = analyze(write(L_lift(on=lambda t: False) + S_every(50)), write(R_lift(shift=0)))
check(nolift['lift_moving_s'] == 0 and nolift['sends_lift_moving_per_s'] is None, f"no lift: {nolift['lift_moving_s']} "
      f"{nolift['sends_lift_moving_per_s']}")
# lifts with other speeds and two lifts (review of item 4): the LIFT_MOVING threshold, the 0.5 s minimum, rounding
def run_lift(liftz, obj=lambda t: 77, t1=10000, send_ms=50):
    L2, R2 = [], []
    for t in range(0, t1, 16):
        o, lp = obj(t), (50.0, 0.0, liftz(t))
        w = tuple(lp[k] + REL[k] for k in range(3))
        L2.append(f"L,{t:.3f},0,1,{w[0]:.3f},{w[1]:.3f},{w[2]:.3f},{o},{lp[0]:.3f},{lp[1]:.3f},{lp[2]:.3f}")
        tg = (REL[0], REL[1], REL[2] + ZOFF)
        a = tuple(lp[k] + tg[k] for k in range(3))
        R2.append(f"R,{t:.3f},0,2,00000003,{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},"
                  f"{tg[0]:.3f},{tg[1]:.3f},{tg[2]:.3f},0,-1,0.0,0,{o},{lp[0]:.3f},{lp[1]:.3f},{lp[2]:.3f}")
    S2 = [f"S,{t}.000,0,1,{i + 1},1.000,0.000,3.000,0410,0,{obj(t)},50.000,0.000,12.000,0,0,0"
          for i, t in enumerate(range(0, t1, send_ms))]
    return analyze(write(L2 + S2), write(R2))
def ramp(segs):    # [(t_from, t_to, speed u/s)]: z from 10, rising at that speed in each span
    return lambda t: 10 + sum(v * (min(t, b) - a) / 1000 for a, b, v in segs if t > a)
t1l = run_lift(ramp([(3000, 5000, 1.0), (5000, 7000, 0.2)]))
t2l = run_lift(ramp([(3000, 3300, 2.0)]))
t3l = run_lift(ramp([(3000, 5500, 2.0)]))
t4l = run_lift(ramp([(3000, 5000, 2.0), (6000, 8000, 2.0)]), obj=lambda t: 77 if t < 5500 else 78)
check(near(t1l['lift_moving_s'], 2.0, 0.1), f"1 u/s counts, 0.2 u/s doesn't: {t1l['lift_moving_s']}")
check(t2l['sends_lift_moving_per_s'] is None and near(t2l['lift_moving_s'], 0.3, 0.05),
      f"0.3 s of motion: no rate: {t2l['lift_moving_s']} {t2l['sends_lift_moving_per_s']}")
check(near(t3l['lift_moving_s'], 2.5, 0.05), f"2.5 s to 0.1 s: {t3l['lift_moving_s']}")
check(near(t4l['lift_moving_s'], 4.0, 0.1) and near(t4l['sends_lift_moving_per_s'], 20, 0.6),
      f"two lifts: {t4l['lift_moving_s']} {t4l['sends_lift_moving_per_s']}")

# t. heading and mode (refine item 6): L rows end with the sender's heading (u16) and heartbeat mode, R rows with the
# avatar's drawn heading, its steering target's heading and the mode it is steered with.
from analyze import ang_diff, FacingTrack, heading as parse_heading
def deg(d):        # degrees -> engine heading
    return round(d * 65536 / 360) % 65536
def turn(t, h0=0.0, rate=90.0, t_from=2500, t_to=3500):   # turn at `rate` deg/s in [t_from, t_to]
    return deg(h0 + rate * (min(max(t, t_from), t_to) - t_from) / 1000)
def crouch(t):     # crouched 4..6 s
    return 1 if 4000 <= t < 6000 else 0
def run_facing(shown_h, shown_m, walk=path_stop, true_h=turn, true_m=crouch, lag=200, target_h=None, l_cols=True,
               r_cols=True, extra=()):
    L2, R2 = [], []
    for t in range(0, 8000, 16):
        p = walk(t)
        row = f"L,{t:.3f},0,1,{p[0]:.3f},{p[1]:.3f},{p[2]:.3f},0,0.000,0.000,0.000"
        L2.append(row + (f",{true_h(t)},{true_m(t)}" if l_cols else ""))
        a = lift(walk(max(0, t - lag)))
        row = (f"R,{t:.3f},0,2,00000003,{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},"
               f"{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},1,0,100.0,0,0,0.000,0.000,0.000")
        h = shown_h(t)
        R2.append(row + (f",{h},{(target_h or shown_h)(t)},{shown_m(t)}" if r_cols else ""))
    return analyze(write(L2 + list(extra)), write(R2))
check(ang_diff(deg(350), deg(10)) == ang_diff(deg(10), deg(350)) and near(ang_diff(deg(350), deg(10)), 20, 0.01)
      and near(ang_diff(0, 32768), 180, 1e-9) and ang_diff(5, 5) == 0, "ang_diff")
check(parse_heading('-1') is None and parse_heading('65535') == 65535, "heading()")
ft = FacingTrack([(0, deg(350), 0), (100, deg(10), 0)])
check(near(ang_diff(ft.heading_at(50), 0), 0, 0.01), f"heading_at interpolates across 0: {ft.heading_at(50)}")
# a. the avatar turns and crouches 200 ms after the sender: facing lag 200, no error, no mode mismatch
fa = run_facing(lambda t: turn(t - 200), lambda t: crouch(t - 200))
check(near(fa['facing_lag_ms'], 200, 25), f"facing lag should be 200: {fa['facing_lag_ms']}")
check(fa['facing_err_max'] < 1.0 and fa['facing_err_frames'] > 300, f"facing error on a good run: {fa['facing_err_max']}")
check(fa['facing_rest_err_max'] < 0.1 and fa['facing_rest_err_frames'] > 200,
      f"facing at rest: {fa['facing_rest_err_max']} {fa['facing_rest_err_frames']}")
check(fa['facing_aim_err_max'] == 0, f"aim: {fa['facing_aim_err_max']}")
check(fa['mode_mismatch_frames'] == 0 and fa['mode_frames'] > 300 and fa['mode_mismatch_pairs'] == {},
      f"mode on a good run: {fa['mode_mismatch_frames']} {fa['mode_mismatch_pairs']}")
check(near(fa['mode_true_s']['1'], 2.0, 0.05) and near(fa['mode_shown_s']['1'], 2.0, 0.05),
      f"seconds per mode: {fa['mode_true_s']} {fa['mode_shown_s']}")
# b. the avatar's heading sticks at 27 deg from 3 s (a lost "stopped" heartbeat): the error at rest is 45, and the
#    target (the true lagged heading) shows the avatar did not take it
fb = run_facing(lambda t: turn(min(t, 3000) - 200), lambda t: crouch(t - 200), target_h=lambda t: turn(t - 200))
check(near(fb['facing_rest_err_max'], 90 - 27, 0.5) and near(fb['facing_rest_err_p50'], 63, 0.5),
      f"stuck heading at rest: {fb['facing_rest_err_p50']} {fb['facing_rest_err_max']}")
check(near(fb['facing_err_max'], 63, 0.5) and near(fb['facing_aim_err_max'], 63, 0.5),
      f"stuck heading: {fb['facing_err_max']} {fb['facing_aim_err_max']}")
# c. the avatar never crouches: a mismatch only where the sender was crouched for the whole [t - 1.5 s, t + 0.1 s]
fc = run_facing(lambda t: turn(t - 200), lambda t: 0)
check(near(fc['mode_mismatch_max_ms'], 400, 20) and set(fc['mode_mismatch_pairs']) == {'1->0'}
      and near(fc['mode_mismatch_frames'], 25, 2), f"never crouches: {fc['mode_mismatch_max_ms']} "
      f"{fc['mode_mismatch_pairs']} {fc['mode_mismatch_frames']}")
check('1' not in fc['mode_shown_s'], f"shown: {fc['mode_shown_s']}")
#    the avatar stays crouched after 6 s: a mismatch from 7.5 s to the end of the run
fd = run_facing(lambda t: turn(t - 200), lambda t: 1 if t >= 4200 else 0)
check(set(fd['mode_mismatch_pairs']) == {'0->1'} and near(fd['mode_mismatch_max_ms'], 7984 - 7500, 20),
      f"stays crouched: {fd['mode_mismatch_pairs']} {fd['mode_mismatch_max_ms']}")
# d. old telemetry on either side: no facing/mode keys (and no facing_lag_ms)
for kw in (dict(l_cols=False), dict(r_cols=False)):
    fo = run_facing(lambda t: turn(t - 200), lambda t: crouch(t - 200), **kw)
    check(not any(k.startswith(('facing', 'mode_')) for k in fo), f"old telemetry {kw}: "
          f"{[k for k in fo if k.startswith(('facing', 'mode_'))]}")
# e. a turn through north (300 -> 30 deg at 90 deg/s): no 300-degree errors
fe = run_facing(lambda t: turn(t - 100, h0=300), lambda t: 0, true_h=lambda t: turn(t, h0=300), true_m=lambda t: 0)
check(fe['facing_err_max'] < 1.0 and near(fe['facing_lag_ms'], 100, 25), f"wrap: {fe['facing_err_max']} "
      f"{fe['facing_lag_ms']}")
# f. stock-like: the heading arrives at once while the position lags 1 s; the facing lag is fitted on its own (0),
#    not taken from the position lag (which would read an 18-degree error during the turn)
ff = run_facing(lambda t: turn(t), lambda t: crouch(t), walk=path, lag=1000)
check(ff['facing_lag_ms'] == 0 and ff['facing_err_max'] < 1.0 and ff['lag_ms_median_used'] > 800,
      f"stock-like heading: {ff['facing_lag_ms']} {ff['facing_err_max']} {ff['lag_ms_median_used']}")
#    a sender that never turns: the facing lag falls back to the position lag
fg = run_facing(lambda t: 0, lambda t: 0, true_h=lambda t: 0, true_m=lambda t: 0)
check(fg['facing_lag_ms'] == fg['lag_ms_median_used'] and fg['facing_err_max'] == 0, f"no turn: {fg['facing_lag_ms']}")
# g. -1 heading (no position) is skipped; per-window values
fh = run_facing(lambda t: -1 if t < 3000 else turn(t - 200), lambda t: crouch(t - 200),
                extra=["M,3000.000,0,mark a", "M,5000.000,0,mark b"])
check(fh['facing_err_frames'] < fa['facing_err_frames'] and fh['facing_err_max'] < 1.0,
      f"-1 rows skipped: {fh['facing_err_frames']} {fh['facing_err_max']}")
check(near(fh['windows']['a']['mode_true_s'].get('1', 0), 1.0, 0.05)
      and near(fh['windows']['b']['mode_true_s'].get('1', 0), 1.0, 0.05)
      and fh['windows']['b']['facing_rest_err_frames'] > 0, f"windows: {fh['windows']['a']['mode_true_s']} "
      f"{fh['windows']['b']['mode_true_s']}")
# t (review of item 6). The facing lag is fitted on the avatar's turning frames: with 300 ms turns and a 600 ms lag,
# frames picked by the sender's turning read 200 (every lag >= 400 matched equally, the smallest won)
from analyze import fit_facing_lag, load_facing
def short(t, dur=300):   # 300 ms turns at 120 deg/s every 3 s
    k, r = divmod(t, 3000); return deg(k * 120 * dur / 1000 + 120 * min(max(r - 1000, 0), dur) / 1000)
ft6 = FacingTrack([(t, short(t), 0) for t in range(0, 30000, 16)])
check(fit_facing_lag(ft6, [dict(t=t, facing=short(t - 600)) for t in range(2000, 30000, 16)], 999) == 600,
      "short turns, long lag")
# a cut-off last L line (game killed mid-write) is skipped, not a crash; mode -1 (before the first decide) is no mode
good_l = "L,100.000,0,1,1.000,0.000,5.000,0,0.000,0.000,0.000,1000,0"
for cut in ("L,116.000,0,1,1.000,0.000,5.000,0,0.000,0.000,0.000,10", "L,116.000,0,1,1.000,0.000,5.000,0,0.000,0.000,0.000,1000,"):
    try:
        check(len(load_facing(write([good_l, cut]))) == 1, f"cut-off L line: {cut}")
    except Exception as e:
        check(False, f"cut-off L line raised {e!r}")
check(load_facing(write(["L,100.000,0,1,1.000,0.000,5.000,0,0.000,0.000,0.000,1000,-1"]))[0][2] is None, "mode -1")
k2 = run_facing(lambda t: turn(t - 200), lambda t: 0, true_m=lambda t: -1 if t < 500 else 0)
check('-1' not in k2['mode_true_s'], f"-1 in mode_true_s: {k2['mode_true_s']}")
# a backward turn through north (30 -> 300 deg) interpolates on the short arc
ftb = FacingTrack([(0, deg(10), 0), (100, deg(350), 0)])
check(near(ang_diff(ftb.heading_at(50), 0), 0, 0.01), f"backward wrap: {ftb.heading_at(50)}")
k3 = run_facing(lambda t: turn(t - 100, h0=30, rate=-90), lambda t: 0, true_h=lambda t: turn(t, h0=30, rate=-90),
                true_m=lambda t: 0)
check(k3['facing_err_max'] < 1.0 and near(k3['facing_lag_ms'], 100, 25), f"backward wrap: {k3['facing_err_max']} "
      f"{k3['facing_lag_ms']}")
# turning in place (standing from 3 s, turning 4.5..5.5 s, the avatar 200 ms behind) is not rest; walking never is
tip = lambda t: turn(t, t_from=4500, t_to=5500)
k4 = run_facing(lambda t: tip(t - 200), lambda t: 0, true_h=tip, true_m=lambda t: 0)
check(k4['facing_rest_err_max'] is not None and k4['facing_rest_err_max'] < 1.0,
      f"turn in place counted as rest: {k4['facing_rest_err_max']}")
k5 = run_facing(lambda t: turn(t - 200), lambda t: 0, walk=path, true_m=lambda t: 0)
check(k5['facing_rest_err_frames'] == 0, f"rest frames while walking: {k5['facing_rest_err_frames']}")
# mismatches count only in their own window; two runs: the max is the longest, not the sum
k6 = run_facing(lambda t: turn(t - 200), lambda t: 0, extra=["M,3000.000,0,mark a", "M,7000.000,0,mark b"])
wa, wb = k6['windows']['a'], k6['windows']['b']
check(wb['mode_mismatch_frames'] == 0 and wb['mode_mismatch_pairs'] == {} and wb['mode_mismatch_max_ms'] == 0
      and near(wa['mode_mismatch_frames'], 25, 2), f"window mismatch: a {wa['mode_mismatch_frames']} b "
      f"{wb['mode_mismatch_frames']} {wb['mode_mismatch_pairs']} {wb['mode_mismatch_max_ms']}")
def run_long(shown_h, shown_m, true_h, true_m, end):
    L2, R2 = [], []
    for t in range(0, end, 16):
        p, a = path_stop(t), lift(path_stop(max(0, t - 200)))
        L2.append(f"L,{t:.3f},0,1,{p[0]:.3f},{p[1]:.3f},{p[2]:.3f},0,0.000,0.000,0.000,{true_h(t)},{true_m(t)}")
        R2.append(f"R,{t:.3f},0,2,00000003,{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},"
                  f"{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},1,0,100.0,0,0,0.000,0.000,0.000,{shown_h(t)},{shown_h(t)},"
                  f"{shown_m(t)}")
    return analyze(write(L2), write(R2))
cr2 = lambda t: 1 if 4000 <= t < 6000 or 9000 <= t < 11000 else 0
k7 = run_long(lambda t: turn(t - 200), lambda t: 0, turn, cr2, 13000)
check(near(k7['mode_mismatch_max_ms'], 400, 20) and near(k7['mode_mismatch_frames'], 50, 3),
      f"two runs: {k7['mode_mismatch_max_ms']} {k7['mode_mismatch_frames']}")
# p95 and max are what they say: 10 deg off on every 10th frame, 30 deg on one frame
def noisy(t):
    base = turn(t - 200)
    return (base + deg(30)) % 65536 if t == 6000 else (base + deg(10)) % 65536 if (t // 16) % 10 == 0 else base
k8 = run_facing(noisy, lambda t: 0, true_m=lambda t: 0)
check(near(k8['facing_err_p50'], 0, 0.2) and near(k8['facing_err_p95'], 10, 0.5) and near(k8['facing_err_max'], 30, 0.5),
      f"percentiles: {k8['facing_err_p50']} {k8['facing_err_p95']} {k8['facing_err_max']}")
check(isinstance(fg['facing_lag_ms'], int), f"fallback lag type: {fg['facing_lag_ms']!r}")
# mode changes (review M1): a 0.8 s jump and a 1.4 s crouch the avatar never shows are missed (the windowed mismatch
# can't see episodes shorter than 1.5 s); shown 40 ms late they are not, and the lag reads 40 ± one 16 ms row (both
# sides log a change at their first row after it)
eps = lambda t: 6 if 3000 <= t < 3800 else 1 if 5000 <= t < 6400 else 0
m1 = run_long(lambda t: 0, lambda t: 0, lambda t: 0, eps, 9000)
check(m1['mode_mismatch_frames'] == 0 and m1['mode_changes'] == 4 and m1['mode_missed'] == 2
      and m1['mode_missed_by'] == {'1': 1, '6': 1}, f"missed episodes: {m1['mode_changes']} {m1['mode_missed']} "
      f"{m1['mode_missed_by']}")
m2 = run_long(lambda t: 0, lambda t: eps(t - 40), lambda t: 0, eps, 9000)
check(m2['mode_changes'] == 4 and m2['mode_missed'] == 0 and 24 <= m2['mode_lag_ms_p50'] <= 56
      and m2['mode_lag_ms_max'] <= 56, f"shown late: {m2['mode_missed']} {m2['mode_lag_ms_p50']} {m2['mode_lag_ms_max']}")
#   a change in the last 1.5 s of the data can't be judged; one before the analysed span (t0 = 2 s) is not counted
m3 = run_long(lambda t: 0, lambda t: 0, lambda t: 0, lambda t: 1 if 1000 <= t < 8000 else 0, 9000)
check(m3['mode_changes'] == 0 and m3['mode_missed'] == 0 and m3['mode_lag_ms_p50'] is None,
      f"unjudgeable changes: {m3['mode_changes']} {m3['mode_missed']}")
# u. per stop (refine item 7): three moves of 0.5 s at 10 u/s, each followed by a rest (2.5, 2.5, 3 s). The avatar
# follows 150 ms late; at the second stop it rests `short` units short and faces `turned` degrees off (a lost
# "stopped" heartbeat); `blip` puts it 1.0 off for two frames of the first stop (the median ignores that).
from analyze import stop_medians, REST_OFF, FACING_REST_OFF
def walk3(t):
    moving = sum(max(0, min(t, a + 500) - a) for a in (0, 3000, 6000))
    return (10 * moving / 1000, 0.0, 5.0)
def run_stops(short=0.5, turned=10.0, blip=False, extra=()):
    L2, R2 = [], []
    for t in range(0, 9000, 16):
        p = walk3(t)
        a = list(lift(walk3(max(0, t - 150))))
        h = 0
        if 3650 <= t < 6150:
            a[0] = min(a[0], 10 - short)
            h = deg(turned)
        if blip and t in (2400, 2416):
            a[1] += 1.0
        L2.append(f"L,{t:.3f},0,1,{p[0]:.3f},{p[1]:.3f},{p[2]:.3f},0,0.000,0.000,0.000,0,0")
        R2.append(f"R,{t:.3f},0,2,00000003,{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},"
                  f"{a[0]:.3f},{a[1]:.3f},{a[2]:.3f},1,0,100.0,0,0,0.000,0.000,0.000,{h},{h},0")
    return analyze(write(L2 + list(extra)), write(R2))
u1 = run_stops(blip=True)
check(u1['rest_stops'] == 3 and u1['rest_stops_off'] == 1 and near(u1['rest_stop_err_max'], 0.5, 0.01)
      and near(u1['rest_err_max'], 1.0, 0.01), f"stops: {u1['rest_stops']} {u1['rest_stops_off']} "
      f"{u1['rest_stop_err_max']} {u1['rest_err_max']}")
check(u1['facing_rest_stops'] == 3 and u1['facing_rest_stops_off'] == 1 and near(u1['facing_rest_stop_err_max'], 10, 0.1),
      f"facing stops: {u1['facing_rest_stops']} {u1['facing_rest_stops_off']} {u1['facing_rest_stop_err_max']}")
u2 = run_stops(short=0.0, turned=0.0)
check(u2['rest_stops'] == 3 and u2['rest_stops_off'] == 0 and u2['rest_stop_err_max'] < 0.01
      and u2['facing_rest_stops_off'] == 0 and u2['facing_rest_stop_err_max'] == 0, f"good stops: {u2['rest_stops_off']} "
      f"{u2['rest_stop_err_max']} {u2['facing_rest_stops_off']}")
#   the thresholds: just under and just over REST_OFF / FACING_REST_OFF
u3 = run_stops(short=REST_OFF - 0.02, turned=FACING_REST_OFF - 0.1)
u4 = run_stops(short=REST_OFF + 0.02, turned=FACING_REST_OFF + 0.1)
check(u3['rest_stops_off'] == 0 and u3['facing_rest_stops_off'] == 0 and u4['rest_stops_off'] == 1
      and u4['facing_rest_stops_off'] == 1, f"thresholds: {u3['rest_stops_off']} {u3['facing_rest_stops_off']} "
      f"{u4['rest_stops_off']} {u4['facing_rest_stops_off']}")
#   windows: a mark inside the bad stop splits it in two (like a freeze), each window counts its part
u5 = run_stops(extra=["M,2000.000,0,mark a", "M,5000.000,0,mark b"])
check(u5['windows']['a']['facing_rest_stops'] == 2 and u5['windows']['a']['facing_rest_stops_off'] == 1
      and u5['windows']['b']['facing_rest_stops'] == 2 and u5['windows']['b']['facing_rest_stops_off'] == 1,
      f"facing stop windows: {u5['windows']['a']['facing_rest_stops']} {u5['windows']['b']['facing_rest_stops']}")
check(u5['windows']['a']['rest_stops'] == 2 and u5['windows']['a']['rest_stops_off'] == 1
      and u5['windows']['b']['rest_stops'] == 2 and u5['windows']['b']['rest_stops_off'] == 1, f"stop windows: "
      f"{u5['windows']['a']['rest_stops']} {u5['windows']['a']['rest_stops_off']} {u5['windows']['b']['rest_stops']}")
check(stop_medians([{'r': 1}, {'r': 3}, {}, {'r': 5}], [True, True, True, True], 'r') == [2, 5]
      and stop_medians([{'r': 1}, {'r': 3}, {'r': 5}], [True, False, True], 'r') == [1, 5]
      and stop_medians([{}], [True], 'r') == []
      and stop_medians([{'r': 0}, {'r': 0}, {'r': 9}, {}, {'r': 0}, {'r': 0}, {'r': 9}], [True] * 7, 'r') == [0, 0],
      "stop_medians (a median, not a mean)")
check(REST_OFF == 0.1 and FACING_REST_OFF == 2.0, f"thresholds changed: {REST_OFF} {FACING_REST_OFF}: update NOTES")
#   a stop at the bars (within float and u16-heading rounding, just under them) is not off
check(run_stops(short=0.1, turned=0.0)['rest_stops_off'] == 0 and run_stops(short=0.0, turned=2.0)['facing_rest_stops_off'] == 0,
      "exactly at the thresholds is not off")

# u. (refine item 1b) own_span: the receiver's own first L row (not its menu-time M rows), the last row of any type
#    (rows out of time order too); the first R row stands in without L rows
from analyze import own_span, nearest
check(own_span(write(["M,10.000,0,qa wait", "R,20.000,0,2", "L,30.000,0,1,0,0,0", "H,40.000,0,2,1", "M,50.000,0,quit"]))
      == (30.0, 50.0), "own_span: first L, last row")
check(own_span(write(["M,10.000,0,x", "H,15.000,0,2,1", "R,20.000,0,2", "H,40.000,0,2,1"])) == (20.0, 40.0),
      "own_span: the first R row without L rows, not an M or H row")
check(own_span(write(["L,30.000,0,1", "M,90.000,0,x", "L,60.000,0,1", "garbage"])) == (30.0, 90.0),
      "own_span: the latest row, not the last line")
check(own_span(write(["x"])) == (None, None), "own_span: nothing")
# nearest: the segment that starts before the window counts (two rows bracket it), a tie goes to the latest point
Lw = [(0.0, 0.0, 0.0, 0.0), (1000.0, 2.0, 0.0, 0.0)]
check(nearest(Lw, [0.0, 1000.0], (1.0, 0.0, 0.0), 1600.0) == (0.0, 500.0), "nearest: the edge segment")
Lr = [(0.0, 0.0, 0.0, 0.0), (100.0, 0.0, 0.0, 0.0), (200.0, 0.0, 0.0, 0.0)]
check(nearest(Lr, [0.0, 100.0, 200.0], (0.0, 1.0, 0.0), 300.0) == (1.0, 100.0), "nearest: a tie goes to the latest point")
check(math.isnan(nearest(Lw, [0.0, 1000.0], (0.0, 0.0, 0.0), 9000.0)[0]), "nearest: no segment in the window")

# v. (refine item 9a) net_*: what the netsim's D rows say became of each heartbeat message
from analyze import load_net, net_metrics
def D(t, seq, event='delivered', msg='terse', guaranteed=0, held=100.0, obj=2, flags='0010'):
    return f"D,{t:.3f},0,{obj},{seq},{event},{msg},{guaranteed},{held:.3f},{flags}"
check(load_net(write([D(1, 7), D(2, 8, 'dropped', 'mini', flags='-1'), "H,3.000,0,2,9", "D,4.000,0,2"])) ==
      [(1.0, 2, 7, 'delivered', 'terse', 0, 100.0, 0x10), (2.0, 2, 8, 'dropped', 'mini', 0, 100.0, None)], "load_net")
def sends(flags):     # {seq: flags}, sent every 100 ms from t = 100 x seq
    return [hb('S', 100 * q, 1, q, path(100 * q), fl) for q, fl in flags.items()]
fl = {q: 0x10 for q in range(1, 80)} | {25: 0x11, 30: 0x814, 35: 0x801, 78: 0x11, 10: 0x11}
def net_run(drop=(), late=(), gone=(), extra=(), r_end=None, **kw):
    """Each heartbeat delivered 150 ms after its send, but those in drop and gone; late ones 600 ms after it."""
    d = sorted((100 * q + (600 if q in late else 150), q) for q in fl if q not in drop and q not in gone)
    rows = [D(t, q, guaranteed=int(bool(fl[q] & 0x805)), held=t - 100 * q) for t, q in d]
    rows += [D(100 * q + 5, q, 'dropped', held=0) for q in drop]
    end = [] if r_end is None else [f"M,{r_end}.000,0,quit"]
    return analyze(sender(extra=sends(fl)), receiver(lambda t: lift(path(max(0, t - 150))), rows + list(extra) + end), **kw)
n = net_run(r_end=13500)
check((n['net_guaranteed_sent'], n['net_guaranteed_undelivered'], n['net_out_of_order']) == (4, 0, 0),
      f"four guaranteed in the window (seq 10 is before it), all delivered in order: {n}")
check(n['net_delivered'] == 60 and n['net_dropped'] == 0 and near(n['net_delay_ms_p50'], 150, 1)
      and near(n['net_guaranteed_ms_max'], 150, 1), f"counts and delays of a healthy run: {n}")
check(near(n['net_delivered_per_s'], 10, 0.15), f"one heartbeat per 100 ms arrives: {n['net_delivered_per_s']}")
check(net_run()['net_guaranteed_sent'] == 2, "the receiver's last 5 s (it ends at 8050) don't judge: only seqs 25 and 30")
n = net_run(drop=(26, 30), r_end=13500)
check(n['net_dropped'] == 2 and n['net_guaranteed_undelivered'] == 1, f"a dropped guaranteed one is undelivered: {n}")
check(net_run(gone=(25, 35), r_end=13500)['net_guaranteed_undelivered'] == 2, "no D row at all is undelivered too")
n = net_run(late=(30,), r_end=13500)
check(n['net_out_of_order'] == 1 and n['net_guaranteed_undelivered'] == 0 and near(n['net_guaranteed_ms_max'], 600, 1)
      and near(n['net_delay_ms_max'], 600, 1), f"one late one overtaken by five is one out of order: {n}")
check(net_run(extra=[D(5000, 900, obj=3), D(5001, 5, obj=3), D(5002, 40, 'flushed', obj=3)], r_end=13500)['net_out_of_order'] == 0,
      "another ghost's rows don't count")
check(net_run(extra=[D(7900, 99, 'flushed')], r_end=13500)['net_flushed'] == 1, "flushed")
check('net_delivered' not in good, "no D rows: no net_* metrics (a bar on them fails)")
S1 = [(0.0, 65535, 1, 0, 0, 0, 0x11, 0), (100.0, 0, 1, 0, 0, 0, 0x14, 0), (200.0, 1, 1, 0, 0, 0, 0x10, 0)]
def dn(t, q): return (t, 2, q, 'delivered', 'norm', 1, 1.0, 0x11)
w = net_metrics(S1, [dn(50.0, 65535), dn(150.0, 0), dn(250.0, 1)], 9999.0, lambda t: True)
check((w['net_out_of_order'], w['net_guaranteed_sent'], w['net_guaranteed_undelivered']) == (0, 2, 0), f"seq wrap: {w}")
w = net_metrics(S1, [dn(50.0, 65535), dn(60.0, 65535), dn(99999.0, 0)], 1e6, lambda t: True)
check((w['net_out_of_order'], w['net_guaranteed_undelivered']) == (1, 1), f"a repeat is not newer; an hour later is another: {w}")
w = net_metrics(S1, [dn(-5.0, 65535), dn(150.0, 0)], 9999.0, lambda t: True)
check(w['net_guaranteed_undelivered'] == 1, f"delivered before it was sent is an older message: {w}")
m2 = analyze(sender(extra=sends(fl) + ["M,2400.000,0,mark a", "M,3200.000,0,mark b"]),
             receiver(lambda t: lift(path(max(0, t - 150))), [D(100 * q + 150, q) for q in fl if q != 30] + ["M,13500.000,0,quit"]))
check((m2['windows']['a']['net_guaranteed_sent'], m2['windows']['a']['net_guaranteed_undelivered'],
       m2['windows']['b']['net_guaranteed_sent'], m2['windows']['b']['net_guaranteed_undelivered']) == (2, 1, 2, 0),
      f"per window: {m2['windows']['a']['net_guaranteed_sent']}")
# w. (refine item 9a, from its review) the cases section v leaves open
def sn(t, q, flags=0x11): return (t, q, 1, 0, 0, 0, flags, 0)
def ev(t, q, event='delivered', held=1.0): return (t, 2, q, event, 'norm', 1, held, 0x11)
yes = lambda t: True
check(load_net(write(["D,1.000,0,2,7,delivered,terse,0,100.000,"])) == [], "a line cut before its flags")
check(net_metrics([sn(0, 1, 0x800)], [ev(50, 9)], 9999, yes)['net_guaranteed_undelivered'] == 1, "0x800 alone is a FullHB")
check(net_metrics([], [ev(1, 5), ev(2, 3), ev(3, 4)], 9999, yes)['net_out_of_order'] == 1, "each against the one before it")
check(net_metrics([sn(0, 1)], [ev(50, 1), ev(900, 1)], 9999, yes)['net_guaranteed_ms_max'] == 50, "the first delivery counts")
check(net_metrics([sn(0, 1)], [ev(30000, 1)], 99999, yes)['net_guaranteed_undelivered'] == 0, "30 s late is still delivered")
w = net_metrics([], [ev(1, 1, held=100), ev(2, 2, held=200), ev(3, 3, held=300), ev(4, 4, 'flushed', 900)], 9999, yes)
check((w['net_delay_ms_p50'], w['net_delay_ms_max']) == (200, 300), f"delays of the delivered ones only: {w}")
w = net_metrics([], [ev(1, 1, 'dropped'), ev(2, 2, 'flushed'), ev(3, 9), ev(4, 8), ev(2000, 10)], 9999, lambda t: t >= 1000)
check((w['net_delivered'], w['net_dropped'], w['net_flushed'], w['net_out_of_order']) == (1, 0, 0, 0), f"the window: {w}")
w = net_metrics([sn(1000, 1), sn(1050, 2)], [ev(1000, 1)], 6000, yes)
check((w['net_guaranteed_sent'], w['net_guaranteed_undelivered']) == (1, 0), f"NET_SETTLE's and 0 ms edges: {w}")
marks = ["M,2400.000,0,mark a", "M,3250.000,0,mark b", "M,4050.000,0,mark a"]
def win(**kw):
    return analyze(sender(extra=sends(fl) + marks), receiver(lambda t: lift(path(max(0, t - 150))),
                   [D(100 * q + 150, q) for q in fl] + ["M,13500.000,0,quit"]), **kw)
wa, wb, m3 = win(windows=['a']), win(windows=['b']), win()
check(wb['net_delivered'] == 8 and wb['net_guaranteed_sent'] == 1, f"--window b: {wb['net_delivered']}")
check(wa['net_delivered'] == m3['windows']['a']['net_delivered'] == 8 + 40, f"--window a, its two spans, the end mark's row in b only: {wa['net_delivered']}")
w = net_metrics([sn(0, 1), sn(100, 2)], [ev(50, 1), ev(300, 2, 'flushed')], 99999, yes)
check((w['net_guaranteed_sent'], w['net_guaranteed_undelivered'], w['net_flushed']) == (1, 0, 1),
      f"flushed with its ghost (the sender left): not undelivered: {w}")
w = net_metrics([sn(100, 2)], [ev(50, 2, 'flushed')], 99999, yes)
check(w['net_guaranteed_undelivered'] == 1, f"an earlier flush of the same seq excuses nothing: {w}")
# w2. (refine item 3ca) net_delivered_per_s counts the heartbeats that arrived, heartbeats_per_s the frames in which some did
five = [(500 * (q // 5) + 650, q) for q in fl]     # five at a time, in one frame: one H row, of the newest
n = analyze(sender(extra=sends(fl)), receiver(lambda t: lift(path(max(0, t - 150))), [D(t, q) for t, q in five] +
            [hb('H', t, 2, q, lift(path(100 * q)), fl[q]) for t, q in five if q % 5 == 4] + ["M,13500.000,0,quit"]))
check(near(n['net_delivered_per_s'], 10, 0.5) and near(n['heartbeats_per_s'], 2, 0.3),
      f"five per frame: {n['net_delivered_per_s']} arrive, {n['heartbeats_per_s']} frames")
def per_s(D_, inside=yes, seconds=2.0): return net_metrics([], D_, 1e6, inside, seconds=seconds)['net_delivered_per_s']
check(per_s([ev(1, 1), ev(2, 2), ev(3, 3), ev(4, 4, 'dropped'), ev(5, 5, 'flushed'), ev(6, 6, 'ignored')]) == 1.5, "only the delivered ones")
check(per_s([ev(1, 1), ev(2, 1), ev(3, 2), ev(60001, 1)]) == 1.0, "a copy of a heartbeat that arrived is not another one")
check(per_s([ev(1, 1), ev(60002, 1)]) == 1.0, "more than NET_LATE later the seq is another heartbeat's")
check(per_s([ev(1, 1), ev(50000, 1), ev(100000, 1)]) == 0.5, "each copy against the last one of its seq")
check(per_s([ev(1, 1), ev(2000, 1), ev(2001, 2)], lambda t: t >= 1000) == 0.5, "a copy inside the window of one delivered before it")
check(per_s([ev(0, 1), ev(60000, 1)]) == 0.5, "exactly NET_LATE later it is still a copy")
check(per_s([ev(1, 1)], seconds=8.0) == 0.12 and net_metrics([], [ev(1, 1)], 9999, yes)['net_delivered_per_s'] is None, "two decimals; no length, no rate")
from analyze import window_seconds
check(window_seconds(1000, 5000, [(0, 2000), (4000, 9000)]) == 2.0 and window_seconds(1000, 5000) == 4.0 and window_seconds(1000, 5000, []) == 0
      and window_seconds(1000, 5000, [(0, 500), (2000, 3000), (9000, 9500)]) == 1.0, "window_seconds clips the spans to the run")
check(net_run(extra=[D(2000, 900, 'dropped'), D(7984, 901, 'dropped')], r_end=13500)['net_dropped'] == 2, "the run's first and last moment count")
check(per_s([ev(1, 1, 'dropped')]) == 0 and per_s([ev(1, 1)], seconds=0) is None and per_s([ev(1, 1)], seconds=None) is None, "none arrived: 0; no window: None")
check('net_delivered_per_s' not in good, "no D rows: no net_delivered_per_s (its bar fails)")
check(near(wb['net_delivered_per_s'], 10, 0.01) and near(wa['net_delivered_per_s'], 10, 0.3)
      and wa['net_delivered_per_s'] == m3['windows']['a']['net_delivered_per_s'],
      f"per second of the window, not of the run: {wb['net_delivered_per_s']} {wa['net_delivered_per_s']}")
# x. (refine item 7b) flag bit 0 (guaranteed, accepted late) on the sender's stops, relobj changes and turn ends
from analyze import load, bit0_metrics
def sv(t, seq, vel, flags=0x18, ang=0, obj=1, rel=0, cols=True):
    return (f"S,{t:.3f},0,{obj},{seq},1.000,2.000,3.000,{flags:04x},0,{rel},0.000,0.000,0.000,{vel[0]:.9g},{vel[1]:.9g},{vel[2]:.9g}"
            + (f",{ang}" if cols else ""))
go, still0, creep = (0, -2.5, 0), (0, 0, 0), (0, 0.0004, 0)
def b0(*rows, inside=yes):
    return bit0_metrics(load(write(list(rows)))[3], inside)
def b0v(m): return tuple(m[k] for k in ('stops_sent', 'stops_unguaranteed', 'relobj_changes_sent', 'relobj_changes_unguaranteed',
                                        'turn_stops_sent', 'turn_stops_unguaranteed'))
check(b0v(b0(sv(0, 1, go), sv(50, 2, still0, 0x19), sv(350, 3, still0), sv(900, 4, go), sv(950, 5, still0))) == (2, 1, 0, 0, 0, 0),
      "two stops, the second without bit 0; a rest repeat is no stop")
check(b0v(b0(sv(0, 1, go), sv(50, 2, creep), sv(100, 3, still0, 0x19)))[:2] == (1, 0), "0.0004 u/s is not stopped yet")
check(b0v(b0(sv(0, 1, still0), sv(50, 2, still0)))[:2] == (0, 0), "standing from the first row: no stop")
for ax in range(3):
    v = [0, 0, 0]; v[ax] = 1.0
    check(b0v(b0(sv(0, 1, v), sv(50, 2, still0)))[:2] == (1, 1), f"a stop from moving on axis {ax}")
check(b0v(b0(sv(0, 1, go, obj=1), sv(50, 2, still0, obj=3)))[:2] == (0, 0), "another object's row (a new player object) is no stop")
check(b0v(b0(sv(0, 1, go), sv(50, 2, go, 0x41d, rel=27), sv(100, 3, go, 0x418, rel=27), sv(150, 4, go, 0x1c)))[2:4] == (2, 1),
      "relobj changes: on with bit 0, riding is none, off without")
check(b0v(b0(sv(0, 1, go, 0x1c)))[2:4] == (1, 1), "a relobj change in the first row counts (it needs no row before)")
check(b0v(b0(sv(0, 1, still0, ang=700), sv(50, 2, still0, ang=300), sv(150, 3, still0, 0x19), sv(900, 4, still0, ang=-9),
             sv(950, 5, still0)))[4:] == (2, 1), "turns on the spot: the first ends with bit 0, the second without")
check(b0v(b0(sv(0, 1, go, ang=700), sv(50, 2, go)))[4:] == (0, 0), "a turn that ends while walking is not counted")
check(b0v(b0(sv(0, 1, still0, ang=700), sv(50, 2, still0, 0x1a)))[4:] == (0, 0), "flag 2: the field is no turn rate")
check(b0v(b0(sv(0, 1, go, cols=False), sv(50, 2, still0, cols=False))) == (1, 1, 0, 0, None, None), "telemetry before item 7b: no turn rate")
check(b0v(b0(hb('S', 0, 1, 1, (0, 0, 0)), hb('S', 50, 1, 2, (0, 0, 0)))) == (None,) * 6, "telemetry before item 3b: no velocity")
check(b0v(b0()) == (None,) * 6, "no sends: nothing to say")
check(b0v(b0(sv(0, 1, go), sv(50, 2, still0), sv(100, 3, go), sv(150, 4, still0, 0x19), inside=lambda t: 50 <= t < 150))[:2] == (1, 1),
      "only the stops inside the window; the row before may lie outside")
for v, what in (((0, 0, -3), "falling"), ((2.5, -2.5, 0), "moving diagonally"), ((0, 1e-6, 0), "1e-6")):
    check(b0v(b0(sv(0, 1, go), sv(50, 2, v)))[:2] == (0, 0), f"{what} is no stop")
check(b0v(b0(sv(0, 1, go, ang=700), sv(50, 2, still0))) == (1, 1, 0, 0, 1, 1), "a stop that ends a turn counts as both")
check(b0v(b0(sv(0, 1, still0, ang=-700), sv(50, 2, still0, ang=-90)))[4:] == (0, 0) and
      b0v(b0(sv(0, 1, still0, ang=700), sv(50, 2, still0, ang=1)))[4:] == (0, 0), "any rate but 0 is still turning")
check(load(write([sv(0, 1, go, ang=-700)]))[3][0][11] == -700, "load: the turn rate is signed")
check(b0v(b0(sv(0, 1, go, 0x418, ang=5), sv(50, 2, still0, 0x418))) == (1, 1, 0, 0, 1, 1), "on a lift too")
check(b0v(b0(sv(0, 1, go), sv(50, 2, still0, cols=False)))[4:] == (None, None), "one row without the rate: unknown")
cut = write([sv(0, 1, go), sv(50, 2, still0)])
open(cut, 'a').write("S,100.000,0,1,3,1.000,2.000,3.000,0018,0,0,0.0")
check(b0v(bit0_metrics(load(cut)[3], yes))[:2] == (1, 1), "a last row cut off when the game was killed is dropped")
m4 = analyze(sender(extra=["M,2400.000,0,mark a", "M,3040.000,0,mark c", "M,3060.000,0,mark a", "M,4000.000,0,mark b", sv(3000, 1, go), sv(3050, 2, still0), sv(5000, 3, go),
                           sv(5050, 4, still0, 0x19)]), receiver(lambda t: lift(path(max(0, t - 150)))))
check((m4['stops_sent'], m4['stops_unguaranteed']) == (2, 1), f"in the summary: {m4.get('stops_sent')}")
check([(m4['windows'][k]['stops_sent'], m4['windows'][k]['stops_unguaranteed']) for k in 'abc'] == [(0, 0), (1, 0), (1, 1)],
      "per window, the row before a stop outside it")
# y. (refine item 7b) the offset band's |xy|: 0.4 for an avatar recv_fix steers, 1.0 for a stock-steered one (it cuts corners)
def off_run(dx, fixed, dz=0.0):
    rows = R_rows(lambda t: (lambda p: (p[0] + dx, p[1], p[2] + dz))(lift(path_stop(max(0, t - 150)))))
    return analyze(sender(path_stop), write([r if fixed(i) else r.replace(',1,0,100', ',0,0,100') for i, r in enumerate(rows)]))
real_offset = lambda r: math.hypot(*r['offset'][:2])
for dx, fixed, warned in ((-0.6, lambda i: True, True), (-0.6, lambda i: False, False), (-1.2, lambda i: False, True),
                          (-0.6, lambda i: i % 4 != 0, True), (-0.6, lambda i: i % 4 == 0, False)):
    o = off_run(dx, fixed)
    check(near(real_offset(o), abs(dx), 0.15) and (o['offset_warning'] is not None) == warned,
          f"dx {dx}, {o['fixed_frames']} of {o['frames']} frames fixed: {o['offset']} {o['offset_warning']}")
check(off_run(0, lambda i: False, dz=-0.3)['offset_warning'] is not None, "the height's band is the same for both")
# z. (refine item 9b) outages: the netsim's bursts, stalls and blackouts (N rows)
from analyze import load_outages
def N(t, kind, on): return f"N,{t:.3f},0,{kind},{on}"
check(load_outages(write([N(1, 'stall', 1), N(2, 'burst', 1), N(4, 'burst', 0), "D,5.000,0,2", N(6, 'stall', 0), N(7, 'burst', 1), "N,8.000,0,burst,0,9"]))
      == [('stall', 1.0, 6.0), ('burst', 2.0, 4.0), ('burst', 7.0, math.inf)], "load_outages: pairs by kind, by start; one still on")
def frozen(a, b, back):     # the avatar 150 ms behind; from a to b it stands, then it is back on its place in `back` ms (0: in one step)
    def show(t):
        now = max(0, t - 150)
        if not a <= t < b + back: return lift(path(now))
        stuck = a - 150
        return lift(path(stuck if t < b else stuck + (now - stuck) * (t - b) / back))
    return show
def out_run(show, rows, walk=path): return analyze(sender(walk), receiver(show, rows)).get('outages')
o = out_run(frozen(4000, 5000, 0), [N(4000, 'stall', 1), N(5000, 'stall', 0)])
check(list(o) == ['stall'] and (o['stall']['n'], o['stall']['moving'], o['stall']['ms_max'], o['stall']['not_recovered']) == (1, 1, 1000, 0), f"one stall: {o}")
check(near(o['stall']['step_max'], 10, 0.3) and o['stall']['recover_ms_max'] <= 16, f"it catches up in one step of 10 units: {o}")
o = out_run(frozen(4000, 5000, 1500), [N(4000, 'blackout', 1), N(5000, 'blackout', 0)])['blackout']
# x ms after the end it is 1150 + x - (1000 + x) x / 1500 ms behind: 700 (CAUGHT_MS + 1 unit at 10 u/s) at x = 1109
check(o['step_max'] < 0.5 and near(o['recover_ms_max'], 1109, 17) and o['recover_ms_p50'] == o['recover_ms_max'], f"it glides back: {o}")
o = out_run(lambda t: lift(path(max(0, min(t, 4000) - 150))), [N(4000, 'stall', 1), N(5000, 'stall', 0)])['stall']
check((o['moving'], o['not_recovered'], o['recover_ms_max']) == (1, 1, None), f"it never comes back: {o}")
o = out_run(frozen(4000, 5000, 1500), [N(4000, 'burst', 1), N(5000, 'burst', 0), N(5300, 'burst', 1), N(5400, 'burst', 0)])['burst']
check((o['n'], o['moving'], o['not_recovered']) == (2, 2, 1), f"the next one comes before it is back: {o}")
o = out_run(lambda t: lift(path_stop(max(0, t - 150))), [N(4000, 'stall', 1), N(5000, 'stall', 0)], path_stop)['stall']
check((o['n'], o['moving'], o['recover_ms_max']) == (1, 0, None), f"a standing player shows nothing: {o}")
o = out_run(frozen(4000, 5000, 0), [N(500, 'stall', 1), N(900, 'stall', 0), N(4000, 'stall', 1), N(5000, 'stall', 0), N(7900, 'stall', 1), N(9900, 'stall', 0)])['stall']
check(o['n'] == 1, f"only those inside the run: {o}")
check('outages' not in good, "none without N rows")
def late_g(rows):       # a guaranteed one sent at 7200, still on its way when the receiver's telemetry ends at 13500
    fl2 = [hb('S', 7200, 1, 72, path(7200), 0x11)]
    return analyze(sender(extra=fl2), receiver(lambda t: lift(path(max(0, t - 150))), [D(3000, 9)] + rows + ["M,13500.000,0,quit"]))
check(late_g([])['net_guaranteed_undelivered'] == 1, "5 s are enough without outages")
check(late_g([N(3000, 'blackout', 1), N(5000, 'blackout', 0)])['net_guaranteed_sent'] == 0, "with an outage of 2 s they need 7 s")
check(late_g([N(7000, 'blackout', 1)])['net_guaranteed_sent'] == 0, "one still on at the end counts to the end")
check(late_g([N(3000, 'burst', 1), N(4000, 'burst', 0), N(5000, 'burst', 1), N(6000, 'burst', 0)])['net_guaranteed_sent'] == 1, "the longest one, not all")
check(late_g([N(3000, 'blackout', 1), N(5000, 'blackout', 0), N(5500, 'burst', 1), N(5600, 'burst', 0)])['net_guaranteed_sent'] == 0, "not the shortest one")
# edges from the review
def raw(text):
    f = tempfile.NamedTemporaryFile('w', suffix='.csv', delete=False); f.write(text); f.close(); return f.name
check(load_outages(raw(N(1, 'burst', 1) + '\nN,2.000,0,burst,0')) == [('burst', 1.0, math.inf)], "a cut last line")
check(load_outages(write([N(1, 'burst', 1), N(2, 'burst', 0), N(3, 'burst', 0)])) == [('burst', 1.0, 2.0)], "an end without a start")
late = lambda t: lift(path(max(0, t - 150)))
def stall_run(show, rows=(), walk=path): return out_run(show, [N(4000, 'stall', 1), N(5000, 'stall', 0)] + list(rows), walk)
check(out_run(late, [N(7000, 'stall', 1), N(7984, 'stall', 0)])['stall']['n'] == 1, "one that ends with the run")
hop = lambda t: (30.0 if t < 4500 else 80.0, 0.0, 5.0) if t >= 3000 else path(t)
check(stall_run(lambda t: lift(hop(max(0, t - 150))), (), hop)['stall']['moving'] == 0, "a teleport is no walk")
check(out_run(late, [N(4000, 'stall', 1), N(4000, 'stall', 0)])['stall']['moving'] == 0, "no length")
slow = lambda t: (4 * t / 1000, 0.0, 5.0)
check(stall_run(lambda t: lift(slow(max(0, t - 150))), (), slow)['stall']['moving'] == 1, "4 u/s moves")
o = out_run(frozen(4000, 6000, 0), [N(4000, 'stall', 1), N(4400, 'burst', 1), N(4500, 'burst', 0), N(6000, 'stall', 0)])
check(o['stall']['recover_ms_max'] <= 16 and (o['burst']['n'], o['burst']['moving'], o['burst']['recover_ms_max']) == (1, 0, None),
      f"a burst inside a stall doesn't end the stall's recovery and isn't blamed for it: {o}")
o = stall_run(frozen(4000, 5000, 0), [N(5000, 'burst', 1), N(5100, 'burst', 0)])['stall']
check((o['recover_ms_max'], o['moving'], o['not_recovered']) == (None, 0, 0), f"the next one starts at its end: {o}")
check(stall_run(late, [N(5200, 'burst', 1), N(5400, 'burst', 0)])['stall'] | {'step_max': 0} == {'n': 1, 'moving': 1, 'ms_max': 1000, 'step_max': 0, 'not_recovered': 0,
      'recover_ms_p50': None, 'recover_ms_max': None}, "200 ms to the next one: too short to tell")
o = out_run(late, [N(7300, 'stall', 1), N(7800, 'stall', 0)])['stall']
check((o['recover_ms_max'], o['not_recovered']) == (None, 0), f"the run's end too: {o}")
o = stall_run(frozen(4000, 5000, 0), [N(4500, 'burst', 1), N(5000, 'burst', 0)])
check((o['stall']['moving'], o['burst']['moving']) == (1, 1), f"two that end in one frame both count: {o}")
check(out_run(late, [N(4000, 'burst', 1), N(4500, 'burst', 0), N(4300, 'stall', 1)])['burst']['moving'] == 0, "one ends inside a stall still on")
for nxt in (5150, 5350):
    o = out_run(frozen(4000, 5200, 0), [N(4000, 'stall', 1), N(5000, 'stall', 0), N(nxt, 'burst', 1), N(nxt + 50, 'burst', 0)])['stall']
    check((o['not_recovered'], o['recover_ms_max']) == (0, None), f"the next one {nxt - 5000} ms after it: too short to tell: {o}")
long_ = lambda t: (10 * t / 1000, 0.0, 5.0)
def long_run(back):      # 16 s; frozen from 2500 to 3000, back on its place at `back`
    show = lambda t: lift(long_(max(0, (2500 if 2500 <= t < back else t) - 150)))
    ls = [f"L,{t:.3f},0,1,{long_(t)[0]:.3f},0.000,5.000" for t in range(0, 16000, 16)]
    rs = [f"R,{t:.3f},0,2,00000003,{x},{y},{z},{x},{y},{z},0,0,0,1,0,100" for t in range(0, 16000, 16) for x, y, z in [show(t)]]
    return analyze(write(ls), write(rs + [N(2500, 'stall', 1), N(3000, 'stall', 0)]))['outages']['stall']
o = long_run(8000); check(near(o['recover_ms_max'], 5000, 17), f"5 s after it: {o}")
o = long_run(10000); check(o['not_recovered'] == 1 and o['step_max'] < 1, f"7 s after it is too late: {o}")
side = lambda t: (lambda p: (p[0], p[1] + (5 if 4300 <= t < 4600 else 0), p[2]))(late(t))
check(near(stall_run(side)['stall']['step_max'], 5, 0.3), "a step during it counts")
check(out_run(late, [N(2000, 'stall', 1), N(2300, 'stall', 0)])['stall']['step_max'] < 0.5, "from the window's first frame")
rs = [','.join(p[:5] + ['999', '999', '999'] + p[8:]) for p in (r.split(',') for r in R_rows(late))]
check(analyze(sender(), write(rs + [N(4000, 'stall', 1), N(5000, 'stall', 0)]))['outages']['stall']['step_max'] < 0.5, "from the last frame's shown place")
check(stall_run(lambda t: late(5600 if 5600 <= t < 7000 else t))['stall']['recover_ms_max'] <= 16, "a later freeze is not its own")
check(stall_run(lambda t: late(4000 if 4000 <= t < 5000 or 5200 <= t < 6200 else t))['stall']['recover_ms_max'] > 1000, "back for 200 ms only")
two = lambda t: frozen(2200, 2900, 900)(t) if t < 4000 else frozen(4000, 5000, 1500)(t)
o = out_run(two, [N(2200, 'stall', 1), N(2900, 'stall', 0), N(4000, 'stall', 1), N(5000, 'stall', 0), N(6700, 'stall', 1), N(6900, 'stall', 0)])['stall']
check(100 < o['recover_ms_p50'] < o['recover_ms_max'], f"the median of three: {o}")
# guessed (extrapolated) frames per heartbeat gap: 170 ms (short), 180 (not short any more), 300, one still open at the end
def guess_run(walk, guessed, gaps=((2000, 2170), (2500, 2680), (3000, 3300)), last=7000, beats=True, marks=()):
    ts = [t for t in sorted(set(range(0, last + 1, 50)) | {b for _, b in gaps}) if not any(a < t < b for a, b in gaps)]
    Sg = [hb('S', t - 20, 1, i + 1, walk(t - 20)) for i, t in enumerate(ts)]
    Hg = [hb('H', t, 2, i + 1, lift(walk(t - 20))) for i, t in enumerate(ts)] if beats else []
    rows = [r.split(',') for r in R_rows(lambda t: lift(walk(max(0, t - 150))))]
    rows = [','.join(p[:15] + ['1' if any(a <= float(p[1]) < b for a, b in guessed) else p[15]] + p[16:]) for p in rows]
    return analyze(sender(walk, Sg + list(marks)), write(rows + Hg))
short, edge, long_ = (2120, 2170), (2670, 2680), (3200, 3300)       # 3, 1 and 7 frames of 16 ms
gg = guess_run(path, [short, edge, long_])
check(gg['extrap_gap_max'] == 7 and gg['extrap_short_gap'] == 3 and gg['moving_extrapolated'] == 11, f"guesses per gap: "
      f"{gg.get('extrap_gap_max')} {gg.get('extrap_short_gap')} {gg['moving_extrapolated']}")
g2 = guess_run(path, [(3200, 3300), (4210, 4240), (4260, 4290)], gaps=((3000, 3300),))
check(g2['extrap_gap_max'] == 7 and g2['extrap_short_gap'] == 3, f"two short gaps add up, the longest gap alone is the maximum: {g2.get('extrap_gap_max')} {g2.get('extrap_short_gap')}")
g3 = guess_run(path, [(7010, 7200)])
check(g3['extrap_gap_max'] == 11 and g3['extrap_short_gap'] == 0, f"a gap still open at the end isn't short: {g3.get('extrap_gap_max')} {g3.get('extrap_short_gap')}")
g4 = guess_run(path_stop, [(4000, 4500)])
check(g4['extrap_gap_max'] == 0 and g4['extrap_short_gap'] == 0, f"standing: not counted: {g4.get('extrap_gap_max')}")
g5 = guess_run(path, [short], beats=False)
check(g5['extrap_gap_max'] is None and g5['extrap_short_gap'] is None, f"no heartbeats: unknown, not 0: {g5.get('extrap_gap_max')}")
g6 = guess_run(path, [short, long_], marks=("M,2300.000,0,mark late",))
check(g6['windows']['late']['extrap_short_gap'] == 0 and g6['windows']['late']['extrap_gap_max'] == 7, "guesses per window")
# aa. (refine item 2c) the fitted offset of a player who mostly jumps on the spot: matching the shown height against the true
#     one without the AvatarZOffset paired the avatar on the floor with the top of a jump (stored jumper runs: z 0.06, not 1.41)
def hopper(t):   # 1.35 up and down in 1 s, on the floor for 0.2 s
    u = (t % 1200) / 1000.0
    return (0.02 * t / 1000, 0.0, 5.0 + max(0.0, 5.4 * u * (1 - u)))
hop = analyze(sender(hopper), receiver(lambda t: lift(hopper(max(0, t - 150)))))
check(near(hop['offset'][2], ZOFF, 0.03) and hop['offset_warning'] is None and hop['path_dev_max'] < 0.05,
      f"jumping on the spot: {hop['offset']} {hop['offset_warning']} {hop['path_dev_max']}")
sunk_hop = analyze(sender(hopper), receiver(lambda t: lift(hopper(max(0, t - 150)), ZOFF - 1.0)))
check(sunk_hop['offset_warning'] is not None, f"a sunk jumper: {sunk_hop['offset']}")
# ab. (refine item 2c) a stock-steered avatar sits low for a while after a jump (Observed: ~12 s each, about half the run), so its median
#     height says which half was longer: judged by the share of frames at the right height instead; one recv_fix steers: by the median
def half_low(share, fixed, dz=-2.5):
    low = lambda t: 2000 + 6000 * (1 - share) <= t
    rows = R_rows(lambda t: lift(path(max(0, t - 150)), ZOFF + (dz if low(t) else 0)))
    return analyze(s, write([r if fixed else r.replace(',1,0,100', ',0,0,100') for r in rows]))
for share, fixed, warned in ((0.6, False, False), (0.7, False, False), (0.8, False, True), (1.0, False, True), (0.6, True, True),
                             (0.4, True, False)):
    h = half_low(share, fixed)
    check((h['offset_warning'] is not None) == warned and near(h.get('offset_near'), 1 - share, 0.03),
          f"low for {share} of the run, recv_fix {fixed}: {h['offset']} {h.get('offset_near')} {h['offset_warning']}")
h = half_low(0.6, False)
check(near(h['offset'][2], ZOFF, 0.03) and near(h['path_dev_max'], 2.5, 0.1),
      f"the low stretch is a deviation, not the offset: {h['offset']} {h['path_dev_max']}")
# a stock-steered avatar that is sunk all the time, of a player who jumps all the time (in the air it pairs with a lower part of the jump)
def stock_steered(show, extra=()):
    return write([r.replace(',1,0,100', ',0,0,100') for r in R_rows(show)] + list(extra))
for sink in (0.5, 1.0, 1.35, 2.5):
    o = analyze(sender(hopper), stock_steered(lambda t: lift(hopper(max(0, t - 150)), ZOFF - sink)))
    check(o['offset_warning'] is not None, f"stock-steered, sunk by {sink}, jumping: {o['offset']} {o['offset_near']}")
o = analyze(sender(hopper), stock_steered(lambda t: lift(hopper(max(0, t - 150)))))
check(o['offset_warning'] is None, f"the same at the right height: {o['offset']} {o['offset_near']}")
def walk_hop(t):   # the same jumps for the first 4 s, then a walk on flat ground
    return hopper(t) if t < 3600 else (0.072 + 0.01 * (t - 3600), 0.0, 5.0)
o = analyze(sender(walk_hop), stock_steered(lambda t: lift(walk_hop(max(0, t - 150)), ZOFF - (0.8 if t < 7000 else 0))))
check(near(o['offset_near'], 0.36, 0.08), f"the share is taken where the ground is flat: {o['offset_near']}")
# the height at the one lag that fits: no sideways motion (only the height's spread tells the lag), and a ramp (only the sideways distance)
def on_the_spot(t): return (0.0, 0.0, hopper(t)[2])
def saw(t): return (0.0, 0.0, 5.0 + 1.35 * (t % 1200) / 1200)   # up slowly, down at once: at a wrong lag the median height is off
def ramp(t): return (0.01 * t, 0.0, 5.0 + 0.005 * t)
for walk_, delay, dz in ((on_the_spot, 400, -1.0), (on_the_spot, 400, 0.0), (saw, 400, 0.0), (ramp, 400, 0.0), (ramp, 900, 0.0), (ramp, 900, -0.5)):
    o = analyze(sender(walk_), receiver(lambda t: lift(walk_(max(0, t - delay)), ZOFF + dz)))
    check(near(o['offset'][2], ZOFF + dz, 0.06) and (o['offset_warning'] is not None) == (dz != 0),
          f"{walk_.__name__}, {delay} ms late, {dz}: {o['offset']} {o['offset_warning']}")
# an AvatarZOffset of its own, measured from the heartbeats (2.4), for a jumper
z24 = analyze(sender(hopper, [hb('S', 1000 + 500 * i, 1, i, hopper(1000 + 500 * i)) for i in range(12)]),
              stock_steered(lambda t: lift(hopper(max(0, t - 150)), 2.4), [hb('H', 1050 + 500 * i, 2, i, lift(hopper(1000 + 500 * i), 2.4)) for i in range(12)]))
check(z24['offset_zoff'] == 2.4 and near(z24['offset'][2], 2.4, 0.03) and z24['offset_warning'] is None and z24['path_dev_max'] < 0.05,
      f"zoff 2.4: {z24['offset_zoff']} {z24['offset']} {z24['path_dev_max']}")
# ac. (refine item 2c) LiftTrack.path_dev: the pieces of the segments that cross the window's edges count, clipped to the window
ed = LiftTrack({77: [(0.0, (0, 0, 0), (0, 0, 0)), (100.0, (0, 0, 0), (1, 0, 0)), (1700.0, (0, 0, 0), (9, 0, 0)), (1800.0, (0, 0, 0), (10, 0, 0))]})
check(near(ed.path_dev(77, 1550, (0.7, 0, 0)), 0, 1e-9) and near(ed.path_dev(77, 1550, (0, 0, 0)), 0.5, 1e-9)
      and near(ed.path_dev(77, 1650, (9.3, 0, 0)), 0, 1e-9) and near(ed.path_dev(77, 1650, (10, 0, 0)), 0.5, 1e-9)
      and near(ed.path_dev(77, 1610, (1, 0, 0)), 8, 1e-9) and ed.path_dev(77, 3400, (0, 0, 0)) is None,
      "LiftTrack.path_dev at the window's edges")
for why, second in (('a gap', (300.0, (0, 0, 0), (1, 0, 0))), ('a teleport', (100.0, (0, 0, 0), (9, 0, 0)))):   # no path between the two rows
    br = LiftTrack({77: [(0.0, (0, 0, 0), (0, 0, 0)), second]})
    check(near(br.path_dev(77, 1550, (0.5, 0, 0)), second[2][0] - 0.5, 1e-9), f"the window's edge in {why}")
# ad. (refine item 2c) a lift id the sender never stood on: the two machines number the lift differently, and every *_rel metric is empty
ids = analyze(ls, write([r.replace(',77,', ',78,') for r in R_lift()]))
same = analyze(ls, write(R_lift()))
check(any('lift' in w and '78' in w and '77' in w for w in ids['warnings']) and not any('lift' in w for w in same['warnings']),
      f"lift ids that differ: {ids['warnings']}, the same: {same['warnings']}")
# ae. (refine item 2c) no result is a failure of the command, with the reason in the JSON
import json, subprocess
for tel, code in ((write(['M,1.000,0,nothing']), 1), (receiver(lambda t: lift(path(t))), 0)):
    js = tel + '.json'
    r = subprocess.run([sys.executable, '-I', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'analyze.py'), s, tel, '--json', js], capture_output=True)
    with open(js) as f:
        check(r.returncode == code and ('error' in json.load(f)) == bool(code), f"exit {r.returncode}, want {code}")
print('ALL OK' if not fails else f'{fails} FAILED')
sys.exit(1 if fails else 0)
