#!/usr/bin/env python3
"""The game's real transport under loss: a session whose client reaches the host only through tools/win/relay.ps1, a UDP relay that
delays and drops packets. No netsim: what is measured is DirectPlay itself.

  relay.py run <out folder> <mode> <host bot> <client bot> "<secs> <ctl>" ["<secs> <ctl>"...]
      one session, host + client1; each phase applies <ctl> (relay.ps1: delay= jitter= loss= up= down= lone= lonedown= hole=1 rate= queue= bg=) for
      <secs>; "<secs> <ctl>; <QA command>; ..." first runs those in both games. Leaves host_tel.csv, client1_tel.csv, both logs and relay.csv in the folder (a new one). Exit 1 if the session didn't
      start, a quit wasn't normal, or relay.csv shows that the phases didn't run as asked (problems()).
  relay.py read <folder> [--slices]
      per phase of >= 20 s (its first 4 s left out: the link just changed), client1's side as the sender: what became of its
      heartbeats and packets, as JSON lines (read()); --slices also writes <folder>/phase<n>_{client1,host}_tel.csv for analyze.py.
      A run_ab.sh folder with NETSIM (client1 moving) gives one line with the same figures for the heartbeats: netsim against relay.

DirectPlay binds port 5198 on each of the PC's addresses and not on 127.0.0.1, so the relay takes port 5298 of one of them; client1
joins that address (hostaddr_default in its dark_net.cfg and cam.cfg, put back afterwards) on that port (QA command "port")."""
import bisect, json, os, re, shutil, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lanes

PORT = 5298
HEADERS = 28            # bytes of IP and UDP header, which a line carries too (relay.ps1 counts them in rate=)
DIR = f'{lanes.TEST}/relay'
WIN = f'{lanes.WIN_TEST}\\relay'
CFGS = ('dark_net.cfg', 'cam.cfg')


def ctl(text):
    with open(f'{DIR}/ctl.tmp', 'w') as f:
        f.write(text + '\n')
    os.replace(f'{DIR}/ctl.tmp', f'{DIR}/ctl.txt')


def own_address():
    """An IPv4 address of this PC that DirectPlay will listen on; a virtual switch's rather than the LAN's, if there is one."""
    out = subprocess.run(['powershell.exe', '-NoProfile', '-Command', "Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred | "
                          "Where-Object { $_.IPAddress -ne '127.0.0.1' } | Sort-Object { $_.InterfaceAlias -notlike 'vEthernet*' } | "
                          "Select-Object -ExpandProperty IPAddress"], capture_output=True, text=True).stdout.split()
    if not out:
        sys.exit('FAIL no IPv4 address but 127.0.0.1')
    return out[0]


def lobby_ctl(plan):
    """The link while the players meet: the first phase's delay and jitter, no loss and no limit: a round trip that begins at 0 would be a link no one has."""
    return ' '.join([w for w in plan[0][1].split() if w.split('=')[0] in ('delay', 'jitter')] + ['lobby=1'])


def start_relay(secs, addr, first='delay=0'):
    os.makedirs(DIR, exist_ok=True)
    shutil.copy(f'{lanes.ROOT}/tools/win/relay.ps1', f'{DIR}/relay.ps1')
    if os.path.exists(f'{DIR}/log.csv'):
        os.remove(f'{DIR}/log.csv')
    ctl(first)
    p = subprocess.Popen(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', f'{WIN}\\relay.ps1', '-Ctl', f'{WIN}\\ctl.txt',
                          '-Log', f'{WIN}\\log.csv', '-Addr', addr, '-Port', str(PORT), '-MaxSecs', str(int(secs))],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for _ in range(60):
        if os.path.exists(f'{DIR}/log.csv'):
            return p
        if p.poll() is not None:
            break
        time.sleep(0.5)
    p.kill()
    sys.exit(f'FAIL the relay did not start: {p.communicate()[0]}')


def join_address(addr):
    """Set client1's default host address; -> the files' old bytes by path (all of them read before one is written)."""
    old, new = {}, {}
    for name in CFGS:
        path = f'{lanes.TEST}/client1/{name}'
        with open(path, 'rb') as f:
            old[path] = f.read()
        new[path], n = re.subn(rb'(?m)^hostaddr_default [^\r\n]*', b'hostaddr_default ' + addr.encode(), old[path])
        if name == 'dark_net.cfg' and n != 1:
            raise ValueError(f'{path}: {n} hostaddr_default lines')
    try:
        write_files(new)
    except OSError:
        write_files(old)
        raise
    return old


def write_files(texts):
    for path, text in texts.items():
        with open(path, 'wb') as f:
            f.write(text)


def problems(text, plan):
    """What a run's relay.csv lacks to count: the relay's own end, each phase's settings, packets, and drops where they were asked for."""
    lines = text.splitlines()
    bad = [] if lines and lines[-1] == '# end' else ['the relay did not end by itself']
    if sum(not l.startswith('#') for l in lines) < 100:
        bad.append('fewer than 100 packets went through the relay')
    at = [i for i, l in enumerate(lines) if l.startswith('# ctl ')] + [len(lines)]
    seen = [(dict(re.findall(r'\[(\w+), ([\d.]+)\]', lines[i])), lines[i:j]) for i, j in zip(at, at[1:])]
    seen.insert(0, ({'delay': '0'}, lines[:at[0]]))
    k = 0
    for _, ctl_text in plan:
        want = {w.split('=')[0]: float(w.split('=')[1]) for w in ctl_text.split()}
        while k < len(seen) and {a: float(b) for a, b in seen[k][0].items()} != want:
            k += 1
        if k == len(seen):
            bad.append(f'phase "{ctl_text}" never began')
            break
        rows = [l.split(',') for l in seen[k][1] if not l.startswith('#')]
        if any(want.get(key, 0) > 0 for key in ('loss', 'up', 'down', 'lone', 'lonedown', 'hole')) and not {r[2] for r in rows} - {'pass', 'full'}:
            bad.append(f'phase "{ctl_text}" dropped nothing')
        rate = {'U': want.get('rateup', want.get('rate', 0)), 'D': want.get('ratedown', want.get('rate', 0))}
        least = want.get('delay', 0) - want.get('jitter', 0)
        if any(r[2] == 'pass' and rate[r[1]] and float(r[3]) - float(r[0]) < least + (int(r[4]) + HEADERS) * 1000 / rate[r[1]] - 1 for r in rows):
            bad.append(f'phase "{ctl_text}": the line let a packet through too early')
        for way in 'UD':
            ins = [float(r[0]) for r in rows if r[1] == way]
            most = rate[way] * (ins[-1] - ins[0] + want.get('queue', 200) + 2000) / 1000 if ins else 0        # 2 s: the last one's own time at the slowest rates
            if rate[way] and sum(int(r[4]) + HEADERS for r in rows if r[1] == way and r[2] == 'pass') > most:
                bad.append(f'phase "{ctl_text}": more went through than the line holds ({way})')
        others = [l.split() for l in seen[k][1] if l.startswith('# bg ')]
        for way, at_ in (('U', 4), ('D', 7)):
            asked = want.get('bgup' if way == 'U' else 'bgdown', want.get('bg', 0))
            if asked and (len(others) < 2 or (float(others[-1][at_]) - float(others[0][at_])) * 1200e3 / max(1, float(others[-1][2]) - float(others[0][2])) < 0.8 * asked):
                bad.append(f'phase "{ctl_text}": the other traffic was missing ({way})')
    return bad


def session(mode, bots, plan, qa_cmds):
    """Launch, join through the relay, run the phases (qa_cmds: each one's QA commands), quit. True if all of it went well."""
    if not lanes.launch('host', 'client1') or lanes.check_ran(mode, *bots) is False:
        return False
    lanes.park_cursor()
    lanes.host_lobby('host')
    lanes.qa('client1', f'port {PORT}')
    lanes.join('client1')
    time.sleep(2)
    lanes.start('host')
    if lanes.wait_ingame('host', 'client1', '60') is False:
        return False
    for (secs, text), cmds in zip(plan, qa_cmds):
        ctl(text)
        for lane in ('client1', 'host') if cmds else ():
            if lanes.qa(lane, cmds) is None:
                return False
        time.sleep(secs)
    ctl('delay=0')
    time.sleep(3)
    return lanes.quit_games('client1', 'host')


def run(out, mode, host_bot, client_bot, *phases):
    phases, qa_cmds = zip(*[(p.split(';', 1) + [''])[:2] for p in phases])
    plan = [(float(p.split()[0]), ' '.join(p.split()[1:])) for p in phases]
    if os.path.exists(f'{out}/relay.csv'):
        sys.exit(f'FAIL {out} holds a run already')
    os.makedirs(out, exist_ok=True)
    bots = [f'host:{host_bot}', f'client1:{client_bot}']
    if not lanes.kill():
        return False
    lanes.setup(mode, *bots)
    addr = own_address()
    relay = start_relay(sum(s for s, _ in plan) + 300, addr, lobby_ctl(plan))
    ok, old = False, {}
    try:
        old = join_address(addr)
        ok = session(mode, bots, plan, qa_cmds)
    finally:
        try:
            ctl('quit=1')
            relay.wait(15)
        except (OSError, subprocess.TimeoutExpired):
            relay.kill()
        try:
            ok = lanes.kill() and ok
        finally:
            write_files(old)                # after the game: it rewrites cam.cfg
        for lane in ('host', 'client1'):
            for name, to in (('T2MPFix_tel.csv', 'tel.csv'), ('T2MPFix.log', 'T2MPFix.log')):
                src = f'{lanes.TEST}/{lane}/{name}'
                if os.path.exists(src):
                    shutil.copy(src, f'{out}/{lane}_{to}')
        if os.path.exists(f'{DIR}/log.csv'):
            shutil.copy(f'{DIR}/log.csv', f'{out}/relay.csv')
    with open(f'{out}/relay.csv') as f:
        bad = problems(f.read(), plan)
    for b in bad:
        print(f'FAIL {b}')
    print(f'session and quit normal: {ok}')
    return ok and not bad


# ---------- reading a run ----------

def parse_packet(hexa):
    """A DirectPlay 8 packet ([MC-DPL8R] 2.2) -> dict: data (carries messages), reliable, retry, seq, ack (the next seq its sender
    expects), got (seqs after ack that arrived all the same: the SACK mask), dropped (seqs before seq that are given up: the send mask).
    ack is None in a control packet that acknowledges nothing."""
    b = bytes.fromhex(hexa)
    p = {'data': False, 'reliable': False, 'retry': False, 'seq': None, 'ack': None, 'got': [], 'dropped': []}
    if len(b) >= 4 and b[0] & 1 and not b[0] & 0x80:            # PACKET_COMMAND_DATA
        p.update(data=True, reliable=bool(b[0] & 2), retry=bool(b[1] & 1), seq=b[2], ack=b[3])
        flags, at = b[1] >> 4, 4
    elif len(b) >= 12 and b[0] & 0x80 and b[1] == 6:            # FRAME_EXOPCODE_SACK; b[4] = the next seq it will send
        p.update(seq=b[4], ack=b[5])
        flags, at = b[2] >> 1, 12
    else:
        return p
    masks = []
    for bit in range(4):
        masks.append(int.from_bytes(b[at:at + 4], 'little') if flags >> bit & 1 else 0)
        at += 4 * (flags >> bit & 1)
    got, dropped = masks[0] | masks[1] << 32, masks[2] | masks[3] << 32
    p['got'] = [(p['ack'] + 1 + i) & 0xff for i in range(64) if got >> i & 1]
    p['dropped'] = [(p['seq'] - 1 - i) & 0xff for i in range(64) if dropped >> i & 1]
    return p


def rows_of(path, letter):
    with open(path) as f:
        return [l.rstrip('\n').split(',') for l in f if l.startswith(letter + ',')]


def load(folder):
    """-> phases [(start ms, ctl)], packets [(ms in, U|D, fate, ms out, bytes, hex)]; a phase ends where the next one starts."""
    phases, packets = [], []
    with open(f'{folder}/relay.csv') as f:
        for l in f:
            if l.startswith('# ctl '):
                w = l.split(None, 3)
                phases.append((float(w[2]), ' '.join(f'{k}={v}' for k, v in re.findall(r'\[(\w+), ([\d.]+)\]', w[3]))))
            elif not l.startswith('#'):
                w = l.strip().split(',')
                packets.append((float(w[0]), w[1], w[2], float(w[3]), int(w[4]), w[5]))
    if packets:
        phases.insert(0, (packets[0][0], 'delay=0'))
        phases.append((packets[-1][0], 'end'))
    return phases, packets


def pct(v, p):
    v = sorted(v)
    return round(v[min(len(v) - 1, int(p * len(v)))], 1) if v else None


def spread(v):
    return {'n': len(v), 'p50': pct(v, .5), 'p95': pct(v, .95), 'max': round(max(v), 1) if v else None}


COPY_WITHIN = 230       # ms: link_fix's last copy leaves 120 ms after its packet, at most 100 late
REPEAT_WITHIN = 150     # ms: the same for a repeat's copies: DirectPlay's own repeats are > 150 ms apart


def copies_of(packets):
    """link_fix's copies: the indices in packets of data packets that are byte for byte one the same side sent shortly before."""
    first, found = {}, set()
    for i, (t, way, _, _, _, h) in enumerate(packets):
        p = parse_packet(h)
        if p['data']:
            if t - first.get((way, h), -1e9) <= (REPEAT_WITHIN if p['retry'] else COPY_WITHIN):
                found.add(i)
            else:
                first[way, h] = t
    return found


def window_and_repair(packets):
    """The client's data packets as its DirectPlay saw them -> [(ms, span: packets from the oldest unacknowledged one to this new one)],
    [(ms, ms sent -> acknowledged)], [(ms lost, reliable, 'copy' | 'repeat' | 'give up', ms until then)]; 'copy': one of link_fix's got through."""
    copies = copies_of(packets)
    events = sorted([(t, 0, 'copy' if i in copies and fate == 'pass' else 'copy lost' if i in copies else fate, h)
                     for i, (t, way, fate, _, _, h) in enumerate(packets) if way == 'U']
                    + [(out, 1, fate, h) for _, way, fate, out, _, h in packets if way == 'D' and fate == 'pass'], key=lambda e: e[:2])
    oldest, sent, lost, spans, acked, repaired = None, {}, {}, [], [], []      # sent: seq -> ms, None once it was lost
    for t, incoming, fate, h in events:
        p = parse_packet(h)
        if incoming:
            if p['ack'] is None or oldest is None:
                continue
            done = [s for s in sent if 0 < (p['ack'] - s) & 0xff < 128 or s in p['got']]
            for s in done:
                at = sent.pop(s)
                if at is not None:
                    acked.append((t, t - at))
            if (p['ack'] - oldest) & 0xff < 128:
                oldest = p['ack']
            continue
        if fate == 'copy' and p['seq'] in lost:
            repaired.append((*lost.pop(p['seq']), 'copy', t))
        if fate.startswith('copy'):
            continue
        for s in p['dropped']:
            if s in lost:
                repaired.append((*lost.pop(s), 'give up', t))
        if not p['data']:
            continue
        s = p['seq']
        if p['retry']:
            if s in lost:
                repaired.append((*lost.pop(s), 'repeat', t))
            continue
        oldest = s if oldest is None else oldest
        lost.pop(s, None)                       # 256 packets on, the same number again
        sent[s] = t
        spans.append((t, ((s - oldest) & 0xff) + 1))
        if fate != 'pass':
            sent[s], lost[s] = None, (t, p['reliable'])
    return spans, acked, [(t0, rel, how, t1 - t0) for t0, rel, how, t1 in repaired]


def steady(sends, a, b, most=100):
    """Did the client send all along from a to b (ms), never more than `most` ms apart? Else a gap at the host is the player's rest."""
    i, j = bisect.bisect_right(sends, a) - 1, bisect.bisect_left(sends, b)
    return i >= 0 and j < len(sends) and all(y - x <= most for x, y in zip(sends[i:j + 1], sends[i + 1:j + 1]))


def heartbeats(sent, here, lost_at, delay, t0, end, lag=0):
    """What became of the client's heartbeats from t0 to end (ms), as read() describes them. sent, here: [(ms, seq)] of the client's S
    and the host's H rows; lost_at: when packets of the client's were lost; delay: the link's, one way; lag: a
    heartbeat's way from its send to where the losses happen."""
    times, sends, when = [t for t, _ in here], [t for t, _ in sent], {}
    for t, seq in sent:
        when.setdefault(seq, t)                             # (a run is shorter than 65536 heartbeats)
    hbs = [s for s in sent if t0 <= s[0] < end - 4000]
    deliver = []
    for t, seq in hbs:
        hit = next((i for i in range(bisect.bisect_left(times, t), len(here)) if (here[i][1] - seq) & 0xffff < 0x8000), None)
        if hit is not None:
            deliver.append(times[hit] - t)
    rows = [t for t in times if t0 <= t < end]
    gaps = [b - a for a, b in zip(rows, rows[1:]) if steady(sends, a - delay, b - delay)]
    after, fresh, usual = [], [], (pct(deliver, .5) or 0) + 50
    for at in lost_at:
        i = bisect.bisect_right(sends, at - lag)            # the first heartbeat sent after the drop
        if not t0 <= at < end or i == len(sent):
            continue
        newer = [(t, seq) for t, seq in here[bisect.bisect_right(times, at):] if (seq - sent[i][1]) & 0xffff < 0x8000]
        if newer:
            after.append(newer[0][0] - at)
        t = next((t for t, seq in newer if t - when.get(seq, -1e9) <= usual), None)
        if t is not None:
            fresh.append(t - at)
    return {'hb_per_s': round(len(hbs) / (end - 4000 - t0) * 1000, 1), 'deliver_ms': spread(deliver), 'hb_gap_ms': spread(gaps),
            'after_loss_ms': spread(after), 'fresh_ms': spread(fresh)}


def read_netsim(folder):
    """The same for a run_ab.sh folder with NETSIM (client1 moving, no relay): one dict, its losses from the netsim's P rows. The heartbeats
    reach the netsim through the real localhost link, ~17 ms after their send."""
    with open(f'{folder}/host_T2MPFix.log') as f:
        m = re.search(r'\] (netsim: delay (\d+) ms.*)', f.read())
    sent, here = ([(float(r[1]), int(r[4])) for r in rows_of(f'{folder}/{name}_tel.csv', letter)] for name, letter in (('client1', 'S'), ('host', 'H')))
    if not m or not sent or not here:
        sys.exit(f'FAIL {folder}: neither a relay run (relay.csv) nor a netsim run')
    begin, end = sent[0][0], sent[-1][0]
    lost_at = [float(r[1]) for r in rows_of(f'{folder}/host_tel.csv', 'P')]
    when = {seq: t for t, seq in reversed(sent)}
    way = [float(r[1]) - float(r[8]) - when[int(r[4])] for r in rows_of(f'{folder}/host_tel.csv', 'D') if len(r) > 8 and int(r[4]) in when]
    return {'ctl': m[1], 'seconds': round((end - begin) / 1000), **heartbeats(sent, here, lost_at, float(m[2]), begin + 4000, end, pct([w for w in way if w >= 0], .5) or 0)}


def read(folder, slices=False):
    """One dict per phase: hb_per_s, packets_per_s and copies_per_s (client1's data packets, link_fix's copies of them), lost_pct (without the copies, nor what a full line dropped);
    full_pct (dropped by the full queue of rate=, of all packets each way, copies too), kb_per_s (offered to the line, headers included); deliver_ms (a heartbeat's send -> the host's first H row with
    it or a later one), hb_gap_ms (between H rows while the client kept sending: steady()), after_loss_ms (a dropped data packet -> the first H
    row with a heartbeat sent after the drop), fresh_ms (-> the first of those that is no older than usual: the phase's median + 50),
    span (packets in flight, how often), ack_ms, copy_ms, repeat_ms and
    give_up_ms (a lost packet -> its first copy that gets through, its repetition, or the word that it won't come)."""
    if not os.path.exists(f'{folder}/relay.csv'):
        return [read_netsim(folder)]
    phases, packets = load(folder)
    spans, acked, repaired = window_and_repair(packets)
    copies = copies_of(packets)
    sent = [(float(r[1]), int(r[4])) for r in rows_of(f'{folder}/client1_tel.csv', 'S')]
    here = [(float(r[1]), int(r[4])) for r in rows_of(f'{folder}/host_tel.csv', 'H')]
    res = []
    for n, ((begin, ctl_text), (end, _)) in enumerate(zip(phases, phases[1:])):
        if end - begin < 20000 or 'quit' in ctl_text or 'lobby' in ctl_text:
            continue
        t0 = begin + 4000
        inside = lambda t: t0 <= t < end
        delay = float((re.search(r'\bdelay=([\d.]+)', ctl_text) or [0, 0])[1])
        mine = [(i, p) for i, p in enumerate(packets) if p[1] == 'U' and inside(p[0])]
        copied, mine = sum(i in copies for i, _ in mine), [p for i, p in mine if i not in copies]
        data = [p for p in mine if parse_packet(p[5])['data']]
        ways = {w: [p for p in packets if p[1] == w and inside(p[0])] for w in 'UD'}
        hb = heartbeats(sent, here, [p[0] for p in data if p[2] != 'pass'], delay, t0, end)
        flight = [s for t, s in spans if inside(t)]
        res.append({'phase': n, 'ctl': ctl_text, 'seconds': round((end - begin) / 1000), 'hb_per_s': hb['hb_per_s'],
                    'packets_per_s': round(len(data) / (end - t0) * 1000, 1), 'copies_per_s': round(copied / (end - t0) * 1000, 1),
                    'lost_pct': round(100 * sum(p[2] not in ('pass', 'full') for p in mine) / max(1, len(mine)), 1),
                    'full_pct': {w: round(100 * sum(p[2] == 'full' for p in v) / max(1, len(v)), 1) for w, v in ways.items()},
                    'kb_per_s': {w: round(sum(p[4] + HEADERS for p in v) / (end - t0), 2) for w, v in ways.items()},
                    **{k: hb[k] for k in ('deliver_ms', 'hb_gap_ms', 'after_loss_ms', 'fresh_ms')}, 'span': {s: flight.count(s) for s in sorted(set(flight))},
                    'ack_ms': spread([ms for t, ms in acked if inside(t)]),
                    'copy_ms': spread([ms for t, _, how, ms in repaired if inside(t) and how == 'copy']),
                    'repeat_ms': spread([ms for t, _, how, ms in repaired if inside(t) and how == 'repeat']),
                    'give_up_ms': spread([ms for t, _, how, ms in repaired if inside(t) and how == 'give up'])})
        if slices:
            for lane in ('client1', 'host'):
                with open(f'{folder}/{lane}_tel.csv') as f, open(f'{folder}/phase{n}_{lane}_tel.csv', 'w') as g:
                    for l in f:
                        w = l.split(',', 2)
                        if len(w) == 3 and w[1].replace('.', '', 1).isdigit() and inside(float(w[1])):
                            g.write(l)
    return res


if __name__ == '__main__':
    if len(sys.argv) in (3, 4) and sys.argv[1] == 'read' and sys.argv[3:] in ([], ['--slices']):
        for r in read(sys.argv[2], slices=len(sys.argv) == 4):
            print(json.dumps(r))
        sys.exit(0)
    if len(sys.argv) < 7 or sys.argv[1] != 'run':
        sys.exit(__doc__)
    sys.exit(0 if run(*sys.argv[2:]) else 1)
