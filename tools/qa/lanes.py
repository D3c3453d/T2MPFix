"""Drive Thief2MP test lanes on the Windows desktop from WSL.

  python3 -I lanes.py setup <stock|fixed> host:idle client1:walker   copy DLL, ini, bots; clear telemetry
                                                                     (env MAXP=max_players, DAMAGE=damage_fix, STEER=steer_fix, NETSIM,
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
  python3 -I lanes.py meta host client1 [out.json]                   lane, mode, ini, DLL and FM SHA-256 (JSON)

setup first moves each lane's evidence of the previous run (T2MPFix.log, T2MPFix_tel.csv, crash.dmp, qa_status.txt)
into tools/qa/results/lanes/<time>_<lane>/ with a meta.json (see meta()), so no attempt's evidence is lost; KEEP=0
deletes it instead, as before.
"""
import hashlib, json, os, re, shutil, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEST = os.environ.get('T2_TEST_DIR')   # Windows folder with the lanes, as a WSL path
if not TEST:
    sys.exit('set T2_TEST_DIR to the Windows folder that holds the test lanes, as a WSL path')
try:
    WIN_TEST = subprocess.run(['wslpath', '-w', TEST], capture_output=True, text=True).stdout.strip()
except OSError:                            # not WSL (the offline tests in CI): only the file helpers work
    WIN_TEST = ''
PLACE = {'host': (0, 0), 'client1': (1020, 0), 'client2': (0, 640), 'client3': (1020, 640)}
MODES = {'stock': (0, 0, 0), 'fixed': (1, 1, 1), 'send_only': (1, 0, 0), 'recv_only': (0, 1, 0), 'steer_only': (0, 0, 1)}  # send, recv, steer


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
    out = {}
    if os.path.exists(path):
        for line in open(path, errors='replace'):
            k, eq, v = line.strip().partition('=')
            if eq and not k.startswith(('[', ';')):
                out[k.strip()] = v.strip()
    return out


def mode_of(ini):
    """The setup mode whose send/recv/steer flags the ini holds; 'custom' for another mix (e.g. STEER=0 on fixed)."""
    flags = tuple(int(ini.get(k, '0') or 0) for k in ('send_fix', 'recv_fix', 'steer_fix'))
    return next((m for m, f in MODES.items() if f == flags), 'custom')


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
    return {'lane': lane, 'mode': mode_of(ini) if ini else None, 'ini': ini,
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


def setup(mode, *lane_bots):
    """lane_bots: "lane:bot" or "lane:bot:mode" (per-lane mode override, e.g. a player without the send fix)."""
    for tool in ('place.ps1', 'shot.ps1', 'input.ps1', 'unfocus.ps1'):
        shutil.copy(f'{ROOT}/tools/win/{tool}', f'{TEST}/{tool}')
    for lb in lane_bots:
        lane, bot, *lm = lb.split(':')
        sf, rf, st = MODES[lm[0] if lm else mode]
        st = os.environ.get('STEER', st)
        d = f'{TEST}/{lane}'
        if os.environ.get('KEEP', '1') != '0':
            kept = keep_evidence(lane)
            if kept:
                print(f'{lane}: kept the last run\'s evidence in {os.path.relpath(kept, ROOT)}')
        shutil.copy(f'{ROOT}/mod/build/dinput.dll', f'{d}/dinput.dll')
        shutil.copy(f'{ROOT}/tools/qa/bots/{bot}.txt', f'{d}/bot_{lane}.txt')
        with open(f'{d}/T2MPFix.ini', 'w') as f:
            f.write(f'[T2MPFix]\nsend_fix={sf}\nrecv_fix={rf}\nsteer_fix={st}\ntelemetry=1\nmax_players={os.environ.get("MAXP", "0")}\ndamage_fix={os.environ.get("DAMAGE", "1")}\n[qa]\nenable=1\nbot=bot_{lane}.txt\n')
            net = os.environ.get('NETSIM')            # "delay_ms,jitter_ms,loss_pct[,seed]"
            if net:
                v = (net.split(',') + ['1'])[:4]
                f.write(f'net_delay_ms={v[0]}\nnet_jitter_ms={v[1]}\nnet_loss_pct={v[2]}\nnet_seed={v[3]}\n')
        fm_config(d, os.environ.get('FM', ''))
        if os.path.isdir(f'{d}/MOVIES'):            # test copies only: no cutscenes, so sessions start fast
            os.rename(f'{d}/MOVIES', f'{d}/MOVIES_off')
        for fn in ('T2MPFix_tel.csv', 'T2MPFix.log', 'qa_status.txt', 'qa_cmd.txt', 'crash.dmp'):
            if os.path.exists(f'{d}/{fn}'):
                os.remove(f'{d}/{fn}')
    print(f'setup {mode}: {lane_bots}')


def check_unlocked(image='LogonUI.exe'):
    """A locked Windows session can't present D3D frames: every live test would fail without saying why."""
    out = subprocess.run(['tasklist.exe', '/FI', f'IMAGENAME eq {image}'], capture_output=True, text=True).stdout
    if image.split('.')[0].lower() in out.lower():
        sys.exit(f'Windows session is locked ({image} is running): unlock it before a live test')


def launch(*lanes):
    check_unlocked()
    for lane in lanes:
        subprocess.Popen([f'{TEST}/{lane}/Thief2MP.exe'], cwd=f'{TEST}/{lane}',
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(2)
    for lane in lanes:
        for _ in range(60):
            log = f'{TEST}/{lane}/T2MPFix.log'
            if os.path.exists(log) and 'subclassed' in open(log).read():
                break
            time.sleep(0.5)
        else:
            print(f'{lane}: QA channel not ready'); continue
        place(lane)
        qa(lane, 'restore; activate')
    print('launched', lanes)


def place(lane, shot=''):
    x, y = PLACE.get(lane, (0, 0))
    ps('place.ps1', '-ProcId', str(pid_of(lane)), '-X', str(x), '-Y', str(y), *(['-Shot', shot] if shot else []))


def qa(lane, cmds, wait=True):
    path = f'{TEST}/{lane}/qa_cmd.txt'
    status = f'{TEST}/{lane}/qa_status.txt'
    if os.path.exists(status):
        os.remove(status)
    with open(path + '.tmp', 'w') as f:
        f.write('\n'.join(c.strip() for c in cmds.split(';') if c.strip()) + '\n')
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
    ps('unfocus.ps1')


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
    """Main menu -> host lobby; clients join 127.0.0.1; host starts a new game (mission 1, Normal)."""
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
    was not running (it crashed or was killed before the quit), did not end by itself, or its exit wasn't
    'process exit' (run kill() afterwards in any case)."""
    ok = True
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
        state = exit_state(open(log, errors='replace').read()) if os.path.exists(log) else None
        print(f'{lane}: {"quit" if ended else "still running"} after {time.time() - t0:.1f} s, exit line: {state}')
        ok = ok and ended and state == 'process exit'
    return ok


def kill():
    pids = lane_pids()
    if pids:
        subprocess.run(['taskkill.exe', '/F', *[a for p in pids for a in ('/PID', str(p))]], capture_output=True)
    for _ in range(40):
        if not lane_pids():
            break
        time.sleep(0.5)
    time.sleep(1)


if __name__ == '__main__':
    fn = globals()[sys.argv[1]]
    r = fn(*sys.argv[2:])
    if isinstance(r, str):
        print(r)
    sys.exit(1 if r is False else 0)
