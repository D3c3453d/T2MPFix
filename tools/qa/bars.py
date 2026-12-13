"""Pass bars of regress.sh's scenarios, checked on analyze.py's summary.json (refine item 1b).

  python3 -I bars.py <scenario> <summary.json> [name]   -> one PASS/FAIL line, a line per failed bar, the report-only
                                                         values with their reason; exit 1 on a FAIL
  scenarios: stock fixed fixed_net60 fixed_net150 send_only recv_only steer_only mixed

A bar whose metric is missing or None FAILS (the run could not show it: old telemetry, no rest stops, no heartbeats).
A report-only line never fails: it is a known defect or an unknown, printed with its reason and the item that ends it.
Each threshold sits between the healthy values and the broken synthetic traces of test_bars.py; "healthy" is the 16
regress runs of 2026-12-10 on DLL d87924d3 (two runs per scenario, re-analyzed by the item-1b analyze.py; per-scenario
values in the derivation comments, Observed). Netsim is 60+-30 ms/2 % (seed 1) and 150+-75 ms/10 % (seed 7).
"""
import json, sys

# (metric, op, value, derivation). ops: < <= > >= == in (a tuple of allowed values), range (lo, hi inclusive),
# eq (equal to another metric of the same summary)
COMMON = [
    ('seconds', '>=', 60, 'run_ab runs 70 s; healthy 68.2-71.8 (a short run hides a late or vanished avatar)'),
    ('frames', '>=', 3000, 'healthy 6126-6493 (session 1)'),
    ('ghost_by', 'in', ('heartbeat seq', 'only ghost'), 'healthy: heartbeat seq; the closest track can be the wrong player'),
    ('warnings', '==', [], 'healthy []: "barely moved" or the offset outside the AvatarZOffset band (a sunk, floating or '
                           'displaced avatar the fitted offset hides from path_dev)'),
    ('avatar_missing_ms', '<', 500, 'healthy 0; vanished after 6 s or appearing at 64 s: ~60000'),
    ('r_gap_max_ms', '<', 200, 'healthy 27-44 (receiver frames at 100 fps); edges count'),
    ('path_len_ratio', 'range', (0.8, 1.4), 'healthy fixed 1.000-1.054, stock-like 1.110-1.208 (overshoot); shaking 2.5 '
                                            'units per frame: > 10'),
    ('rest_stops', '>=', 3, 'the walker stops 7 times in 70 s: fewer and the rest metrics measure nothing'),
    ('rest_err_max', '<', 2.0, 'healthy fixed <= 0.049, stock-like 0.33-1.15; sunk 3 or 1000 off: >= 3'),
    ('facing_err_max', '<', 30, 'healthy fixed 4.5-9.4, stock-like 18.3-20.0 (deg); heading frozen: up to 180'),
]
LOCAL_MODE = [
    ('mode_mismatch_frames', '==', 0, 'healthy 0 on localhost in every scenario'),
    ('mode_missed', '==', 0, 'healthy 0 on localhost in every scenario'),
    ('mode_lag_ms_max', '<', 60, 'healthy 19-24 ms on localhost in every scenario'),
]
NET_MODE = [  # report-only: netsim fills the mode at arrival and reorders until item 9a
    ('mode_mismatch_frames', 'netsim fills the mode at arrival, drops guaranteed messages and reorders until item 9a '
                             '(healthy 241-1314 under netsim, 0 on localhost)'),
    ('mode_missed', 'the same netsim defect, until item 9a (healthy 0-1)'),
    ('mode_lag_ms_max', 'the same netsim defect, until item 9a (healthy 107-243)'),
]
FIXED = [
    ('fixed_frames', 'eq', 'frames', 'every frame steered by recv_fix from 2 s into the run'),
    ('path_dev_max', '<', 0.5, 'healthy 0.049-0.195'),
    ('frames_off_path_gt1', '==', 0, 'healthy 0'),
    ('jumps_gt3', '==', 0, 'healthy 0 (every stock-like run has 1, at its start)'),
    ('freeze_max_ms', '<', 300, 'healthy 0 / 66-67 / 125-136 (localhost / 60 / 150); freezing 1.35 s: 1350'),
    ('rest_stops_off', '==', 0, 'healthy 0 (stock-like 5-7 of 7)'),
    ('rest_err_max', '<', 0.2, 'healthy 0.046-0.049; two lost "stopped" heartbeats leave 0.24 (item 7)'),
    ('path_len_ratio', 'range', (0.9, 1.15), 'healthy 1.000-1.054; stock-like 1.110-1.208'),
]
STOCK_RATE = [('heartbeats_per_s', 'range', (0.5, 3), 'a sender without send_fix: healthy 1.3-1.4 hb/s; none: 0')]
REPORT_FIXED = [
    ('path_dev_before_max', 'R.before, one engine frame after R.after: which one the player sees is Unknown (bars on '
                            'R.after; healthy 0.122-0.200)'),
]
REPORT_NET = [
    ('frozen_moving_pct', 'recv_fix freezes moving frames under loss until item 5b (healthy 1.21-1.37 / 12.34-13.54 % at '
                          '60 / 150; localhost has a bar)'),
    ('moving_held', 'held frames while the truth moves: the loss stutter of item 5b (healthy 0)'),
    ('moving_fallback', 'the placement fallback of item 5c (healthy 0; seen at 150+-75/20 %)'),
    ('moving_extrapolated', 'extrapolation under loss, item 5b (healthy 4-59 frames)'),
]

def merged(*groups):
    """The bars of the groups in order; a later bar on the same metric replaces an earlier one (a scenario's own,
    tighter bar replaces the common one)."""
    out = {}
    for g in groups:
        for b in g:
            out.pop(b[0], None)
            out[b[0]] = b
    return list(out.values())


BARS = {
    'stock': merged(COMMON, LOCAL_MODE, STOCK_RATE, [
        ('path_dev_max', '>', 1.0, 'the control must show the bug: healthy 7.62-7.85'),
        ('freeze_max_ms', '>', 1000, 'the second sign of the bug (session 1): healthy 2263-2658'),
        ('fixed_frames', '==', 0, 'stock steering')]),
    'fixed': merged(COMMON, LOCAL_MODE, FIXED, [
        ('lag_ms_p95', '<', 300, 'healthy 113-114; 1.4 s late: > 1400'),
        ('speed_err_p95', '<', 1.5, 'healthy 0.52-0.53 (session 1: < 1.5)'),
        ('hb_gap_moving_max_ms', '<', 300, 'healthy 69-70; stock rate ~2000'),
        ('heartbeats_per_s', '>=', 10, 'send_fix: healthy 16.6'),
        ('facing_err_max', '<', 10, 'healthy 4.5-4.8 deg'),
        ('moving_interpolated', 'eq', 'moving_frames', 'healthy: every moving frame interpolated on localhost'),
        ('moving_fallback', '==', 0, 'healthy 0'),
        ('frozen_moving_pct', '<', 1, 'healthy 0-0.04 % on localhost (the loss stutter of item 5b needs loss)')]),
    'fixed_net60': merged(COMMON, FIXED, [
        ('lag_ms_p95', '<', 400, 'healthy 242-243'),
        ('speed_err_p95', '<', 4, 'healthy 2.62-2.66 (session 1: < 4)'),
        ('hb_gap_moving_max_ms', '<', 500, 'healthy 154'),
        ('heartbeats_per_s', '>=', 10, 'healthy 15.8-15.9'),
        ('facing_err_max', '<', 10, 'healthy 5.0-6.2 deg')]),
    'fixed_net150': merged(COMMON, FIXED, [
        ('lag_ms_p95', '<', 700, 'healthy 407-410'),
        ('hb_gap_moving_max_ms', '<', 800, 'healthy 254-256'),
        ('heartbeats_per_s', '>=', 8, 'healthy 11.6-11.7 (16.6 sent, 70 % seen)'),
        ('facing_err_max', '<', 15, 'healthy 9.4 deg')]),
    'send_only': merged(COMMON, LOCAL_MODE, [
        ('heartbeats_per_s', '>=', 10, 'send_fix on the sender: healthy 16.6'),
        ('fixed_frames', '==', 0, 'stock steering on the receiver')]),
    'recv_only': merged(COMMON, LOCAL_MODE, STOCK_RATE, [
        ('fixed_frames', '==', 0, 'a stock-rate sender is never interpolated')]),
    'steer_only': merged(COMMON, LOCAL_MODE, STOCK_RATE, [
        ('path_dev_max', '<', 4, 'healthy 2.97-3.01 (stock 7.6-7.9)'),
        ('fixed_frames', '==', 0, 'no recv_fix')]),
    'mixed': merged(COMMON, LOCAL_MODE, STOCK_RATE, [
        ('path_dev_max', '<', 4, 'healthy 3.04-3.07: the observer steer_fix on a sender without T2MPFix'),
        ('fixed_frames', '==', 0, 'no recv_fix on a stock-rate sender')]),
}
REPORT = {
    'stock': [], 'send_only': [], 'recv_only': [], 'steer_only': [], 'mixed': [],
    'fixed': REPORT_FIXED,
    'fixed_net60': REPORT_FIXED + NET_MODE + REPORT_NET,
    'fixed_net150': REPORT_FIXED + NET_MODE + REPORT_NET + [
        ('speed_err_p95', 'recv_fix stutters under loss until item 5b (healthy 5.17-5.28, stock 5.6-6.6)')],
}


def holds(r, key, op, value):
    """True if the bar holds on summary r; a missing or None metric, or one of the wrong type, never holds."""
    x = r.get(key)
    if x is None:
        return False
    try:
        if op == 'eq':
            return r.get(value) is not None and x == r[value]
        if op == 'in':
            return x in value
        if op == 'range':
            return value[0] <= x <= value[1]
        return {'<': lambda: x < value, '<=': lambda: x <= value, '>': lambda: x > value, '>=': lambda: x >= value,
                '==': lambda: x == value}[op]()
    except TypeError:
        return False


def check(scenario, r):
    """(ok, [failed (metric, op, value, its value, derivation)], [report-only (metric, its value, reason)])."""
    if 'error' in r:
        return False, [('error', '', '', r['error'], 'analyze.py found no measurable run')], []
    failed = [(k, op, v, r.get(k), why) for k, op, v, why in BARS[scenario] if not holds(r, k, op, v)]
    return not failed, failed, [(k, r.get(k), why) for k, why in REPORT[scenario]]


def line(name, r):
    def g(k, f='{}'):
        x = r.get(k)
        return '-' if x is None else f.format(x)
    return (f"{name:28s} travelled {g('sender_travelled', '{:.1f}')} path_dev p95 {g('path_dev_p95')} max "
            f"{g('path_dev_max')} lag p95 {g('lag_ms_p95', '{:.0f}')} freeze {g('freeze_max_ms')} hb/s "
            f"{g('heartbeats_per_s')} fixed {g('fixed_frames')}/{g('frames')} missing {g('avatar_missing_ms')} ms")


def main(args):
    scenario, path = args[0], args[1]
    name = args[2] if len(args) > 2 else scenario
    if scenario not in BARS:
        print(f'FAIL {name:28s} unknown scenario {scenario!r} (bars.py: {" ".join(BARS)})')
        return 1
    try:
        with open(path) as f:
            r = json.load(f)
        if not isinstance(r, dict):
            raise ValueError('not a JSON object')
    except (OSError, ValueError) as e:
        print(f'FAIL {name:28s} cannot read {path}: {e}')
        return 1
    ok, failed, report = check(scenario, r)
    print(f"{'PASS' if ok else 'FAIL'} {line(name, r)}")
    for k, op, v, x, why in failed:
        print(f'  FAIL {k} = {x!r}, bar {op} {v!r} ({why})')
    for k, x, why in report:
        print(f'  report-only {k} = {x!r}: {why}')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
