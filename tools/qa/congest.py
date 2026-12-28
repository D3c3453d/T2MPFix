#!/usr/bin/env python3
"""link_fix on a full line (refine item 9g): the same sessions with it on and off through relay.py's rate limit, host and client1 both walking.

  congest.py run <plan> <out prefix> [<rounds>]     sessions <prefix>_<n>_on | _off, in the order on off off on (rounds 1: on off); each runs
                                                    the plan's phases (PLANS), each from all three copies and nothing learned, as if the
                                                    players had just met on that line ("copies 3 20": does nothing with link_fix off). Goes on after a failed session (a player may be dropped: that is a result).
  congest.py table <folder>...                      per phase, direction (U: client1's avatar at the host, so the client's upload; D: the host's at
                                                    client1) and on | off: the medians over the folders, then the bar's verdict. Exit 1 if it is missed.

The bar, settled before the first measurement: wherever the session works with link_fix off (WORKS), on is at most MORE_FROZEN points of frozen_moving_pct
and MORE_LAG of lag p95 worse than off, and no player is dropped. Not met either: a run that failed (its run.txt), a phase without as many runs on as off."""
import glob, json, os, re, statistics, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

LINK = 'delay=30 jitter=5'
RATES = (8000, 6000, 4500, 3000, 2000, 1500)            # bytes/s, each way
SECS = 94                                               # the first 4 s of a phase are left out: three rounds of the walker bot
PLANS = {
    'short': [LINK] + [f'{LINK} rate={r} queue=200' for r in RATES],
    'long': [f'{LINK} rate={r} queue=1000' for r in RATES],
    'shared': [f'{LINK} rate=64000 queue={q} bg={bg}' for q in (200, 1000) for bg in (48000, 58000, 64000, 70000)],
    'small': [f'{LINK} rate={r} queue=60' for r in RATES[1:4]],
    'loss': [f'{p}{loss}' for p, loss in (('delay=60 jitter=30', ''), ('delay=60 jitter=30', ' loss=2'), ('delay=150 jitter=75', ''), ('delay=150 jitter=75', ' loss=10'))],
    # what missed the bar with 4ccc22fe (the slowest last: its jam would last into the next phase), and where the copies must come back
    'missed': [f'{LINK} rate={r} queue=200' for r in (4500, 3000)] + [f'{LINK} rate={r} queue=1000' for r in (6000, 4500, 3000)]
              + [f'{LINK} rate=64000 queue=1000 bg={bg}' for bg in (48000, 58000)] + [f'{LINK} rate=2000 queue=200'],
    'helps': [f'{LINK} rate=64000 queue=200 bg={bg}' for bg in (58000, 64000)] + ['delay=60 jitter=30 loss=2', 'delay=150 jitter=75 loss=10'],
    'pilot': [LINK, f'{LINK} rate=4500 queue=200'],
}
WORKS = {'frozen': 50, 'lag': 1500}                     # %, ms: beyond either the session with link_fix off is no longer called working
MORE_FROZEN, MORE_LAG = 2, 1.2
DROPPED_MS = 5000                                       # an avatar missing this long: its player is gone


def order(rounds):
    return [('on', 'off') if n % 2 == 0 else ('off', 'on') for n in range(rounds)]


def run(plan, prefix, rounds=2):
    ok = True
    for n, pair in enumerate(order(rounds)):
        for link in pair:
            out = f'{prefix}_{n + 1}_{link}'
            r = subprocess.run([sys.executable, '-I', 'relay.py', 'run', out, 'fixed', 'walker', 'walker', *(f'{SECS} {p};copies 3 20' for p in PLANS[plan])],
                               cwd=os.path.dirname(os.path.abspath(__file__)), env=os.environ | {'LINK': '1' if link == 'on' else '0'},
                               capture_output=True, text=True)
            with open(f'{out}/run.txt', 'w') as f:
                f.write(r.stdout + r.stderr)
            print(out, 'exit', r.returncode, *[l for l in r.stdout.splitlines() if 'FAIL' in l or 'normal' in l], flush=True)
            ok = ok and r.returncode == 0
    return ok


def link_of(folder):
    """on | off, from what the client's own log says was active (not from the folder's name)."""
    with open(f'{folder}/client1_T2MPFix.log', errors='replace') as f:
        m = re.search(r'\] active:(.*)', f.read())
    return 'on' if m and 'link_fix' in m[1].split() else 'off'


def phases_of(folder):
    """-> [{ctl, link, way, frozen, lag, freeze, jumps, dropped, full, kb, copies}], one per phase and direction."""
    import analyze, relay
    rows, link, times = [], link_of(folder), relay.load(folder)[0]
    for r in relay.read(folder, slices=True):
        end = times[r['phase'] + 1][0]
        for way, sender, viewer in (('U', 'client1', 'host'), ('D', 'host', 'client1')):
            files = [f'{folder}/phase{r["phase"]}_{lane}_tel.csv' for lane in (sender, viewer)]
            try:
                a = analyze.analyze(*files)
            except Exception as e:                      # hardly any telemetry left: the session broke down
                a = {'error': repr(e)}
            a, stuck = moving(a)
            rows.append({'ctl': r['ctl'], 'link': link, 'way': way, 'frozen': a.get('frozen_moving_pct'), 'lag': a.get('lag_ms_p95'),
                         'freeze': a.get('freeze_max_ms'), 'jumps': a.get('jumps_gt3'), 'full': r['full_pct'][way], 'kb': r['kb_per_s'][way],
                         'copies': mean_copies(files[0]),
                         'dropped': 'error' in a or any(last_row(f) < end - DROPPED_MS for f in files) or a.get('avatar_missing_ms', 0) >= DROPPED_MS, 'error': a.get('error'), 'stuck': stuck})
    return rows


def moving(a):
    """analyze.py's result -> (it, False), or (it without the avatar's numbers, True) if the bot got stuck: that says nothing about the line."""
    if not any('barely moved' in w for w in a.get('warnings') or []):
        return a, False
    return {k: v for k, v in a.items() if k not in ('frozen_moving_pct', 'lag_ms_p95', 'freeze_max_ms')}, True


def last_row(tel):
    """ms of a telemetry's last row, 0 without any: a game that has left the mission writes no more."""
    with open(tel) as f:
        return max((float(l.split(',', 2)[1]) for l in f), default=0)


def failed(folder):
    """The FAIL lines of a run's own output; a word for a run without any or that didn't quit normally."""
    if not os.path.exists(f'{folder}/run.txt'):
        return ['no run.txt']
    with open(f'{folder}/run.txt') as f:
        text = f.read()
    return [l for l in text.splitlines() if l.startswith('FAIL')] + ([] if 'session and quit normal: True' in text else ['no normal quit'])


def mean_copies(tel):
    """How many copies link_fix sent of each packet, on average over its looks (C rows); None: a DLL without them, or link_fix off."""
    with open(tel) as f:
        v = [int(l.rsplit(',', 1)[1]) for l in f if l.startswith('C,')]
    return round(sum(v) / len(v), 1) if v else None


def median(rows, key):
    v = [r[key] for r in rows if r[key] is not None]
    return statistics.median(v) if v else None


def verdict(off, on):
    """off, on: the rows of one phase and direction -> 'no data' | 'runs missing' | 'off fails' | 'ok' | 'MISSED: ...'."""
    if not off or not on:
        return 'no data'
    if len(off) != len(on):
        return 'runs missing'
    if all(r.get('stuck') for r in off) or all(r.get('stuck') for r in on):
        return 'no data'
    frozen, lag, gone = median(off, 'frozen'), median(off, 'lag'), sum(r['dropped'] for r in off)
    if sum(r['dropped'] for r in on) > gone:
        return 'MISSED: dropped'
    if gone == len(off) or frozen is None or lag is None or frozen > WORKS['frozen'] or lag > WORKS['lag']:
        return 'off fails'
    bad = []
    f, l = median(on, 'frozen'), median(on, 'lag')
    if f is None or f > frozen + MORE_FROZEN:
        bad.append('frozen')
    if l is None or l > lag * MORE_LAG:
        bad.append('lag')
    return 'MISSED: ' + ', '.join(bad) if bad else 'ok'


def table(rows):
    """-> (lines, bar met: at least one phase was judged and none missed)."""
    lines, results = ['| line | way | link_fix | runs | copies | kB/s offered | full % | frozen % | lag p95 | longest freeze | verdict |', '|' + '---|' * 11], []
    for ctl, way in dict.fromkeys((r['ctl'], r['way']) for r in rows):
        of = {link: [r for r in rows if (r['ctl'], r['way'], r['link']) == (ctl, way, link)] for link in ('off', 'on')}
        v = verdict(of['off'], of['on'])
        results.append(v)
        for link in ('off', 'on'):
            show = lambda key: ' / '.join('gone' if r['dropped'] and r[key] is None else str(r[key]) for r in of[link])
            lines.append(f'| {ctl} | {way} | {link} | {len(of[link])} | ' + ' | '.join(show(k) for k in ('copies', 'kb', 'full', 'frozen', 'lag', 'freeze'))
                         + f' | {v if link == "on" else ""} |')
    judged = [v for v in results if v == 'ok' or v.startswith('MISSED')]
    return lines, bool(judged) and all(v in ('ok', 'off fails') for v in results)


if __name__ == '__main__':
    if len(sys.argv) in (4, 5) and sys.argv[1] == 'run' and sys.argv[2] in PLANS:
        if glob.glob(f'{sys.argv[3]}_[0-9]*'):
            sys.exit(f'FAIL {sys.argv[3]}_* exists')
        sys.exit(0 if run(sys.argv[2], sys.argv[3], *map(int, sys.argv[4:])) else 1)
    if len(sys.argv) < 3 or sys.argv[1] != 'table':
        sys.exit(__doc__)
    lines, met = table([r for folder in sys.argv[2:] for r in phases_of(folder)])
    print('\n'.join(lines))
    for folder in sys.argv[2:]:
        for l in failed(folder):
            print(f'{folder}: {l}')
            met = False
    print('bar met' if met else 'BAR NOT MET')
    sys.exit(0 if met else 1)
