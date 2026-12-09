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
print('ALL OK' if not fails else f'{fails} FAILED')
sys.exit(1 if fails else 0)
