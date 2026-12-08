"""Zone checks on the test FM: place the local player on every target in zones.json and judge telemetry L rows.

  python3 -I testmap.py <zones.json> [--lane host] [--zones H,D,...] [--mission 1] [--shots] [--lava]

The game must already be in the mission (testmap.sh does setup/launch/start). Each target: `place x y z`, wait, then
the L rows logged after the place command are checked against the target's expectation (spec.EXPECT_KINDS).
Falls (fall damage) and the exit (ends the mission) run last; lava targets only with --lava (lava kills with
damage_fix=1, so testmap.sh runs them in their own session). Prints one line per target and writes
results/testmap_<time>.json. Exit 1 if any target fails.
"""
import argparse, json, math, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lanes   # noqa: E402

WAIT = {'stand': 2500, 'fall': 4000, 'swim': 4000, 'ride': 15000, 'teleport': 4000, 'climb': 1000, 'gate': 1000,
        'lava': 6000, 'look': 1500, 'exit': 8000}
LAST = ('fall', 'exit')


def rows_after(tel, marker):
    """L rows (t, x, y, z) after the last M row whose text is `marker`, up to the next 'qa status'."""
    lines = open(tel).read().splitlines()
    start = max((i for i, l in enumerate(lines) if l.startswith('M,') and l.split(',', 3)[3] == marker), default=None)
    if start is None:
        return []
    out = []
    for l in lines[start + 1:]:
        f = l.split(',')
        if f[0] == 'M' and f[3] == 'qa status':
            break
        if f[0] == 'L':
            out.append((float(f[1]), float(f[4]), float(f[5]), float(f[6])))
    return out


def judge(p, rows, log_before, log_after):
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
        span = max(math.dist(a[1:], b[1:]) for a in (rows[0], rows[len(rows) // 2]) for b in rows)
        return span >= p['min_move'], f'{where}; moved up to {span:.2f} (want >= {p["min_move"]})'
    if e == 'teleport':
        d = math.dist(last[1:], p['dest'])
        return d <= 2.0, f'{where}; {d:.2f} from the destination {p["dest"]}'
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
        n = log_after.count('local-only damage') - log_before.count('local-only damage')
        return True, f'{where}; local-only damage lines +{n} (judged by testmap.sh against DAMAGE)'
    if e == 'exit':
        d = math.dist(last[1:], p['next_start'])
        return d <= 1.0, f'{where}; {d:.2f} from the next mission\'s start {p["next_start"]}'
    return False, f'unknown expectation {e}'


def main():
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
    for attempt in range(8 if 'retry_min_z' in p else 1):
        lanes.qa(a.lane, '; '.join(pre + [cmd, 'wait 300'] + p.get('steps', []) + [f'wait {WAIT[p["expect"]]}', 'status']))
        rows = rows_after(tel, f'qa {cmd}')
        if 'retry_min_z' not in p:
            break
        early = [r for r in rows if r[0] - rows[0][0] < 1200] if rows else []
        if early and early[-1][3] >= p['retry_min_z']:   # still up after 1.2 s: it landed on the platform
            break
        print(f'     {z["key"]} attempt {attempt + 1}: not on the platform (z {early[-1][3] if early else "?"}), retrying',
              flush=True)
    ok, why = judge(p, rows, log_before, open(log, errors='replace').read())
    shot = None
    if a.shots:
        shot = f'tm_{z["key"]}_{k}'
        lanes.shot(a.lane, shot)
    if post:
        lanes.qa(a.lane, '; '.join(post + ['status']))
    print(f'{"PASS" if ok else "FAIL"} {z["key"]:3} {p["expect"]:8} {p["label"]}: {why}', flush=True)
    return {'zone': z['key'], 'label': p['label'], 'expect': p['expect'], 'pos': p['pos'], 'ok': ok, 'why': why,
            'shot': shot}


if __name__ == '__main__':
    main()
