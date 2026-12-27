"""Pass bars of regress.sh's scenarios, checked on analyze.py's summary.json (refine item 1b).

  python3 -I bars.py <scenario> <summary.json> [name]   -> one PASS/FAIL line, a line per failed bar, the report-only
                                                         values with their reason; exit 1 on a FAIL
  scenarios: stock fixed fixed_net60 fixed_net150 send_only recv_only steer_only mixed

A bar whose metric is missing or None FAILS (the run could not show it: old telemetry, no rest stops, no heartbeats).
A report-only line never fails: it is a known defect or an unknown, printed with its reason and the item that ends it.
Each threshold sits between the healthy values and the broken synthetic traces of test_bars.py; "healthy" is the 16
regress runs of 2026-12-10 on DLL d87924d3 (two runs per scenario, re-analyzed by the item-1b analyze.py; per-scenario
values in the derivation comments, Observed). Netsim is 60+-30 ms/2 % (seed 1; client1 gets seed + 1000) and 150+-75 ms/10 % (seed 7), since refine
item 9a a model of the game's transport (mod/src/netsim.h): the net bars' healthy values are the runs of 2026-12-15 on its
DLLs (docs/results/2026-12-15-realistic-netsim.md). There a lost guaranteed heartbeat (a mode change, a stock stop) comes one
round trip later, 120 or 300 ms, and holds up the ones behind it: at 10 % loss one in ten does, one in a hundred twice.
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
    ('path_len_ratio', 'range', (0.8, 1.4), 'healthy fixed 0.996-1.054, stock-like 1.110-1.254 (overshoot); shaking 2.5 '
                                            'units per frame: > 10'),
    ('rest_stops', '>=', 3, 'the walker stops 7 times in 70 s: fewer and the rest metrics measure nothing'),
    ('rest_err_max', '<', 2.0, 'healthy fixed <= 0.049, stock-like 0.33-1.15; sunk 3 or 1000 off: >= 3'),
    ('facing_err_max', '<', 30, 'healthy fixed 4.5-9.4, stock-like 18.3-20.0 (deg); heading frozen: up to 180'),
]
LOCAL_MODE = [
    ('mode_mismatch_frames', '==', 0, 'healthy 0 on localhost in every scenario'),
    ('mode_missed', '==', 0, 'healthy 0 on localhost in every scenario'),
    ('mode_lag_ms_max', '<', 60, 'healthy 19-29 ms on localhost in every scenario'),
]
NET = [   # the mode bars were report-only until item 9a: the old netsim filled the mode at arrival (241-1501 mismatch frames)
    ('mode_mismatch_frames', '==', 0, 'healthy 0 (DLL d87924d3 and its netsim: 241-1501)'),
    ('mode_missed', '==', 0, 'healthy 0: mode changes go guaranteed'),
    ('net_guaranteed_sent', '>=', 5, 'healthy 16 (the walker\'s 10 mode changes and 6 stops): fewer and the next bar proves nothing'),
    ('net_guaranteed_undelivered', '==', 0, 'the netsim never loses a guaranteed heartbeat'),
    ('net_out_of_order', '==', 0, 'the netsim keeps each ghost\'s order (NET_REORDER=1, the stress mode: hundreds)'),
    ('net_delivered_per_s', '>=', 15.5, 'healthy 16.55-16.69: every one of the 16.6 sent arrives; 10 % lost for good leave 14.9 (the '
                                        'netsim before item 9eb). Not a test of link_fix: without it 14.7-15.8 at 10 % loss, 16.1-16.2 at 2 % '
                                        '(late, not lost: the freeze, lag and gap bars fail there)'),
]
FIXED = [
    ('fixed_frames', 'eq', 'frames', 'every frame steered by recv_fix from 2 s into the run'),
    ('path_dev_max', '<', 0.5, 'healthy 0.049-0.195'),
    ('frames_off_path_gt1', '==', 0, 'healthy 0'),
    ('jumps_gt3', '==', 0, 'healthy 0 (every stock-like run has 1, at its start)'),
    ('freeze_max_ms', '<', 300, 'healthy 0 / 0-78 (localhost / 60); freezing 1.35 s: 1350'),
    ('rest_stops_off', '==', 0, 'healthy 0 (stock-like 5-7 of 7)'),
    ('rest_err_max', '<', 0.2, 'healthy 0.046-0.049; two lost "stopped" heartbeats leave 0.24 (item 7)'),
    ('path_len_ratio', 'range', (0.9, 1.15), 'healthy 0.996-1.054; stock-like 1.110-1.254'),
]
SEND_FIX = [   # what send_fix sends (refine item 7b)
    ('stops_sent', '>=', 3, 'the walker stops 6 times in 70 s: fewer and the next bar proves nothing'),
    ('stops_unguaranteed', '==', 0, 'every stop carries flag bit 0, as stock\'s do (DLLs before item 7b: 6 of 6 without)'),
]
STOCK_RATE = [('heartbeats_per_s', 'range', (0.5, 3), 'a sender without send_fix: healthy 1.3-1.4 hb/s; none: 0')]
REPORT_FIXED = [
    ('path_dev_before_max', 'R.before, one engine frame after R.after: which one the player sees is Unknown (bars on '
                            'R.after; healthy 0.122-0.200, at 150+-75 ms/10 % up to 0.283)'),
]
REPORT_NET = REPORT_FIXED + [
    ('heartbeats_per_s', 'the frames in which a heartbeat arrived: several in one packet count once (item 3ca: net_delivered_per_s is the '
                         'bar, hb_gap_moving_max_ms judges the gaps); healthy 12.5-13.4 at 60+-30 ms/2 %, 5.4-6.2 at 150+-75 ms/10 %, '
                         'without link_fix 10.4 and 2.4'),
]
NO_FALLBACK = [('moving_fallback', '==', 0, 'healthy 0: the walker fits everywhere it walks, so recv_fix never has to place it; before '
                                            'item 5ca 0-2 at 10 % loss, each into a wall')]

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
        ('path_dev_max', '>', 1.0, 'the control must show the bug: healthy 7.40-7.91'),
        ('freeze_max_ms', '>', 1000, 'the second sign of the bug (session 1): healthy 2073-2708'),
        ('fixed_frames', '==', 0, 'stock steering')]),
    'fixed': merged(COMMON, LOCAL_MODE, FIXED, SEND_FIX, [
        ('lag_ms_p95', '<', 300, 'healthy 113-114; 1.4 s late: > 1400'),
        ('speed_err_p95', '<', 1.5, 'healthy 0.52-0.56 (session 1: < 1.5)'),
        ('hb_gap_moving_max_ms', '<', 300, 'healthy 68-80; stock rate ~2000'),
        ('heartbeats_per_s', '>=', 10, 'send_fix: healthy 16.6'),
        ('facing_err_max', '<', 10, 'healthy 4.5-5.1 deg'),
        ('moving_interpolated', 'eq', 'moving_frames', 'healthy: every moving frame interpolated on localhost'),
        ('moving_fallback', '==', 0, 'healthy 0'),
        ('frozen_moving_pct', '<', 1, 'healthy 0-0.04 % on localhost (the loss stutter of item 5b needs loss)')]),
    'fixed_net60': merged(COMMON, FIXED, SEND_FIX, NET, NO_FALLBACK, [
        ('path_dev_max', '<', 0.5, 'healthy 0.054-0.300'),
        ('lag_ms_p95', '<', 400, 'healthy 239-243'),
        ('speed_err_p95', '<', 4, 'healthy 2.39-2.71 (session 1: < 4)'),
        ('hb_gap_moving_max_ms', '<', 500, 'healthy 134-211'),
        ('facing_err_max', '<', 10, 'healthy 3.8-6.4 deg'),
        # the loss stutter (refine item 5b; before it, DLLs to d218d033: frozen 1.12-1.52 %)
        ('frozen_moving_pct', '<', 0.8, 'healthy 0-0.16 %'),
        ('moving_held', '<=', 10, 'healthy 0: the delay and the extrapolation cover one round trip'),
        ('moving_extrapolated', '<=', 20, 'healthy 1-10 frames'),
        ('mode_lag_ms_max', '<', 400, 'healthy 97-228; two round trips: 60 + 30 + 2 x 120 + ~40 ms = 370')]),
    'fixed_net150': merged(COMMON, FIXED, SEND_FIX, NET, NO_FALLBACK, [
        # a gap of 400-690 ms behind a retransmitted heartbeat: recv_fix goes on for 100 ms, slowing down, then holds, and crosses
        # the gap along the jump's arc (before item 5cb straight, up to 1.3-1.4 off) at 30 units/s (before item 9c in one step: 3.4-3.8
        # after a gap of two round trips with a take-off in it, which failed jumps_gt3 in 4 of 9 runs at 20 % loss).
        ('path_dev_max_no_jump', '<', 0.5, 'healthy <= 0.31, at 20 % loss <= 0.24; before item 5ca 0.67-0.75 in 6 of 10 runs (guesses '
                                           'and placements into walls)'),
        ('path_dev_max', '<', 0.5, 'healthy <= 0.26, at 20 % loss 0.12-0.42; jumps crossed straight (before item 5cb): '
                                   '0.63, 1.31, 1.42 at 20 % loss'),
        ('path_dev_p95', '<', 0.05, 'healthy 0.008-0.012: off the path only in such a gap; stock-like ~6'),
        ('frames_off_path_gt1', '==', 0, 'healthy 0, also at 20 % loss; a jump crossed straight in a gap of 690 ms: 8, 10'),
        ('freeze_max_ms', '<', 500, 'healthy 21-90, once 355 (before item 5b 126-146); two round trips: a gap of ~730 ms less ~200 '
                                    'buffered and 100 extrapolated: ~430; freezing 1.35 s: 1350'),
        # the loss stutter (refine item 5b; before it, DLLs to d218d033: frozen 12.2-14.9 %, 43-70 extrapolated, speed
        # error 5.88-6.08). "Offline": item 5b's interp.c on the heartbeats two older runs received
        ('frozen_moving_pct', '<', 3, 'healthy 0.20-0.70 %, offline <= 0.6; one gap of two round trips: 1 %'),
        ('moving_held', '<=', 60, 'healthy 0-9, once 33, offline <= 17; one gap of two round trips: ~43 frames'),
        # guesses are judged per heartbeat gap, not in total: how many long gaps a run has is the network's doing (total
        # 9-25 in seven healthy runs, 45 in the eighth: that failed the old bar, <= 40, with interp.c unchanged)
        ('extrap_gap_max', '<=', 11, 'healthy 2-10 (20 % loss: 9-10): 100 ms of guessing (max_extrap_ms) at the lanes\' 100 fps, one '
                                     'frame at the edge'),
        ('extrap_short_gap', '<=', 2, 'healthy 0-1 (20 % loss: 0); the loss stutter, a buffer that runs dry (before item 5b): 3-10'),
        ('speed_err_p95', '<', 5.5, 'healthy 4.49-4.85: the jitter of the receive times'),
        ('lag_ms_p95', '<', 700, 'healthy 419-437'),
        ('hb_gap_moving_max_ms', '<', 800, 'healthy 227-416, once 661; two round trips: ~730'),
        ('facing_err_max', '<', 15, 'healthy 4.9-9.3 deg, once 11.1: a gap of 446 ms from a walk into a turn, which is spread over it; '
                                    'before item 5e 13.2 and 19.8 in two of five: a turn that began inside a batch was held back'),
        ('mode_lag_ms_max', '<', 1000, 'healthy 235-551, once 797; two round trips: 150 + 75 + 2 x 300 + ~40 ms = 865')]),
    'send_only': merged(COMMON, LOCAL_MODE, SEND_FIX, [
        ('heartbeats_per_s', '>=', 10, 'send_fix on the sender: healthy 16.6'),
        ('fixed_frames', '==', 0, 'stock steering on the receiver')]),
    'recv_only': merged(COMMON, LOCAL_MODE, STOCK_RATE, [
        ('fixed_frames', '==', 0, 'a stock-rate sender is never interpolated')]),
    'steer_only': merged(COMMON, LOCAL_MODE, STOCK_RATE, [
        ('path_dev_max', '<', 4, 'healthy 2.97-3.57 (stock 7.4-7.9)'),
        ('fixed_frames', '==', 0, 'no recv_fix')]),
    'mixed': merged(COMMON, LOCAL_MODE, STOCK_RATE, [
        ('path_dev_max', '<', 4, 'healthy 3.03-3.75: the observer steer_fix on a sender without T2MPFix'),
        ('fixed_frames', '==', 0, 'no recv_fix on a stock-rate sender')]),
}
REPORT = {
    'stock': [], 'send_only': [], 'recv_only': [], 'steer_only': [], 'mixed': [],
    'fixed': REPORT_FIXED,
    'fixed_net60': REPORT_NET,
    'fixed_net150': REPORT_NET,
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
    arrived = f"delivered/s {r['net_delivered_per_s']} " if r.get('net_delivered_per_s') is not None else ''   # netsim runs only
    return (f"{name:28s} travelled {g('sender_travelled', '{:.1f}')} path_dev p95 {g('path_dev_p95')} max "
            f"{g('path_dev_max')} lag p95 {g('lag_ms_p95', '{:.0f}')} freeze {g('freeze_max_ms')} hb/s "
            f"{g('heartbeats_per_s')} {arrived}fixed {g('fixed_frames')}/{g('frames')} missing {g('avatar_missing_ms')} ms")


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
