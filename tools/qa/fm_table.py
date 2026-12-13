"""Table of a remote player's avatar per test-FM target and mode, from fm_remote.sh's run folders.

  python3 -I fm_table.py <run dir>... [--md out.md]

Each run folder holds summary.json (analyze.py, sender host, receiver client1, with per-mark `windows`),
testmap.json (testmap.py --marks: each target with its mark tm_<zone>_<index>) and meta.json (lanes.py meta). One row
per target, mode (the host lane's mode) and run (the run folder's name, column "run"), targets in run order (falls last),
then modes alphabetically, then runs; a target without a window gives its reason in the last column. Above the table, one
line per run: the ghost choice, the whole run's path_dev max and fallback frames (a place or teleport under recv_fix's
snap distance glides between two windows, where no window sees it) and the run-level warnings (an offset outside the
AvatarZOffset band: a sink or float that path_dev hides). "worst stop" is the worst rest stop's median error
(rest_stop_err_max), "fallback" the frames recv_fix placed by its fallback. Column meanings: analyze.py's
docstring. "moved" is the sender's travel in the window: under 1 unit per second the window can't show the avatar
following anything (analyze.py's `warning`). Below it, a lift table (refine item 3b telemetry) for the windows where
the receiver's ghost was relative to a lift: the lift desync and its time shift, path_dev in world and in the lift's
frame, and that relative error split into a wrong steering target and an avatar off its target. Below that, a heading
and mode table (refine item 6 telemetry) for the windows that have those values: the avatar's heading error (against the
sender's at t - the run's facing lag, at rest, against its own steering target) in degrees, and the frames whose
heartbeat mode is none of the sender's modes in the path_dev window, the sender's mode changes the avatar missed
(not shown within 1.5 s) and the time it took to show the others, with seconds per mode on each side. Exit 1 if no target of a run has a measured window, or a run folder lacks
a file.
"""
import json, os, sys

COLS = ['zone', 'target', 'mode', 'run', 'local', 's', 'moved', 'path_dev p95/max', '>1 off', 'jumps', 'freeze max (≥200)',
        'lag_ms p95', 'rest p95/max', 'worst stop', 'S/s', 'H/s', 'relobj s', 'S/s on relobj', 'fixed', 'fallback', 'note']


LIFT_COLS = ['zone', 'target', 'mode', 'run', 'lift frames', 'lift', 'desync p50/max', 'shift ms (err)', 'path_dev p95/max',
             'path_dev_rel p95/max', 'target_dev_rel p95/max', 'aim_err_rel p95/max', 'hb |vz| max',
             'S/s while the lift moves (s)']


def fnum(x, n=2):
    return '–' if x is None else f'{x:.{n}f}' if isinstance(x, float) else str(x)


def rows(runs):
    """runs: [(mode, summary, targets[, run name])] -> [list of cells per COLS], sorted by mark, mode, then run."""
    out = []
    for mode, summ, targets, *run in runs:
        wins = summ.get('windows') or {}
        for t in targets:
            mark = t.get('mark')
            local = 'PASS' if t.get('ok') else 'FAIL'
            w = wins.get(mark) if mark else None
            head = [t['zone'], t['label'], mode, run[0] if run else '', local]
            if not mark:
                out.append((mark or '', head + [''] * (len(COLS) - 6) + ['no mark (run without --marks)']))
                continue
            if not w or 'error' in w:
                why = (w or {}).get('error') or summ.get('error') or 'no window for this mark in summary.json'
                out.append((mark, head + [''] * (len(COLS) - 6) + [why]))
                continue
            note = [x for x in (w.get('warning'),) if x]
            out.append((mark, head + [
                fnum(w['seconds'], 1), fnum(w['sender_travelled'], 1),
                f"{fnum(w['path_dev_p95'])}/{fnum(w['path_dev_max'])}", str(w['frames_off_path_gt1']),
                str(w['jumps_gt3']), f"{w['freeze_max_ms']} ({w['freezes_gt200']})", fnum(w['lag_ms_p95'], 0),
                f"{fnum(w['rest_err_p95'])}/{fnum(w['rest_err_max'])}" if w['rest_frames'] else '–',
                fnum(w.get('rest_stop_err_max'), 3),
                fnum(w['sends_per_s'], 1), fnum(w['heartbeats_per_s'], 1), fnum(w['relobj_seconds'], 1),
                fnum(w['sends_relobj_per_s'], 1), str(w['fixed_frames']), fnum(w.get('fallback_frames')),
                '; '.join(note)]))
    return in_order(out)


def in_order(out):
    """[(mark, cells)] -> the cells, marks in first-seen order, then by mode and run (cells 2 and 3)."""
    order = {}
    for mark, _ in out:
        order.setdefault(mark, len(order))
    return [cells for _, cells in sorted(out, key=lambda mc: (order[mc[0]], mc[1][2], mc[1][3]))]


def lift_rows(runs):
    """runs: [(mode, summary, targets[, run name])] -> a LIFT_COLS row per window with lift frames, sorted like rows()."""
    out = []
    for mode, summ, targets, *run in runs:
        wins = summ.get('windows') or {}
        for t in targets:
            w = wins.get(t.get('mark')) or {}
            if not w.get('lift_frames'):
                continue
            def pm(key):
                return f"{fnum(w.get(key + '_p95'))}/{fnum(w.get(key + '_max'))}"
            sh = w.get('lift_shift_ms')
            objs = ','.join(map(str, w['lift_objs']))
            out.append((t['mark'], [t['zone'], t['label'], mode, run[0] if run else '', fnum(w['lift_frames']), objs,
                                    f"{fnum(w.get('lift_desync_p50'))}/{fnum(w.get('lift_desync_max'))}",
                                    '–' if sh is None else f"{sh} ({fnum(w.get('lift_shift_err'))})",
                                    f"{fnum(w['path_dev_p95'])}/{fnum(w['path_dev_max'])}", pm('path_dev_rel'),
                                    pm('target_dev_rel'), pm('aim_err_rel'), fnum(w.get('hb_rel_vz_max')),
                                    f"{fnum(w.get('sends_lift_moving_per_s'), 1)} "
                                    f"({fnum(w.get('lift_moving_s'), 1)})"]))
    return in_order(out)


FACING_COLS = ['zone', 'target', 'mode', 'run', 'facing lag ms', 'facing p95/max°', 'at rest p95/max°', 'aim p95/max°',
               'mode frames', 'mismatch (max ms)', 'true->shown frames', 'changes', 'missed (by mode)',
               'mode lag ms p50/max', 'sender s per mode', 'avatar s per mode']


def per_mode(d):
    return ' '.join(f'{m}:{x:.1f}' for m, x in d.items()) or '–'


def facing_rows(runs):
    """runs: [(mode, summary, targets[, run name])] -> a FACING_COLS row per window with the item-6 values, sorted like
    rows()."""
    out = []
    for mode, summ, targets, *run in runs:
        wins = summ.get('windows') or {}
        for t in targets:
            w = wins.get(t.get('mark')) or {}
            if 'mode_frames' not in w:
                continue
            def pm(key):
                return f"{fnum(w.get(key + '_p95'), 1)}/{fnum(w.get(key + '_max'), 1)}"
            out.append((t['mark'], [t['zone'], t['label'], mode, run[0] if run else '', fnum(summ.get('facing_lag_ms')),
                                    pm('facing_err'),
                                    pm('facing_rest_err'), pm('facing_aim_err'), str(w['mode_frames']),
                                    f"{w['mode_mismatch_frames']} ({w['mode_mismatch_max_ms']})",
                                    ' '.join(f'{k}:{n}' for k, n in w['mode_mismatch_pairs'].items()) or '–',
                                    str(w['mode_changes']),
                                    f"{w['mode_missed']} ({' '.join(f'{k}:{n}' for k, n in w['mode_missed_by'].items()) or '–'})",
                                    f"{fnum(w['mode_lag_ms_p50'], 0)}/{fnum(w['mode_lag_ms_max'], 0)}",
                                    per_mode(w['mode_true_s']), per_mode(w['mode_shown_s'])]))
    return in_order(out)


def markdown(table, cols=COLS):
    lines = ['| ' + ' | '.join(cols) + ' |', '|' + '---|' * len(cols)]
    lines += ['| ' + ' | '.join(c.replace('|', '/') for c in r) + ' |' for r in table]
    return '\n'.join(lines)


def load_json(path):
    with open(path) as f:
        return json.load(f)


def load_run(d):
    """(mode of the host lane, summary.json, testmap.json's targets) of one fm_remote.sh run folder."""
    meta, summ, tm = (load_json(os.path.join(d, n)) for n in ('meta.json', 'summary.json', 'testmap.json'))
    return meta['host']['mode'], summ, tm['targets']


def run_name(d):
    return os.path.basename(os.path.normpath(d))


def run_line(d, mode, summ):
    """One line about a whole run: where it is, the ghost choice, the whole run's path_dev max (a place under recv_fix's
    snap distance glides between two windows, outside both) and fallback frames, the run-level warnings."""
    warn = '; '.join(w for w in summ.get('warnings') or [] if 'barely moved' not in w) or 'none'
    return (f"- {mode}: {run_name(d)}, ghost {summ.get('ghost_obj')} by "
            f"{summ.get('ghost_by')}, offset {summ.get('offset')}, run path_dev max {fnum(summ.get('path_dev_max'))}, "
            f"fallback frames {fnum(summ.get('fallback_frames'))}, warnings: {summ.get('error') or warn}")


def measured(summ, targets):
    """True if at least one target of the run has a window with frames."""
    wins = summ.get('windows') or {}
    return any(t.get('mark') in wins and 'error' not in wins[t['mark']] for t in targets)


def main(args):
    """Returns the exit status (1: a run folder can't be read, or a run has no measured target)."""
    md = args[args.index('--md') + 1] if '--md' in args else None
    dirs = [a for i, a in enumerate(args) if a != '--md' and not (md and i and args[i - 1] == '--md')]
    runs, head, status = [], [], 0 if dirs else 1
    for d in dirs:
        try:
            mode, summ, targets = load_run(d)
        except (OSError, ValueError, KeyError) as e:
            head.append(f'- {d}: FAIL, cannot read the run ({e})')
            status = 1
            continue
        runs.append((mode, summ, targets, run_name(d)))
        head.append(run_line(d, mode, summ))
        if not measured(summ, targets):
            head[-1] += ' — FAIL: no target has a measured window'
            status = 1
    text = '\n'.join(head) + '\n\n' + markdown(rows(runs))
    lifts = lift_rows(runs)
    if lifts:
        text += '\n\nLifts (frames whose ghost is relative to a moving object):\n\n' + \
            markdown(lifts, LIFT_COLS)
    facing = facing_rows(runs)
    if facing:
        text += '\n\nHeading and mode (degrees; heartbeat modes 0 stand, 1 crouch, 2 swim, 3 climb, 6 jump, 7 dead, ' \
            '10 mantle):\n\n' + \
            markdown(facing, FACING_COLS)
    print(text)
    if md:
        with open(md, 'w') as f:
            f.write(text + '\n')
    return status


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
