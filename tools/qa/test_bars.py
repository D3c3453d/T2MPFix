"""python3 -I tools/qa/test_bars.py  -> ALL OK. regress.sh's bars (bars.py) on synthetic 70 s runs through analyze.py: a
healthy run of each kind passes, each broken trace (refine item 1b) fails on the bar meant to catch it."""
import json, os, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bars
from analyze import analyze, ZOFF

END = 70000      # ms of telemetry; analyze's window starts 2 s in: 68 s
LEG, STAND, SPEED = 3000, 2000, 8.0   # walk 3 s at 8 u/s, stand 2 s; legs +x, +y, -x, -y (a square)
DIRS = [(1, 0), (0, 1), (-1, 0), (0, -1)]


def deg(d):
    return round(d * 65536 / 360) % 65536


def truth(t, speed=SPEED):
    """(x, y, z, heading, mode) of the sender at t: walks a square, stops at each corner (crouched at every third),
    turns 90 deg at 180 deg/s in the first 0.5 s of each stop."""
    t = max(0.0, t)
    k, r = divmod(t, LEG + STAND)
    k = int(k)
    x = y = 0.0
    for i in range(k):
        dx, dy = DIRS[i % 4]
        x, y = x + dx * speed * LEG / 1000, y + dy * speed * LEG / 1000
    dx, dy = DIRS[k % 4]
    w = min(r, LEG) / 1000 * speed
    x, y = x + dx * w, y + dy * w
    h = 90.0 * k + 90.0 * min(max(r - LEG, 0), 500) / 500
    m = 1 if r >= LEG and k % 3 == 0 else 0
    return (x, y, 5.0, deg(h), m)


def placed(t):
    """A sender standing still, placed 10 units back and forth every second (QA place: teleports, no travel)."""
    return (10.0 if (t // 1000) % 2 else 0.0, 0.0, 5.0, 0, 0)


def mode_mix(j, ts):
    """recv_fix's (mode, fallback) on receiver frame j showing the truth at ts: while it walks, every 10th frame
    extrapolated and every 10th (offset 5) a single snapshot; while it stands, every 4th held and every 4th (offset 2)
    held by the placement fallback."""
    if max(0.0, ts) % (LEG + STAND) < LEG:
        return {0: (1, 0), 5: (3, 0)}.get(j % 10, (0, 0))
    return {0: (2, 0), 2: (2, 1)}.get(j % 4, (0, 0))


def make_run(lag=110, r_from=0, r_to=END + 1000, dz=0.0, off=(0.0, 0.0, 0.0), freeze=False, shake=0.0,
             heading_frozen=False, hb_ms=60, hb=True, fixed=True, speed=SPEED, truth_fn=None, teleport=False,
             hide=None, stutter=False, blip_before=0.0, blip_after=0.0, modes=None, marks=(), own_end=END + 1000,
             creep=0.0, stop_bit0=True):
    """Sender and receiver telemetry: the receiver shows the sender `lag` ms late (its avatar raised by ZOFF; its mode
    20 ms late), its own player standing at (500, 0, 0); returns analyze()'s summary. truth_fn replaces the walk
    (speed: its speed); teleport: the sender jumps 50 units along x every 10 s; hide(t): no R row then; stutter: the
    avatar's steps alternate 0.3x and 1.7x the truth's; blip_before/blip_after: R.before/R.after raised that much on every
    10th frame; modes(j, ts): recv_fix's (mode, fallback) per frame; marks: (t, label) sender marks; own_end: the receiver's
    telemetry (its own rows and the avatar's) ends then (it quit first); creep: while "frozen" the avatar moves on at this
    fraction of the truth's speed; stop_bit0: the sender's
    stops (velocity 0 after a moving one) carry flag bit 0."""
    base = truth_fn or (lambda t: truth(t, speed))
    def tf(t):
        x, y, z, h, m = base(t)
        return (x + 50.0 * (max(t, 0) // 10000) if teleport else x, y, z, h, m)
    L, S = [], [f"M,{t}.000,{t},mark {label}" for t, label in marks]
    for t in range(0, END, 16):
        x, y, z, h, m = tf(t)
        L.append(f"L,{t}.000,{t},1,{x:.3f},{y:.3f},{z:.3f},0,0.000,0.000,0.000,{h},{m}")
    R, H = [], []
    moving = False
    for i, t in enumerate(range(0, END, hb_ms)):
        x, y, z, h, m = tf(t)
        x1, y1 = tf(t + 1)[:2]
        vx, vy = round((x1 - x) * 1000, 3), round((y1 - y) * 1000, 3)
        stop, moving = moving and not (vx or vy), bool(vx or vy)
        S.append(f"S,{t}.000,{t},1,{i + 1},{x:.3f},{y:.3f},{z:.3f},{0x11 if stop and stop_bit0 else 0x10:04x},{m},0,"
                 f"0.000,0.000,0.000,{vx},{vy},0,0")
        if hb and t + 20 < own_end:
            H.append(f"H,{t + 20}.000,{t},2,{i + 1},{x:.3f},{y:.3f},{z + ZOFF:.3f},0010,{m},0,0.000,0.000,0.000")
    own = []
    for j, t in enumerate(range(0, own_end, 20)):
        own.append(f"L,{t + 3}.000,{t},3,500.000,0.000,0.000,0,0.000,0.000,0.000,0,0")
        if not r_from <= t < r_to or (hide and hide(t)):
            continue
        ts = t - lag - (14 if stutter and j % 2 else 0)
        if freeze and (t % 4000) < 1350:
            ts = t - (t % 4000) * (1 - creep) - lag   # held 1.35 s of every 4 s (or creeping), then back at once
        x, y, z, h, m = tf(ts)
        x += off[0] + (shake if j % 2 else -shake)
        y += off[1]
        z += off[2] + ZOFF + dz
        hs = 0 if heading_frozen else h
        m = tf(t - 20)[4]          # the mode arrives with the newest heartbeat (localhost: 19-24 ms), not interpolated
        blip = j % 10 == 0
        p = f"{x:.3f},{y:.3f},{z + (blip_after if blip else 0):.3f}"
        b = f"{x:.3f},{y:.3f},{z + (blip_before if blip else 0):.3f}"
        rm, fb = modes(j, ts) if modes else ((0, 0) if fixed else (-1, 0))
        R.append(f"R,{t + 3}.000,{t},2,00000003,{b},{p},{p},{1 if fixed else 0},{rm},{lag}.0,{fb},0,"
                 f"0.000,0.000,0.000,{hs},{hs},{m}")
    files = []
    for rows in (L + S, own + R + H):
        f = tempfile.NamedTemporaryFile('w', suffix='.csv', delete=False)
        f.write('\n'.join(rows) + '\n'); f.close(); files.append(f.name)
    try:
        return analyze(*files)
    finally:
        for n in files:
            os.unlink(n)


# name: (scenario, make_run kwargs, expected: 'PASS' or the bar(s) that must be among the failed ones)
CASES = {
    'healthy fixed': ('fixed', {}, 'PASS'),
    'stops without flag bit 0': ('fixed', dict(stop_bit0=False), {'stops_unguaranteed'}),
    'send_only, stops without flag bit 0': ('send_only', dict(fixed=False, stop_bit0=False), {'stops_unguaranteed'}),
    'vanished after 6 s': ('fixed', dict(r_to=6000), {'avatar_missing_ms'}),
    'appears at 64 s': ('fixed', dict(r_from=64000), {'avatar_missing_ms'}),
    'sunk 3': ('fixed', dict(dz=-3.0), {'warnings', 'rest_err_max'}),
    '1.4 s late': ('fixed', dict(lag=1510), {'lag_ms_p95'}),
    'freezing 1.35 s every 4 s': ('fixed', dict(freeze=True), {'freeze_max_ms'}),
    'shaking 2.5 units per frame': ('fixed', dict(shake=1.25), {'path_len_ratio'}),
    'heading frozen': ('fixed', dict(heading_frozen=True), {'facing_err_max'}),
    'healthy recv_only': ('recv_only', dict(hb_ms=750, fixed=False), 'PASS'),
    'recv_only with no heartbeats': ('recv_only', dict(hb_ms=750, fixed=False, hb=False), {'heartbeats_per_s'}),
    'healthy send_only': ('send_only', dict(fixed=False), 'PASS'),
    'send_only 1000 units off': ('send_only', dict(fixed=False, off=(1000.0, 0.0, 0.0)), {'warnings', 'rest_err_max'}),
    # more broken avatars, and traces that pin one metric each (None: no bar verdict, values checked below)
    'flickering 160 ms every 2 s': ('fixed', dict(hide=lambda t: t % 2000 < 160), {'avatar_missing_ms'}),
    'sunk 0.5': ('fixed', dict(dz=-0.5), {'warnings'}),
    'two gaps': ('fixed', dict(hide=lambda t: 10000 <= t < 12000 or 20000 <= t < 23000, marks=((3000, 'a'), (15000, 'b'))),
                 None),
    'lag 2.5 s': ('fixed', dict(lag=2500), None),
    'ahead 0.5 s': ('fixed', dict(lag=-500), None),
    'R.before blips': ('fixed', dict(blip_before=0.3), None),
    'R.after blips': ('fixed', dict(blip_after=0.4), None),
    'mode mix': ('fixed', dict(modes=mode_mix), None),
    'stutter at 5 u/s': ('fixed', dict(speed=5.0, stutter=True), None),
    'freezing at 3 u/s': ('fixed', dict(speed=3.0, freeze=True), None),
    'teleports while walking': ('fixed', dict(teleport=True), None),
    'placed, standing': ('fixed', dict(truth_fn=placed), None),
    'crawling 0.5 u/s': ('fixed', dict(speed=0.5), None),
    'creeping at 15 % for 1.35 s every 4 s': ('fixed', dict(freeze=True, creep=0.15), None),
    'receiver quits at 50 s': ('fixed', dict(own_end=50000), {'seconds'}),
}

HEALTHY = {  # one stored run per scenario (2026-12-10, d87924d3; net60 and net150: the regress of 2026-12-27 on ed0d714a, link_fix), the bars' metrics only;
    # stops_*: the regress of 2026-12-15 on item 7b's DLL (the older ones send every stop without bit 0)
    'stock': {'avatar_missing_ms': 0, 'facing_err_max': 18.5, 'fixed_frames': 0, 'frames': 6468, 'freeze_max_ms': 2263, 'ghost_by': 'heartbeat seq', 'heartbeats_per_s': 1.3, 'mode_lag_ms_max': 22.0, 'mode_mismatch_frames': 0, 'mode_missed': 0, 'path_dev_max': 7.622, 'path_len_ratio': 1.186, 'r_gap_max_ms': 44, 'rest_err_max': 1.142, 'rest_stops': 7, 'seconds': 71.7, 'warnings': []},
    'fixed': {'avatar_missing_ms': 0, 'facing_err_max': 4.8, 'fixed_frames': 6493, 'frames': 6493, 'frames_off_path_gt1': 0, 'freeze_max_ms': 0, 'frozen_moving_pct': 0.0, 'ghost_by': 'heartbeat seq', 'hb_gap_moving_max_ms': 69, 'heartbeats_per_s': 16.6, 'jumps_gt3': 0, 'lag_ms_p95': 114.0, 'mode_lag_ms_max': 22.0, 'mode_mismatch_frames': 0, 'mode_missed': 0, 'moving_fallback': 0, 'moving_frames': 4209, 'moving_interpolated': 4209, 'path_dev_before_max': 0.131, 'path_dev_max': 0.074, 'path_len_ratio': 1.0, 'r_gap_max_ms': 32, 'rest_err_max': 0.046, 'rest_stops': 7, 'rest_stops_off': 0, 'seconds': 71.7, 'speed_err_p95': 0.53, 'stops_sent': 6, 'stops_unguaranteed': 0, 'warnings': []},
    'fixed_net60': {'avatar_missing_ms': 0, 'facing_err_max': 4.5, 'fixed_frames': 6484, 'frames': 6484, 'frames_off_path_gt1': 0, 'freeze_max_ms': 0, 'frozen_moving_pct': 0.0, 'ghost_by': 'heartbeat seq', 'hb_gap_moving_max_ms': 193, 'heartbeats_per_s': 12.7, 'jumps_gt3': 0, 'lag_ms_p95': 322.0, 'mode_lag_ms_max': 173.0, 'mode_mismatch_frames': 0, 'mode_missed': 0, 'moving_extrapolated': 1, 'moving_fallback': 0, 'moving_held': 0, 'net_delivered_per_s': 16.6, 'net_guaranteed_sent': 16, 'net_guaranteed_undelivered': 0, 'net_out_of_order': 0, 'path_dev_before_max': 0.153, 'path_dev_max': 0.188, 'path_len_ratio': 1.001, 'r_gap_max_ms': 32, 'rest_err_max': 0.049, 'rest_stops': 7, 'rest_stops_off': 0, 'seconds': 71.7, 'speed_err_p95': 3.08, 'stops_sent': 6, 'stops_unguaranteed': 0, 'warnings': []},
    'fixed_net150': {'avatar_missing_ms': 0, 'extrap_gap_max': 9, 'extrap_short_gap': 0, 'facing_err_max': 9.3, 'fixed_frames': 6468, 'frames': 6468, 'frames_off_path_gt1': 0, 'freeze_max_ms': 116, 'frozen_moving_pct': 0.08, 'ghost_by': 'heartbeat seq', 'hb_gap_moving_max_ms': 438, 'heartbeats_per_s': 5.8, 'jumps_gt3': 0, 'lag_ms_p95': 566.0, 'mode_lag_ms_max': 480.0, 'mode_mismatch_frames': 0, 'mode_missed': 0, 'moving_fallback': 0, 'moving_held': 6, 'net_delivered_per_s': 16.59, 'net_guaranteed_sent': 16, 'net_guaranteed_undelivered': 0, 'net_out_of_order': 0, 'path_dev_before_max': 0.268, 'path_dev_max': 0.3, 'path_dev_max_no_jump': 0.3, 'path_dev_p95': 0.029, 'path_len_ratio': 1.004, 'r_gap_max_ms': 35, 'rest_err_max': 0.048, 'rest_stops': 7, 'rest_stops_off': 0, 'seconds': 71.7, 'speed_err_p95': 4.26, 'stops_sent': 6, 'stops_unguaranteed': 0, 'warnings': []},
    'send_only': {'avatar_missing_ms': 0, 'facing_err_max': 3.4, 'fixed_frames': 0, 'frames': 6476, 'ghost_by': 'heartbeat seq', 'heartbeats_per_s': 16.6, 'mode_lag_ms_max': 20.0, 'mode_mismatch_frames': 0, 'mode_missed': 0, 'path_len_ratio': 1.116, 'r_gap_max_ms': 29, 'rest_err_max': 0.58, 'rest_stops': 7, 'seconds': 71.6, 'stops_sent': 6, 'stops_unguaranteed': 0, 'warnings': []},
    'recv_only': {'avatar_missing_ms': 0, 'facing_err_max': 18.8, 'fixed_frames': 0, 'frames': 6477, 'ghost_by': 'heartbeat seq', 'heartbeats_per_s': 1.3, 'mode_lag_ms_max': 21.0, 'mode_mismatch_frames': 0, 'mode_missed': 0, 'path_len_ratio': 1.208, 'r_gap_max_ms': 37, 'rest_err_max': 1.153, 'rest_stops': 7, 'seconds': 71.7, 'warnings': []},
    'steer_only': {'avatar_missing_ms': 0, 'facing_err_max': 18.3, 'fixed_frames': 0, 'frames': 6471, 'ghost_by': 'heartbeat seq', 'heartbeats_per_s': 1.3, 'mode_lag_ms_max': 20.0, 'mode_mismatch_frames': 0, 'mode_missed': 0, 'path_dev_max': 3.01, 'path_len_ratio': 1.168, 'r_gap_max_ms': 27, 'rest_err_max': 0.329, 'rest_stops': 7, 'seconds': 71.7, 'warnings': []},
    'mixed': {'avatar_missing_ms': 0, 'facing_err_max': 19.1, 'fixed_frames': 0, 'frames': 6144, 'ghost_by': 'heartbeat seq', 'heartbeats_per_s': 1.4, 'mode_lag_ms_max': 22.0, 'mode_mismatch_frames': 0, 'mode_missed': 0, 'path_dev_max': 3.037, 'path_len_ratio': 1.153, 'r_gap_max_ms': 33, 'rest_err_max': 0.366, 'rest_stops': 7, 'seconds': 68.2, 'warnings': []},
}
# per scenario and bar: values that must FAIL that bar alone, each at (or just past) its threshold, so a loosened
# threshold or a < turned into <= is caught. A callable gets the healthy summary (bars against another metric) and may
# return a dict of metrics to set together (fewer frames: as many fixed frames).
_COMMON_BAD = {'seconds': [59.9], 'frames': [lambda h: {'frames': 2999, 'fixed_frames': 2999 if h['fixed_frames'] else 0}], 'ghost_by': ['closest track', 'ambiguous heartbeat seq, closest track'],
               'warnings': [['sender barely moved: this run proves nothing']], 'avatar_missing_ms': [500],
               'r_gap_max_ms': [200], 'path_len_ratio': [0.79, 1.41], 'rest_stops': [2], 'rest_err_max': [2.0],
               'facing_err_max': [30]}
_MODE_BAD = {'mode_mismatch_frames': [1], 'mode_missed': [1], 'mode_lag_ms_max': [60]}
_NET_BAD = {'mode_mismatch_frames': [1], 'mode_missed': [1], 'net_guaranteed_sent': [4], 'net_guaranteed_undelivered': [1],
            'net_out_of_order': [1], 'net_delivered_per_s': [15.49]}
_STOCK_RATE_BAD = {'heartbeats_per_s': [0.49, 3.01]}
_FIXED_BAD = {'fixed_frames': [lambda h: h['frames'] - 1], 'path_dev_max': [0.5], 'frames_off_path_gt1': [1],
              'jumps_gt3': [1], 'freeze_max_ms': [300], 'rest_stops_off': [1], 'rest_err_max': [0.2],
              'path_len_ratio': [0.89, 1.16]}
_SEND_FIX_BAD = {'stops_sent': [2], 'stops_unguaranteed': [1]}
BAD = {
    'stock': _COMMON_BAD | _MODE_BAD | _STOCK_RATE_BAD | {'path_dev_max': [1.0], 'freeze_max_ms': [1000],
                                                           'fixed_frames': [1]},
    'fixed': _COMMON_BAD | _MODE_BAD | _FIXED_BAD | _SEND_FIX_BAD | {
        'lag_ms_p95': [300], 'speed_err_p95': [1.5], 'hb_gap_moving_max_ms': [300], 'heartbeats_per_s': [9.99],
        'facing_err_max': [10], 'moving_interpolated': [lambda h: h['moving_frames'] - 1], 'moving_fallback': [1],
        'frozen_moving_pct': [1]},
    'fixed_net60': _COMMON_BAD | _FIXED_BAD | _SEND_FIX_BAD | _NET_BAD | {
        'lag_ms_p95': [400], 'speed_err_p95': [4], 'hb_gap_moving_max_ms': [500],
        'facing_err_max': [10], 'mode_lag_ms_max': [400],
        'frozen_moving_pct': [0.8], 'moving_fallback': [1], 'moving_held': [11], 'moving_extrapolated': [21]},
    'fixed_net150': _COMMON_BAD | _FIXED_BAD | _SEND_FIX_BAD | _NET_BAD | {
        'path_dev_max': [0.5], 'path_dev_max_no_jump': [0.5], 'path_dev_p95': [0.05], 'frames_off_path_gt1': [1], 'moving_fallback': [1], 'freeze_max_ms': [500],
        'frozen_moving_pct': [3], 'moving_held': [61], 'extrap_gap_max': [12], 'extrap_short_gap': [3], 'speed_err_p95': [5.5],
        'lag_ms_p95': [700], 'hb_gap_moving_max_ms': [800], 'facing_err_max': [15],
        'mode_lag_ms_max': [1000]},
    'send_only': _COMMON_BAD | _MODE_BAD | _SEND_FIX_BAD | {'heartbeats_per_s': [9.99], 'fixed_frames': [1]},
    'recv_only': _COMMON_BAD | _MODE_BAD | _STOCK_RATE_BAD | {'fixed_frames': [1]},
    'steer_only': _COMMON_BAD | _MODE_BAD | _STOCK_RATE_BAD | {'path_dev_max': [4], 'fixed_frames': [1]},
    'mixed': _COMMON_BAD | _MODE_BAD | _STOCK_RATE_BAD | {'path_dev_max': [4], 'fixed_frames': [1]},
}


def run_case(name):
    scenario, kw, _ = CASES[name]
    return name, make_run(**kw)


fails = 0
def check(c, msg):
    global fails
    if not c: fails += 1; print('FAIL', msg)


def static_checks():
    """Sections 1-3 (no analyze run); kept out of module level: the process pool's workers import this module."""
    # 1. the bar logic alone
    check(bars.holds({'a': 1}, 'a', '<', 2) and not bars.holds({'a': 2}, 'a', '<', 2) and bars.holds({'a': 2}, 'a', '<=', 2)
          and bars.holds({'a': 3}, 'a', '>', 2) and not bars.holds({'a': 2}, 'a', '>', 2) and bars.holds({'a': 2}, 'a', '>=', 2)
          and bars.holds({'a': 2}, 'a', '==', 2) and not bars.holds({'a': 1}, 'a', '==', 2), "ops")
    check(bars.holds({'a': 1.0}, 'a', 'range', (1.0, 2.0)) and bars.holds({'a': 2.0}, 'a', 'range', (1.0, 2.0))
          and not bars.holds({'a': 0.99}, 'a', 'range', (1.0, 2.0)) and not bars.holds({'a': 2.01}, 'a', 'range', (1.0, 2.0)),
          "range is inclusive")
    check(bars.holds({'a': 'x'}, 'a', 'in', ('x', 'y')) and not bars.holds({'a': 'z'}, 'a', 'in', ('x', 'y')), "in")
    check(bars.holds({'a': 5, 'b': 5}, 'a', 'eq', 'b') and not bars.holds({'a': 5, 'b': 4}, 'a', 'eq', 'b')
          and not bars.holds({'a': 5}, 'a', 'eq', 'b') and not bars.holds({'a': None, 'b': None}, 'a', 'eq', 'b'), "eq")
    check(not bars.holds({}, 'a', '<', 2) and not bars.holds({'a': None}, 'a', '<', 2) and not bars.holds({}, 'a', '==', None),
          "a missing or None metric fails")
    check(bars.holds({'w': []}, 'w', '==', []) and not bars.holds({'w': ['x']}, 'w', '==', []), "warnings")
    ok, failed, rep = bars.check('fixed', {'error': 'no data'})
    check(not ok and failed[0][0] == 'error' and rep == [], f"an error summary fails: {failed}")
    check(not bars.holds({'a': 'x'}, 'a', '<', 2) and not bars.holds({'a': [1]}, 'a', 'range', (0, 2))
          and not bars.holds({'a': 'x'}, 'a', '>=', 0), "a metric of the wrong type fails, it does not crash")
    check(set(bars.BARS) == set(bars.REPORT) == {'stock', 'fixed', 'fixed_net60', 'fixed_net150', 'send_only', 'recv_only',
                                                 'steer_only', 'mixed'}, "scenarios")
    check(all(len(b) == 4 and b[3] for bs in bars.BARS.values() for b in bs), "every bar has a derivation")
    check(all(len(b) == 2 and b[1] for bs in bars.REPORT.values() for b in bs), "every report-only line has a reason")
    check(bars.merged([('a', '<', 1, 'x'), ('b', '<', 2, 'y')], [('a', '<', 3, 'z')]) == [('b', '<', 2, 'y'), ('a', '<', 3, 'z')],
          "merged: a later bar on the same metric replaces the earlier one")
    # 2. every scenario's healthy summary passes; each bar fails alone at its threshold and when its metric is missing
    for sc, h in HEALTHY.items():
        ok, failed, rep = bars.check(sc, h)
        check(ok, f"healthy {sc} should pass: {failed}")
        keys = {b[0] for b in bars.BARS[sc]}
        check(set(BAD[sc]) == keys, f"{sc}: bars without a boundary test {sorted(keys - set(BAD[sc]))}, "
                                    f"tests without a bar {sorted(set(BAD[sc]) - keys)}")
        for k, values in BAD[sc].items():
            for v in values:
                v = v(h) if callable(v) else v
                ok, failed, _ = bars.check(sc, dict(h, **(v if isinstance(v, dict) else {k: v})))
                check(not ok and {f[0] for f in failed} == {k}, f"{sc}: {k} = {v!r} should fail that bar alone: {failed}")
            for gone in ({k: None}, None):
                r = dict(h, **gone) if gone else {x: y for x, y in h.items() if x != k}
                ok, failed, _ = bars.check(sc, r)
                check(not ok and k in {f[0] for f in failed}, f"{sc}: {k} missing ({gone}) should fail: {failed}")
        if 'stops_sent' in keys:
            check(bars.check(sc, dict(h, stops_sent=3))[0], f"{sc}: 3 stops are enough")
        # report-only metrics never fail, however bad, and are reported with their value
        worst = dict(h, **{k: 1e9 for k, _ in bars.REPORT[sc] if k not in keys})
        ok, failed, rep = bars.check(sc, worst)
        check(ok and [k for k, _, _ in rep] == [k for k, _ in bars.REPORT[sc]]
              and all(x == 1e9 for k, x, _ in rep if k not in keys), f"{sc}: report-only {failed} {rep}")
    check(not {k for sc in ('fixed_net60', 'fixed_net150') for k, _ in bars.REPORT[sc]} &
          {'speed_err_p95', 'frozen_moving_pct', 'moving_held', 'moving_extrapolated', 'extrap_gap_max', 'extrap_short_gap'},
          "the loss stutter has bars (item 5b)")
    # with loss the heartbeats that arrived are the bar, not the frames in which some did (item 3ca); localhost has no D rows
    for sc in ('fixed_net60', 'fixed_net150'):
        ok, _, rep = bars.check(sc, dict(HEALTHY[sc], heartbeats_per_s=2.4))
        check(ok and ('heartbeats_per_s', 2.4) in [(k, x) for k, x, _ in rep], f"{sc}: heartbeats_per_s is report-only: {rep}")
        check(bars.check(sc, dict(HEALTHY[sc], net_delivered_per_s=15.5))[0], f"{sc}: 15.5 delivered are enough")
        check(f"delivered/s {HEALTHY[sc]['net_delivered_per_s']} " in bars.line(sc, HEALTHY[sc]), f"{sc}: the line shows what arrived")
    check('delivered/s' not in bars.line('fixed', HEALTHY['fixed']) and 'heartbeats_per_s' in {b[0] for b in bars.BARS['fixed']}
          and 'heartbeats_per_s' not in {k for k, _ in bars.REPORT['fixed']}, "localhost: heartbeats_per_s stays the bar")
    n150 = HEALTHY['fixed_net150']
    check('delivered/s 0.0 ' in bars.line('x', dict(n150, net_delivered_per_s=0.0))
          and 'delivered/s' not in bars.line('x', dict(n150, net_delivered_per_s=None)), "the line: none arrived is shown, unknown is not")
    check(all('heartbeats_per_s' not in {k for k, _ in bars.REPORT[sc]} for sc in bars.BARS
              if 'heartbeats_per_s' in {b[0] for b in bars.BARS[sc]}), "a bar or a report-only line, not both")
    many = dict(HEALTHY['fixed_net150'], moving_extrapolated=45)   # the run of 2026-12-22 22:19: 12 long gaps, 0-9 frames each
    check(bars.check('fixed_net150', many)[0], "many long gaps are the network's doing, not a failure")
    check(not {k for sc in bars.REPORT for k, _ in bars.REPORT[sc]} & {'moving_fallback', 'path_dev_max_no_jump'},
          "the placement fallback and the walls have bars (item 5ca)")
    check(not {k for sc in ('fixed', 'fixed_net60', 'fixed_net150') for k, _ in bars.REPORT[sc]} &
          {'mode_mismatch_frames', 'mode_missed', 'mode_lag_ms_max'}, "the mode is a bar, on netsim too (item 9a)")
    check(not {k for k, _ in bars.REPORT['fixed']} & {'mode_mismatch_frames', 'mode_missed', 'speed_err_p95'},
          "localhost bars the mode and the speed error, it does not only report them")
    # 3. main(): the exit status and the printed lines
    import contextlib, io
    def run_main(args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            st = bars.main(args)
        return st, out.getvalue()
    with tempfile.TemporaryDirectory() as d:
        good, bad = os.path.join(d, 'good.json'), os.path.join(d, 'bad.json')
        json.dump(HEALTHY['fixed_net150'], open(good, 'w'))
        json.dump(dict(HEALTHY['fixed'], avatar_missing_ms=64000), open(bad, 'w'))
        st, out = run_main(['fixed_net150', good, 'net150 run'])
        check(st == 0 and out.startswith('PASS net150 run') and f"report-only path_dev_before_max = {HEALTHY['fixed_net150']['path_dev_before_max']}" in out, f"main pass: {st} {out}")
        st, out = run_main(['fixed', bad])
        check(st == 1 and out.startswith('FAIL fixed') and 'FAIL avatar_missing_ms = 64000' in out, f"main fail: {st} {out}")
        st, out = run_main(['fixed', os.path.join(d, 'none.json'), 'gone'])
        check(st == 1 and out.startswith('FAIL gone') and 'cannot read' in out, f"main unreadable: {st} {out}")
        json.dump(None, open(bad, 'w'))
        st, out = run_main(['fixed', bad, 'null'])
        check(st == 1 and out.startswith('FAIL null') and 'cannot read' in out, f"main null: {st} {out}")
        st, out = run_main(['fixd', good, 'typo'])
        check(st == 1 and out.startswith('FAIL typo') and 'unknown scenario' in out, f"main unknown scenario: {st} {out}")

if __name__ == '__main__':
    static_checks()
    with ProcessPoolExecutor() as ex:
        results = dict(ex.map(run_case, CASES))
    for name, (scenario, kw, want) in CASES.items():
        r = results[name]
        ok, failed, rep = bars.check(scenario, r)
        names = {f[0] for f in failed}
        if want == 'PASS':
            check(ok, f"{name} should pass {scenario}: {failed}")
        elif want:
            check(not ok and want <= names, f"{name} should fail {scenario} on {sorted(want)}: failed {sorted(names)}")
    def near(x, want, tol):
        return x is not None and abs(x - want) <= tol
    h = results['healthy fixed']
    check(h['frozen_moving_pct'] == 0 and h['avatar_missing_ms'] == 0 and h['r_gap_max_ms'] == 20
          and h['moving_interpolated'] == h['moving_frames'] > 1000 and h['seconds'] >= 67.9,
          f"healthy values: {h['frozen_moving_pct']} {h['avatar_missing_ms']} {h['r_gap_max_ms']} {h['moving_frames']}")
    check(near(h['path_len_ratio'], 1, 0.02) and h['path_dev_before_max'] == h['path_dev_max'], f"ratio {h['path_len_ratio']}")
    # 14 stops of 2 s, rest frames only after 1 s of rest: ~50 frames each at 20 ms
    check(600 <= h['rest_frames'] <= 760 and near(h['step_p95'], SPEED * 0.02, 0.01) and 15 <= h['mode_lag_ms_max'] <= 45,
          f"rest frames {h['rest_frames']}, step p95 {h['step_p95']}, mode lag {h['mode_lag_ms_max']}")
    v, a = results['vanished after 6 s'], results['appears at 64 s']
    check(abs(v['avatar_missing_ms'] - (END - 16 - 6000)) <= 40 and v['seconds'] >= 67.9,
          f"vanished: the window keeps its length, the rest is missing: {v['avatar_missing_ms']} {v['seconds']}")
    check(abs(a['avatar_missing_ms'] - (64000 - 2003)) <= 40 and a['r_gap_max_ms'] == a['avatar_missing_ms'],
          f"appears late: {a['avatar_missing_ms']} {a['r_gap_max_ms']}")
    fl = results['flickering 160 ms every 2 s']
    check(fl['r_gap_max_ms'] == 180 and near(fl['avatar_missing_ms'], 34 * 180, 400), f"flicker: {fl['r_gap_max_ms']} "
          f"{fl['avatar_missing_ms']}")
    tg = results['two gaps']
    check(near(tg['avatar_missing_ms'], 2020 + 3020, 60) and tg['r_gap_max_ms'] == 3020, f"two gaps: the sum "
          f"{tg['avatar_missing_ms']}, the longest {tg['r_gap_max_ms']}")
    tw = tg['windows']
    check(near(tw['a']['avatar_missing_ms'], 2020, 40) and near(tw['b']['avatar_missing_ms'], 3020, 40)
          and tw['a']['r_gap_max_ms'] == 2020, f"missing per window: {tw['a']['avatar_missing_ms']} "
          f"{tw['b']['avatar_missing_ms']}")
    fz = results['freezing 1.35 s every 4 s']
    check(near(fz['frozen_moving_pct'], 31.1, 1.5) and fz['freeze_max_ms'] >= 1300, f"freezing: {fz['frozen_moving_pct']} "
          f"{fz['freeze_max_ms']}")
    # 15 %: above freeze's 10 %, under the frozen share's 20 % (freeze still sees the ~640 ms where the creeping avatar
    # reaches a corner of the path and stands there while the lagged truth walks on; held, it is 1340)
    cr = results['creeping at 15 % for 1.35 s every 4 s']
    check(cr['freeze_max_ms'] < 1000 and near(cr['frozen_moving_pct'], fz['frozen_moving_pct'], 3),
          f"creeping: {cr['freeze_max_ms']} {cr['frozen_moving_pct']}")
    check(results['shaking 2.5 units per frame']['path_len_ratio'] > 10, "shaking ratio")
    check(results['healthy recv_only']['ghost_by'] == 'heartbeat seq'
          and results['recv_only with no heartbeats']['heartbeats_per_s'] == 0, "recv_only heartbeats")
    # the path_dev window [t - 1500, t + 100]: 2.5 s behind or 0.5 s ahead is off the path
    check(results['lag 2.5 s']['path_dev_max'] > 5 and results['ahead 0.5 s']['path_dev_p95'] > 2,
          f"path_dev window: {results['lag 2.5 s']['path_dev_max']} {results['ahead 0.5 s']['path_dev_p95']}")
    bb, ba = results['R.before blips'], results['R.after blips']
    check(near(bb['path_dev_before_p95'], 0.3, 0.02) and near(bb['path_dev_before_max'], 0.3, 0.02)
          and bb['path_dev_max'] < 0.05, f"R.before: {bb['path_dev_before_p95']} {bb['path_dev_before_max']} "
          f"{bb['path_dev_max']}")
    check(near(ba['path_dev_p95'], 0.4, 0.02) and ba['path_dev_p50'] < 0.05, f"R.after p95: {ba['path_dev_p95']}")
    mm = results['mode mix']   # a frame or two at each of the 28 starts and stops counts on the other side
    walking = mm['moving_frames']
    check(near(mm['moving_extrapolated'], walking / 10, 15) and near(mm['moving_single'], walking / 10, 15)
          and mm['moving_held'] <= 30 and mm['moving_fallback'] <= 30 and mm['fallback_frames'] > 300
          and near(mm['moving_interpolated'], walking * 0.8, 30), f"mode mix: {walking} {mm['moving_interpolated']} "
          f"{mm['moving_extrapolated']} {mm['moving_single']} {mm['moving_held']} {mm['moving_fallback']} "
          f"{mm['fallback_frames']}")
    st5, fz3 = results['stutter at 5 u/s'], results['freezing at 3 u/s']
    check(st5['frozen_moving_pct'] == 0 and st5['frozen_moving_frames'] > 1000, f"steps 0.3x/1.7x at 5 u/s are not "
          f"frozen: {st5['frozen_moving_pct']} of {st5['frozen_moving_frames']}")
    check(fz3['frozen_moving_pct'] is None and fz3['frozen_moving_frames'] == 0 and fz3['freeze_max_ms'] >= 1300,
          f"3 u/s: below the frozen share's 4 u/s, but a freeze: {fz3['frozen_moving_pct']} {fz3['freeze_max_ms']}")
    tp = results['teleports while walking']
    check(near(tp['path_len_ratio'], 1, 0.03) and near(tp['sender_travelled'], h['sender_travelled'], 2),
          f"teleports are no travel: {tp['path_len_ratio']} {tp['sender_travelled']} {h['sender_travelled']}")
    pl = results['placed, standing']
    check(pl['sender_travelled'] < 1 and pl['warning'] and pl['path_len_ratio'] is None, f"placed: {pl['sender_travelled']} "
          f"{pl['warning']} {pl['path_len_ratio']}")
    check(results['crawling 0.5 u/s']['warning'] and h['warning'] is None, "barely moved: 0.5 u/s")
    rq = results['receiver quits at 50 s']
    check(near(rq['seconds'], 48.0, 0.1) and rq['avatar_missing_ms'] == 0, f"the receiver's end ends the window: "
          f"{rq['seconds']} {rq['avatar_missing_ms']}")
    check(near(results['sunk 0.5']['rest_err_p95'], 0.5, 0.01), f"sunk 0.5 rests 0.5 low: {results['sunk 0.5']['rest_err_p95']}")
    print('ALL OK' if not fails else f'{fails} FAILED')
    sys.exit(1 if fails else 0)
