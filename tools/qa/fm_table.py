"""Table of a remote player's avatar per test-FM target and mode, from fm_remote.sh's run folders.

  python3 -I fm_table.py <run dir>... [--md out.md]

Each run folder holds summary.json (analyze.py, sender host, receiver client1, with per-mark `windows`),
testmap.json (testmap.py --marks: each target with its mark tm_<zone>_<index>) and meta.json (lanes.py meta). One row
per target and mode (the host lane's mode), targets in run order (falls last), modes alphabetically; a target without
a window gives its reason in the last column. Above the table, one line per run: the ghost choice and the run-level
warnings (an offset outside the AvatarZOffset band: a sink or float that path_dev hides). Column meanings: analyze.py's
docstring. "moved" is the sender's travel in the window: under 1 unit per second the window can't show the avatar
following anything (analyze.py's `warning`). Exit 1 if no target of a run has a measured window, or a run folder lacks
a file.
"""
import json, os, sys

COLS = ['zone', 'target', 'mode', 'local', 's', 'moved', 'path_dev p95/max', '>1 off', 'jumps', 'freeze max (≥200)',
        'lag_ms p95', 'rest p95/max', 'S/s', 'H/s', 'relobj s', 'S/s on relobj', 'fixed', 'note']


def fnum(x, n=2):
    return '–' if x is None else f'{x:.{n}f}' if isinstance(x, float) else str(x)


def rows(runs):
    """runs: [(mode, summary, targets)] -> [list of cells per COLS], sorted by mark then mode."""
    out = []
    for mode, summ, targets in runs:
        wins = summ.get('windows') or {}
        for t in targets:
            mark = t.get('mark')
            local = 'PASS' if t.get('ok') else 'FAIL'
            w = wins.get(mark) if mark else None
            head = [t['zone'], t['label'], mode, local]
            if not mark:
                out.append((mark or '', head + [''] * (len(COLS) - 5) + ['no mark (run without --marks)']))
                continue
            if not w or 'error' in w:
                why = (w or {}).get('error') or summ.get('error') or 'no window for this mark in summary.json'
                out.append((mark, head + [''] * (len(COLS) - 5) + [why]))
                continue
            note = [x for x in (w.get('warning'),) if x]
            out.append((mark, head + [
                fnum(w['seconds'], 1), fnum(w['sender_travelled'], 1),
                f"{fnum(w['path_dev_p95'])}/{fnum(w['path_dev_max'])}", str(w['frames_off_path_gt1']),
                str(w['jumps_gt3']), f"{w['freeze_max_ms']} ({w['freezes_gt200']})", fnum(w['lag_ms_p95'], 0),
                f"{fnum(w['rest_err_p95'])}/{fnum(w['rest_err_max'])}" if w['rest_frames'] else '–',
                fnum(w['sends_per_s'], 1), fnum(w['heartbeats_per_s'], 1), fnum(w['relobj_seconds'], 1),
                fnum(w['sends_relobj_per_s'], 1), str(w['fixed_frames']), '; '.join(note)]))
    order = {}
    for mark, _ in out:
        order.setdefault(mark, len(order))
    return [cells for _, cells in sorted(out, key=lambda mc: (order[mc[0]], mc[1][2]))]


def markdown(table):
    lines = ['| ' + ' | '.join(COLS) + ' |', '|' + '---|' * len(COLS)]
    lines += ['| ' + ' | '.join(c.replace('|', '/') for c in r) + ' |' for r in table]
    return '\n'.join(lines)


def load_json(path):
    with open(path) as f:
        return json.load(f)


def load_run(d):
    """(mode of the host lane, summary.json, testmap.json's targets) of one fm_remote.sh run folder."""
    meta, summ, tm = (load_json(os.path.join(d, n)) for n in ('meta.json', 'summary.json', 'testmap.json'))
    return meta['host']['mode'], summ, tm['targets']


def run_line(d, mode, summ):
    """One line about a whole run: where it is, the ghost choice, the run-level warnings."""
    warn = '; '.join(w for w in summ.get('warnings') or [] if 'barely moved' not in w) or 'none'
    return (f"- {mode}: {os.path.basename(os.path.normpath(d))}, ghost {summ.get('ghost_obj')} by "
            f"{summ.get('ghost_by')}, offset {summ.get('offset')}, warnings: {summ.get('error') or warn}")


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
        runs.append((mode, summ, targets))
        head.append(run_line(d, mode, summ))
        if not measured(summ, targets):
            head[-1] += ' — FAIL: no target has a measured window'
            status = 1
    text = '\n'.join(head) + '\n\n' + markdown(rows(runs))
    print(text)
    if md:
        with open(md, 'w') as f:
            f.write(text + '\n')
    return status


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
