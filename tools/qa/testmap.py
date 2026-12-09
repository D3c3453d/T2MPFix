"""Zone checks on the test FM: place the local player on every target in zones.json and judge telemetry L rows.

  python3 -I testmap.py <zones.json> [--lane host] [--zones H,D,...] [--mission 1] [--shots] [--lava]

The game must already be in the mission (lanes.py setup with FM=t2mpfix_test, launch, host_lobby, start). Each target:
`place x y z`, wait, then the L rows logged after the place command are checked against the target's expectation
(spec.EXPECT_KINDS). Falls (fall damage) and the exit (ends the mission) run last; lava targets only with --lava,
judged against the lane's damage_fix (T2MPFix.ini): lava kills with damage_fix=1, so run them in a game run of their
own, once with DAMAGE=0 and once with DAMAGE=1. Prints one line per target and writes results/testmap_<time>.json.
Exit 1 if any target fails. tools/qa/testmap.sh runs the whole check (offline tests, build check, the game runs).
"""
import argparse, json, math, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
lanes = None   # imported in main(): it needs T2_TEST_DIR, judge() doesn't (tools/testmap/test_testmap.py tests it)

WAIT = {'stand': 2500, 'fall': 4000, 'swim': 4000, 'ride': 20000, 'teleport': 4000, 'climb': 1000, 'gate': 1000,
        'lava': 6000, 'look': 1500, 'exit': 8000, 'end': 8000}
LAST = ('fall', 'exit', 'end')
CONTINUE = (311, 429)     # the debrief screen's Continue button (640x480 menu coordinates)
FROZEN_MS = 1500          # sim time unchanged this long = the mission ended (debrief or menu; L rows keep coming)
RIDE_LAND_MS = 1200       # a ride target counts as landed if the player is still up this long after the place


SYNC_S = 15             # how long to wait for a batch's telemetry to reach the file (see batch())
_batches = 0


def batch_lines(text, tok):
    """The telemetry lines of the batch marked `tok`: from its `qa cmd mark <tok>` row to its `qa status` row (both
    included), or None while that status row is not in the file yet. A last line without its newline is ignored:
    the file can end anywhere (64 KB buffer, flushed every 120 frames)."""
    lines = text[:text.rfind('\n') + 1].splitlines()
    start = next((i for i, l in enumerate(lines) if l.startswith('M,') and l.split(',', 3)[3] == f'qa cmd mark {tok}'),
                 None)
    if start is None:
        return None
    for i in range(start + 1, len(lines)):
        if lines[i].startswith('M,') and lines[i].split(',', 3)[3] == 'qa status':
            return lines[start:i + 1]
    return None


def batch(lane, cmds, tel):
    """Run the QA commands `cmds` (a list) on the lane and return the telemetry lines they produced.
    qa_status.txt appears as soon as the game has run the batch, but T2MPFix flushes T2MPFix_tel.csv only every 120
    frames: reading at once can miss the batch's last rows or, for a repeated command, find the previous batch's
    rows (session 5's platform-ride FAIL). So each batch starts with a unique mark and ends with `status`, and this
    waits until the status row is in the file."""
    global _batches
    _batches += 1
    tok = f'testmap {os.getpid()} {_batches}'
    lanes.qa(lane, '; '.join([f'cmd mark {tok}'] + cmds + ['status']))
    deadline = time.time() + SYNC_S
    while True:
        text = open(tel, errors='replace').read()
        got = batch_lines(text, tok)
        if got is not None:
            return got
        if time.time() > deadline:
            print(f'     telemetry: the batch\'s status row did not reach {tel} in {SYNC_S} s; judging what is there',
                  flush=True)
            lines = text[:text.rfind('\n') + 1].splitlines()
            k = next((i for i, l in enumerate(lines) if l.endswith(f',qa cmd mark {tok}')), len(lines))
            return lines[k:]
        time.sleep(0.2)


def rows_in(lines, marker=None, sim=False):
    """L rows (t, x, y, z[, sim]) after the last M row whose text is `marker` (None: from the start), up to the
    next 'qa status'."""
    start = -1
    if marker is not None:
        start = max((i for i, l in enumerate(lines) if l.startswith('M,') and l.split(',', 3)[3] == marker),
                    default=None)
        if start is None:
            return []
    out = []
    for l in lines[start + 1:]:
        f = l.split(',')
        if f[0] == 'M' and f[3] == 'qa status':
            break
        if f[0] == 'L' and len(f) >= 7:
            out.append((float(f[1]), float(f[4]), float(f[5]), float(f[6])) + ((int(f[2]),) if sim else ()))
    return out


def rows_after(tel, marker, sim=False):
    """rows_in() on the whole telemetry file (for interactive use; the file may lag, see batch())."""
    return rows_in(open(tel).read().splitlines(), marker, sim)


def frozen(rows):
    """True if the sim time (5th field) did not change over the last FROZEN_MS of the rows."""
    if not rows or rows[-1][0] - rows[0][0] < FROZEN_MS:
        return False
    tail = [r for r in rows if r[0] >= rows[-1][0] - FROZEN_MS]
    return len({r[4] for r in tail}) == 1


def ini_value(path, key):
    for line in open(path, errors='replace'):
        k, _, v = line.strip().partition('=')
        if k.strip() == key:
            return v.strip()
    return None


def judge(p, rows, log_before, log_after, damage_fix=None, after=None):
    """rows: L rows after the place; for exit/end, rows carry the sim time and `after` holds the rows after the
    Continue click on the debrief (None: no debrief, the mission did not end)."""
    if p['expect'] in ('exit', 'end'):
        if after is None:
            return False, 'the mission did not end (sim time still running: no debrief)'
        if not after:
            return False, 'debrief reached, but no L rows after Continue'
        running = not frozen(after)
        last = after[-1]
        if p['expect'] == 'end':
            return not running, ('debrief, then Continue: ' + ('a mission is still running' if running else
                                                               'no mission runs (the campaign ended)'))
        d = math.dist(last[1:4], p['next_start'])
        return running and d <= 1.0, (f'debrief, then Continue: {"a mission runs" if running else "no mission runs"}; '
                                      f'last ({last[1]:.2f}, {last[2]:.2f}, {last[3]:.2f}), {d:.2f} from the next '
                                      f'mission\'s start {p["next_start"]}')
    if not rows:
        return False, 'no L rows after the place command'
    x, y, z = p['pos']
    t0 = rows[0][0]
    settled = [r for r in rows if r[0] - t0 > 500] or rows[-1:]
    last = rows[-1]
    where = f'last ({last[1]:.2f}, {last[2]:.2f}, {last[3]:.2f})'
    e = p['expect']
    if e in ('stand', 'look'):
        dz = max(abs(r[3] - z) for r in settled)
        dxy = max(math.hypot(r[1] - x, r[2] - y) for r in settled)
        return dz <= 0.5 and dxy <= 0.5, f'{where}; max |dz| {dz:.2f}, max dxy {dxy:.2f}'
    if e == 'fall':
        return abs(last[3] - p['land_z']) <= 0.5, f'{where}; landed z {last[3]:.2f} (want {p["land_z"]})'
    if e == 'swim':
        return last[3] < p['surface_z'], f'{where}; z {last[3]:.2f} (water surface {p["surface_z"]})'
    if e == 'ride':
        # judged from landing (the place may drop the player onto the platform) until the player first drops below
        # retry_min_z (off the platform). The z check matters: a platform also shoves a player standing on the floor
        # along (Observed), which moves them without a ride
        on = []
        for r in rows:
            if r[0] - t0 < RIDE_LAND_MS:
                continue
            if r[3] < p['retry_min_z']:
                break
            on.append(r)
        if not on:
            return False, f'{where}; not on the platform after landing'
        span = max(max(r[i] for r in on) - min(r[i] for r in on) for i in (1, 2, 3))   # extent along x, y or z
        secs = (on[-1][0] - on[0][0]) / 1000
        return span >= p['min_move'], (f'{where}; moved {span:.2f} while on it for {secs:.1f} s after landing '
                                       f'(want >= {p["min_move"]})')
    if e == 'teleport':
        d = min(math.dist(r[1:], p['dest']) for r in rows)
        return d <= 2.0, f'{where}; came within {d:.2f} of the destination {p["dest"]}'
    if e == 'climb':
        top = max(r[3] for r in rows)
        if p['rise'] == 0:
            return last[3] - z < 0.5, f'{where}; highest z {top:.2f}; must not climb'
        got = (top if p.get('peak') else last[3]) - z
        return got >= p['rise'], f'{where}; rose {got:.2f} (highest {top:.2f}; want >= {p["rise"]})'
    if e == 'gate':
        ax, at = p['axis'], p['at']
        vals = [r[1 + ax] for r in rows]
        start = vals[0]
        reach = min(vals) if at < start else max(vals)
        crossed = reach <= at if at < start else reach >= at
        return crossed == p['cross'], (f'{where}; reached {"xy"[ax]} {reach:.2f}, gate {at} '
                                       f'({"crossed" if crossed else "not crossed"}, want {"cross" if p["cross"] else "stay short"})')
    if e == 'lava':
        # T2MPFix.log names only the first 3 applications per process: a count > 0 is enough
        n = log_after.count('local-only damage to obj') - log_before.count('local-only damage to obj')
        inside = last[3] < p['surface_z']
        ok = inside and (n > 0 if damage_fix == '1' else n == 0 and damage_fix == '0')
        return ok, (f'{where} ({"in" if inside else "NOT in"} the lava); local-only damage lines +{n} with '
                    f'damage_fix={damage_fix} (want {"> 0" if damage_fix == "1" else "0"})')
    return False, f'unknown expectation {e}'


def main():
    global lanes
    import lanes
    ap = argparse.ArgumentParser()
    ap.add_argument('zones_json')
    ap.add_argument('--lane', default='host')
    ap.add_argument('--zones')
    ap.add_argument('--mission', default='1')
    ap.add_argument('--shots', action='store_true')
    ap.add_argument('--lava', action='store_true', help='run only the lava targets')
    a = ap.parse_args()
    zones = json.load(open(a.zones_json))[a.mission]
    keep = set(a.zones.split(',')) if a.zones else None
    tel = f'{lanes.TEST}/{a.lane}/T2MPFix_tel.csv'
    log = f'{lanes.TEST}/{a.lane}/T2MPFix.log'
    results, fails = [], 0
    lanes.park_cursor()   # a pointer over the game window turns the player, which breaks walks and frob aim
    lanes.unfocus()
    todo = [(z, k, p) for z in zones if not keep or z['key'] in keep for k, p in enumerate(z['places'])
            if (p['expect'] == 'lava') == a.lava]
    todo.sort(key=lambda t: LAST.index(t[2]['expect']) + 1 if t[2]['expect'] in LAST else 0)   # stable
    for z, k, p in todo:
        results.append(run_one(a, z, k, p, tel, log))
        fails += not results[-1]['ok']
    os.makedirs(os.path.join(os.path.dirname(__file__), 'results'), exist_ok=True)
    out = os.path.join(os.path.dirname(__file__), 'results', time.strftime('testmap_%Y%m%d_%H%M%S.json'))
    json.dump(results, open(out, 'w'), indent=1)
    print(f'{len(results) - fails}/{len(results)} targets pass; {out}')
    sys.exit(1 if fails else 0)


def run_one(a, z, k, p, tel, log):
    x, y, zz = p['pos']
    cmd = f'place {x:g} {y:g} {zz:g}'
    pre = ['cmd bind crouch', 'wait 1200'] if p.get('crouch') else []
    post = ['cmd bind crouch', 'wait 1500'] if p.get('crouch') else []
    log_before = open(log, errors='replace').read()
    damage_fix = ini_value(f'{lanes.TEST}/{a.lane}/T2MPFix.ini', 'damage_fix')
    ends = p['expect'] in ('exit', 'end')
    after = None
    if 'retry_min_z' in p:
        # the platform position is unknown: probe with short places until the player is still up after RIDE_LAND_MS
        # (landed on it), then ride; the judge gets the probe's rows followed by the ride's
        for attempt in range(20):
            rows = rows_in(batch(a.lane, [cmd, f'wait {RIDE_LAND_MS + 100}'], tel), f'qa {cmd}')
            if rows and rows[-1][3] >= p['retry_min_z']:
                break
            print(f'     {z["key"]} attempt {attempt + 1}: not on the platform (z {rows[-1][3] if rows else "?"})',
                  flush=True)
        rows = rows + rows_in(batch(a.lane, ['cmd mark ride'] + p.get('steps', []) + [f'wait {WAIT[p["expect"]]}'],
                                    tel), 'qa cmd mark ride')
    else:
        rows = rows_in(batch(a.lane, pre + [cmd, 'wait 300'] + p.get('steps', []) + [f'wait {WAIT[p["expect"]]}'],
                             tel), f'qa {cmd}', sim=ends)
    if ends and frozen(rows):              # the debrief: Continue goes to the next mission or, after the last, the menu
        click = f'click {CONTINUE[0]} {CONTINUE[1]}'
        if a.shots:
            lanes.shot(a.lane, f'tm_{z["key"]}_{k}_debrief')
        lanes.unfocus()
        after = rows_in(batch(a.lane, [click, 'wait 10000'], tel), f'qa {click}', sim=True)
        lanes.unfocus()
    ok, why = judge(p, rows, log_before, open(log, errors='replace').read(), damage_fix, after)
    shot = None
    if a.shots:
        shot = f'tm_{z["key"]}_{k}'
        lanes.shot(a.lane, shot)
    if post:
        batch(a.lane, post, tel)
    print(f'{"PASS" if ok else "FAIL"} {z["key"]:3} {p["expect"]:8} {p["label"]}: {why}', flush=True)
    return {'zone': z['key'], 'label': p['label'], 'expect': p['expect'], 'pos': p['pos'], 'ok': ok, 'why': why,
            'shot': shot}


if __name__ == '__main__':
    main()
