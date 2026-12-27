"""Drive Thief2MP test lanes on the Windows desktop from WSL.

  python3 -I lanes.py setup <stock|fixed> host:idle client1:walker   copy DLL, ini, bots; clear telemetry
                                                                     (env MAXP=max_players, DAMAGE=damage_fix, STEER=steer_fix, LINK=link_fix, NETSIM, NET_REORDER,
                                                                      FM=<name>: install that FM and start it, see fm_config)
  python3 -I lanes.py launch host client1                            start the games, place windows
  python3 -I lanes.py qa <lane> "<cmd>; <cmd>; ..."                  queue QA commands (see mod/src/qa.c)
  python3 -I lanes.py shot <lane> [name]                             screen capture of that window
  python3 -I lanes.py wait_ingame <lane>... [timeout_s]              until every lane has a local player
  python3 -I lanes.py start_session host client1...                 host a game, clients join, start mission 1
                                                                     (the same in steps: host_lobby host, join client1..., start host)
  python3 -I lanes.py check_unlocked                                 fail if the Windows session is locked
  python3 -I lanes.py quit_games client1 host                        quit normally (cmd quit_game), report the exit line
  python3 -I lanes.py kill                                           stop the games started from the lanes
  python3 -I lanes.py meta host client1 [out.json]                   lane, mode, ini, netsim, DLL and FM SHA-256 (JSON)
  python3 -I lanes.py check_ran fixed host:idle client1:walker       after launch, with setup's arguments and env: each
                                                                     lane's ini, DLL hash and log (active fixes, hooks,
                                                                     netsim) are what was asked
  python3 -I lanes.py parse_netsim 150,75,10 [reorder]               exit 1 unless NETSIM is delay,jitter,loss[,seed]
                                                                     (and NET_REORDER 0, 1 or empty; 1 needs NETSIM)
  python3 -I lanes.py check_modes stock fixed                        exit 1 unless every setup mode is known and given once
  python3 -I lanes.py crashes <marker file>                          crash dumps in results/ newer than the marker

Every command exits 1 when it returns False or meets a bad argument. setup first moves each lane's evidence of the previous run (T2MPFix.log, T2MPFix_tel.csv, crash.dmp, qa_status.txt)
into tools/qa/results/lanes/<time>_<lane>/ with a meta.json (see meta()), so no attempt's evidence is lost; KEEP=0
deletes it instead, as before.
"""
import glob, hashlib, json, os, re, shutil, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEST = os.environ.get('T2_TEST_DIR')   # Windows folder with the lanes, as a WSL path
if not TEST:
    sys.exit('set T2_TEST_DIR to the Windows folder that holds the test lanes, as a WSL path')
try:
    WIN_TEST = subprocess.run(['wslpath', '-w', TEST], capture_output=True, text=True).stdout.strip()
except OSError:                            # not WSL (the offline tests in CI): only the file helpers work
    WIN_TEST = ''
INTEROP_DIR = '/run/WSL'   # WSL's sockets, <pid>_interop
PLACE = {'host': (0, 0), 'client1': (1020, 0), 'client2': (0, 640), 'client3': (1020, 640)}
MODES = {'stock': (0, 0, 0), 'fixed': (1, 1, 1), 'send_only': (1, 0, 0), 'recv_only': (0, 1, 0), 'steer_only': (0, 0, 1)}  # send, recv, steer; link_fix: on in fixed alone


def ps(script, *args):
    return subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                           f'{WIN_TEST}\\{script}', *args], capture_output=True, text=True).stdout


def pid_of(lane):
    out = subprocess.run(['powershell.exe', '-NoProfile', '-Command',
                          f"Get-Process Thief2MP -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -like '*\\{lane}\\*' }} | "
                          "Select-Object -ExpandProperty Id"], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


def fm_config(d, name):
    """FM=<name>: copy <FM_DIR>/<name> (default FM_DIR: the workspace's local/testmap) to <lane>/FMs/<name> and switch
    cam_mod.ini to it (fm_path .\\FMs, fm <name>). Without FM: remove <lane>/FMs and comment both lines again, so the
    lane runs the stock campaign exactly as before."""
    ini = f'{d}/cam_mod.ini'
    with open(ini, 'rb') as f:
        lines = f.read().decode('latin-1').splitlines(keepends=True)
    out = []
    for line in lines:
        body, end = line.rstrip('\r\n'), line[len(line.rstrip('\r\n')):]
        if re.fullmatch(r';?fm_path \.\\FMs', body):
            body = 'fm_path .\\FMs' if name else ';fm_path .\\FMs'
        elif re.fullmatch(r';?fm [^ ;]+', body):
            body = f'fm {name}' if name else ';fm TheDarkMansion'
        out.append(body + end)
    if out != lines:
        with open(ini, 'wb') as f:
            f.write(''.join(out).encode('latin-1'))
    if os.path.isdir(f'{d}/FMs'):
        shutil.rmtree(f'{d}/FMs')
    if name:
        ws = os.environ.get('T2_WORKSPACE', os.path.dirname(os.path.dirname(ROOT)))
        src = os.path.join(os.environ.get('FM_DIR', f'{ws}/local/testmap'), name)
        if not os.path.isfile(f'{src}/miss1.mis'):
            sys.exit(f'FM={name}: no miss1.mis in {src} (build it with tools/testmap/build.sh)')
        shutil.copytree(src, f'{d}/FMs/{name}')


EVIDENCE = ('T2MPFix_tel.csv', 'T2MPFix.log', 'crash.dmp', 'qa_status.txt')
RESULTS = os.path.join(ROOT, 'tools', 'qa', 'results')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def tree_sha256(d):
    """One SHA-256 for a folder: over the sorted relative paths (with / separators) and each file's SHA-256."""
    h = hashlib.sha256()
    for top, dirs, files in sorted(os.walk(d)):
        dirs.sort()
        for fn in sorted(files):
            p = os.path.join(top, fn)
            h.update(f'{os.path.relpath(p, d).replace(os.sep, "/")}\0{sha256(p)}\n'.encode())
    return h.hexdigest()


def fm_sha256(d):
    """(hash, extra files) identifying an FM folder by the build's own files: the files its SHA256SUMS lists (build.sh
    writes it), each by its real content, plus SHA256SUMS itself. The game writes files into the lane's FM folder
    while it runs (session-2 check: two runs of one build gave two folder hashes), so files SHA256SUMS doesn't list
    are returned as extras, not hashed. Without SHA256SUMS: tree_sha256 of the whole folder, no extras."""
    sums = os.path.join(d, 'SHA256SUMS')
    if not os.path.isfile(sums):
        return tree_sha256(d), []
    listed = sorted({line.split(None, 1)[1].strip().removeprefix('./') for line in open(sums) if line.strip()})
    h = hashlib.sha256(f'SHA256SUMS\0{sha256(sums)}\n'.encode())
    for rel in listed:
        p = os.path.join(d, *rel.split('/'))
        h.update(f'{rel}\0{sha256(p) if os.path.isfile(p) else "missing"}\n'.encode())
    extra = sorted(os.path.relpath(os.path.join(top, fn), d).replace(os.sep, '/')
                   for top, _, files in os.walk(d) for fn in files)
    extra = [e for e in extra if e != 'SHA256SUMS' and e not in listed]
    return h.hexdigest(), extra


def read_ini(path):
    return read_ini_text(open(path, errors='replace').read()) if os.path.exists(path) else {}


def read_ini_text(text):
    out = {}
    for line in text.splitlines():
        k, eq, v = line.strip().partition('=')
        if eq and not k.startswith(('[', ';')):
            out[k.strip()] = v.strip()
    return out


def mode_of(ini):
    """The setup mode whose send/recv/steer/link flags the ini holds (link_fix: if it names it, older ones don't); 'custom' for another
    mix (e.g. STEER=0 on fixed)."""
    flags = tuple(int(ini.get(k, '0') or 0) for k in ('send_fix', 'recv_fix', 'steer_fix'))
    mode = next((m for m, f in MODES.items() if f == flags), 'custom')
    return mode if int(ini.get('link_fix', mode == 'fixed') or 0) == (mode == 'fixed') else 'custom'


def fm_active(d):
    """The FM name cam_mod.ini starts (an uncommented `fm <name>` line), or None."""
    ini = f'{d}/cam_mod.ini'
    if not os.path.exists(ini):
        return None
    for line in open(ini, encoding='latin-1'):
        m = re.fullmatch(r'fm ([^ ;]+)', line.strip())
        if m:
            return m.group(1)
    return None


def check_modes(*modes):
    """CLI, before any lane is touched: at least one setup mode, each known and only once (a repeated one would write both runs into
    one results folder). ValueError if not."""
    unknown, repeated = [m for m in modes if m not in MODES], sorted({m for m in modes if modes.count(m) > 1})
    if not modes or unknown or repeated:
        raise ValueError(f'modes {" ".join(modes) or "(none)"}: unknown {unknown}, repeated {repeated}; want {" ".join(MODES)}, each once')
    return True


def git_describe():
    try:
        return subprocess.run(['git', '-C', ROOT, 'describe', '--always', '--dirty'], capture_output=True,
                              text=True).stdout.strip() or None
    except OSError:
        return None


def lane_info(lane):
    """What the lane runs now: mode (from T2MPFix.ini), the ini keys, the DLL's SHA-256, the active FM and the
    fm_sha256() of its folder in the lane (with the extra files the game wrote there), the repo commit, the time."""
    d = f'{TEST}/{lane}'
    ini = read_ini(f'{d}/T2MPFix.ini')
    fm = fm_active(d)
    fm_dir = f'{d}/FMs/{fm}' if fm else None
    fm_hash, fm_extra = fm_sha256(fm_dir) if fm_dir and os.path.isdir(fm_dir) else (None, None)
    try:
        net = parse_netsim(','.join(ini[k] for k in ('net_delay_ms', 'net_jitter_ms', 'net_loss_pct', 'net_seed')))
    except (KeyError, ValueError):
        net = None
    return {'lane': lane, 'mode': mode_of(ini) if ini else None, 'ini': ini, 'netsim': net,
            'net_link': link_text(ini) if link_on(ini) else None,
            'net_reorder': bool(net) and ini.get('net_reorder') == '1',
            'dll_sha256': sha256(f'{d}/dinput.dll') if os.path.exists(f'{d}/dinput.dll') else None,
            'fm': fm, 'fm_sha256': fm_hash, 'fm_extra_files': fm_extra,
            'repo': git_describe(), 'time': time.strftime('%Y-%m-%d %H:%M:%S')}


def meta(*args):
    """CLI: {lane: lane_info(lane)} as JSON, written to the last argument if it ends in .json, else printed."""
    out_path = args[-1] if args and args[-1].endswith('.json') else None
    out = {lane: lane_info(lane) for lane in args if lane != out_path}
    text = json.dumps(out, indent=1)
    if out_path:
        with open(out_path, 'w') as f:
            f.write(text + '\n')
    else:
        print(text)
    return True


def keep_evidence(lane):
    """Move the lane's evidence of the last run into results/lanes/<time>_<lane>/ (with meta.json, written before
    setup changes the lane). Returns the folder, or None if there was nothing to keep."""
    d = f'{TEST}/{lane}'
    found = [fn for fn in EVIDENCE if os.path.exists(f'{d}/{fn}')]
    if not any(fn != 'qa_status.txt' for fn in found):
        return None
    stamp = time.strftime('%Y%m%d_%H%M%S', time.localtime(max(os.path.getmtime(f'{d}/{fn}') for fn in found)))
    dest = os.path.join(RESULTS, 'lanes', f'{stamp}_{lane}')
    k = 1
    while os.path.exists(dest):
        k += 1
        dest = os.path.join(RESULTS, 'lanes', f'{stamp}_{lane}_{k}')
    os.makedirs(dest)
    meta(lane, os.path.join(dest, 'meta.json'))   # before setup changes the lane
    for fn in found:
        shutil.move(f'{d}/{fn}', os.path.join(dest, fn))
    return dest


OUTAGE_MAX = 30000   # ms: analyze.py takes a delivery 60 s after the send for another message's (NET_LATE)
NET_PAUSE_MAX = 5000  # ms: the longest pause between two repeats (netsim.h)
NET_BASE = ('net_delay_ms', 'net_jitter_ms', 'net_loss_pct', 'net_seed')
NET_OUTAGES = {   # NETSIM's /<name>=a:b:c -> the DLL's ini keys (netsim.h net_cfg_t)
    'burst': ('net_burst_good_ms', 'net_burst_bad_ms', 'net_burst_loss_pct'),
    'stall': ('net_stall_every_ms', 'net_stall_min_ms', 'net_stall_max_ms'),
    'blackout': ('net_blackout_every_ms', 'net_blackout_ms'),
    'lone': ('net_lone_ms',)}


def parse_link(text):
    """One link of NETSIM, "delay_ms,jitter_ms,loss_pct[,seed][/burst=GOOD:BAD:LOSS][/stall=EVERY:MIN:MAX]
    [/blackout=EVERY:LENGTH][/lone=EVERY]" (ms; loss in %), -> {ini key: int}, the outages' keys only when asked for:
    burst: spells of LOSS % for BAD ms on average, every GOOD ms on average; stall: every EVERY ms nothing is delivered for
    MIN..MAX ms, then all at once; blackout: every EVERY ms nothing sent for LENGTH ms arrives; lone: every EVERY ms one
    packet is lost, as relay.py's lone= (netsim.h). ValueError if bad."""
    base, *outages = text.split('/')
    v = base.split(',')
    if len(v) not in (3, 4) or not all(re.fullmatch(r'\d{1,10}', x) for x in v):
        raise ValueError(f'NETSIM link {text!r}: want delay_ms,jitter_ms,loss_pct[,seed], whole numbers >= 0, no spaces')
    d, j, loss, seed = (list(map(int, v)) + [1])[:4]
    if d > 60000 or j > 60000 or loss > 100 or seed > SEED_MAX:
        raise ValueError(f'NETSIM link {text!r}: delay and jitter <= 60000 ms, loss <= 100 %, seed <= {SEED_MAX}')
    link = dict(zip(NET_BASE, (d, j, loss, seed)))
    for o in outages:
        name, _, vals = o.partition('=')
        keys, vals = NET_OUTAGES.get(name), vals.split(':')
        if not keys or keys[0] in link or len(vals) != len(keys) or not all(re.fullmatch(r'\d{1,7}', x) for x in vals):
            raise ValueError(f'NETSIM link {text!r}: want /burst=GOOD:BAD:LOSS, /stall=EVERY:MIN:MAX, /blackout=EVERY:LENGTH, /lone=EVERY, each once')
        vals = list(map(int, vals))
        if not (min(vals[:2]) > 0 and (name != 'burst' or 0 < vals[2] <= 100)
                and (name != 'stall' or vals[1] <= vals[2] < vals[0] and vals[2] <= OUTAGE_MAX)
                and (name != 'blackout' or vals[1] <= OUTAGE_MAX and vals[0] - vals[1] >= max(NET_PAUSE_MAX, 2 * d))):
            raise ValueError(f'NETSIM link {text!r}: /{o}: lengths > 0, LOSS 1..100, MIN <= MAX < EVERY, {NET_PAUSE_MAX} ms and a '
                             f'round trip (2 x delay) or more between blackouts (a repeat must find one), stalls and blackouts <= {OUTAGE_MAX} ms')
        link.update(zip(keys, vals))
    return link


def parse_links(net):
    """NETSIM "<link>[@<lane>=<link>]..." -> {None: every lane's link, lane: its own} (asymmetric links: each lane impairs what
    it receives, so @host= is the way from the clients to the host). A lane's link without a seed takes the first one's."""
    first, *own = net.split('@')
    links = {None: parse_link(first)}
    for o in own:
        lane, eq, text = o.partition('=')
        if not eq or not re.fullmatch(r'host|client[1-8]', lane) or lane in links:
            raise ValueError(f'NETSIM={net!r}: want @host=<link> or @client<1-8>=<link>, each once')
        links[lane] = parse_link(text)
        if text.split('/')[0].count(',') == 2:
            links[lane]['net_seed'] = links[None]['net_seed']
    return links


def link_on(link):
    """True if the ini keys (parse_link, or a read_ini dict) ask for any impairment."""
    n = {k: int(link.get(k, 0) or 0) for ks in (NET_BASE[:3], *NET_OUTAGES.values()) for k in ks}
    return (any(n[k] for k in NET_BASE[:3]) or (n['net_burst_good_ms'] > 0 and n['net_burst_bad_ms'] > 0 and n['net_burst_loss_pct'] > 0)
            or (n['net_stall_every_ms'] > 0 and n['net_stall_max_ms'] > 0 and n['net_stall_max_ms'] >= n['net_stall_min_ms'])
            or (n['net_blackout_every_ms'] > 0 and n['net_blackout_ms'] > 0) or n['net_lone_ms'] > 0)


def link_text(ini):
    """The netsim's settings as the DLL logs them (netsim.h net_describe)."""
    n = lambda k: int(ini.get(k, '1' if k == 'net_seed' else '0') or 0)
    text = (f'delay {n("net_delay_ms")} ms, jitter +-{n("net_jitter_ms")} ms, loss {n("net_loss_pct")}%, seed {n("net_seed")}, '
            + ('REORDERED (stress)' if n('net_reorder') else 'in order'))
    b, s, o = ([n(k) for k in NET_OUTAGES[name]] for name in ('burst', 'stall', 'blackout'))
    return (text + (f', burst {b[0]}/{b[1]} ms {b[2]}%' if all(b) else '')
            + (f', stall every {s[0]} ms {s[1]}..{s[2]} ms' if s[0] and s[2] and s[2] >= s[1] else '')
            + (f', blackout every {o[0]} ms {o[1]} ms' if all(o) else '') + (f', one lost every {n("net_lone_ms")} ms' if n('net_lone_ms') else ''))


def parse_netsim(net, reorder=None):
    """NETSIM (parse_links: "delay_ms,jitter_ms,loss_pct[,seed]", outages, a lane's own link) checked -> the first link's
    (delay, jitter, loss, seed), seed 1 by default; None if empty.
    reorder: NET_REORDER, checked too: 1 (the stress mode: messages overtake each other, which the game's transport
    doesn't do) needs a NETSIM; 0 or empty is in order.
    Anything else raises ValueError before a lane is touched: 1, 2 or 5+ fields, a field that isn't a whole number
    >= 0 (no spaces: the scripts pass NETSIM unquoted), delay or jitter > 60000 ms, loss > 100, seed > SEED_MAX (the
    DLL reads each with GetPrivateProfileInt into an int, main.c load_config; lane_seed adds to it)."""
    if reorder not in (None, '', '0', '1'):
        raise ValueError(f'NET_REORDER={reorder!r}: want 0 or 1')
    if not net:
        if reorder == '1':
            raise ValueError('NET_REORDER=1 without NETSIM')
        return None
    links = parse_links(net)
    if reorder == '1' and not any(map(link_on, links.values())):
        raise ValueError(f'NET_REORDER=1 with NETSIM={net!r}: no impairment, so netsim is off')
    if reorder == '1' and any('net_lone_ms' in link for link in links.values()):
        raise ValueError(f'NET_REORDER=1 with NETSIM={net!r}: the stress mode has no packets, so /lone= does nothing')
    return tuple(links[None][k] for k in NET_BASE)


SEED_MAX = 2 ** 31 - 1 - 100000   # room for lane_seed


def lane_seed(seed, lane):
    """Each lane's own net_seed (the same one gave every lane the same losses): host NETSIM's, client<N> + 1000 N."""
    m = re.fullmatch(r'client(\d{1,2})', lane)
    return seed + 1000 * int(m.group(1)) if m else seed


def expected_ini(mode, lane_bot, env=None):
    """(lane, bot, ini text) that setup writes for one "lane:bot[:mode]" with the env's STEER, LINK, MAXP, DAMAGE, NETSIM,
    NET_REORDER. Raises KeyError for an unknown mode, ValueError for a bad NETSIM, NET_REORDER, STEER (0|1), LINK (0|1), DAMAGE (0|1), MAXP (0..64)
    or lane:bot."""
    env = os.environ if env is None else env
    lane, bot, *lm = lane_bot.split(':')
    if not lane or not bot or len(lm) > 1:
        raise ValueError(f'{lane_bot!r}: want lane:bot[:mode]')
    for k, ok in (('STEER', ('0', '1')), ('LINK', ('0', '1')), ('DAMAGE', ('0', '1')), ('MAXP', tuple(str(i) for i in range(65)))):
        if k in env and env[k] not in ok:
            raise ValueError(f'{k}={env[k]!r}: want one of {ok[0]}..{ok[-1]}')
    mode = lm[0] if lm else mode
    sf, rf, st = MODES[mode]
    st = env.get('STEER', st)
    text = (f'[T2MPFix]\nsend_fix={sf}\nrecv_fix={rf}\nsteer_fix={st}\nlink_fix={env.get("LINK", int(mode == "fixed"))}\ntelemetry=1\nmax_players={env.get("MAXP", "0")}\n'
            f'damage_fix={env.get("DAMAGE", "1")}\n[qa]\nenable=1\nbot=bot_{lane}.txt\n')
    if parse_netsim(env.get('NETSIM'), env.get('NET_REORDER')):
        links = parse_links(env['NETSIM'])
        link = dict(links.get(lane, links[None]))
        link['net_seed'] = lane_seed(link['net_seed'], lane)
        text += ''.join(f'{k}={v}\n' for k, v in link.items())
        if env.get('NET_REORDER') == '1':
            text += 'net_reorder=1\n'
    return lane, bot, text


def setup(mode, *lane_bots):
    """lane_bots: "lane:bot" or "lane:bot:mode" (per-lane mode override, e.g. a player without the send fix).
    Every argument, the bots and NETSIM are checked before any lane is touched; a failure after that (a DLL copy
    while the game runs: "Permission denied") raises, so the CLI exits 1."""
    plan = [expected_ini(mode, lb) for lb in lane_bots]
    for lane, bot, _ in plan:
        if not os.path.isdir(f'{TEST}/{lane}'):
            raise ValueError(f'no lane folder {TEST}/{lane}')
        if not os.path.isfile(f'{ROOT}/tools/qa/bots/{bot}.txt'):
            raise ValueError(f'no bot tools/qa/bots/{bot}.txt')
    inis = [read_ini_text(text) for _, _, text in plan]
    if any(map(link_on, inis)) and len({ini['link_fix'] for ini in inis}) > 1:
        raise ValueError('NETSIM with link_fix on in some lanes only: the netsim takes its own lane\'s for the senders\' (netsim.h)')
    for tool in ('place.ps1', 'shot.ps1', 'input.ps1', 'unfocus.ps1'):
        shutil.copy(f'{ROOT}/tools/win/{tool}', f'{TEST}/{tool}')
    for lane, bot, ini in plan:
        d = f'{TEST}/{lane}'
        if os.environ.get('KEEP', '1') != '0' or os.path.exists(f'{d}/crash.dmp'):   # a crash is kept even with KEEP=0
            kept = keep_evidence(lane)
            if kept:
                print(f'{lane}: kept the last run\'s evidence in {os.path.relpath(kept, ROOT)}')
        shutil.copy(f'{ROOT}/mod/build/dinput.dll', f'{d}/dinput.dll')
        shutil.copy(f'{ROOT}/tools/qa/bots/{bot}.txt', f'{d}/bot_{lane}.txt')
        with open(f'{d}/T2MPFix.ini', 'w') as f:
            f.write(ini)
        fm_config(d, os.environ.get('FM', ''))
        if os.path.isdir(f'{d}/MOVIES'):            # test copies only: no cutscenes, so sessions start fast
            os.rename(f'{d}/MOVIES', f'{d}/MOVIES_off')
        for fn in ('T2MPFix_tel.csv', 'T2MPFix.log', 'qa_status.txt', 'qa_cmd.txt', 'crash.dmp'):
            if os.path.exists(f'{d}/{fn}'):
                os.remove(f'{d}/{fn}')
    print(f'setup {mode}: {lane_bots}')


NET_HOOKS = ('hb_full', 'hb_norm', 'hb_mini', 'hb_obj', 'hb_rot', 'hb_ai', 'remote_remove',
             'ghost_owner')   # main.c netsim_init
FIX_KEYS = ('send_fix', 'recv_fix', 'steer_fix', 'link_fix', 'max_players', 'damage_fix')   # the DLL's fix names = their ini keys


def log_problems(log, ini):
    """What a lane's T2MPFix.log (text, written at DLL load) says against its ini (read_ini dict): [] if the fixes
    the ini turns on are exactly the `active:` ones, every hook is MH_OK, no signature mismatch or failed hook or
    bot, and the netsim line is there with the ini's values (and its order: in order, or the reordering stress mode) iff
    the ini asks for netsim, with each of its hooks (NET_HOOKS) MH_OK."""
    bad = []
    if 'subclassed' not in log:
        bad.append('no "subclassed" line (the QA channel never came up)')
    act = re.findall(r'\] active:(.*)', log)
    want = sorted(k for k in FIX_KEYS if int(ini.get(k, '1' if k != 'max_players' else '0') or 0) > 0)
    if len(act) != 1:
        bad.append(f'{len(act)} "active:" lines')
    else:
        got = sorted(act[0].split()) if 'none (stock game)' not in act[0] else []
        if got != want:
            bad.append(f'active {got}, the ini asks for {want}')
    for name, status in re.findall(r'\] hook (\S+)\s+0x[0-9a-f]+: (\S+?),', log):
        if status != 'MH_OK':
            bad.append(f'hook {name}: {status}')
    for pat in ('signature mismatch', 'hook failed', 'MH_Initialize failed', 'bot: cannot open'):
        bad += [l.split('] ', 1)[-1] for l in log.splitlines() if pat in l]
    lines = [l.strip() for l in re.findall(r'\] netsim: (delay .*)', log)]
    if link_on(ini):
        if lines != [link_text(ini)]:
            bad.append(f'netsim lines {lines}, the ini asks for {link_text(ini)!r}')
        missing = [h for h in NET_HOOKS if not re.search(rf'\] hook {h}\s+0x[0-9a-f]+: MH_OK,', log)]
        if missing:
            bad.append(f'no MH_OK hook {", ".join(missing)} (netsim is not running)')
    elif lines:
        bad.append(f'netsim {lines[0]!r} in a lane without net_* in its ini')
    return bad


def check_ran(mode, *lane_bots):
    """CLI, after launch, with setup's arguments and env: each lane holds the ini setup would write and the DLL in
    mod/build/, and its log (from this launch: launch refuses a lane with an old log) shows those fixes active,
    the hooks in place and the netsim asked for (log_problems). Prints one line per lane; False if any is wrong.
    The log names no build, but the DLL's file is the one that loaded: only our DLL writes that log, Windows finds it next to the
    exe, and a loaded DLL's file can't be replaced (setup's copy fails while the game runs)."""
    build = sha256(f'{ROOT}/mod/build/dinput.dll')
    ok = True
    for lane, _, ini_text in [expected_ini(mode, lb) for lb in lane_bots]:
        d = f'{TEST}/{lane}'
        bad = []
        dll = sha256(f'{d}/dinput.dll') if os.path.exists(f'{d}/dinput.dll') else None
        if dll != build:
            bad.append(f'dinput.dll {(dll or "missing")[:16]} != mod/build {build[:16]}')
        ini_path = f'{d}/T2MPFix.ini'
        have = open(ini_path).read() if os.path.exists(ini_path) else None
        if have != ini_text:
            bad.append('T2MPFix.ini is not what setup writes for these arguments')
        log_path = f'{d}/T2MPFix.log'
        if not os.path.exists(log_path):
            bad.append('no T2MPFix.log')
        else:
            bad += log_problems(open(log_path, errors='replace').read(), read_ini(ini_path))
        print(f'{lane}: ' + ('ran as asked' if not bad else 'FAIL ' + '; '.join(bad)))
        ok = ok and not bad
    return ok


def exit_counts(log):
    """(frames, netsim delayed, netsim dropped) from the log's last exit line, or None without one."""
    m = re.findall(r'\] exit: frames (\d+), netsim delayed (\d+) dropped (\d+);', log)
    return tuple(map(int, m[-1])) if m else None


def net_asked(ini):
    """True if the ini (read_ini dict) asks for the netsim."""
    return link_on(ini)


def netsim_problems(exits):
    """exits: {lane: (ini dict, exit_counts or None)} of one run's lanes. Netsim ran where asked: each such lane's exit
    line shows netsim handled a heartbeat (delayed + dropped > 0: every lane receives at least the spawn heartbeats;
    an idle peer without send_fix sends only those, so delayed alone can be 0 by chance under loss), and, with delay
    jitter or stalls asked, the run's lanes delayed > 0 heartbeats in all (the observer's, in practice). [] if fine."""
    bad, delayed, want_delay = [], 0, False
    for lane, (ini, counts) in sorted(exits.items()):
        if not net_asked(ini):
            continue
        if counts is None or counts[1] + counts[2] == 0:
            bad.append(f'{lane}: netsim asked for, its exit line shows no heartbeat handled ({counts})')
        delayed += counts[1] if counts else 0
        want_delay |= any(int(ini.get(k, '0') or 0) for k in ('net_delay_ms', 'net_jitter_ms', 'net_stall_every_ms'))
    if want_delay and delayed == 0:
        bad.append('netsim delay asked for, no lane delayed a heartbeat')
    return bad


def check_quits(marker, results=None):
    """CLI (regress.sh): every run folder newer than the marker (one with a summary.json or quit.txt) ended with a normal quit of both games: its quit.txt says "<lane>: quit after" for host and
    client1 (quit_games writes "still running" or "not running before the quit" there, which the logs don't show),
    and both copied logs' exit lines say 'process exit' and show netsim ran where meta.json's ini asks for it
    (netsim_problems). Prints one line; False if a run fails or there is none."""
    results = results or RESULTS
    t = os.path.getmtime(marker)
    runs = sorted(d for d in glob.glob(os.path.join(results, '*/')) if os.path.basename(d[:-1]) != 'lanes'
                  and any(os.path.exists(d + f) and os.path.getmtime(d + f) > t for f in ('summary.json', 'quit.txt')))
    bad = []
    for d in runs:
        name = os.path.basename(d[:-1])
        quit_txt = open(d + 'quit.txt', errors='replace').read() if os.path.exists(d + 'quit.txt') else ''
        meta = json.load(open(d + 'meta.json')) if os.path.exists(d + 'meta.json') else {}
        exits = {}
        for lane in ('host', 'client1'):
            if not re.search(rf'^{lane}: quit after', quit_txt, re.M):
                bad.append(f'{name}: quit.txt has no "{lane}: quit after"')
            log = d + f'{lane}_T2MPFix.log'
            text = open(log, errors='replace').read() if os.path.exists(log) else ''
            state, counts = exit_state(text), exit_counts(text)
            if state != 'process exit':
                bad.append(f'{name}: {lane} log exit {state}')
            exits[lane] = (meta.get(lane, {}).get('ini', {}), counts)
        bad += [f'{name}: {b}' for b in netsim_problems(exits)]
    ok = bool(runs) and not bad
    print(f"{'PASS' if ok else 'FAIL'} {'normal quit, DLL exit':28s} {len(runs)} runs, {2 * len(runs)} logs and quit.txt"
          + ''.join(f'\n  {b}' for b in bad) + ('' if runs else ' (no run found)'))
    return ok


def crashes(marker, results=None):
    """CLI: crash dumps newer than the marker file under results/: a run's copy (results/<run>/*_crash.dmp) and one
    that a later setup kept (results/lanes/<time>_<lane>[_k]/crash.dmp, e.g. a failed first attempt before a good
    retry). Prints them; False if any."""
    results = results or RESULTS
    t = os.path.getmtime(marker)
    found = sorted(p for pat in ('*/*_crash.dmp', 'lanes/*/crash.dmp')
                   for p in glob.glob(os.path.join(results, pat)) if os.path.getmtime(p) > t)
    for p in found:
        print(f'CRASH {os.path.relpath(p, results)}')
    return not found


def check_unlocked(image='LogonUI.exe'):
    """A locked Windows session can't present D3D frames: every live test would fail without saying why."""
    out = subprocess.run(['tasklist.exe', '/FI', f'IMAGENAME eq {image}'], capture_output=True, text=True).stdout
    if image.split('.')[0].lower() in out.lower():
        sys.exit(f'Windows session is locked ({image} is running): unlock it before a live test')


def dll_search_normal(sock):
    """Does a Windows program started through this WSL_INTEROP socket look for DLLs in its own folder first?"""
    try:
        out = subprocess.run(['powershell.exe', '-NoProfile', '-Command', '(Get-ProcessMitigation -Id $PID).ImageLoad.PreferSystem32'],
                             capture_output=True, text=True, timeout=15, env=dict(os.environ, WSL_INTEROP=sock)).stdout
    except (OSError, subprocess.TimeoutExpired):       # a socket whose session is gone
        return False
    return out.strip() in ('OFF', 'NOTSET')


def interop_socket():
    """The WSL_INTEROP to start the games with: the shell's own if it is good, else the newest wsl.exe session's that is, else None.
    A shell that came in over SSH has none; WSL's service then starts programs with the PreferSystem32 image-load policy, which they
    can't turn off, and the game loads Windows' own dinput.dll instead of ours (WSL 3.0.5, Observed 2026-12-23)."""
    own = os.environ.get('WSL_INTEROP', '')
    if dll_search_normal(own):
        return own
    found = [s for s in glob.glob(f'{INTEROP_DIR}/*_interop') if not os.path.islink(s) and s != own]
    for sock in sorted(found, key=lambda s: int(re.sub(r'\D', '', os.path.basename(s)) or 0), reverse=True):
        if dll_search_normal(sock):
            print(f'WSL_INTEROP={sock} (the shell\'s own, "{own}", makes the games load Windows\' dinput.dll)')
            return sock
    return None


def launch(*lanes):
    """Start each lane's game and wait for its QA channel. False (nothing started) if a lane already has a
    T2MPFix.log, i.e. no setup since its last run, so that log would pass for this launch's, or if no WSL_INTEROP
    lets the games load our DLL (interop_socket); False if a lane's QA channel doesn't come up within 30 s."""
    check_unlocked()
    stale = [lane for lane in lanes if os.path.exists(f'{TEST}/{lane}/T2MPFix.log')]
    if stale:
        print(f'FAIL {stale}: T2MPFix.log from an earlier run (run setup before launch); nothing launched')
        return False
    sock = interop_socket()
    if sock is None:
        print('FAIL: started from here the games would load Windows\' own dinput.dll (PreferSystem32), and no other wsl.exe session is '
              'open: open a WSL terminal and try again; nothing launched')
        return False
    ok = True
    for lane in lanes:
        subprocess.Popen([f'{TEST}/{lane}/Thief2MP.exe'], cwd=f'{TEST}/{lane}', env=dict(os.environ, WSL_INTEROP=sock),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(2)
    for lane in lanes:
        for _ in range(60):
            log = f'{TEST}/{lane}/T2MPFix.log'
            if os.path.exists(log) and 'subclassed' in open(log).read():
                break
            time.sleep(0.5)
        else:
            print(f'FAIL {lane}: QA channel not ready' + ('' if os.path.exists(log) else
                  ' (no T2MPFix.log: the game did not load our dinput.dll)'))
            ok = False; continue
        place(lane)
        qa(lane, 'restore; activate')
    print('launched', lanes)
    return ok


def place(lane, shot=''):
    x, y = PLACE.get(lane, (0, 0))
    ps('place.ps1', '-ProcId', str(pid_of(lane)), '-X', str(x), '-Y', str(y), *(['-Shot', shot] if shot else []))


QA_LINES, QA_LINE_MAX = 64, 159   # qa.c tick(): its queue; a longer line's rest runs as a command of its own, lines past the 64th are lost


def qa(lane, cmds, wait=True):
    """Run the ';'-separated QA commands in the lane; with wait, until they are done -> qa_status.txt's text (None after 60 s).
    ValueError, with nothing written, if the DLL would split or lose one."""
    lines = [c.strip() for c in cmds.split(';') if c.strip()]
    long = [c for c in lines if len(c.encode()) > QA_LINE_MAX]
    if long or sum(not c.startswith('#') for c in lines) > QA_LINES:
        raise ValueError(f'qa {lane}: {len(lines)} commands, {len(long)} too long ({long[:1]}): the DLL takes {QA_LINES} of {QA_LINE_MAX} '
                         'characters at once')
    path = f'{TEST}/{lane}/qa_cmd.txt'
    status = f'{TEST}/{lane}/qa_status.txt'
    if os.path.exists(status):
        os.remove(status)
    with open(path + '.tmp', 'w') as f:
        f.write('\n'.join(lines) + '\n')
    os.replace(path + '.tmp', path)
    if wait:
        for _ in range(600):
            if os.path.exists(status):
                return open(status).read()
            time.sleep(0.1)
        print(f'{lane}: qa timeout')


def shot(lane, name=None):
    os.makedirs(f'{TEST}/shots', exist_ok=True)
    name = name or lane
    place(lane, f'{WIN_TEST}\\shots\\{name}.png')
    print(f'{TEST}/shots/{name}.png')


def wait_ingame(*args):
    lanes = [a for a in args if not a.isdigit()]
    timeout = int(next((a for a in args if a.isdigit()), '180'))
    t0 = time.time()
    while time.time() - t0 < timeout:
        ok = []
        for lane in lanes:
            st = qa(lane, 'status') or ''
            ok.append('local_player 0' not in st and 'local_player' in st)
        if all(ok):
            print('in game:', lanes); return True
        time.sleep(2)
    print('timeout waiting for', lanes); return False


def unfocus():
    """Injected input only works while the game window is NOT the foreground window."""
    out = ps('unfocus.ps1')
    if 'FAIL' in out:
        print(out.strip())


def park_cursor():
    """Move the mouse pointer to the bottom-right screen corner. With the QA window subclass the game keeps acting
    as if focused, and a pointer resting over its window turns the view continuously (Observed 2026-12-09)."""
    subprocess.run(['powershell.exe', '-NoProfile', '-Command',
                    'Add-Type -AssemblyName System.Windows.Forms; $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; '
                    '[System.Windows.Forms.Cursor]::Position = New-Object System.Drawing.Point(($b.Right - 1), ($b.Bottom - 1))'],
                   capture_output=True)


# Menu coordinates in the engine's mouse space (screenshot px of the 1008x786 window: ((x-4)/1.6, (y-33)/1.6)).
MENU = {'multiplayer': (312, 233), 'first_option': (310, 92), 'second_option': (310, 114), 'next': (457, 428),
        'start_game': (329, 286)}


def host_lobby(host='host'):
    """Host: main menu -> multiplayer -> host a game; stays in the lobby."""
    unfocus()
    m = MENU
    return qa(host, f"click {m['multiplayer'][0]} {m['multiplayer'][1]}; wait 1500; click {m['next'][0]} {m['next'][1]}; wait 1500;"
                    f"click {m['next'][0]} {m['next'][1]}; wait 2000; status")


def join(*clients, settle=3000):
    """Clients: main menu -> multiplayer -> join 127.0.0.1, one after the other."""
    unfocus()
    m = MENU
    for c in clients:
        qa(c, f"click {m['multiplayer'][0]} {m['multiplayer'][1]}; wait 1500; click {m['second_option'][0]} {m['second_option'][1]};"
              f"wait 500; click {m['next'][0]} {m['next'][1]}; wait 1500; click {m['next'][0]} {m['next'][1]}; wait {settle}; status")


def start(host='host'):
    """Host in the lobby: start a new game (mission 1, Normal)."""
    unfocus()
    m = MENU
    qa(host, f"click {m['next'][0]} {m['next'][1]}; wait 2000; click {m['second_option'][0]} {m['second_option'][1]}; wait 2000;"
             f"click {m['start_game'][0]} {m['start_game'][1]}; wait 2000; status")
    print('session started')


def lobby(host='host', *clients):
    """Main menu -> host lobby; clients join. Leaves the host in the lobby."""
    host_lobby(host)
    join(*(clients or ('client1',)), settle=4000)
    print('lobby filled')


def start_session(host='host', *clients):
    """Main menu -> host lobby; clients join 127.0.0.1; host starts a new game (mission 1, Normal). Parks the mouse pointer
    first: resting over a window it turned the walking bot by 39 deg at random moments (Observed 2026-12-15: facing
    errors of 18-41 deg with any DLL)."""
    park_cursor()
    host_lobby(host)
    join(*(clients or ('client1',)))
    time.sleep(2)
    start(host)


def lane_pids():
    """Thief2MP processes started from a lane folder; never a game the owner runs elsewhere."""
    out = subprocess.run(['powershell.exe', '-NoProfile', '-Command',
                          f"Get-Process Thief2MP -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -like '{WIN_TEST}\\*' }} | "
                          "Select-Object -ExpandProperty Id"], capture_output=True, text=True).stdout.split()
    return [int(p) for p in out]


def exit_state(log):
    """How the DLL's last exit went, from the text of a T2MPFix.log: 'process exit' (DLL_PROCESS_DETACH at process
    exit, the safe case), 'UNSAFE' (unloaded by the exe's FreeLibrary while hooks lead into it), 'unloaded' (unloaded,
    nothing hooked), 'exit' (an exit line from a DLL older than d87924d3, which doesn't say), None (no exit line: the
    game was killed or crashed)."""
    lines = [l for l in log.splitlines() if '] exit: ' in l]
    if not lines:
        return None
    last = lines[-1]
    for key, state in (('; process exit (', 'process exit'), ('; UNSAFE: ', 'UNSAFE'), ('; unloaded by ', 'unloaded')):
        if key in last:
            return state
    return 'exit'


def quit_games(*lanes_):
    """Quit each lane's game normally (`cmd quit_game` over the QA channel), one after the other (clients before the
    host), and wait up to 15 s for each process to end. Prints the DLL's exit_state per lane. Returns False if a game
    was not running (it crashed or was killed before the quit), did not end by itself, its exit wasn't
    'process exit', or netsim didn't run where the ini asks for it (netsim_problems; run kill() afterwards in any
    case)."""
    ok = True
    exits = {}
    for lane in lanes_:
        if pid_of(lane) is None:
            print(f'{lane}: not running before the quit')
            ok = False
            continue
        qa(lane, 'cmd quit_game', wait=False)
        t0 = time.time()
        while pid_of(lane) is not None and time.time() - t0 < 15:
            time.sleep(0.3)
        ended = pid_of(lane) is None
        log = f'{TEST}/{lane}/T2MPFix.log'
        text = open(log, errors='replace').read() if os.path.exists(log) else ''
        state, counts = exit_state(text), exit_counts(text)
        ini = read_ini(f'{TEST}/{lane}/T2MPFix.ini')
        exits[lane] = (ini, counts)
        print(f'{lane}: {"quit" if ended else "still running"} after {time.time() - t0:.1f} s, exit line: {state}'
              + (f', netsim delayed {counts[1]} dropped {counts[2]}' if counts and net_asked(ini) else ''))
        ok = ok and ended and state == 'process exit'
    bad = netsim_problems(exits)
    for b in bad:
        print(f'FAIL {b}')
    return ok and not bad


def kill():
    """Stop every game started from a lane folder (taskkill /F); False if one is still running after 20 s."""
    pids = lane_pids()
    if pids:
        subprocess.run(['taskkill.exe', '/F', *[a for p in pids for a in ('/PID', str(p))]], capture_output=True)
    for _ in range(40):
        if not lane_pids():
            break
        time.sleep(0.5)
    else:
        left = lane_pids()
        if left:
            print(f'FAIL kill: still running {left}')
            return False
    time.sleep(1)
    return True


if __name__ == '__main__':
    fn = globals()[sys.argv[1]]
    try:
        r = fn(*sys.argv[2:])
    except (KeyError, ValueError) as e:   # a bad argument (mode, lane:bot, NETSIM), found before a lane is touched
        sys.exit(f'FAIL {sys.argv[1]}: {e!r}')
    if isinstance(r, str):
        print(r)
    sys.exit(1 if r is False else 0)
